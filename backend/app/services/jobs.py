"""Apply one email's JobExtraction to the tracker: find or create the job, advance it."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Job
from app.domain.jobs import (
    EXTRACTED_TO_JOB,
    TERMINAL,
    UNKNOWN_TITLE,
    JobKey,
    advance_status,
    company_key,
    find_matching_job,
    is_unknown_title,
    position_key,
)
from app.schemas.enums import JobStatus
from app.schemas.llm import JobExtraction


@dataclass
class JobChange:
    job: Job
    previous_status: JobStatus | None  # None = job was created by this email

    @property
    def status_changed(self) -> bool:
        return self.previous_status != self.job.current_status


async def _user_job_keys(session: AsyncSession, user_id) -> list[JobKey]:
    rows = await session.execute(
        select(Job.id, Job.company_key, Job.position_key)
        .where(Job.user_id == user_id)
        .order_by(Job.created_at)
    )
    return [JobKey(*r) for r in rows]


async def apply_extraction(session: AsyncSession, user_id, ex: JobExtraction) -> JobChange:
    """Idempotent: applying the same extraction twice leaves the job unchanged."""
    ckey, pkey = company_key(ex.company_name), position_key(ex.position_title)
    incoming = EXTRACTED_TO_JOB[ex.status]

    job_id = find_matching_job(await _user_job_keys(session, user_id), ckey, pkey)
    if job_id is None:
        job = await _create_job(session, user_id, ex, ckey, pkey, incoming)
        if job is not None:
            return JobChange(job=job, previous_status=None)
        # Lost a race with a concurrent insert of the same identity: fall through to update.
        job_id = find_matching_job(await _user_job_keys(session, user_id), ckey, pkey)
        assert job_id is not None

    job = await session.get_one(Job, job_id)
    previous = job.current_status
    job.current_status = advance_status(previous, incoming)

    if is_unknown_title(job.position_key) and not is_unknown_title(pkey):
        job.position_title, job.position_key = ex.position_title, pkey  # learned the role

    if job.current_status != previous:
        _set_action(job, ex)
    elif ex.action_required and job.current_status not in TERMINAL:
        _set_action(job, ex)  # e.g. a reschedule: same stage, new time
    await session.flush()
    return JobChange(job=job, previous_status=previous)


def _set_action(job: Job, ex: JobExtraction) -> None:
    if job.current_status in TERMINAL:
        job.action_required, job.action_summary, job.deadline_at = False, None, None
        return
    job.action_required = ex.action_required
    job.action_summary = ex.action_summary
    job.deadline_at = ex.deadline_or_interview_time


async def _create_job(
    session: AsyncSession, user_id, ex: JobExtraction, ckey: str, pkey: str, status: JobStatus
) -> Job | None:
    unknown = is_unknown_title(pkey)
    job = Job(
        user_id=user_id,
        company_name=ex.company_name,
        position_title=UNKNOWN_TITLE if unknown else ex.position_title,
        company_key=ckey,
        position_key=position_key(UNKNOWN_TITLE) if unknown else pkey,
        current_status=status,
    )
    _set_action(job, ex)
    try:
        async with session.begin_nested():
            session.add(job)
    except IntegrityError:
        return None
    return job
