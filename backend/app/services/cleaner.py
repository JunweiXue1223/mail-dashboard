"""Shrink an email to the text a model needs: no markup, pixels, quotes or signatures.

Output is also what the dashboard shows, so secrets (codes, card numbers) are masked here,
before anything is stored or sent to an LLM.
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

# Verification codes / account numbers (6+ digits) and spaced card numbers.
# Dates and times ("2026-11-14 15:00") are deliberately left alone: the extractor needs them.
_SECRETS = re.compile(r"\b\d{6,}\b|\b(?:\d{4}[ -]){3}\d{4}\b")
# Zero-width and soft-hyphen characters used to pad marketing preheaders.
_INVISIBLE = re.compile("[​‌‍⁠﻿͏­]")
_HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|max-height\s*:\s*0", re.I)

# Reply markers only. Forward markers ("---- Forwarded message ----", "From: ...") are kept:
# forwarding a job email to the ingest address is a primary input path.
_QUOTE_HEADER = re.compile(r"^(On .{5,200} wrote:|-{2,}\s*Original Message\s*-{2,})$", re.I)
_SIGNATURE = re.compile(r"^--\s?$")
_SIGNATURE_MAX_LINES = 12  # a "--" with more text after it is a separator, not a signature
_MOBILE_FOOTER = re.compile(r"^Sent from my \w+", re.I)


def mask_secrets(text: str) -> str:
    return _SECRETS.sub("[number]", text)


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    # img covers tracking pixels; images carry no text worth tokens.
    for tag in soup(["script", "style", "head", "title", "meta", "noscript", "svg", "img"]):
        tag.decompose()
    for tag in soup.find_all(style=_HIDDEN_STYLE):
        tag.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    return soup.get_text("\n")


def strip_reply_and_signature(text: str) -> str:
    """Keep only the newest message: cut at a quoted reply header or a signature delimiter."""
    lines = text.splitlines()
    kept: list[str] = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _QUOTE_HEADER.match(stripped):
            break
        if _SIGNATURE.match(line) and len(lines) - i - 1 <= _SIGNATURE_MAX_LINES:
            break
        if stripped.startswith(">") or _MOBILE_FOOTER.match(stripped):
            continue
        kept.append(line)
    return "\n".join(kept)


def _collapse(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):  # at most one blank line in a row
            out.append(line)
    return "\n".join(out).strip()


def clean_body(plain: str, html: str, limit: int) -> str:
    """Prefer the text/plain part; fall back to the HTML part."""
    text = plain if plain.strip() else html_to_text(html)
    text = _INVISIBLE.sub("", text)
    text = strip_reply_and_signature(text)
    text = mask_secrets(_collapse(text))
    return text[:limit]
