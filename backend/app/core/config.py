"""Settings loaded from backend/.env (or the process environment)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

# Fixed at the schema level: changing it needs a migration and re-embedding every resume.
# 768 keeps the column under pgvector's 2000-dim index limit; Gemini embeddings
# are requested with output_dimensionality=EMBEDDING_DIM.
EMBEDDING_DIM = 768


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = "postgresql+asyncpg://jobtracker:jobtracker@localhost:5432/jobtracker"
    redis_url: str | None = None

    gemini_api_key: str | None = None
    router_model: str = "gemini-3.5-flash-lite"
    extract_model: str = "gemini-3.5-flash-lite"
    prep_model: str = "gemini-3.5-flash"
    embedding_model: str = "gemini-embedding-001"
    # minimal | low | medium | high; empty = model default. Routing/extraction need little.
    router_thinking: str = "minimal"
    extract_thinking: str = "minimal"
    prep_thinking: str = ""
    # Client-side pacing per model. Gemini's free tier allows 15 requests/minute per
    # model; raise this on a paid tier. 0 = no pacing.
    gemini_max_rpm: int = 14

    tavily_api_key: str | None = None

    default_user_email: str = "me@example.com"
    cors_origins: list[str] = ["http://localhost:3000"]
    body_char_limit: int = 4000  # cleaned body length kept and sent to the model
    # If set, the ingest endpoints require header X-Ingest-Token: <value>. Set it before
    # exposing the webhook beyond localhost; anything that can post here can add emails.
    ingest_token: str | None = None
    # If set, every /api/v1 route requires header X-API-Token: <value>, and /docs is off.
    # Required whenever the API is reachable from the internet (the API has no user auth;
    # the frontend proxy and the scheduler are the only intended callers).
    api_token: str | None = None
    max_upload_bytes: int = 5 * 1024 * 1024  # .eml and resume uploads
    max_resume_chars: int = 50_000

    # Gmail sync. Defaults share the Streamlit app's OAuth client and token (same
    # gmail.readonly scope), so an existing sign-in carries over.
    gmail_credentials_path: Path = REPO_DIR / "data" / "credentials.json"
    gmail_token_path: Path = REPO_DIR / "data" / "token.json"
    gmail_initial_days: int = 14  # first sync (or after history expires) looks back this far
    gmail_max_messages: int = 200  # cap per window sync; incremental syncs take everything new
    gmail_query: str = "-in:sent -in:drafts -in:chats"

    @property
    def llm_enabled(self) -> bool:
        """False → services use deterministic mock fallbacks (also what tests rely on)."""
        return bool(self.gemini_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
