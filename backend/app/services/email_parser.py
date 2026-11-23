"""Turn an ingest request (raw .eml or pre-parsed fields) into one flat ParsedEmail."""
from __future__ import annotations

import email
import email.policy
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parsedate_to_datetime

from app.schemas.api import EmailIngestRequest


@dataclass(frozen=True)
class ParsedEmail:
    message_id: str
    sender: str | None
    subject: str | None
    body_text: str
    body_html: str
    received_at: datetime


def parse_eml(raw: str | bytes) -> EmailMessage:
    if isinstance(raw, bytes):
        return email.message_from_bytes(raw, policy=email.policy.default)  # type: ignore[return-value]
    return email.message_from_string(raw, policy=email.policy.default)  # type: ignore[return-value]


def _part(msg: EmailMessage, subtype: str) -> str:
    part = msg.get_body(preferencelist=(subtype,))
    if part is None or part.get_content_type() != f"text/{subtype}":
        return ""
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):  # unknown/lying charset
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", errors="replace")


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _header(msg: EmailMessage, name: str) -> str | None:
    value = msg.get(name)
    return str(value).strip() or None if value is not None else None


def synthetic_message_id(sender: str | None, subject: str | None, body: str) -> str:
    """Stable id for emails without a Message-ID, so re-ingesting them is still a no-op."""
    digest = hashlib.sha256(f"{sender}\x00{subject}\x00{body}".encode()).hexdigest()[:32]
    return f"<sha256-{digest}@ingest.local>"


def from_raw(raw: bytes) -> ParsedEmail:
    """A full RFC 822 message as bytes (e.g. Gmail format=raw); keeps 8-bit charsets intact."""
    msg = parse_eml(raw)
    sender, subject = _header(msg, "From"), _header(msg, "Subject")
    text, html = _part(msg, "plain"), _part(msg, "html")
    message_id = _header(msg, "Message-ID") or synthetic_message_id(sender, subject, text or html)
    return ParsedEmail(
        message_id=message_id,
        sender=sender,
        subject=subject,
        body_text=text,
        body_html=html,
        received_at=_date(_header(msg, "Date")) or datetime.now(UTC),
    )


def from_request(req: EmailIngestRequest) -> ParsedEmail:
    """raw_eml wins where it has a value; explicit fields fill the gaps."""
    sender, subject, text, html, received, message_id = (
        req.sender, req.subject, req.body_text or "", req.body_html or "",
        req.received_at, req.message_id,
    )
    if req.raw_eml:
        msg = parse_eml(req.raw_eml)
        sender = _header(msg, "From") or sender
        subject = _header(msg, "Subject") or subject
        message_id = _header(msg, "Message-ID") or message_id
        received = _date(_header(msg, "Date")) or received
        text = _part(msg, "plain") or text
        html = _part(msg, "html") or html

    if received is not None and received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    return ParsedEmail(
        message_id=message_id or synthetic_message_id(sender, subject, text or html),
        sender=sender,
        subject=subject,
        body_text=text,
        body_html=html,
        received_at=received or datetime.now(UTC),
    )
