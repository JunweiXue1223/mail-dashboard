"""Pull new Gmail messages into email_logs, then run each through the pipeline.

First sync (or after the history cursor expires): list a time window with a search
query. After that: Gmail's History API returns only messages added since the stored
cursor. Messages already stored (by Gmail id) are never downloaded again.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.models import EmailLog, User
from app.schemas.enums import EmailCategory, ProcessingStatus
from app.services.email_parser import from_raw
from app.services.gmail import GmailSource, HistoryExpired
from app.services.ingest import store_email
from app.services.pipeline import PipelineDeps, process_email

log = logging.getLogger(__name__)

# Gmail already knows these; trusting it saves an LLM call per message.
LABEL_CATEGORY = {"SPAM": EmailCategory.SPAM, "CATEGORY_PROMOTIONS": EmailCategory.PROMOTIONAL}
# Your own outgoing mail and chat transcripts are not inbox email.
SKIP_LABELS = frozenset({"SENT", "DRAFT", "CHAT"})
_IN_CHUNK = 500


@dataclass
class SyncResult:
    mode: Literal["window", "incremental"]
    started_at: datetime
    listed: int = 0  # ids Gmail returned
    already_had: int = 0  # stored before (by Gmail id or Message-ID)
    skipped: int = 0  # sent/draft/chat, or deleted before we could fetch it
    new: int = 0  # stored by this sync
    processed: int = 0
    failed: int = 0
    finished_at: datetime | None = None
    error: str | None = None
    new_ids: list = field(default_factory=list, repr=False)


async def _known_gmail_ids(session: AsyncSession, user_id, ids: list[str]) -> set[str]:
    known: set[str] = set()
    for i in range(0, len(ids), _IN_CHUNK):
        chunk = ids[i : i + _IN_CHUNK]
        known.update(
            await session.scalars(
                select(EmailLog.gmail_id).where(
                    EmailLog.user_id == user_id, EmailLog.gmail_id.in_(chunk)
                )
            )
        )
    return known


async def sync_gmail(
    session: AsyncSession,
    user: User,
    source: GmailSource,
    deps: PipelineDeps,
    settings: Settings,
    *,
    full: bool = False,
    days: int | None = None,
    process: bool = True,
) -> SyncResult:
    """Idempotent: an interrupted sync can simply be run again."""
    started = datetime.now(UTC)
    ids: list[str] | None = None
    cursor: str | None = None
    mode: Literal["window", "incremental"] = "incremental"

    if user.gmail_history_id and not full:
        try:
            ids, cursor = await source.added_since(user.gmail_history_id)
        except HistoryExpired:
            log.info("Gmail history cursor expired; falling back to a window sync")
    if ids is None:
        mode = "window"
        cursor = await source.current_history_id()  # taken first, so nothing slips between
        query = f"newer_than:{days or settings.gmail_initial_days}d {settings.gmail_query}"
        ids = await source.list_message_ids(query.strip(), settings.gmail_max_messages)

    result = SyncResult(mode=mode, started_at=started, listed=len(ids))
    known = await _known_gmail_ids(session, user.id, ids)
    result.already_had = len(known)

    # Gmail lists newest first; store oldest first so status changes apply in order.
    for gmail_id in reversed([i for i in ids if i not in known]):
        msg = await source.get_message(gmail_id)
        if msg is None or SKIP_LABELS.intersection(msg.label_ids):
            result.skipped += 1
            continue
        parsed = from_raw(msg.raw)
        if msg.internal_date:
            parsed = replace(parsed, received_at=msg.internal_date)
        category = next((c for lbl, c in LABEL_CATEGORY.items() if lbl in msg.label_ids), None)
        row, duplicate = await store_email(
            session, user, parsed, settings.body_char_limit, gmail_id=gmail_id, category=category
        )
        if duplicate:
            result.already_had += 1
        else:
            result.new += 1
            result.new_ids.append(row.id)

    user.gmail_history_id = cursor
    user.gmail_synced_at = datetime.now(UTC)
    await session.commit()

    if process:
        for email_id in result.new_ids:
            outcome = await process_email(session, email_id, deps)
            if outcome.email.processing_status is ProcessingStatus.FAILED:
                result.failed += 1
            else:
                result.processed += 1
    result.finished_at = datetime.now(UTC)
    return result
