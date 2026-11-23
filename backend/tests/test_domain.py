import pytest

from app.domain.jobs import EXTRACTED_TO_JOB, advance_status, company_key, position_key
from app.schemas.enums import ExtractedStatus, JobStatus

A, OA, INT, OFFER, REJ = (JobStatus.APPLIED, JobStatus.OA, JobStatus.INTERVIEW,
                        JobStatus.OFFER, JobStatus.REJECTED)


def test_every_extracted_status_maps_to_a_column():
    assert set(EXTRACTED_TO_JOB) == set(ExtractedStatus)
    assert set(EXTRACTED_TO_JOB.values()) == set(JobStatus)


@pytest.mark.parametrize(
    ("current", "incoming", "expected"),
    [
        (None, OA, OA),            # first email creates the job at its stage
        (A, INT, INT),                 # forward
        (INT, OA, INT),                # late/out-of-order email never moves back
        (INT, INT, INT),                 # same email twice is a no-op
        (OA, REJ, REJ),            # rejection from any open stage
        (A, OFFER, OFFER),
        (REJ, INT, REJ),             # terminal states stick
        (OFFER, REJ, OFFER),
    ],
)
def test_advance_status(current, incoming, expected):
    assert advance_status(current, incoming) is expected


def test_advance_status_is_idempotent_over_any_sequence():
    signals = [A, INT, OA, INT, A]
    state = None
    for s in signals:
        state = advance_status(state, s)
    assert state is INT and advance_status(state, signals[-1]) is INT


@pytest.mark.parametrize(
    "name",
    ["Acme", "ACME, Inc.", "acme inc", "Acme Corp.", "Acme  LLC", "Acme Group",
     "Acme Pty Ltd", "Acme Holdings Pty. Ltd."],
)
def test_company_key_collapses_variants(name):
    assert company_key(name) == "acme"


def test_company_key_keeps_distinct_names():
    assert company_key("Acme Robotics") != company_key("Acme")
    assert company_key("Co-op Bank") == "co op bank"  # 'co' only stripped as a trailing suffix


def test_position_key_normalizes_case_and_punctuation():
    assert position_key("Software Engineer, Backend") == position_key("software engineer  backend")
    assert position_key("SWE II") != position_key("SWE I")


@pytest.mark.parametrize(
    ("kind", "company", "reason"),
    [
        ("application_update", "Acme", None),
        ("application_update", "KPMG Australia", None),
        ("account_notice", "Acme", "not an application update (account notice)"),
        ("job_alert", "Acme", "not an application update (job alert)"),
        ("application_update", "Unknown", "the email doesn't name the employer"),
        ("application_update", "Employment Hero", "Employment Hero is a job platform"),
        ("application_update", "Greenhouse", "Greenhouse is a job platform"),
        ("application_update", "LinkedIn Corp.", "LinkedIn Corp. is a job platform"),
    ],
)
def test_untracked_reason(kind, company, reason):
    from app.domain.jobs import untracked_reason
    from app.schemas.enums import JobEmailKind

    got = untracked_reason(JobEmailKind(kind), company)
    assert got == reason if reason is None else got.startswith(reason)
