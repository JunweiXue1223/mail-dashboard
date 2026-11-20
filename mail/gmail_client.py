"""Gmail API access: OAuth sign-in and fetching messages (read-only)."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from email.utils import parseaddr

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from .config import CREDENTIALS_PATH, TOKEN_PATH

# Read-only: this app can never send, delete or modify mail.
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

# googleapiclient retries 429s and 403 rateLimitExceeded with exponential backoff.
# Gmail's per-user quota is easy to hit when fetching many messages in a row.
API_RETRIES = 6


def get_service():
    """Return an authorised Gmail service. Opens a browser for sign-in the first time."""
    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Missing {CREDENTIALS_PATH}. See README: 'Google Cloud setup'."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_PATH.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def list_message_ids(service, query: str = "", max_results: int = 200) -> list[str]:
    """IDs of the newest messages matching a Gmail search query (e.g. 'newer_than:30d')."""
    ids: list[str] = []
    page_token = None
    while len(ids) < max_results:
        resp = (
            service.users()
            .messages()
            .list(
                userId="me",
                q=query,
                maxResults=min(500, max_results - len(ids)),
                pageToken=page_token,
            )
            .execute(num_retries=API_RETRIES)
        )
        ids += [m["id"] for m in resp.get("messages", [])]
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return ids


def get_message(service, msg_id: str) -> dict:
    raw = (
        service.users()
        .messages()
        .get(userId="me", id=msg_id, format="full")
        .execute(num_retries=API_RETRIES)
    )
    return parse_message(raw)


def parse_message(raw: dict) -> dict:
    """Turn a Gmail API message into a flat dict ready for the database."""
    payload = raw.get("payload", {})
    headers = {h["name"].lower(): h["value"] for h in payload.get("headers", [])}
    sender_name, sender_email = parseaddr(headers.get("from", ""))
    plain, html = _extract_bodies(payload)
    ts = int(raw.get("internalDate", "0")) / 1000
    return {
        "id": raw["id"],
        "thread_id": raw.get("threadId"),
        "sender": sender_name or sender_email,
        "sender_email": sender_email.lower(),
        "recipient": headers.get("to", ""),
        "subject": headers.get("subject", "(no subject)"),
        "date": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(),
        "snippet": raw.get("snippet", ""),
        "body_plain": plain,
        "body_html": html,
        "labels": raw.get("labelIds", []),
        "list_unsubscribe": "list-unsubscribe" in headers,
    }


def _extract_bodies(part: dict) -> tuple[str, str]:
    """Walk the MIME tree; return (text/plain, text/html) bodies."""
    plain, html = "", ""
    mime = part.get("mimeType", "")
    data = part.get("body", {}).get("data")
    if data:
        text = base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
        if mime == "text/plain":
            plain = text
        elif mime == "text/html":
            html = text
    for sub in part.get("parts", []) or []:
        p, h = _extract_bodies(sub)
        plain = plain or p
        html = html or h
    return plain, html
