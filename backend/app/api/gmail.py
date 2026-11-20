"""Gmail sync: status and a background "sync now". Sign-in itself is CLI-only."""
from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.api.deps import CurrentUser, SettingsDep
from app.core.config import Settings
from app.db.models import User
from app.schemas.api import APIModel
from app.services.gmail import AUTH_HINT, GmailNotConnected, GmailSource
from app.services.gmail_sync import SyncResult, sync_gmail

log = logging.getLogger(__name__)
router = APIRouter(prefix="/gmail", tags=["gmail"])

GmailSourceFactory = Callable[[Settings], Awaitable[GmailSource]]


@dataclass
class GmailSyncState:
    """Per-process: one sync at a time, and the outcome of the last one."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last: SyncResult | None = None


class SyncResultRead(APIModel):
    mode: str
    started_at: datetime
    finished_at: datetime | None
    listed: int
    already_had: int
    skipped: int
    new: int
    processed: int
    failed: int
    error: str | None


class GmailStatus(APIModel):
    configured: bool  # OAuth client file present
    authorized: bool  # a token exists (it may still need a refresh)
    running: bool
    last_synced_at: datetime | None
    last_result: SyncResultRead | None
    hint: str | None


def _read(r: SyncResult | None) -> SyncResultRead | None:
    return SyncResultRead.model_validate(r, from_attributes=True) if r else None


@router.get("/status")
async def status(request: Request, user: CurrentUser, settings: SettingsDep) -> GmailStatus:
    state: GmailSyncState = request.app.state.gmail
    configured = settings.gmail_credentials_path.exists()
    authorized = settings.gmail_token_path.exists()
    hint = None
    if not configured:
        hint = f"Put the OAuth client file at {settings.gmail_credentials_path}, then {AUTH_HINT}."
    elif not authorized:
        hint = f"Gmail is not connected; {AUTH_HINT}."
    return GmailStatus(
        configured=configured,
        authorized=authorized,
        running=state.lock.locked(),
        last_synced_at=user.gmail_synced_at,
        last_result=_read(state.last),
        hint=hint,
    )


async def _run_sync(app_state, source: GmailSource, user_id: uuid.UUID, full: bool) -> None:
    state: GmailSyncState = app_state.gmail
    started = datetime.now().astimezone()
    try:
        async with app_state.sessionmaker() as session:
            user = await session.get_one(User, user_id)
            state.last = await sync_gmail(
                session, user, source, app_state.pipeline_deps, app_state.settings, full=full
            )
    except Exception as exc:  # noqa: BLE001  (reported through /status)
        log.exception("Gmail sync failed")
        state.last = SyncResult(mode="window" if full else "incremental", started_at=started,
                                finished_at=datetime.now().astimezone(),
                                error=f"{type(exc).__name__}: {exc}"[:500])
    finally:
        state.lock.release()


@router.post("/sync", status_code=202, summary="Fetch new Gmail messages and process them")
async def sync(
    request: Request,
    background: BackgroundTasks,
    user: CurrentUser,
    settings: SettingsDep,
    full: bool = False,
) -> GmailStatus:
    state: GmailSyncState = request.app.state.gmail
    if state.lock.locked():
        raise HTTPException(409, "a Gmail sync is already running")
    await state.lock.acquire()
    try:
        factory: GmailSourceFactory = request.app.state.gmail_source_factory
        source = await factory(settings)  # fails fast on a missing/expired sign-in
    except GmailNotConnected as exc:
        state.lock.release()
        raise HTTPException(409, str(exc)) from None
    except Exception:
        state.lock.release()
        raise
    background.add_task(_run_sync, request.app.state, source, user.id, full)
    return await status(request, user, settings)
