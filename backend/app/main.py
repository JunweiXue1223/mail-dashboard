"""FastAPI entry point: uvicorn app.main:app --reload (run from backend/)."""
from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api import emails, gmail, jobs, users
from app.api.deps import require_api_token
from app.api.gmail import GmailSourceFactory, GmailSyncState
from app.core.config import Settings, get_settings
from app.services.pipeline import PipelineDeps, default_deps


def create_app(
    settings: Settings | None = None,
    sessionmaker: async_sessionmaker[AsyncSession] | None = None,
    pipeline_deps: PipelineDeps | None = None,
    gmail_source_factory: GmailSourceFactory | None = None,
) -> FastAPI:
    """Everything the routes need hangs off app.state, so tests can swap the DB and AI."""
    settings = settings or get_settings()
    if sessionmaker is None:
        from app.db.session import get_sessionmaker

        sessionmaker = get_sessionmaker()

    # With an API token set the service is meant to be internet-facing: hide the schema too.
    docs = {} if not settings.api_token else {
        "docs_url": None, "redoc_url": None, "openapi_url": None
    }
    app = FastAPI(title="Job Tracker & Mail Agent", version="0.1.0", **docs)
    app.state.settings = settings
    app.state.sessionmaker = sessionmaker
    app.state.pipeline_deps = pipeline_deps or default_deps()
    if gmail_source_factory is None:
        from app.services.gmail import open_gmail

        gmail_source_factory = open_gmail
    app.state.gmail_source_factory = gmail_source_factory
    app.state.gmail = GmailSyncState()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for router in (emails.router, jobs.router, jobs.prep_router, users.router, gmail.router):
        app.include_router(router, prefix="/api/v1", dependencies=[Depends(require_api_token)])

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str | bool]:
        return {"status": "ok", "llm": settings.llm_enabled}

    return app


app = create_app()
