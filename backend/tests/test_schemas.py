from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.api import EmailIngestRequest, InterviewPrepRead
from app.schemas.enums import ExtractedStatus
from app.schemas.llm import (
    BehavioralQuestion,
    InterviewPrepContent,
    JobExtraction,
    RouterResult,
    StarOutline,
    TechnicalQuestion,
)


def _extraction(**over):
    data = {
        "company_name": "  Acme Corp ",
        "position_title": "Backend Engineer",
        "status": "interview_invitation",
        "action_required": True,
        "action_summary": "Book a slot by Friday",
        "deadline_or_interview_time": "2026-11-14T15:00:00-08:00",
    }
    return JobExtraction.model_validate({**data, **over})


def test_job_extraction_parses_llm_json():
    raw = _extraction().model_dump_json()
    parsed = JobExtraction.model_validate_json(raw)
    assert parsed.company_name == "Acme Corp"
    assert parsed.status is ExtractedStatus.INTERVIEW_INVITATION
    assert parsed.deadline_or_interview_time.utcoffset().total_seconds() == -8 * 3600


def test_job_extraction_rejects_unknown_status():
    with pytest.raises(ValidationError):
        _extraction(status="ghosted")


def test_job_extraction_naive_time_assumed_utc_and_blank_summary_is_null():
    e = _extraction(deadline_or_interview_time="2026-11-14T15:00:00", action_summary="")
    assert e.deadline_or_interview_time == datetime(2026, 11, 14, 15, tzinfo=UTC)
    assert e.action_summary is None


def test_job_extraction_requires_company():
    with pytest.raises(ValidationError):
        _extraction(company_name="   ")


def test_router_confidence_bounds():
    assert RouterResult(category="housing", confidence=0.9).category == "housing"
    with pytest.raises(ValidationError):
        RouterResult(category="housing", confidence=1.5)
    with pytest.raises(ValidationError):
        RouterResult(category="newsletter", confidence=0.5)


def _bq(evidence: str) -> BehavioralQuestion:
    return BehavioralQuestion(
        question="Tell me about a time you improved performance.",
        resume_evidence=evidence,
        star=StarOutline(situation="s", task="t", action="a", result="r"),
    )


def _tq() -> TechnicalQuestion:
    return TechnicalQuestion(question="How do B-tree indexes work?", focus_area="SQL",
                             answer_guidelines=["page splits", "range scans"])


RESUME = "Built a Gmail   dashboard that classifies email with Gemini.\nCut p95 latency by 40%."


def test_prep_question_count_bounds():
    InterviewPrepContent(behavioral_questions=[_bq("x")] * 3, technical_questions=[_tq()] * 5)
    with pytest.raises(ValidationError):
        InterviewPrepContent(behavioral_questions=[_bq("x")] * 2, technical_questions=[_tq()] * 3)
    with pytest.raises(ValidationError):
        InterviewPrepContent(behavioral_questions=[_bq("x")] * 3, technical_questions=[_tq()] * 6)


def test_prep_flags_ungrounded_behavioral_answers():
    good = [_bq("built a gmail dashboard"), _bq("Cut p95 latency by 40%"), _bq("classifies email")]
    prep = InterviewPrepContent(behavioral_questions=good, technical_questions=[_tq()] * 3)
    assert prep.ungrounded(RESUME) == []

    invented = _bq("Led a team of 12 at Google")
    prep = InterviewPrepContent(behavioral_questions=[*good, invented],
                                technical_questions=[_tq()] * 3)
    assert prep.ungrounded(RESUME) == [invented]


def test_prep_read_validates_stored_jsonb():
    content = InterviewPrepContent(behavioral_questions=[_bq("x")] * 3,
                                   technical_questions=[_tq()] * 3)
    row = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "questions_and_answers": content.model_dump(mode="json"),
        "company_insights": None,
        "model": "mock",
        "created_at": "2026-11-10T00:00:00Z",
    }
    assert InterviewPrepRead.model_validate(row).questions_and_answers == content


def test_ingest_request_needs_content():
    with pytest.raises(ValidationError):
        EmailIngestRequest(subject="hi")
    assert EmailIngestRequest(raw_eml="Subject: hi\n\nbody").raw_eml
    assert EmailIngestRequest(body_html="<p>hi</p>").body_html


def _bq_star(result: str) -> BehavioralQuestion:
    return BehavioralQuestion(
        question="q", resume_evidence="x",
        star=StarOutline(situation="s", task="t", action="a", result=result),
    )


def test_unsupported_numbers_only_flags_figures_missing_from_resume():
    prep = InterviewPrepContent(
        behavioral_questions=[
            _bq_star("Cut p95 latency by 40%"),                       # both in resume
            _bq_star("Saved $1,200 a month across 12 services"),      # invented
            _bq_star("Improved it by [how much, e.g. 25%] in 3 sprints"),  # bracket skipped
        ],
        technical_questions=[_tq()] * 3,
    )
    resume = "Cut p95 API latency by 40% with Redis"
    assert prep.unsupported_numbers(resume) == ["1,200", "12", "3"]


def test_with_numbers_masked_keeps_resume_figures():
    prep = InterviewPrepContent(
        behavioral_questions=[_bq_star("From 400ms to 240ms, a 40% cut")] * 3,
        technical_questions=[_tq()] * 3,
    )
    masked = prep.with_numbers_masked(["400", "240"])
    assert masked.behavioral_questions[0].star.result == (
        "From [your figure]ms to [your figure]ms, a 40% cut"
    )
    assert prep.behavioral_questions[0].star.result.startswith("From 400ms")  # original intact


def test_extraction_kind_is_required_for_the_model_but_defaults_for_stored_rows():
    from app.schemas.enums import JobEmailKind

    assert "kind" in JobExtraction.model_json_schema()["required"]
    assert list(JobExtraction.model_fields)[0] == "kind"  # decided before company/status
    legacy = {"company_name": "Acme", "position_title": "SWE", "status": "applied",
              "action_required": False}
    assert JobExtraction.model_validate(legacy).kind is JobEmailKind.APPLICATION_UPDATE
