"""Request/response models for the HTTP API (/api/v1)."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.enums import EmailCategory, JobStatus, ProcessingStatus
from app.schemas.llm import InterviewPrepContent, JobExtraction


class APIModel(BaseModel):
    """Base for every response model."""

    @field_validator("*", mode="after")
    @classmethod
    def _utc(cls, v):
        # SQLite (tests, local smoke runs) returns naive datetimes; Postgres timestamptz
        # doesn't. Always emit an offset so browsers never read UTC as local time.
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=UTC)
        return v


class _ORM(APIModel):
    model_config = ConfigDict(from_attributes=True)


# --- emails -----------------------------------------------------------------


class EmailIngestRequest(BaseModel):
    """POST /api/v1/emails/ingest: either a raw RFC 822 message or pre-parsed fields.

    When raw_eml is given, headers and body are parsed from it and the other fields
    only fill gaps. Email content is untrusted input end to end.
    """

    raw_eml: str | None = Field(default=None, description="Full .eml source")
    message_id: str | None = None
    sender: str | None = None
    subject: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    received_at: datetime | None = None

    @model_validator(mode="after")
    def _has_content(self) -> EmailIngestRequest:
        if not (self.raw_eml or self.body_text or self.body_html):
            raise ValueError("provide raw_eml, body_text or body_html")
        return self


class EmailIngestResponse(BaseModel):
    email_log_id: uuid.UUID
    processing_status: ProcessingStatus
    duplicate: bool = Field(description="True if this Message-ID was already ingested")


class EmailLogRead(_ORM):
    id: uuid.UUID
    job_id: uuid.UUID | None
    sender: str | None
    subject: str | None
    category: EmailCategory | None
    processing_status: ProcessingStatus
    extraction: JobExtraction | None
    received_at: datetime
    gmail_id: str | None = None


class EmailLogDetail(EmailLogRead):
    cleaned_body: str
    error: str | None


# --- jobs -------------------------------------------------------------------


class JobRead(_ORM):
    id: uuid.UUID
    company_name: str
    position_title: str
    current_status: JobStatus
    action_required: bool
    action_summary: str | None
    deadline_at: datetime | None
    created_at: datetime
    updated_at: datetime


class JobCreate(BaseModel):
    """POST /api/v1/jobs: add an application by hand (e.g. one applied to outside email)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str = Field(min_length=1, max_length=255)
    position_title: str = Field(min_length=1, max_length=255)
    current_status: JobStatus = JobStatus.APPLIED
    action_required: bool = False
    action_summary: str | None = None
    deadline_at: datetime | None = None


class JobUpdate(BaseModel):
    """PATCH /api/v1/jobs/{id}: manual Kanban moves and edits (bypasses advance_status).

    Only fields present in the body change; send null to clear action_summary/deadline_at.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    current_status: JobStatus | None = None
    company_name: str | None = Field(default=None, min_length=1, max_length=255)
    position_title: str | None = Field(default=None, min_length=1, max_length=255)
    action_required: bool | None = None
    action_summary: str | None = None
    deadline_at: datetime | None = None

    @model_validator(mode="after")
    def _no_null_for_required(self) -> JobUpdate:
        required = {"current_status", "company_name", "position_title", "action_required"}
        nulls = [f for f in required & self.model_fields_set if getattr(self, f) is None]
        if nulls:
            raise ValueError(f"cannot be null: {', '.join(sorted(nulls))}")
        return self


# --- users / resume ---------------------------------------------------------


class ResumeUpdate(BaseModel):
    resume_text: str = Field(min_length=1)


class UserRead(_ORM):
    id: uuid.UUID
    email: str
    has_resume: bool


# --- interview prep ---------------------------------------------------------


class InterviewPrepRead(_ORM):
    id: uuid.UUID
    job_id: uuid.UUID
    questions_and_answers: InterviewPrepContent
    company_insights: str | None
    model: str | None
    practice_notes: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


NOTE_KEY = r"^[bt][0-4]$"


class PracticeNotesUpdate(BaseModel):
    """Merged into the stored notes; an empty string deletes that note."""

    notes: dict[Annotated[str, StringConstraints(pattern=NOTE_KEY)],
                Annotated[str, StringConstraints(max_length=10_000)]]
