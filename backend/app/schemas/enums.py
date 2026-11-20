"""Enumerations shared by DB models, LLM output schemas and the API.

Values are what gets stored in the DB (as VARCHAR + CHECK, not native PG enums,
so adding a value is a one-line migration instead of ALTER TYPE).
"""
from enum import StrEnum


class EmailCategory(StrEnum):
    JOB_HUNT = "job_hunt"
    HOUSING = "housing"
    PERSONAL = "personal"
    PROMOTIONAL = "promotional"
    SPAM = "spam"


class JobEmailKind(StrEnum):
    """What a job-related email actually is; only application updates touch the board."""

    APPLICATION_UPDATE = "application_update"
    ACCOUNT_NOTICE = "account_notice"  # codes, verification, sign-in/data-sharing notices
    JOB_ALERT = "job_alert"  # recommendations, digests, newsletters
    OTHER = "other"


class ExtractedStatus(StrEnum):
    """What a single email says about an application (LLM extractor output)."""

    APPLIED = "applied"
    OA_RECEIVED = "oa_received"
    INTERVIEW_INVITATION = "interview_invitation"
    REJECTED = "rejected"
    OFFER = "offer"


class JobStatus(StrEnum):
    """Kanban column a job sits in."""

    APPLIED = "applied"
    OA = "oa"
    INTERVIEW = "interview"
    OFFER = "offer"
    REJECTED = "rejected"


class ProcessingStatus(StrEnum):
    """Lifecycle of an ingested email through the pipeline. failed rows are retried."""

    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"
