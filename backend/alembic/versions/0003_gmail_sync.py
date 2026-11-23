"""gmail sync: email_logs.gmail_id, users.gmail_history_id / gmail_synced_at

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-10
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("gmail_history_id", sa.String(32)))
    op.add_column("users", sa.Column("gmail_synced_at", sa.DateTime(timezone=True)))
    op.add_column("email_logs", sa.Column("gmail_id", sa.String(32)))
    op.create_unique_constraint(
        op.f("uq_email_logs_gmail"), "email_logs", ["user_id", "gmail_id"]
    )


def downgrade() -> None:
    op.drop_constraint(op.f("uq_email_logs_gmail"), "email_logs", type_="unique")
    op.drop_column("email_logs", "gmail_id")
    op.drop_column("users", "gmail_synced_at")
    op.drop_column("users", "gmail_history_id")
