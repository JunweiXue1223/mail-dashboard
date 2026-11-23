"""Email ingestion (webhook / .eml upload) and the email log feed."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    PipelineDepsDep,
    SessionDep,
    SessionmakerDep,
    SettingsDep,
    not_found,
    read_upload,
    require_ingest_token,
)
from app.db.models import EmailLog
from app.schemas.api import EmailIngestRequest, EmailIngestResponse, EmailLogDetail, EmailLogRead
from app.schemas.enums import EmailCategory, ProcessingStatus
from app.services.ingest import ingest_email
from app.services.pipeline import process_email_task

router = APIRouter(prefix="/emails", tags=["emails"])


async def _ingest_and_schedule(
    req: EmailIngestRequest,
    session, user, settings, maker, deps, background: BackgroundTasks,
) -> EmailIngestResponse:
    log, duplicate = await ingest_email(session, user, req, settings.body_char_limit)
    if not duplicate:
        background.add_task(process_email_task, maker, deps, log.id)
    return EmailIngestResponse(
        email_log_id=log.id, processing_status=log.processing_status, duplicate=duplicate
    )


@router.post(
    "/ingest",
    status_code=202,
    dependencies=[Depends(require_ingest_token)],
    summary="Ingest one email (raw .eml text or parsed fields); processed in the background",
)
async def ingest(
    req: EmailIngestRequest,
    background: BackgroundTasks,
    session: SessionDep,
    user: CurrentUser,
    settings: SettingsDep,
    maker: SessionmakerDep,
    deps: PipelineDepsDep,
) -> EmailIngestResponse:
    return await _ingest_and_schedule(req, session, user, settings, maker, deps, background)


@router.post(
    "/ingest/eml",
    status_code=202,
    dependencies=[Depends(require_ingest_token)],
    summary="Upload a .eml file",
)
async def ingest_eml_file(
    file: Annotated[UploadFile, File(description="RFC 822 message (.eml)")],
    background: BackgroundTasks,
    session: SessionDep,
    user: CurrentUser,
    settings: SettingsDep,
    maker: SessionmakerDep,
    deps: PipelineDepsDep,
) -> EmailIngestResponse:
    raw = await read_upload(file, settings)
    req = EmailIngestRequest(raw_eml=raw.decode("utf-8", errors="replace"))
    return await _ingest_and_schedule(req, session, user, settings, maker, deps, background)


class RetryFailedResponse(BaseModel):
    queued: int


async def _process_many(maker, deps, ids: list[uuid.UUID]) -> None:
    for email_id in ids:  # one at a time: keeps within the AI provider's rate limits
        await process_email_task(maker, deps, email_id)


@router.post(
    "/retry-failed",
    status_code=202,
    summary="Re-run every failed email (e.g. after a rate limit), resuming where each stopped",
)
async def retry_failed(
    background: BackgroundTasks,
    session: SessionDep,
    user: CurrentUser,
    maker: SessionmakerDep,
    deps: PipelineDepsDep,
) -> RetryFailedResponse:
    failed = list(
        await session.scalars(
            select(EmailLog)
            .where(EmailLog.user_id == user.id,
                   EmailLog.processing_status == ProcessingStatus.FAILED)
            .order_by(EmailLog.received_at)
        )
    )
    for email in failed:
        email.processing_status = ProcessingStatus.PENDING
        email.error = None
    await session.commit()
    if failed:
        background.add_task(_process_many, maker, deps, [e.id for e in failed])
    return RetryFailedResponse(queued=len(failed))


@router.get("", summary="Email log feed, newest first")
async def list_emails(
    session: SessionDep,
    user: CurrentUser,
    category: EmailCategory | None = None,
    processing_status: ProcessingStatus | None = None,
    job_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EmailLogRead]:
    q = select(EmailLog).where(EmailLog.user_id == user.id)
    if category is not None:
        q = q.where(EmailLog.category == category)
    if processing_status is not None:
        q = q.where(EmailLog.processing_status == processing_status)
    if job_id is not None:
        q = q.where(EmailLog.job_id == job_id)
    q = q.order_by(EmailLog.received_at.desc(), EmailLog.id).limit(limit).offset(offset)
    return [EmailLogRead.model_validate(e) for e in await session.scalars(q)]


async def _get_email(session, user, email_id: uuid.UUID) -> EmailLog:
    email = await session.get(EmailLog, email_id)
    if email is None or email.user_id != user.id:
        raise not_found("email")
    return email


@router.get("/{email_id}")
async def get_email(email_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> EmailLogDetail:
    return EmailLogDetail.model_validate(await _get_email(session, user, email_id))


@router.post(
    "/{email_id}/reprocess",
    status_code=202,
    summary="Run the pipeline again (reset=true also discards the stored category/extraction)",
)
async def reprocess_email(
    email_id: uuid.UUID,
    background: BackgroundTasks,
    session: SessionDep,
    user: CurrentUser,
    maker: SessionmakerDep,
    deps: PipelineDepsDep,
    reset: bool = False,
) -> EmailIngestResponse:
    # Allowed for pending rows too: a server restart can strand one mid-pipeline, and
    # re-running is idempotent. Reset does not undo status changes already applied to a job.
    email = await _get_email(session, user, email_id)
    if reset:
        email.category = None
        email.extraction = None
        email.job_id = None
    email.processing_status = ProcessingStatus.PENDING
    email.error = None
    await session.commit()
    background.add_task(process_email_task, maker, deps, email.id)
    return EmailIngestResponse(
        email_log_id=email.id, processing_status=email.processing_status, duplicate=False
    )
