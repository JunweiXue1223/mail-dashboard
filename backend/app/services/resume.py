"""Resume text extraction (txt / md / pdf) and storage with its embedding."""
from __future__ import annotations

import io
import logging
import re

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.services.ai import AIProvider

log = logging.getLogger(__name__)

TEXT_SUFFIXES = (".txt", ".md")
_BLANK_RUNS = re.compile(r"\n{3,}")


class ResumeError(ValueError):
    """Unusable upload; the message is safe to show the user."""


class UnsupportedResumeType(ResumeError):
    pass


def normalize(text: str) -> str:
    text = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n"))
    return _BLANK_RUNS.sub("\n\n", text).strip()


def extract_text(filename: str, data: bytes) -> str:
    name = filename.casefold()
    if name.endswith(".pdf") or data.startswith(b"%PDF"):
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        except (PdfReadError, ValueError) as exc:
            raise ResumeError(f"could not read PDF: {exc}") from None
        if not text.strip():
            raise ResumeError("PDF has no extractable text (scanned image?); upload a .txt instead")
        return normalize(text)
    if name.endswith(TEXT_SUFFIXES):
        return normalize(data.decode("utf-8", errors="replace"))
    raise UnsupportedResumeType("unsupported file type; use .pdf, .txt or .md")


async def save_resume(
    session: AsyncSession, user: User, text: str, provider: AIProvider, max_chars: int
) -> User:
    """The embedding is best-effort: a failed embed keeps the text and clears the vector."""
    text = normalize(text)
    if not text:
        raise ResumeError("resume is empty")
    if len(text) > max_chars:
        raise ResumeError(f"resume is longer than {max_chars} characters")
    user.resume_text = text
    try:
        user.resume_embedding = await provider.embed(text)
    except Exception:  # noqa: BLE001
        log.exception("resume embedding failed; stored text without a vector")
        user.resume_embedding = None
    await session.commit()
    return user
