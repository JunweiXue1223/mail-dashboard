"""Shared fixtures. Everything is offline: SQLite in memory, mock or fake AI, no search."""
from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.db.models  # noqa: F401
from app.db.base import Base
from app.db.models import User
from app.schemas.api import EmailIngestRequest
from app.services.ai import MockProvider
from app.services.pipeline import PipelineDeps
from app.services.search import NoSearch

EMAILS = Path(__file__).parent / "fixtures" / "emails"

RESUME = """Jun Xue - Software Engineer
- Built a Gmail dashboard that classifies email with Gemini and SQLite
- Cut p95 API latency by 40% by adding Redis caching to a FastAPI service
- Led migration of 3 services from Heroku to Kubernetes with zero downtime
- Mentored two interns on testing practices and code review
"""


def eml(name: str) -> str:
    return (EMAILS / name).read_text()


def ingest_req(name: str) -> EmailIngestRequest:
    return EmailIngestRequest(raw_eml=eml(name))


@pytest.fixture
async def sessionmaker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """One in-memory SQLite DB per test, shared by every session made from it."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _fk_on(dbapi_conn, _):  # SQLite ignores FOREIGN KEY clauses unless asked
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def session(sessionmaker) -> AsyncIterator[AsyncSession]:
    async with sessionmaker() as s:
        yield s


@pytest.fixture
async def user(session: AsyncSession) -> User:
    u = User(email="me@example.com", resume_text=RESUME)
    session.add(u)
    await session.commit()
    return u


@pytest.fixture
def mock_deps() -> PipelineDeps:
    return PipelineDeps(provider=MockProvider(), search=NoSearch())
