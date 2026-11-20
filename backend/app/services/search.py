"""Web search for company/role interview insights.

TavilySearch when TAVILY_API_KEY is set; otherwise NoSearch, and prep is generated
from the resume and role alone. Results are untrusted text and are only ever passed
to the model inside a <search_results> block.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
SNIPPET_CHARS = 600


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str


class SearchClient(Protocol):
    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]: ...


class NoSearch:
    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        return []


class TavilySearch:
    def __init__(self, api_key: str, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key
        self._transport = transport  # injectable for offline tests

    async def search(self, query: str, max_results: int = 5) -> list[SearchHit]:
        """Best effort: a search outage degrades prep quality, it never fails the pipeline."""
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=15) as client:
                resp = await client.post(
                    TAVILY_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={"query": query, "max_results": max_results, "search_depth": "basic"},
                )
                resp.raise_for_status()
                results = resp.json().get("results", [])
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Tavily search failed for %r: %s", query, exc)
            return []
        return [
            SearchHit(
                title=str(r.get("title", "")),
                url=str(r.get("url", "")),
                snippet=str(r.get("content", ""))[:SNIPPET_CHARS],
            )
            for r in results[:max_results]
        ]


def get_search(settings: Settings) -> SearchClient:
    return TavilySearch(settings.tavily_api_key) if settings.tavily_api_key else NoSearch()


def company_queries(company: str, title: str) -> list[str]:
    return [
        f"{company} {title} interview questions",
        f"{company} engineering tech stack",
    ]


def format_insights(hits: list[SearchHit]) -> str:
    """Stored as interview_preps.company_insights and fed to the prep prompt."""
    seen: set[str] = set()
    blocks = []
    for h in hits:
        if h.url in seen:
            continue
        seen.add(h.url)
        blocks.append(f"[{h.title}]({h.url})\n{h.snippet}")
    return "\n\n".join(blocks)
