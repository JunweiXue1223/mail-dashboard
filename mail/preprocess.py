"""Clean email bodies, mask obvious secrets, and apply free rule-based labels."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .config import BODY_CHAR_LIMIT

# Runs of 6+ digits (verification codes, card/account numbers) are masked
# before anything is sent to the model or shown to the agent.
_LONG_DIGITS = re.compile(r"\b(?:\d[ -]?){6,}\b")
_WHITESPACE = re.compile(r"[ \t]*\n\s*\n\s*|[ \t]{2,}")


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()
    return soup.get_text("\n")


def clean_body(plain: str, html: str, limit: int = BODY_CHAR_LIMIT) -> str:
    text = plain.strip() or html_to_text(html)
    text = mask_secrets(text)
    text = _WHITESPACE.sub(lambda m: "\n\n" if "\n" in m.group() else " ", text).strip()
    return text[:limit]


def mask_secrets(text: str) -> str:
    return _LONG_DIGITS.sub("[number]", text)


def rule_category(email: dict) -> str | None:
    """Label an email without calling the model when Gmail already knows. None = ask the model."""
    if "CATEGORY_PROMOTIONS" in email.get("labels", []):
        return "ads"
    return None
