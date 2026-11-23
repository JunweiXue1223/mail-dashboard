"""SQLAlchemy 2.0 models. Every schema change needs a matching Alembic revision."""
from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import EMBEDDING_DIM
from app.db.base import Base
from app.schemas.enums import EmailCategory, JobStatus, ProcessingStatus


def _str_enum(cls: type[StrEnum], name: str) -> Enum:
    """VARCHAR + CHECK constraint storing the enum *values* (not member names)."""
    return Enum(
        cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
        validate_strings=True,
    )


# JSONB on Postgres, plain JSON elsewhere (SQLite in offline tests).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(Uuid, primary_key=True, default=uuid.uuid4)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# passive_deletes: the DB enforces ON DELETE CASCADE / SET NULL, so the ORM never has to
# lazy-load children (which async sessions cannot do) just to delete a parent.


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    resume_text: Mapped[str | None] = mapped_column(Text)
    resume_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Gmail History API cursor: the next sync asks for changes after this point.
    gmail_history_id: Mapped[str | None] = mapped_column(String(32))
    gmail_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()

    jobs: Mapped[list[Job]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def has_resume(self) -> bool:
        return bool(self.resume_text)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        # Dedup anchor: one row per (user, normalized company, normalized title).
        UniqueConstraint("user_id", "company_key", "position_key", name="uq_jobs_identity"),
        Index("ix_jobs_user_status", "user_id", "current_status"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    company_name: Mapped[str] = mapped_column(String(255), nullable=False)
    position_title: Mapped[str] = mapped_column(String(255), nullable=False)
    company_key: Mapped[str] = mapped_column(String(255), nullable=False)
    position_key: Mapped[str] = mapped_column(String(255), nullable=False)
    current_status: Mapped[JobStatus] = mapped_column(
        _str_enum(JobStatus, "job_status"), nullable=False, default=JobStatus.APPLIED
    )
    action_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    action_summary: Mapped[str | None] = mapped_column(Text)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    user: Mapped[User] = relationship(back_populates="jobs")
    email_logs: Mapped[list[EmailLog]] = relationship(back_populates="job", passive_deletes=True)
    interview_preps: Mapped[list[InterviewPrep]] = relationship(
        back_populates="job", cascade="all, delete-orphan", passive_deletes=True
    )


class EmailLog(Base):
    __tablename__ = "email_logs"
    __table_args__ = (
        # Re-ingesting the same message is a no-op (NULL message_ids never collide).
        UniqueConstraint("user_id", "message_id", name="uq_email_logs_message"),
        UniqueConstraint("user_id", "gmail_id", name="uq_email_logs_gmail"),
        Index("ix_email_logs_user_received", "user_id", "received_at"),
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    message_id: Mapped[str | None] = mapped_column(String(998))  # RFC 5322 Message-ID
    gmail_id: Mapped[str | None] = mapped_column(String(32))  # set when synced from Gmail
    sender: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    cleaned_body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[EmailCategory | None] = mapped_column(
        _str_enum(EmailCategory, "email_category")
    )  # NULL until the router has run
    processing_status: Mapped[ProcessingStatus] = mapped_column(
        _str_enum(ProcessingStatus, "processing_status"),
        nullable=False,
        default=ProcessingStatus.PENDING,
    )
    extraction: Mapped[dict[str, Any] | None] = mapped_column(JSONType)  # JobExtraction dump
    error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = _created_at()

    job: Mapped[Job | None] = relationship(back_populates="email_logs")


class InterviewPrep(Base):
    __tablename__ = "interview_preps"

    id: Mapped[uuid.UUID] = _uuid_pk()
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    questions_and_answers: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    company_insights: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(100))  # "mock" when no API key
    # Candidate's own practice notes, keyed by question ("b0".."b4", "t0".."t4").
    practice_notes: Mapped[dict[str, str]] = mapped_column(
        JSONType, nullable=False, default=dict, server_default=text("'{}'")
    )
    created_at: Mapped[datetime] = _created_at()

    job: Mapped[Job] = relationship(back_populates="interview_preps")
