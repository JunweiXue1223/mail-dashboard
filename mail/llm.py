"""Thin LLM layer. Everything Gemini-specific for classification lives here,
so swapping providers (or A/B testing another model) touches only this file and agent.py.

    python -m mail.llm --list-models     # show models your key can use
"""
from __future__ import annotations

import sys
from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    return genai.Client()  # reads GEMINI_API_KEY from the environment (.env)


def thinking(level: str | None) -> types.ThinkingConfig | None:
    return types.ThinkingConfig(thinking_level=level.upper()) if level else None


def generate_structured(model: str, system: str, prompt: str, schema: type[T],
                        thinking_level: str | None = None) -> T:
    """One call, output constrained to `schema` and returned as a validated Pydantic object."""
    resp = get_client().models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            thinking_config=thinking(thinking_level),
        ),
    )
    if isinstance(resp.parsed, schema):
        return resp.parsed
    return schema.model_validate_json(resp.text or "{}")


if __name__ == "__main__":
    from . import config  # noqa: F401  (loads .env)

    if "--list-models" in sys.argv:
        for m in get_client().models.list():
            actions = getattr(m, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                print(m.name)
