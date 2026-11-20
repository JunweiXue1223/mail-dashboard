"""Store an incoming email as a pending email_logs row (idempotent on Message-ID)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import EmailLog, User
from app.schemas.api import EmailIngestRequest
from app.schemas.enums import EmailCategory, ProcessingStatus
from app.services.cleaner import clean_body, mask_secrets
from app.services.email_parser import ParsedEmail, from_request


async def get_or_create_user(session: AsyncSession, email: str) -> User:
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email)
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            user = await session.scalar(select(User).where(User.email == email))
    return user


async def _existing(session: AsyncSession, user_id, message_id: str) -> EmailLog | None:
    return await session.scalar(
        select(EmailLog).where(EmailLog.user_id == user_id, EmailLog.message_id == message_id)
    )


async def ingest_email(
    session: AsyncSession, user: User, req: EmailIngestRequest, body_limit: int
) -> tuple[EmailLog, bool]:
    """Returns (row, duplicate). Processing is a separate step (pipeline.process_email)."""
    return await store_email(session, user, from_request(req), body_limit)


async def store_email(
    session: AsyncSession,
    user: User,
    parsed: ParsedEmail,
    body_limit: int,
    *,
    gmail_id: str | None = None,
    category: EmailCategory | None = None,
) -> tuple[EmailLog, bool]:
    """Insert a pending email_logs row; (existing row, True) if the Message-ID is known.

    `category` pre-fills the router's answer (e.g. from Gmail's own Promotions/Spam
    labels), so the pipeline skips that LLM call.
    """
    if existing := await _existing(session, user.id, parsed.message_id):
        if gmail_id and existing.gmail_id is None:  # imported as .eml earlier: link it
            existing.gmail_id = gmail_id
            await session.commit()
        return existing, True

    log = EmailLog(
        user_id=user.id,
        message_id=parsed.message_id,
        gmail_id=gmail_id,
        category=category,
        sender=parsed.sender,
        subject=mask_secrets(parsed.subject) if parsed.subject else None,
        cleaned_body=clean_body(parsed.body_text, parsed.body_html, body_limit),
        received_at=parsed.received_at,
        processing_status=ProcessingStatus.PENDING,
    )
    session.add(log)
    try:
        await session.commit()
    except IntegrityError:  # concurrent ingest of the same message
        await session.rollback()
        existing = await _existing(session, user.id, parsed.message_id)
        assert existing is not None
        return existing, True
    return log, False
