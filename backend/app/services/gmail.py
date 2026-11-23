"""Read-only Gmail access: OAuth credentials and a small async wrapper over the API.

Scope is gmail.readonly and must stay that way: this app never sends, deletes or
modifies mail. The token is shared with the Streamlit app by default (same client,
same scope), so signing in once covers both.
"""
from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings

log = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
# googleapiclient retries 429 / rateLimitExceeded with exponential backoff.
API_RETRIES = 6
AUTH_HINT = "run `cd backend && .venv/bin/python -m app.cli gmail-auth` to sign in"


class GmailNotConnected(Exception):
    """No usable Gmail sign-in. The message says what to do; safe to show the user."""


class HistoryExpired(Exception):
    """The stored history cursor is too old (Gmail keeps roughly a week); resync a window."""


@dataclass(frozen=True)
class GmailMessage:
    id: str
    raw: bytes  # full RFC 822 message
    label_ids: tuple[str, ...]
    internal_date: datetime | None  # when Gmail received it (more reliable than Date:)


class GmailSource(Protocol):
    async def current_history_id(self) -> str: ...
    async def list_message_ids(self, query: str, limit: int) -> list[str]: ...
    async def added_since(self, history_id: str) -> tuple[list[str], str]: ...
    async def get_message(self, gmail_id: str) -> GmailMessage | None: ...


# --- credentials ----------------------------------------------------------------


def _save_refreshed(token_path: Path, token_json: str) -> None:
    """Best-effort: persisting the new access token only saves a refresh next time.

    On Cloud Run the token is a read-only Secret Manager mount, so the write fails;
    the refresh token in the secret still works, and each instance refreshes in memory.
    """
    try:
        token_path.write_text(token_json)
    except OSError as exc:
        log.info("Gmail token not saved (%s); keeping the refreshed token in memory", exc)


def load_credentials(settings: Settings, *, interactive: bool = False) -> Any:
    """Valid credentials, refreshing (and re-saving) the token when needed.

    Only `interactive=True` (the CLI) may open a browser for first-time consent.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    token_path = settings.gmail_token_path
    creds = (
        Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if token_path.exists()
        else None
    )
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_refreshed(token_path, creds.to_json())
            return creds
        except RefreshError:
            # Typical for OAuth apps in "Testing" mode: refresh tokens die after ~7 days.
            if not interactive:
                raise GmailNotConnected(f"Gmail sign-in expired; {AUTH_HINT}.") from None
    if not interactive:
        raise GmailNotConnected(f"Gmail is not connected; {AUTH_HINT}.")
    if not settings.gmail_credentials_path.exists():
        raise GmailNotConnected(
            f"Missing OAuth client file {settings.gmail_credentials_path} "
            "(Google Cloud console → Credentials → Desktop app → download JSON)."
        )

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(
        str(settings.gmail_credentials_path), SCOPES
    )
    creds = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json())
    return creds


# --- API wrapper ----------------------------------------------------------------


def _status(exc: Exception) -> int | None:
    resp = getattr(exc, "resp", None)
    return getattr(resp, "status", None)


class GoogleGmailSource:
    """googleapiclient is blocking, so every call runs in a worker thread."""

    def __init__(self, service: Any):
        self._users = service.users()

    async def _run(self, request: Any) -> dict:
        return await asyncio.to_thread(request.execute, num_retries=API_RETRIES)

    async def email_address(self) -> str:
        return (await self._run(self._users.getProfile(userId="me")))["emailAddress"]

    async def current_history_id(self) -> str:
        return str((await self._run(self._users.getProfile(userId="me")))["historyId"])

    async def list_message_ids(self, query: str, limit: int) -> list[str]:
        ids: list[str] = []
        page_token = None
        while len(ids) < limit:
            resp = await self._run(
                self._users.messages().list(
                    userId="me", q=query, maxResults=min(500, limit - len(ids)),
                    pageToken=page_token,
                )
            )
            ids += [m["id"] for m in resp.get("messages", [])]
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return ids

    async def added_since(self, history_id: str) -> tuple[list[str], str]:
        from googleapiclient.errors import HttpError

        ids: list[str] = []
        seen: set[str] = set()
        page_token = None
        latest = history_id
        while True:
            try:
                resp = await self._run(
                    self._users.history().list(
                        userId="me", startHistoryId=history_id,
                        historyTypes=["messageAdded"], pageToken=page_token,
                    )
                )
            except HttpError as exc:
                if _status(exc) == 404:
                    raise HistoryExpired(history_id) from exc
                raise
            for record in resp.get("history", []):
                for added in record.get("messagesAdded", []):
                    mid = added["message"]["id"]
                    if mid not in seen:
                        seen.add(mid)
                        ids.append(mid)
            latest = str(resp.get("historyId", latest))
            page_token = resp.get("nextPageToken")
            if not page_token:
                return ids, latest

    async def get_message(self, gmail_id: str) -> GmailMessage | None:
        from googleapiclient.errors import HttpError

        try:
            resp = await self._run(
                self._users.messages().get(userId="me", id=gmail_id, format="raw")
            )
        except HttpError as exc:
            if _status(exc) == 404:  # deleted between listing and fetching
                return None
            raise
        millis = resp.get("internalDate")
        return GmailMessage(
            id=gmail_id,
            raw=base64.urlsafe_b64decode(resp["raw"] + "=" * (-len(resp["raw"]) % 4)),
            label_ids=tuple(resp.get("labelIds", [])),
            internal_date=datetime.fromtimestamp(int(millis) / 1000, UTC) if millis else None,
        )


async def open_gmail(settings: Settings) -> GoogleGmailSource:
    """Default source factory (non-interactive; raises GmailNotConnected)."""
    from googleapiclient.discovery import build

    def _build() -> GoogleGmailSource:
        creds = load_credentials(settings)
        return GoogleGmailSource(build("gmail", "v1", credentials=creds, cache_discovery=False))

    return await asyncio.to_thread(_build)
