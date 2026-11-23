"""initial schema: users, jobs, email_logs, interview_preps

Revision ID: 0001
Revises:
Create Date: 2026-11-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen copies of the enum values at this revision (don't import app enums here).
JOB_STATUS = ("applied", "oa", "interview", "offer", "rejected")
EMAIL_CATEGORY = ("job_hunt", "housing", "personal", "promotional", "spam")
PROCESSING_STATUS = ("pending", "done", "failed")
EMBEDDING_DIM = 768


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _ts(name: str, **kw) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("resume_text", sa.Text()),
        sa.Column("resume_embedding", Vector(EMBEDDING_DIM)),
        _ts("created_at", server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )

    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("company_name", sa.String(255), nullable=False),
        sa.Column("position_title", sa.String(255), nullable=False),
        sa.Column("company_key", sa.String(255), nullable=False),
        sa.Column("position_key", sa.String(255), nullable=False),
        sa.Column("current_status", sa.String(32), nullable=False),
        sa.Column("action_required", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("action_summary", sa.Text()),
        _ts("deadline_at"),
        _ts("created_at", server_default=sa.func.now(), nullable=False),
        _ts("updated_at", server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
        sa.UniqueConstraint(
            "user_id", "company_key", "position_key", name=op.f("uq_jobs_identity")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_jobs_user_id_users"), ondelete="CASCADE"
        ),
        sa.CheckConstraint(_in("current_status", JOB_STATUS), name=op.f("ck_jobs_job_status")),
    )
    op.create_index("ix_jobs_user_status", "jobs", ["user_id", "current_status"])

    op.create_table(
        "email_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True)),
        sa.Column("message_id", sa.String(998)),
        sa.Column("sender", sa.Text()),
        sa.Column("subject", sa.Text()),
        sa.Column("cleaned_body", sa.Text(), nullable=False),
        sa.Column("category", sa.String(32)),
        sa.Column("processing_status", sa.String(32), nullable=False),
        sa.Column("extraction", postgresql.JSONB()),
        sa.Column("error", sa.Text()),
        _ts("received_at", nullable=False),
        _ts("created_at", server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_email_logs")),
        sa.UniqueConstraint("user_id", "message_id", name=op.f("uq_email_logs_message")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_email_logs_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_email_logs_job_id_jobs"), ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            _in("category", EMAIL_CATEGORY), name=op.f("ck_email_logs_email_category")
        ),
        sa.CheckConstraint(
            _in("processing_status", PROCESSING_STATUS),
            name=op.f("ck_email_logs_processing_status"),
        ),
    )
    op.create_index("ix_email_logs_user_received", "email_logs", ["user_id", "received_at"])
    op.create_index("ix_email_logs_job_id", "email_logs", ["job_id"])

    op.create_table(
        "interview_preps",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("questions_and_answers", postgresql.JSONB(), nullable=False),
        sa.Column("company_insights", sa.Text()),
        sa.Column("model", sa.String(100)),
        _ts("created_at", server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_interview_preps")),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_interview_preps_job_id_jobs"), ondelete="CASCADE"
        ),
    )
    op.create_index("ix_interview_preps_job_id", "interview_preps", ["job_id"])


def downgrade() -> None:
    op.drop_table("interview_preps")
    op.drop_table("email_logs")
    op.drop_table("jobs")
    op.drop_table("users")
    # The vector extension is left installed; other schemas may use it.
