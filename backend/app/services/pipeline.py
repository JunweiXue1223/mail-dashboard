"""Email processing as a small state machine.

    ROUTE ──not job_hunt──▶ DONE
      │ job_hunt
      ▼
    EXTRACT ─▶ UPDATE_JOB ──moved into interview, no prep yet──▶ PREP ─▶ DONE
                    └────────────────otherwise─────────────────────────▶ DONE

Each stage commits, and its output is persisted on the email_logs row (category,
extraction, job_id). A failed run marks the row FAILED; re-running it resumes
from the stored state, so a successful LLM step is never paid for twice.
Interview prep is best-effort: if it fails, the email still counts as processed and
the reason goes to email_logs.error.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.db.models import EmailLog, Job
from app.domain.jobs import untracked_reason
from app.schemas.enums import EmailCategory, JobStatus, ProcessingStatus
from app.schemas.llm import JobExtraction
from app.services.ai import AIProvider, EmailContent, get_provider
from app.services.jobs import apply_extraction
from app.services.prep import PrepError, generate_prep, has_prep
from app.services.search import SearchClient, get_search

log = logging.getLogger(__name__)


class Stage(StrEnum):
    ROUTE = "route"
    EXTRACT = "extract"
    UPDATE_JOB = "update_job"
    PREP = "prep"
    DONE = "done"


@dataclass(frozen=True)
class PipelineDeps:
    provider: AIProvider
    search: SearchClient


@lru_cache(maxsize=1)
def default_deps() -> PipelineDeps:
    """Real clients when keys are configured, mocks otherwise."""
    settings = get_settings()
    return PipelineDeps(provider=get_provider(settings), search=get_search(settings))


@dataclass
class _Run:
    session: AsyncSession
    email: EmailLog
    deps: PipelineDeps
    job: Job | None = None
    trace: list[Stage] = field(default_factory=list)

    @property
    def content(self) -> EmailContent:
        return EmailContent(self.email.sender, self.email.subject, self.email.cleaned_body)


@dataclass(frozen=True)
class PipelineResult:
    email: EmailLog
    job: Job | None
    trace: list[Stage]


async def _route(run: _Run) -> Stage:
    if run.email.category is None:
        run.email.category = (await run.deps.provider.route(run.content)).category
    return Stage.EXTRACT if run.email.category == EmailCategory.JOB_HUNT else Stage.DONE


async def _extract(run: _Run) -> Stage:
    if run.email.extraction is None:
        extraction = await run.deps.provider.extract_job(run.content)
        run.email.extraction = extraction.model_dump(mode="json")
    return Stage.UPDATE_JOB


async def _update_job(run: _Run) -> Stage:
    extraction = JobExtraction.model_validate(run.email.extraction)
    if reason := untracked_reason(extraction.kind, extraction.company_name):
        run.email.job_id = None
        run.email.error = f"Not added to the board: {reason}."
        return Stage.DONE
    change = await apply_extraction(run.session, run.email.user_id, extraction)
    run.job = change.job
    run.email.job_id = change.job.id
    entered_interview = (
        change.job.current_status == JobStatus.INTERVIEW and change.status_changed
    )
    if entered_interview and not await has_prep(run.session, change.job.id):
        return Stage.PREP
    return Stage.DONE


async def _prep(run: _Run) -> Stage:
    assert run.job is not None
    try:
        async with run.session.begin_nested():
            await generate_prep(run.session, run.job, run.deps.provider, run.deps.search)
    except PrepError as exc:
        run.email.error = f"interview prep skipped: {exc}"
    except Exception as exc:  # noqa: BLE001  (prep must not fail the email)
        log.exception("interview prep failed for job %s", run.job.id)
        run.email.error = f"interview prep failed: {type(exc).__name__}: {exc}"
    return Stage.DONE


_HANDLERS: dict[Stage, Callable[[_Run], Awaitable[Stage]]] = {
    Stage.ROUTE: _route,
    Stage.EXTRACT: _extract,
    Stage.UPDATE_JOB: _update_job,
    Stage.PREP: _prep,
}


async def process_email(
    session: AsyncSession, email_log_id: uuid.UUID, deps: PipelineDeps | None = None
) -> PipelineResult:
    email = await session.get(EmailLog, email_log_id)
    if email is None:
        raise LookupError(f"email_log {email_log_id} not found")

    run = _Run(session=session, email=email, deps=deps or default_deps())
    email.error = None
    stage = Stage.ROUTE
    try:
        while stage is not Stage.DONE:
            run.trace.append(stage)
            stage = await _HANDLERS[stage](run)
            await session.commit()
        email.processing_status = ProcessingStatus.DONE
        await session.commit()
    except Exception as exc:
        log.exception("pipeline failed at %s for email %s", stage, email_log_id)
        await session.rollback()
        await session.refresh(email)
        email.processing_status = ProcessingStatus.FAILED
        email.error = f"{stage}: {type(exc).__name__}: {exc}"[:2000]
        await session.commit()
    return PipelineResult(email=email, job=run.job, trace=run.trace)


async def process_email_task(
    sessionmaker: async_sessionmaker[AsyncSession], deps: PipelineDeps, email_log_id: uuid.UUID
) -> None:
    """Entry point for FastAPI BackgroundTasks / a worker: owns its own session.

    process_email records failures on the row; anything escaping (e.g. the DB is down)
    is logged here so a background task never dies silently.
    """
    try:
        async with sessionmaker() as session:
            await process_email(session, email_log_id, deps)
    except Exception:
        log.exception("background processing crashed for email %s", email_log_id)
