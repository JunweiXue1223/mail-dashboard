"""Pure job-tracking rules: dedup keys and idempotent status transitions. No I/O."""
from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.schemas.enums import ExtractedStatus, JobEmailKind, JobStatus

EXTRACTED_TO_JOB: dict[ExtractedStatus, JobStatus] = {
    ExtractedStatus.APPLIED: JobStatus.APPLIED,
    ExtractedStatus.OA_RECEIVED: JobStatus.OA,
    ExtractedStatus.INTERVIEW_INVITATION: JobStatus.INTERVIEW,
    ExtractedStatus.OFFER: JobStatus.OFFER,
    ExtractedStatus.REJECTED: JobStatus.REJECTED,
}

_STAGE_RANK = {JobStatus.APPLIED: 0, JobStatus.OA: 1, JobStatus.INTERVIEW: 2}
TERMINAL = frozenset({JobStatus.OFFER, JobStatus.REJECTED})


def advance_status(current: JobStatus | None, incoming: JobStatus) -> JobStatus:
    """Status after applying one email's signal.

    Never moves backwards and never leaves a terminal state, so re-processing an
    email (or receiving them out of order) is idempotent. Manual Kanban moves
    bypass this and set the status directly.
    """
    if current is None:
        return incoming
    if current in TERMINAL:
        return current
    if incoming in TERMINAL:
        return incoming
    return incoming if _STAGE_RANK[incoming] > _STAGE_RANK[current] else current


_NON_WORD = re.compile(r"[^\w]+")
_COMPANY_SUFFIX = re.compile(
    r"\s+(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|gmbh|plc|ag|sa"
    r"|pty|group|holdings)$"
)


def _base_key(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(_NON_WORD.sub(" ", text).split())


def company_key(name: str) -> str:
    """'Acme, Inc.' and 'ACME' map to the same key. Stored in jobs.company_key."""
    key = _base_key(name)
    while (stripped := _COMPANY_SUFFIX.sub("", key)) != key:
        key = stripped
    return key


_TITLE_ABBREVIATIONS = {
    "sr": "senior", "jr": "junior", "swe": "software engineer", "sde": "software engineer",
    "eng": "engineer", "engr": "engineer", "mgr": "manager", "dev": "developer",
    "i": "1", "ii": "2", "iii": "3", "iv": "4",
}
# Words that make two titles at the same company different jobs, however similar the rest is.
_LEVEL_TOKENS = frozenset({"senior", "junior", "staff", "principal", "lead", "intern",
                           "internship", "1", "2", "3", "4", "manager", "director"})
UNKNOWN_TITLE = "Unknown"
_UNKNOWN_KEYS = frozenset({"", "unknown", "n a", "none"})

COMPANY_MATCH_RATIO = 0.9
TITLE_MATCH_RATIO = 0.9


def position_key(title: str) -> str:
    """'Sr. SWE II' == 'senior software engineer 2'. Stored in jobs.position_key."""
    words = [_TITLE_ABBREVIATIONS.get(w, w) for w in _base_key(title).split()]
    return " ".join(" ".join(words).split())


# Job boards and applicant-tracking systems relay mail but are never the employer.
PLATFORM_KEYS = frozenset({
    "linkedin", "indeed", "seek", "glassdoor", "jora", "google", "employment hero",
    "employmenthero", "greenhouse", "greenhouse io", "lever", "workday", "myworkday",
    "ashby", "ashbyhq", "smartrecruiters", "icims", "jobvite", "workable", "bamboohr",
    "teamtailor", "jobadder", "pageup", "taleo", "successfactors", "hirevue",
})


def untracked_reason(kind: JobEmailKind, company: str) -> str | None:
    """Why an extraction must not create or move a card; None if it should."""
    if kind is not JobEmailKind.APPLICATION_UPDATE:
        return f"not an application update ({kind.value.replace('_', ' ')})"
    key = company_key(company)
    if key in _UNKNOWN_KEYS:
        return "the email doesn't name the employer"
    if key in PLATFORM_KEYS:
        return f"{company} is a job platform, not the employer"
    return None


def is_unknown_title(key: str) -> bool:
    return key in _UNKNOWN_KEYS


@dataclass(frozen=True)
class JobKey:
    id: uuid.UUID
    company_key: str
    position_key: str


def _ratio(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def _titles_match(a: str, b: str) -> bool:
    ta, tb = set(a.split()), set(b.split())
    if (ta ^ tb) & _LEVEL_TOKENS:
        return False
    return ta == tb or _ratio(" ".join(sorted(ta)), " ".join(sorted(tb))) >= TITLE_MATCH_RATIO


def find_matching_job(
    candidates: Sequence[JobKey], company: str, position: str
) -> uuid.UUID | None:
    """Existing job an extraction refers to, or None to create one. Keys must be normalized.

    An email that names no role (common for rejections) attaches to the company's only
    job; with several jobs there, it goes to that company's "Unknown" job rather than
    guessing.
    """
    same_company = [
        c for c in candidates
        if c.company_key == company or _ratio(c.company_key, company) >= COMPANY_MATCH_RATIO
    ]
    if not same_company:
        return None
    unknown = [c for c in same_company if is_unknown_title(c.position_key)]
    if is_unknown_title(position):
        if len(same_company) == 1:
            return same_company[0].id
        return unknown[0].id if unknown else None
    for c in same_company:
        if c.position_key == position:
            return c.id
    for c in same_company:
        if not is_unknown_title(c.position_key) and _titles_match(c.position_key, position):
            return c.id
    return unknown[0].id if len(unknown) == 1 and len(same_company) == 1 else None
