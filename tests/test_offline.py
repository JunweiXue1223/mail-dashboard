"""Offline tests: no Gmail or Gemini calls."""
import base64

from mail import db
from mail.agent import get_email as agent_get_email, search_emails
from mail.classifier import Classification, JobDetails, classify, details_of
from mail.gmail_client import parse_message
from mail.preprocess import clean_body, mask_secrets, rule_category

CATS = [{"key": k, "name": k, "description": k} for k in ("job", "rent", "personal", "ads", "other")]


def b64(s):
    return base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")


def test_parse_multipart_message():
    raw = {
        "id": "m1", "threadId": "t1", "internalDate": "1700000000000", "labelIds": ["INBOX"],
        "snippet": "hi",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [{"name": "From", "value": "Acme HR <HR@acme.com>"},
                        {"name": "Subject", "value": "Interview"}],
            "parts": [{"mimeType": "text/html", "body": {"data": b64("<p>Hello <b>you</b></p>")}}],
        },
    }
    e = parse_message(raw)
    assert e["sender"] == "Acme HR" and e["sender_email"] == "hr@acme.com"
    assert e["subject"] == "Interview" and "Hello" in e["body_html"]
    assert clean_body(e["body_plain"], e["body_html"]).replace("\n", " ").split() == ["Hello", "you"]


def test_mask_and_rules():
    assert "123456" not in mask_secrets("Your code is 123456")
    assert "4111 1111 1111 1111" not in mask_secrets("card 4111 1111 1111 1111")
    assert mask_secrets("Room 12, 2025") == "Room 12, 2025"
    assert rule_category({"labels": ["CATEGORY_PROMOTIONS"]}) == "ads"
    assert rule_category({"labels": ["INBOX"]}) is None


def test_classify_with_fake_llm():
    fake = lambda model, system, prompt, schema: Classification(
        category="job", confidence=0.9, summary="Interview invite",
        job=JobDetails(company="Acme", stage="interview"))
    c = classify({"subject": "Interview"}, CATS, llm=fake)
    assert details_of(c) == {"company": "Acme", "stage": "interview"}

    bad = lambda *a: Classification(category="spaceship", confidence=0.95, summary="?")
    c = classify({"subject": "?"}, CATS, llm=bad)
    assert c.category == "other" and c.confidence <= 0.3


def test_db_and_agent_tools(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    for i, (cat, subj) in enumerate([("job", "Interview at Acme"), ("personal", "Bank statement")]):
        db.upsert_email(conn, {"id": f"m{i}", "sender": "x", "sender_email": "x@y.com",
                               "subject": subj, "date": f"2026-10-0{i+1}T00:00:00+00:00",
                               "body_text": f"secret body {i}", "labels": []})
        db.save_classification(conn, f"m{i}", cat, 0.9, subj, {}, "llm", "test")

    assert db.category_counts(conn) == {"job": 1, "personal": 1}
    assert [r["id"] for r in search_emails(conn, keyword="Acme")] == ["m0"]
    assert [r["id"] for r in search_emails(conn, date_from="2026-10-02", date_to="2026-10-02")] == ["m1"]
    assert agent_get_email(conn, "m0")["body"] == "secret body 0"
    assert "hidden" in agent_get_email(conn, "m1")["body"]  # personal body never reaches the agent
    assert db.unclassified(conn) == []
