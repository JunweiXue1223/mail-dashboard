"""AI provider for the three pipeline layers, plus resume embeddings.

GeminiProvider is the real one. MockProvider is a deterministic keyword/regex stand-in
used when GEMINI_API_KEY is absent (and in tests), so the whole app runs offline.
Switching vendor means adding another class with the same four methods.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from app.core.config import EMBEDDING_DIM, Settings
from app.schemas.enums import EmailCategory, ExtractedStatus, JobEmailKind
from app.schemas.llm import (
    BehavioralQuestion,
    InterviewPrepContent,
    JobExtraction,
    RouterResult,
    StarOutline,
    TechnicalQuestion,
)
from app.services import prompts

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class EmailContent:
    sender: str | None
    subject: str | None
    body: str  # already cleaned

    @property
    def prompt(self) -> str:
        return prompts.email_prompt(self.sender, self.subject, self.body)


@dataclass(frozen=True)
class PrepInput:
    company: str
    title: str
    resume: str
    insights: str = ""
    rejected_evidence: tuple[str, ...] = field(default_factory=tuple)
    unsupported_numbers: tuple[str, ...] = field(default_factory=tuple)


class AIProviderError(Exception):
    """The AI vendor failed (overloaded, rate-limited, bad key...). Message is user-safe."""

    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


def _gemini_error(exc: Exception) -> AIProviderError:
    code = getattr(exc, "code", None)
    if code == 503:
        msg = "Gemini is overloaded right now (503). Try again in a minute."
    elif code == 429:
        msg = "Gemini rate limit or quota reached (429). Wait a bit or check your quota."
    elif code in (401, 403):
        msg = f"Gemini rejected the API key ({code}). Check GEMINI_API_KEY in backend/.env."
    else:
        msg = f"Gemini request failed ({code}): {getattr(exc, 'message', exc)}"
    return AIProviderError(msg, retryable=code in (429, 500, 502, 503, 504))


class AIProvider(Protocol):
    prep_model: str  # recorded on interview_preps.model

    async def route(self, email: EmailContent) -> RouterResult: ...
    async def extract_job(self, email: EmailContent) -> JobExtraction: ...
    async def interview_prep(self, data: PrepInput) -> InterviewPrepContent: ...
    async def embed(self, text: str) -> list[float]: ...


def _unit(vec: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# --- Gemini -------------------------------------------------------------------


class RateLimiter:
    """Spaces calls evenly so a burst (e.g. a Gmail sync) stays under a per-minute quota."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / per_minute if per_minute > 0 else 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        if not self.interval:
            return
        async with self._lock:
            now = time.monotonic()
            if self._next > now:
                await asyncio.sleep(self._next - now)
            self._next = max(now, self._next) + self.interval


def _retry_delay(exc: Exception) -> float | None:
    """Seconds Gemini asks us to wait (RetryInfo.retryDelay, e.g. "54s"), if it says."""
    details = getattr(exc, "details", None)
    if not isinstance(details, dict):
        return None
    for item in details.get("error", {}).get("details", []) or []:
        if not str(item.get("@type", "")).endswith("RetryInfo"):
            continue
        if m := re.fullmatch(r"([\d.]+)s", str(item.get("retryDelay", ""))):
            return float(m.group(1))
    return None


MAX_RETRIES = 2  # on top of the SDK's own quick retries
MAX_RETRY_WAIT = 65.0  # free-tier quotas reset per minute


class GeminiProvider:
    def __init__(self, settings: Settings, client: Any = None):
        if client is None:
            from google import genai  # imported lazily: the mock path never needs it

            client = genai.Client(api_key=settings.gemini_api_key)
        self._client = client
        self._s = settings
        self.prep_model = settings.prep_model
        self._limiters: dict[str, RateLimiter] = {}  # Gemini quotas are per model

    async def _call(self, model: str, fn: Callable[[], Awaitable[Any]]) -> Any:
        """Rate-limited call that waits out 429/503 using Gemini's own retry hint."""
        from google.genai import errors

        limiter = self._limiters.setdefault(model, RateLimiter(self._s.gemini_max_rpm))
        for attempt in range(MAX_RETRIES + 1):
            await limiter.wait()
            try:
                return await fn()
            except errors.APIError as exc:
                if exc.code in (429, 503) and attempt < MAX_RETRIES:
                    hint = _retry_delay(exc)
                    delay = min(hint if hint is not None else 5.0 * 2**attempt, MAX_RETRY_WAIT)
                    log.info("Gemini %s on %s; retrying in %.0fs", exc.code, model, delay)
                    await asyncio.sleep(delay)
                    continue
                raise _gemini_error(exc) from exc
        raise AssertionError("unreachable")

    async def _structured(
        self, model: str, system: str, prompt: str, schema: type[T], thinking: str
    ) -> T:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            thinking_config=(
                types.ThinkingConfig(thinking_level=thinking.upper()) if thinking else None
            ),
        )
        resp = await self._call(
            model,
            lambda: self._client.aio.models.generate_content(
                model=model, contents=prompt, config=config
            ),
        )
        if isinstance(resp.parsed, schema):
            return resp.parsed
        return schema.model_validate_json(resp.text or "{}")

    async def route(self, email: EmailContent) -> RouterResult:
        return await self._structured(
            self._s.router_model, prompts.ROUTER_SYSTEM, email.prompt, RouterResult,
            self._s.router_thinking,
        )

    async def extract_job(self, email: EmailContent) -> JobExtraction:
        return await self._structured(
            self._s.extract_model, prompts.EXTRACT_SYSTEM, email.prompt, JobExtraction,
            self._s.extract_thinking,
        )

    async def interview_prep(self, data: PrepInput) -> InterviewPrepContent:
        prompt = prompts.prep_prompt(
            data.company, data.title, data.resume, data.insights,
            data.rejected_evidence, data.unsupported_numbers,
        )
        return await self._structured(
            self._s.prep_model, prompts.PREP_SYSTEM, prompt, InterviewPrepContent,
            self._s.prep_thinking,
        )

    async def embed(self, text: str) -> list[float]:
        from google.genai import types

        resp = await self._call(
            self._s.embedding_model,
            lambda: self._client.aio.models.embed_content(
                model=self._s.embedding_model,
                contents=text,
                config=types.EmbedContentConfig(
                    output_dimensionality=EMBEDDING_DIM, task_type="RETRIEVAL_DOCUMENT"
                ),
            ),
        )
        # Truncated (non-3072) Gemini embeddings are not unit length; normalize for cosine.
        return _unit(list(resp.embeddings[0].values))


# --- Mock -----------------------------------------------------------------------

_ROUTER_KEYWORDS: dict[EmailCategory, tuple[str, ...]] = {
    EmailCategory.SPAM: (
        "lottery", "you have won", "claim your prize", "wire transfer", "bitcoin",
        "inheritance", "verify your account immediately",
    ),
    EmailCategory.JOB_HUNT: (
        "your application", "thank you for applying", "interview", "recruiter",
        "online assessment", "coding challenge", "hackerrank", "codesignal",
        "move forward", "offer letter", "candidacy", "hiring team", "position", "role",
    ),
    EmailCategory.HOUSING: (
        "lease", "landlord", "tenant", "rent", "apartment", "viewing", "security deposit",
        "sublet", "roommate",
    ),
    EmailCategory.PROMOTIONAL: (
        "unsubscribe", "% off", "sale", "newsletter", "deal", "limited time", "job alert",
        "jobs you may be interested in", "promo code",
    ),
}


def _keyword_regex(words: tuple[str, ...]) -> re.Pattern[str]:
    def bound(w: str) -> str:
        return (r"\b" if w[0].isalnum() else "") + re.escape(w) + (r"\b" if w[-1].isalnum() else "")

    return re.compile("|".join(bound(w) for w in words))


_ROUTER_PATTERNS = {c: _keyword_regex(words) for c, words in _ROUTER_KEYWORDS.items()}

_KIND_KEYWORDS: tuple[tuple[JobEmailKind, tuple[str, ...]], ...] = (
    (JobEmailKind.ACCOUNT_NOTICE, (
        "one-time password", "one-time code", "verification code", "verify your email",
        "activate your", "reset your password", "shared some google account data",
    )),
    (JobEmailKind.JOB_ALERT, ("job alert", "jobs you may be interested in", "recommended jobs")),
)

# Checked in order: a rejection mentioning "interview" is still a rejection.
_STATUS_KEYWORDS: tuple[tuple[ExtractedStatus, tuple[str, ...]], ...] = (
    (ExtractedStatus.OFFER, ("pleased to offer", "offer letter", "extend an offer")),
    (ExtractedStatus.REJECTED, (
        "unfortunately", "not to move forward", "not be moving forward", "other candidates",
        "decided to pursue", "regret to inform",
    )),
    (ExtractedStatus.OA_RECEIVED, (
        "online assessment", "coding challenge", "hackerrank", "codesignal", "take-home",
        "assessment",
    )),
    (ExtractedStatus.INTERVIEW_INVITATION, (
        "invite you to interview", "interview", "schedule a call", "your availability",
    )),
)
_ROLE_RE = re.compile(
    r"(?:for|to) (?:the|our) (?P<role>[A-Z][\w/&+.\- ]{2,60}?) (?:position|role|opening)"
)
_COMPANY_RE = re.compile(
    r"(?:applying to|application to|interest in|position at|role at|opening at|team at|"
    r"joining) (?P<company>[A-Z][\w&\-]*(?: [A-Z][\w&\-]*){0,3})"
)
_FORWARDED_FROM = re.compile(r"^From: (.+)$", re.M)
_DATETIME_RE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?")
_ATS_DOMAINS = ("greenhouse", "lever", "workday", "myworkday", "ashbyhq", "smartrecruiters",
                "icims", "jobvite")
_GENERIC_SENDER_WORDS = {"careers", "career", "recruiting", "recruitment", "talent", "jobs",
                         "team", "hr", "hiring", "no-reply", "noreply", "notifications"}


def _company_from_sender(sender: str | None) -> str | None:
    if not sender:
        return None
    name, addr = parseaddr(sender)
    words = [w for w in re.split(r"[\s,|]+", name) if w and w.casefold() not in
             _GENERIC_SENDER_WORDS]
    domain = addr.rpartition("@")[2].casefold()
    if any(ats in domain for ats in _ATS_DOMAINS):
        return " ".join(words) or None
    if words:
        return " ".join(words)
    parts = domain.split(".")
    return parts[-2].capitalize() if len(parts) >= 2 else None


_MOCK_ACTIONS = {
    ExtractedStatus.OA_RECEIVED: "Complete the online assessment",
    ExtractedStatus.INTERVIEW_INVITATION: "Reply with your interview availability",
}


class MockProvider:
    """Deterministic heuristics. Good enough to demo the app and to test the plumbing."""

    prep_model = "mock"

    async def route(self, email: EmailContent) -> RouterResult:
        text = f"{email.subject or ''}\n{email.body}".casefold()
        scores = {c: len(rx.findall(text)) for c, rx in _ROUTER_PATTERNS.items()}
        best = max(scores, key=lambda c: scores[c])  # ties: dict order (spam first)
        if scores[best] == 0:
            return RouterResult(category=EmailCategory.PERSONAL, confidence=0.3)
        return RouterResult(category=best, confidence=0.5)

    async def extract_job(self, email: EmailContent) -> JobExtraction:
        text = f"{email.subject or ''}\n{email.body}"
        lowered = text.casefold()
        status = next(
            (s for s, words in _STATUS_KEYWORDS if any(w in lowered for w in words)),
            ExtractedStatus.APPLIED,
        )
        role = m.group("role") if (m := _ROLE_RE.search(text)) else "Unknown"
        forwarded = _FORWARDED_FROM.search(email.body)
        company = (
            (m.group("company") if (m := _COMPANY_RE.search(text)) else None)
            or _company_from_sender(forwarded.group(1) if forwarded else email.sender)
            or "Unknown"
        )
        when = None
        if m := _DATETIME_RE.search(text):
            when = datetime.fromisoformat(f"{m.group(1)}T{m.group(2) or '00:00'}").replace(
                tzinfo=UTC
            )
        needs_action = status in (
            ExtractedStatus.OA_RECEIVED, ExtractedStatus.INTERVIEW_INVITATION
        )
        kind = next(
            (k for k, words in _KIND_KEYWORDS if any(w in lowered for w in words)),
            JobEmailKind.APPLICATION_UPDATE,
        )
        return JobExtraction(
            kind=kind,
            company_name=company.rstrip(".,"),
            position_title=role,
            status=status,
            action_required=needs_action,
            action_summary=_MOCK_ACTIONS.get(status),
            deadline_or_interview_time=when,
        )

    async def interview_prep(self, data: PrepInput) -> InterviewPrepContent:
        evidence = _resume_evidence(data.resume)
        if not evidence:
            raise ValueError("resume has no usable lines to ground behavioral answers")
        behavioral = [
            BehavioralQuestion(
                question=q,
                resume_evidence=evidence[i % len(evidence)],
                star=StarOutline(
                    situation=evidence[i % len(evidence)],
                    task=f"[What you owned there that matters for {data.title}]",
                    action="[The concrete steps you personally took, in order]",
                    result="[The outcome, with only figures you can back up]",
                ),
            )
            for i, q in enumerate(_MOCK_BQ[: max(3, min(5, len(evidence)))])
        ]
        technical = [
            TechnicalQuestion(question=q, focus_area=area, answer_guidelines=points)
            for q, area, points in _technical_for(data.title)
        ]
        return InterviewPrepContent(
            behavioral_questions=behavioral, technical_questions=technical
        )

    async def embed(self, text: str) -> list[float]:
        """Hashed bag of words: deterministic, and similar texts get similar vectors."""
        vec = [0.0] * EMBEDDING_DIM
        for token in re.findall(r"\w+", text.casefold()):
            h = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], "big")
            vec[h % EMBEDDING_DIM] += 1.0 if h & 1 << 31 else -1.0
        return _unit(vec)


_MOCK_BQ = (
    "Tell me about a project you are proud of and your specific contribution.",
    "Describe a time you had to solve a hard technical problem under time pressure.",
    "Tell me about a time you disagreed with a teammate and how you resolved it.",
    "Describe a situation where you had to learn something new quickly.",
    "Tell me about a time something you built failed and what you changed.",
)
_TECH_BANK: dict[str, list[tuple[str, str, list[str]]]] = {
    "backend": [
        ("Design a rate limiter for a public API.", "System design",
         ["token vs. sliding window", "distributed counters", "failure modes"]),
        ("How would you find and fix a slow SQL query?", "Databases",
         ["EXPLAIN plans", "indexes", "N+1 queries"]),
        ("How do you make a message consumer idempotent?", "Distributed systems",
         ["dedup keys", "at-least-once delivery", "transactions"]),
    ],
    "frontend": [
        ("How does the browser render a page after a state change?", "Rendering",
         ["reflow vs. repaint", "virtual DOM diffing", "layout thrashing"]),
        ("How would you manage server state in a large React app?", "State management",
         ["caching", "invalidation", "optimistic updates"]),
        ("How do you make a component accessible?", "Accessibility",
         ["semantic HTML", "ARIA", "keyboard navigation"]),
    ],
    "data": [
        ("Write a query for the top 3 products per category.", "SQL",
         ["window functions", "ties", "performance"]),
        ("How would you design an idempotent daily ETL job?", "Data pipelines",
         ["partitioning", "backfills", "data quality checks"]),
        ("How do you evaluate a classification model?", "ML evaluation",
         ["precision/recall", "class imbalance", "offline vs. online metrics"]),
    ],
}
_TECH_DEFAULT = [
    ("Walk through how you would design a URL shortener.", "System design",
     ["API", "storage", "scaling reads"]),
    ("Find the first non-repeating character in a string.", "Coding",
     ["hash map counts", "O(n) time", "edge cases"]),
    ("How do you debug an issue that only happens in production?", "Debugging",
     ["logs and metrics", "reproduction", "safe rollout"]),
]


def _technical_for(title: str) -> list[tuple[str, str, list[str]]]:
    lowered = title.casefold()
    for key, bank in _TECH_BANK.items():
        if key in lowered or (key == "data" and ("ml" in lowered.split() or "machine" in lowered)):
            return bank
    return _TECH_DEFAULT


def _resume_evidence(resume: str, max_words: int = 12) -> list[str]:
    """Verbatim phrases from resume bullet-like lines (4+ words)."""
    bullets, other = [], []
    for line in resume.splitlines():
        stripped = line.strip()
        words = stripped.lstrip("-•*·▪ ").split()
        if len(words) >= 4:
            target = bullets if stripped[:1] in "-•*·▪" else other
            target.append(" ".join(words[:max_words]))
    # Bullets are achievements; other long lines are often the name/title header.
    return (bullets or other)[:5]


def get_provider(settings: Settings) -> AIProvider:
    return GeminiProvider(settings) if settings.llm_enabled else MockProvider()
