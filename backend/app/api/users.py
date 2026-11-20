"""The (single) user and their resume."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.api.deps import CurrentUser, PipelineDepsDep, SessionDep, SettingsDep, read_upload
from app.schemas.api import ResumeUpdate, UserRead
from app.services.resume import (
    ResumeError,
    UnsupportedResumeType,
    extract_text,
    save_resume,
)

router = APIRouter(prefix="/me", tags=["user"])


class ResumeRead(BaseModel):
    resume_text: str | None
    has_embedding: bool


@router.get("")
async def get_me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)


@router.get("/resume")
async def get_resume(user: CurrentUser) -> ResumeRead:
    return ResumeRead(
        resume_text=user.resume_text, has_embedding=user.resume_embedding is not None
    )


async def _save(session, user, text: str, deps, settings) -> UserRead:
    try:
        await save_resume(session, user, text, deps.provider, settings.max_resume_chars)
    except ResumeError as exc:
        raise HTTPException(422, str(exc)) from None
    return UserRead.model_validate(user)


@router.put("/resume", summary="Set the resume from pasted text")
async def put_resume(
    body: ResumeUpdate,
    session: SessionDep,
    user: CurrentUser,
    deps: PipelineDepsDep,
    settings: SettingsDep,
) -> UserRead:
    return await _save(session, user, body.resume_text, deps, settings)


@router.post("/resume/file", summary="Upload the resume as .pdf, .txt or .md")
async def upload_resume(
    file: Annotated[UploadFile, File()],
    session: SessionDep,
    user: CurrentUser,
    deps: PipelineDepsDep,
    settings: SettingsDep,
) -> UserRead:
    data = await read_upload(file, settings)
    try:
        text = extract_text(file.filename or "", data)
    except ResumeError as exc:
        code = (
            415
            if isinstance(exc, UnsupportedResumeType)
            else 422
        )
        raise HTTPException(code, str(exc)) from None
    return await _save(session, user, text, deps, settings)
