"""Parser + cleaner accuracy on sample .eml files."""
from datetime import UTC, datetime

from app.schemas.api import EmailIngestRequest
from app.services.cleaner import clean_body, mask_secrets, strip_reply_and_signature
from app.services.email_parser import from_request
from tests.conftest import ingest_req

LIMIT = 4000


def test_headers_and_utc_date():
    p = from_request(ingest_req("02_interview_invite.eml"))
    assert p.message_id == "<interview-002@acme.com>"
    assert p.sender == "Acme Careers <careers@acme.com>"
    assert p.subject == "Interview invitation: Backend Engineer"
    assert p.received_at == datetime(2026, 11, 10, 18, 0, tzinfo=UTC)
    assert "Backend Engineer position" in p.body_text and "<img" in p.body_html


def test_base64_body_is_decoded():
    p = from_request(ingest_req("03_rejection_base64.eml"))
    assert "Unfortunately, we have decided not to move forward" in p.body_text


def test_html_only_quoted_printable_is_decoded_and_cleaned():
    p = from_request(ingest_req("06_promo_html_qp.eml"))
    assert p.body_text == ""
    body = clean_body(p.body_text, p.body_html, LIMIT)
    assert "Flash sale: 30% off" in body and "Unsubscribe" in body
    assert "Don’t miss out" not in body  # hidden preheader
    assert "‌" not in body and "pixel.png" not in body and "<" not in body


def test_missing_message_id_gets_stable_synthetic_id():
    a = from_request(ingest_req("08_no_message_id.eml"))
    b = from_request(ingest_req("08_no_message_id.eml"))
    assert a.message_id == b.message_id and a.message_id.startswith("<sha256-")


def test_explicit_fields_without_eml():
    p = from_request(EmailIngestRequest(subject="Hi", body_html="<p>Hello <b>there</b></p>"))
    assert p.subject == "Hi" and p.received_at.tzinfo is not None
    assert clean_body(p.body_text, p.body_html, LIMIT) == "Hello\nthere"


def test_plain_part_drops_signature_and_quoted_reply():
    p = from_request(ingest_req("02_interview_invite.eml"))
    body = clean_body(p.body_text, p.body_html, LIMIT)
    assert "2026-11-14 15:00" in body  # dates survive secret masking
    assert "Jane Doe" not in body and "Looking forward" not in body and "wrote:" not in body


def test_forwarded_message_is_kept():
    p = from_request(ingest_req("07_forwarded_offer.eml"))
    body = clean_body(p.body_text, p.body_html, LIMIT)
    assert "From: Initech HR <hr@initech.com>" in body
    assert "pleased to offer you" in body


def test_secrets_masked():
    assert mask_secrets("code 58213977, card 4111 1111 1111 1111") == "code [number], card [number]"
    assert mask_secrets("on 2026-11-20 23:59, call 415 555 0100") == (
        "on 2026-11-20 23:59, call 415 555 0100"
    )
    p = from_request(ingest_req("04_online_assessment.eml"))
    assert "58213977" not in clean_body(p.body_text, p.body_html, LIMIT)


def test_double_dash_far_from_end_is_not_a_signature():
    text = "Intro\n--\n" + "\n".join(f"line {i}" for i in range(20))
    assert "line 19" in strip_reply_and_signature(text)


def test_truncation():
    assert len(clean_body("word " * 5000, "", 100)) == 100
