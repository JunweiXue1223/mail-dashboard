"""End-to-end pipeline on SQLite: ingest .eml → route → extract → job tracker → prep."""
from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from sqlalchemy import func, select

from app.db.models import EmailLog, InterviewPrep, Job
from app.schemas.enums import EmailCategory, ExtractedStatus, JobStatus, ProcessingStatus
from app.schemas.llm import (
    BehavioralQuestion,
    InterviewPrepContent,
    JobExtraction,
    RouterResult,
    StarOutline,
    TechnicalQuestion,
)
from app.services.ai import EmailContent, MockProvider, PrepInput
from app.services.ingest import ingest_email
from app.services.pipeline import PipelineDeps, Stage, process_email
from app.services.search import NoSearch
from tests.conftest import RESUME, ingest_req

LIMIT = 4000


async def run(session, user, name, deps):
    log, duplicate = await ingest_email(session, user, ingest_req(name), LIMIT)
    return await process_email(session, log.id, deps), duplicate


async def jobs(session) -> list[Job]:
    return list(await session.scalars(select(Job).order_by(Job.created_at, Job.company_key)))


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


# --- with the mock provider (what runs when no API key is set) -------------------


async def test_application_lifecycle(session, user, mock_deps):
    r, _ = await run(session, user, "01_application_received.eml", mock_deps)
    assert r.trace == [Stage.ROUTE, Stage.EXTRACT, Stage.UPDATE_JOB]
    [job] = await jobs(session)
    assert (job.company_name, job.position_title, job.current_status) == (
        "Acme", "Backend Engineer", JobStatus.APPLIED
    )

    r, _ = await run(session, user, "02_interview_invite.eml", mock_deps)
    assert r.trace[-1] is Stage.PREP and r.email.error is None
    [job] = await jobs(session)  # "Acme Corp" deduped onto "Acme"
    assert job.current_status is JobStatus.INTERVIEW and job.action_required
    assert job.deadline_at.replace(tzinfo=None).isoformat() == "2026-11-14T15:00:00"
    prep = await session.scalar(select(InterviewPrep))
    content = InterviewPrepContent.model_validate(prep.questions_and_answers)
    assert prep.job_id == job.id and prep.model == "mock" and content.ungrounded(RESUME) == []

    r, _ = await run(session, user, "03_rejection_base64.eml", mock_deps)  # names no role
    [job] = await jobs(session)
    assert job.current_status is JobStatus.REJECTED
    assert not job.action_required and job.deadline_at is None
    assert r.email.job_id == job.id

    await run(session, user, "01_application_received.eml", mock_deps)  # duplicate: no-op
    assert (await jobs(session))[0].current_status is JobStatus.REJECTED
    assert await count(session, EmailLog) == 3


async def test_reingesting_same_message_is_a_noop(session, user, mock_deps):
    first, dup1 = await run(session, user, "02_interview_invite.eml", mock_deps)
    log, dup2 = await ingest_email(session, user, ingest_req("02_interview_invite.eml"), LIMIT)
    assert (dup1, dup2) == (False, True) and log.id == first.email.id
    await process_email(session, log.id, mock_deps)  # re-processing is idempotent too
    assert await count(session, Job) == 1 and await count(session, InterviewPrep) == 1


async def test_out_of_order_email_does_not_move_job_back(session, user, mock_deps):
    await run(session, user, "02_interview_invite.eml", mock_deps)
    await run(session, user, "01_application_received.eml", mock_deps)
    [job] = await jobs(session)
    assert job.current_status is JobStatus.INTERVIEW


async def test_non_job_emails_exit_after_routing(session, user, mock_deps):
    for name, category in [("05_housing.eml", EmailCategory.HOUSING),
                           ("06_promo_html_qp.eml", EmailCategory.PROMOTIONAL),
                           ("08_no_message_id.eml", EmailCategory.PERSONAL)]:
        r, _ = await run(session, user, name, mock_deps)
        assert r.trace == [Stage.ROUTE]
        assert (r.email.category, r.email.processing_status) == (category, ProcessingStatus.DONE)
        assert r.email.extraction is None and r.email.job_id is None
    assert await count(session, Job) == 0


async def test_separate_companies_get_separate_jobs(session, user, mock_deps):
    await run(session, user, "04_online_assessment.eml", mock_deps)
    await run(session, user, "07_forwarded_offer.eml", mock_deps)
    by_company = {j.company_name: j for j in await jobs(session)}
    assert by_company["Globex"].current_status is JobStatus.OA
    assert by_company["Initech"].current_status is JobStatus.OFFER
    assert by_company["Initech"].position_title == "Software Engineer II"


async def test_interview_without_resume_skips_prep(session, user, mock_deps):
    user.resume_text = None
    await session.commit()
    r, _ = await run(session, user, "02_interview_invite.eml", mock_deps)
    assert r.email.processing_status is ProcessingStatus.DONE
    assert r.email.error.startswith("interview prep skipped: no resume")
    assert (await jobs(session))[0].current_status is JobStatus.INTERVIEW
    assert await count(session, InterviewPrep) == 0


# --- with a scripted provider ---------------------------------------------------


def _prep(evidence: str, result: str = "r") -> InterviewPrepContent:
    bq = BehavioralQuestion(question="q", resume_evidence=evidence,
                            star=StarOutline(situation="s", task="t", action="a", result=result))
    tq = TechnicalQuestion(question="q", focus_area="f", answer_guidelines=["g"])
    return InterviewPrepContent(behavioral_questions=[bq] * 3, technical_questions=[tq] * 3)


GROUNDED = "Cut p95 API latency by 40%"
INVENTED = "Led a team of 30 engineers at Google"


@dataclass
class ScriptedProvider:
    """Interview-invite extraction; prep answers follow `prep_evidence`, one per call."""

    prep_evidence: list[str] = field(default_factory=lambda: [GROUNDED])
    prep_results: list[str] = field(default_factory=lambda: ["r"])  # STAR result per call
    extract_kind: str = "application_update"
    extract_company: str = "Acme"
    fail_extract_times: int = 0
    calls: dict[str, int] = field(default_factory=lambda: {"route": 0, "extract": 0, "prep": 0})
    prep_inputs: list[PrepInput] = field(default_factory=list)
    prep_model: str = "scripted"

    async def route(self, email: EmailContent) -> RouterResult:
        self.calls["route"] += 1
        return RouterResult(category=EmailCategory.JOB_HUNT, confidence=0.9)

    async def extract_job(self, email: EmailContent) -> JobExtraction:
        self.calls["extract"] += 1
        if self.calls["extract"] <= self.fail_extract_times:
            raise TimeoutError("model timed out")
        return JobExtraction(kind=self.extract_kind, company_name=self.extract_company,
                             position_title="Backend Engineer",
                             status=ExtractedStatus.INTERVIEW_INVITATION, action_required=True)

    async def interview_prep(self, data: PrepInput) -> InterviewPrepContent:
        self.calls["prep"] += 1
        self.prep_inputs.append(data)
        def nth(items: list[str]) -> str:
            return items[min(self.calls["prep"], len(items)) - 1]

        return _prep(nth(self.prep_evidence), nth(self.prep_results))

    async def embed(self, text: str) -> list[float]:
        return await MockProvider().embed(text)


async def test_failure_marks_failed_and_retry_resumes(session, user):
    provider = ScriptedProvider(fail_extract_times=1)
    deps = PipelineDeps(provider, NoSearch())
    r, _ = await run(session, user, "02_interview_invite.eml", deps)
    assert r.email.processing_status is ProcessingStatus.FAILED
    assert r.email.error == "extract: TimeoutError: model timed out"
    assert r.email.category is EmailCategory.JOB_HUNT  # routing result was kept
    assert await count(session, Job) == 0

    r = await process_email(session, r.email.id, deps)
    assert r.email.processing_status is ProcessingStatus.DONE and r.email.error is None
    assert provider.calls == {"route": 1, "extract": 2, "prep": 1}  # route not re-run
    assert await count(session, Job) == 1


async def test_ungrounded_prep_is_retried_with_feedback(session, user):
    provider = ScriptedProvider(prep_evidence=[INVENTED, GROUNDED])
    r, _ = await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, NoSearch()))
    assert r.email.error is None and provider.calls["prep"] == 2
    assert provider.prep_inputs[1].rejected_evidence == (INVENTED,) * 3
    assert await count(session, InterviewPrep) == 1


async def test_persistently_ungrounded_prep_is_not_stored(session, user):
    provider = ScriptedProvider(prep_evidence=[INVENTED])
    r, _ = await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, NoSearch()))
    assert r.email.processing_status is ProcessingStatus.DONE
    assert "not found in the resume" in r.email.error
    assert await count(session, InterviewPrep) == 0
    assert (await jobs(session))[0].current_status is JobStatus.INTERVIEW


async def test_prep_receives_search_insights(session, user):
    class OneHit:
        async def search(self, query, max_results=5):
            from app.services.search import SearchHit
            return [SearchHit("Acme uses Go", "https://acme.dev/stack", f"result for {query}")]

    provider = ScriptedProvider()
    await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, OneHit()))
    assert "Acme uses Go" in provider.prep_inputs[0].insights
    prep = await session.scalar(select(InterviewPrep))
    assert prep.company_insights.startswith("[Acme uses Go](https://acme.dev/stack)")


async def test_invented_star_numbers_are_retried_with_feedback(session, user):
    provider = ScriptedProvider(prep_results=["Cut latency by 65% for 12 teams", "Cut it 40%"])
    r, _ = await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, NoSearch()))
    assert r.email.error is None and provider.calls["prep"] == 2
    assert provider.prep_inputs[1].unsupported_numbers == ("65", "12")
    assert provider.prep_inputs[1].rejected_evidence == ()
    prep = await session.scalar(select(InterviewPrep))
    assert prep.questions_and_answers["behavioral_questions"][0]["star"]["result"] == "Cut it 40%"


async def test_persistently_invented_numbers_are_masked_not_refused(session, user):
    provider = ScriptedProvider(prep_results=["Cut latency by 65% in 2 weeks (40% p95)"])
    r, _ = await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, NoSearch()))
    assert r.email.error is None and provider.calls["prep"] == 2
    prep = await session.scalar(select(InterviewPrep))
    result = prep.questions_and_answers["behavioral_questions"][0]["star"]["result"]
    assert result == "Cut latency by [your figure] in [your figure] weeks (40% p95)"


@pytest.mark.parametrize(
    ("kind", "company", "note"),
    [
        ("account_notice", "Acme", "not an application update (account notice)"),
        ("application_update", "Employment Hero",
         "Employment Hero is a job platform, not the employer"),
        ("application_update", "Unknown", "the email doesn't name the employer"),
    ],
)
async def test_non_applications_never_reach_the_board(session, user, kind, company, note):
    provider = ScriptedProvider(extract_kind=kind, extract_company=company)
    r, _ = await run(session, user, "02_interview_invite.eml", PipelineDeps(provider, NoSearch()))
    assert r.email.processing_status is ProcessingStatus.DONE
    assert r.email.error == f"Not added to the board: {note}."
    assert r.email.extraction["kind"] == kind and r.email.job_id is None
    assert await count(session, Job) == 0 and provider.calls["prep"] == 0
