"""FastAPI dependencies. All of them read from app.state (see main.create_app)."""
from __future__ import annotations

import hmac
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import User
from app.services.ingest import get_or_create_user
from app.services.pipeline import PipelineDeps


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_sessionmaker_dep(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.sessionmaker


def get_pipeline_deps(request: Request) -> PipelineDeps:
    return request.app.state.pipeline_deps


async def get_db(
    maker: Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker_dep)],
) -> AsyncIterator[AsyncSession]:
    async with maker() as session:
        yield session


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
SessionDep = Annotated[AsyncSession, Depends(get_db)]
PipelineDepsDep = Annotated[PipelineDeps, Depends(get_pipeline_deps)]
SessionmakerDep = Annotated[async_sessionmaker[AsyncSession], Depends(get_sessionmaker_dep)]


async def current_user(session: SessionDep, settings: SettingsDep) -> User:
    """Single-user MVP: everything belongs to DEFAULT_USER_EMAIL. Swap for real auth later."""
    return await get_or_create_user(session, settings.default_user_email)


CurrentUser = Annotated[User, Depends(current_user)]


def require_api_token(
    settings: SettingsDep,
    x_api_token: Annotated[str | None, Header()] = None,
) -> None:
    """Gate for the whole /api/v1 surface once API_TOKEN is set (deployed setups)."""
    if settings.api_token and not hmac.compare_digest(
        x_api_token or "", settings.api_token
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing X-API-Token")


def require_ingest_token(
    settings: SettingsDep,
    x_ingest_token: Annotated[str | None, Header()] = None,
) -> None:
    if settings.ingest_token and not hmac.compare_digest(
        x_ingest_token or "", settings.ingest_token
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or missing X-Ingest-Token")


async def read_upload(file: UploadFile, settings: Settings) -> bytes:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "file too large")
    return data


def not_found(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")
