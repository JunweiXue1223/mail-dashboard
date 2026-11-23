"""Structured-output schemas the LLM must fill (passed to Gemini as response_schema).

Field descriptions are read by the model, so they double as extraction instructions.
Keep constraints on free-text fields loose: a too-strict validator turns a usable
answer into a failed call.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.enums import EmailCategory, ExtractedStatus, JobEmailKind

_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_BRACKETED = re.compile(r"\[[^\]]*\]")


class RouterResult(BaseModel):
    """Layer 1: cheap single-label routing."""

    category: EmailCategory
    confidence: float = Field(ge=0, le=1, description="0-1, how sure you are of the category")


class JobExtraction(BaseModel):
    """Layer 2: what one job_hunt email says about one application.

    `kind` comes first so the model decides whether this is an application at all
    before it fills in a company and status.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    kind: JobEmailKind = Field(
        description="application_update only if the email is about the candidate's own "
        "candidacy for a specific role at a specific employer"
    )
    company_name: str = Field(
        min_length=1,
        description="The employer applied to; never a job board or applicant-tracking "
        'system. "Unknown" if no employer is named.',
    )
    position_title: str = Field(min_length=1, description="Role title as written in the email")
    status: ExtractedStatus = Field(description="Application stage this email indicates")
    action_required: bool = Field(
        description="True if the candidate must do something (book a slot, take an OA, reply)"
    )
    action_summary: str | None = Field(
        default=None, description="One sentence on what to do and by when; null if nothing"
    )
    deadline_or_interview_time: datetime | None = Field(
        default=None,
        description="ISO 8601 datetime of the OA deadline or interview start, with timezone "
        "offset if the email states one; null if no specific time is given",
    )

    @model_validator(mode="before")
    @classmethod
    def _legacy_kind(cls, data: Any) -> Any:
        # Extractions stored before `kind` existed were all treated as applications.
        if isinstance(data, dict) and "kind" not in data:
            return {**data, "kind": JobEmailKind.APPLICATION_UPDATE}
        return data

    @field_validator("action_summary")
    @classmethod
    def _blank_to_none(cls, v: str | None) -> str | None:
        return v or None

    @field_validator("deadline_or_interview_time")
    @classmethod
    def _assume_utc(cls, v: datetime | None) -> datetime | None:
        # Naive times are stored as UTC so the timestamptz column stays unambiguous.
        return v.replace(tzinfo=UTC) if v is not None and v.tzinfo is None else v


_STAR_RULE = (
    " Restate only what the resume says about this item; for any detail it does not state, "
    "write a bracketed prompt for the candidate, e.g. [which caching pattern you chose]."
)


class StarOutline(BaseModel):
    situation: str = Field(description="The project or role and the problem." + _STAR_RULE)
    task: str = Field(description="What the candidate was responsible for." + _STAR_RULE)
    action: str = Field(description="The steps the candidate took." + _STAR_RULE)
    result: str = Field(
        description="The outcome, using only figures that appear in the resume." + _STAR_RULE
    )

    def text(self) -> str:
        return " ".join((self.situation, self.task, self.action, self.result))


class BehavioralQuestion(BaseModel):
    question: str
    resume_evidence: str = Field(
        description="Phrase copied verbatim from the resume (project, role or achievement) "
        "that this answer is built on. Never invent experience."
    )
    star: StarOutline


class TechnicalQuestion(BaseModel):
    question: str
    focus_area: str = Field(description="Skill or topic being tested, e.g. 'SQL indexing'")
    answer_guidelines: list[str] = Field(description="Key points a strong answer covers")


class InterviewPrepContent(BaseModel):
    """Layer 3 output; stored as interview_preps.questions_and_answers."""

    behavioral_questions: list[BehavioralQuestion] = Field(min_length=3, max_length=5)
    technical_questions: list[TechnicalQuestion] = Field(min_length=3, max_length=5)

    def ungrounded(self, resume_text: str) -> list[BehavioralQuestion]:
        """Behavioral questions whose evidence is not in the resume (anti-hallucination)."""
        haystack = " ".join(resume_text.casefold().split())
        return [
            q
            for q in self.behavioral_questions
            if " ".join(q.resume_evidence.casefold().split()) not in haystack
        ]

    def unsupported_numbers(self, resume_text: str) -> list[str]:
        """Numbers in STAR outlines that the resume never mentions (invented metrics).

        Bracketed prompts like "[how much faster]" are the candidate's to fill and skipped.
        """
        allowed = set(_NUMBER.findall(resume_text))
        found: list[str] = []
        for q in self.behavioral_questions:
            for n in _NUMBER.findall(_BRACKETED.sub(" ", q.star.text())):
                if n not in allowed and n not in found:
                    found.append(n)
        return found

    def with_numbers_masked(self, numbers: list[str]) -> InterviewPrepContent:
        """Last resort after retries: replace invented figures with a fill-in prompt."""
        if not numbers:
            return self
        alternatives = "|".join(map(re.escape, numbers))
        # Same boundaries as _NUMBER: not part of a larger number, but units may follow
        # ("400ms", "3x"). A trailing % goes too, so "65%" doesn't become "[your figure]%".
        pattern = re.compile(rf"(?<![\d.,])(?:{alternatives})(?![\d.,]?\d)%?")

        def mask(text: str) -> str:
            return pattern.sub("[your figure]", text)

        copy = self.model_copy(deep=True)
        for q in copy.behavioral_questions:
            q.star = StarOutline(**{k: mask(v) for k, v in q.star.model_dump().items()})
        return copy
