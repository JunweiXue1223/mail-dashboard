"""Job tracker (Kanban) and per-job interview prep."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, PipelineDepsDep, SessionDep, not_found
from app.db.models import InterviewPrep, Job
from app.domain.jobs import company_key, position_key
from app.schemas.api import (
    InterviewPrepRead,
    JobCreate,
    JobRead,
    JobUpdate,
    PracticeNotesUpdate,
)
from app.schemas.enums import JobStatus
from app.services.ai import AIProviderError
from app.services.prep import PrepError, generate_prep

router = APIRouter(prefix="/jobs", tags=["jobs"])
prep_router = APIRouter(prefix="/interview-preps", tags=["jobs"])

_DUPLICATE = "a job with this company and title already exists"


@router.get("", summary="All jobs; the frontend groups them into Kanban columns by status")
async def list_jobs(
    session: SessionDep,
    user: CurrentUser,
    status_filter: Annotated[JobStatus | None, Query(alias="status")] = None,
) -> list[JobRead]:
    q = select(Job).where(Job.user_id == user.id)
    if status_filter is not None:
        q = q.where(Job.current_status == status_filter)
    q = q.order_by(Job.updated_at.desc(), Job.id)
    return [JobRead.model_validate(j) for j in await session.scalars(q)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_job(body: JobCreate, session: SessionDep, user: CurrentUser) -> JobRead:
    job = Job(
        user_id=user.id,
        company_key=company_key(body.company_name),
        position_key=position_key(body.position_title),
        **body.model_dump(),
    )
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, _DUPLICATE) from None
    await session.refresh(job)
    return JobRead.model_validate(job)


async def _get_job(session, user, job_id: uuid.UUID) -> Job:
    job = await session.get(Job, job_id)
    if job is None or job.user_id != user.id:
        raise not_found("job")
    return job


@router.get("/{job_id}")
async def get_job(job_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> JobRead:
    return JobRead.model_validate(await _get_job(session, user, job_id))


@router.patch("/{job_id}", summary="Move a card or edit a job (sets status directly)")
async def update_job(
    job_id: uuid.UUID, body: JobUpdate, session: SessionDep, user: CurrentUser
) -> JobRead:
    job = await _get_job(session, user, job_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(job, field, value)
    job.company_key = company_key(job.company_name)
    job.position_key = position_key(job.position_title)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, _DUPLICATE) from None
    await session.refresh(job)
    return JobRead.model_validate(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(job_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> Response:
    """Its emails stay in the log (job_id becomes null); its interview preps are deleted."""
    job = await _get_job(session, user, job_id)
    await session.delete(job)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{job_id}/interview-prep", summary="Prep sets for a job, newest first")
async def list_preps(
    job_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> list[InterviewPrepRead]:
    await _get_job(session, user, job_id)
    preps = await session.scalars(
        select(InterviewPrep)
        .where(InterviewPrep.job_id == job_id)
        .order_by(InterviewPrep.created_at.desc(), InterviewPrep.id)
    )
    return [InterviewPrepRead.model_validate(p) for p in preps]


@router.post(
    "/{job_id}/interview-prep",
    status_code=status.HTTP_201_CREATED,
    summary="Generate a new prep set now (synchronous: one search + one or two LLM calls)",
)
async def create_prep(
    job_id: uuid.UUID, session: SessionDep, user: CurrentUser, deps: PipelineDepsDep
) -> InterviewPrepRead:
    job = await _get_job(session, user, job_id)
    try:
        prep = await generate_prep(session, job, deps.provider, deps.search)
    except PrepError as exc:
        await session.rollback()
        raise HTTPException(422, str(exc)) from None
    except AIProviderError as exc:
        await session.rollback()
        raise HTTPException(503 if exc.retryable else 502, str(exc)) from None
    await session.commit()
    await session.refresh(prep)
    return InterviewPrepRead.model_validate(prep)


@prep_router.patch("/{prep_id}/notes", summary="Merge practice notes (empty string deletes)")
async def update_notes(
    prep_id: uuid.UUID, body: PracticeNotesUpdate, session: SessionDep, user: CurrentUser
) -> InterviewPrepRead:
    prep = await session.get(InterviewPrep, prep_id)
    if prep is None:
        raise not_found("interview prep")
    await _get_job(session, user, prep.job_id)  # ownership check
    notes = dict(prep.practice_notes or {})
    for key, value in body.notes.items():
        if value.strip():
            notes[key] = value
        else:
            notes.pop(key, None)
    prep.practice_notes = notes  # reassign: JSON columns don't track in-place mutation
    await session.commit()
    await session.refresh(prep)
    return InterviewPrepRead.model_validate(prep)
