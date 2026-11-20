"""HTTP API over SQLite + mock provider. Background tasks finish before the client returns."""
from __future__ import annotations

import uuid

import httpx
import pytest

from app.core.config import Settings
from app.main import create_app
from app.services.ai import AIProviderError, MockProvider
from app.services.pipeline import PipelineDeps
from app.services.search import NoSearch
from tests.conftest import RESUME, eml

API = "/api/v1"


def make_client(sessionmaker, provider=None, **settings) -> httpx.AsyncClient:
    app = create_app(
        settings=Settings(_env_file=None, gemini_api_key=None, tavily_api_key=None, **settings),
        sessionmaker=sessionmaker,
        pipeline_deps=PipelineDeps(provider or MockProvider(), NoSearch()),
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(sessionmaker):
    async with make_client(sessionmaker) as c:
        yield c


async def ingest(client, name: str) -> dict:
    r = await client.post(f"{API}/emails/ingest", json={"raw_eml": eml(name)})
    assert r.status_code == 202, r.text
    return r.json()


async def set_resume(client, text: str = RESUME) -> None:
    r = await client.put(f"{API}/me/resume", json={"resume_text": text})
    assert r.status_code == 200, r.text


def text_pdf(lines: list[str]) -> bytes:
    """Smallest valid one-page PDF with real (extractable) text."""
    stream = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(
        "(" + ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") '"
        for ln in lines
    ) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = "%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


# --- meta / user ------------------------------------------------------------


async def test_health_reports_mock_mode(client):
    assert (await client.get("/health")).json() == {"status": "ok", "llm": False}


async def test_resume_text_and_embedding(client):
    me = (await client.get(f"{API}/me")).json()
    assert me["email"] == "me@example.com" and me["has_resume"] is False
    await set_resume(client, "  " + RESUME + "\n\n\n\n")
    r = (await client.get(f"{API}/me/resume")).json()
    assert r == {"resume_text": RESUME.strip(), "has_embedding": True}


async def test_resume_pdf_upload(client):
    pdf = text_pdf(["Jun Xue", "Built a Gmail dashboard that classifies email with Gemini"])
    r = await client.post(f"{API}/me/resume/file",
                          files={"file": ("cv.pdf", pdf, "application/pdf")})
    assert r.status_code == 200, r.text
    text = (await client.get(f"{API}/me/resume")).json()["resume_text"]
    assert "Built a Gmail dashboard" in text


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [("cv.docx", b"PK\x03\x04", 415), ("cv.pdf", b"%PDF-1.4 garbage", 422),
     ("cv.txt", b"   \n ", 422)],
)
async def test_bad_resume_uploads(client, name, data, code):
    r = await client.post(f"{API}/me/resume/file", files={"file": (name, data)})
    assert r.status_code == code, r.text


async def test_upload_size_limit(sessionmaker):
    async with make_client(sessionmaker, max_upload_bytes=10) as c:
        r = await c.post(f"{API}/me/resume/file", files={"file": ("cv.txt", b"x" * 11)})
    assert r.status_code == 413


# --- ingest + pipeline over HTTP ----------------------------------------------


async def test_ingest_runs_pipeline_and_builds_board(client):
    await set_resume(client)
    first = await ingest(client, "01_application_received.eml")
    assert first["duplicate"] is False
    await ingest(client, "02_interview_invite.eml")
    await ingest(client, "05_housing.eml")
    again = await ingest(client, "01_application_received.eml")
    assert again == {**first, "duplicate": True, "processing_status": "done"}

    [job] = (await client.get(f"{API}/jobs")).json()
    assert (job["company_name"], job["current_status"]) == ("Acme", "interview")

    feed = (await client.get(f"{API}/emails")).json()
    assert [e["category"] for e in feed] == ["job_hunt", "housing", "job_hunt"]  # newest first
    assert all(e["processing_status"] == "done" for e in feed)
    job_emails = (await client.get(f"{API}/emails", params={"job_id": job["id"]})).json()
    assert len(job_emails) == 2
    assert job_emails[0]["extraction"]["status"] == "interview_invitation"

    preps = (await client.get(f"{API}/jobs/{job['id']}/interview-prep")).json()
    assert len(preps) == 1 and preps[0]["model"] == "mock"
    assert len(preps[0]["questions_and_answers"]["behavioral_questions"]) >= 3


async def test_eml_file_upload_and_detail(client):
    raw = eml("04_online_assessment.eml").encode()
    r = await client.post(f"{API}/emails/ingest/eml", files={"file": ("oa.eml", raw)})
    assert r.status_code == 202
    detail = (await client.get(f"{API}/emails/{r.json()['email_log_id']}")).json()
    assert detail["subject"] == "Next step: online assessment"
    assert "[number]" in detail["cleaned_body"] and "58213977" not in detail["cleaned_body"]


async def test_feed_filters(client):
    for name in ("01_application_received.eml", "05_housing.eml", "06_promo_html_qp.eml"):
        await ingest(client, name)
    promo = (await client.get(f"{API}/emails", params={"category": "promotional"})).json()
    assert [e["subject"] for e in promo] == ["48 hours only: 30% off everything"]
    page = (await client.get(f"{API}/emails", params={"limit": 1, "offset": 1})).json()
    assert len(page) == 1
    assert (await client.get(f"{API}/emails", params={"limit": 0})).status_code == 422


async def test_ingest_validation(client):
    r = await client.post(f"{API}/emails/ingest", json={"subject": "no body"})
    assert r.status_code == 422


async def test_ingest_token(sessionmaker):
    async with make_client(sessionmaker, ingest_token="s3cret") as c:
        body = {"body_text": "hello"}
        assert (await c.post(f"{API}/emails/ingest", json=body)).status_code == 401
        r = await c.post(f"{API}/emails/ingest", json=body, headers={"X-Ingest-Token": "nope"})
        assert r.status_code == 401
        r = await c.post(f"{API}/emails/ingest", json=body, headers={"X-Ingest-Token": "s3cret"})
        assert r.status_code == 202
        assert (await c.get(f"{API}/emails")).status_code == 200  # only ingest is gated


async def test_api_token_gates_every_route_but_health(sessionmaker):
    async with make_client(sessionmaker, api_token="t0ken") as c:
        assert (await c.get("/health")).status_code == 200
        for path in ("/emails", "/jobs", "/me", "/gmail/status"):
            assert (await c.get(f"{API}{path}")).status_code == 401, path
            r = await c.get(f"{API}{path}", headers={"X-API-Token": "wrong"})
            assert r.status_code == 401, path
        ok = {"X-API-Token": "t0ken"}
        assert (await c.get(f"{API}/jobs", headers=ok)).status_code == 200
        r = await c.post(f"{API}/emails/ingest", json={"body_text": "hi"}, headers=ok)
        assert r.status_code == 202
        # Deployed mode hides the schema as well.
        assert (await c.get("/docs")).status_code == 404
        assert (await c.get("/openapi.json")).status_code == 404


async def test_no_api_token_keeps_local_dev_open(client):
    assert (await client.get(f"{API}/jobs")).status_code == 200
    assert (await client.get("/openapi.json")).status_code == 200


async def test_reprocess_with_reset(client):
    eid = (await ingest(client, "05_housing.eml"))["email_log_id"]
    r = await client.post(f"{API}/emails/{eid}/reprocess", params={"reset": True})
    assert r.status_code == 202
    detail = (await client.get(f"{API}/emails/{eid}")).json()
    assert (detail["category"], detail["processing_status"]) == ("housing", "done")


# --- jobs / kanban ------------------------------------------------------------


async def test_manual_job_crud_and_kanban_move(client):
    r = await client.post(f"{API}/jobs", json={"company_name": " Globex ",
                                               "position_title": "Data Engineer"})
    assert r.status_code == 201
    job = r.json()
    assert job["company_name"] == "Globex" and job["current_status"] == "applied"

    dup = await client.post(f"{API}/jobs", json={"company_name": "Globex, Inc.",
                                                 "position_title": "data engineer"})
    assert dup.status_code == 409

    r = await client.patch(f"{API}/jobs/{job['id']}",
                           json={"current_status": "offer", "deadline_at": "2026-12-01T17:00:00Z"})
    assert r.status_code == 200 and r.json()["current_status"] == "offer"
    r = await client.patch(f"{API}/jobs/{job['id']}", json={"deadline_at": None})
    assert r.json()["deadline_at"] is None and r.json()["current_status"] == "offer"

    offers = (await client.get(f"{API}/jobs", params={"status": "offer"})).json()
    assert [j["id"] for j in offers] == [job["id"]]

    assert (await client.patch(f"{API}/jobs/{job['id']}",
                               json={"current_status": None})).status_code == 422
    assert (await client.patch(f"{API}/jobs/{job['id']}",
                               json={"current_status": "ghosted"})).status_code == 422


async def test_rename_into_existing_job_conflicts(client):
    a = (await client.post(f"{API}/jobs", json={"company_name": "Acme",
                                                "position_title": "Backend Engineer"})).json()
    b = (await client.post(f"{API}/jobs", json={"company_name": "Acme",
                                                "position_title": "Data Engineer"})).json()
    r = await client.patch(f"{API}/jobs/{b['id']}", json={"position_title": "Backend Engineer"})
    assert r.status_code == 409
    assert (await client.get(f"{API}/jobs/{a['id']}")).status_code == 200


async def test_delete_job_keeps_emails_and_drops_preps(client):
    await set_resume(client)
    await ingest(client, "02_interview_invite.eml")
    [job] = (await client.get(f"{API}/jobs")).json()
    assert (await client.delete(f"{API}/jobs/{job['id']}")).status_code == 204
    assert (await client.get(f"{API}/jobs/{job['id']}")).status_code == 404
    [email] = (await client.get(f"{API}/emails")).json()
    assert email["job_id"] is None


async def test_unknown_ids_404(client):
    missing = uuid.uuid4()
    assert (await client.get(f"{API}/jobs/{missing}")).status_code == 404
    assert (await client.get(f"{API}/emails/{missing}")).status_code == 404
    assert (await client.post(f"{API}/jobs/{missing}/interview-prep")).status_code == 404


# --- interview prep on demand -------------------------------------------------


async def test_manual_prep_generation(client):
    job = (await client.post(f"{API}/jobs", json={"company_name": "Acme",
                                                  "position_title": "Backend Engineer"})).json()
    r = await client.post(f"{API}/jobs/{job['id']}/interview-prep")
    assert r.status_code == 422 and "no resume" in r.json()["detail"]

    await set_resume(client)
    r = await client.post(f"{API}/jobs/{job['id']}/interview-prep")
    assert r.status_code == 201, r.text
    qa = r.json()["questions_and_answers"]
    assert qa["technical_questions"][0]["focus_area"] == "System design"
    for q in qa["behavioral_questions"]:
        assert q["resume_evidence"] in RESUME


async def test_practice_notes_merge(client):
    await set_resume(client)
    job = (await client.post(f"{API}/jobs", json={"company_name": "Acme",
                                                  "position_title": "Backend Engineer"})).json()
    prep = (await client.post(f"{API}/jobs/{job['id']}/interview-prep")).json()
    assert prep["practice_notes"] == {}
    url = f"{API}/interview-preps/{prep['id']}/notes"
    r = await client.patch(url, json={"notes": {"b0": "lead with the latency win", "t1": "x"}})
    assert r.json()["practice_notes"] == {"b0": "lead with the latency win", "t1": "x"}
    r = await client.patch(url, json={"notes": {"t1": "  ", "b2": "story 3"}})
    assert r.json()["practice_notes"] == {"b0": "lead with the latency win", "b2": "story 3"}
    listed = (await client.get(f"{API}/jobs/{job['id']}/interview-prep")).json()
    assert listed[0]["practice_notes"]["b2"] == "story 3"
    assert (await client.patch(url, json={"notes": {"zz": "bad key"}})).status_code == 422
    assert (await client.patch(f"{API}/interview-preps/{job['id']}/notes",
                               json={"notes": {}})).status_code == 404


async def test_datetimes_always_carry_utc_offset(client):
    """SQLite hands back naive datetimes; the API must still say they are UTC."""
    await ingest(client, "02_interview_invite.eml")
    [job] = (await client.get(f"{API}/jobs")).json()
    for field in ("created_at", "updated_at", "deadline_at"):
        assert job[field].endswith(("Z", "+00:00")), (field, job[field])
    [email] = (await client.get(f"{API}/emails")).json()
    assert email["received_at"].endswith(("Z", "+00:00"))



class OverloadedPrep(MockProvider):
    async def interview_prep(self, data):
        raise AIProviderError("Gemini is overloaded right now (503).", retryable=True)


async def test_provider_outage_is_a_clear_503_not_a_500(sessionmaker):
    async with make_client(sessionmaker, provider=OverloadedPrep()) as c:
        await set_resume(c)
        job = (await c.post(f"{API}/jobs", json={"company_name": "Acme",
                                                 "position_title": "Backend Engineer"})).json()
        r = await c.post(f"{API}/jobs/{job['id']}/interview-prep")
        assert r.status_code == 503
        assert r.json()["detail"] == "Gemini is overloaded right now (503)."
        assert (await c.get(f"{API}/jobs/{job['id']}/interview-prep")).json() == []


class FlakyRouter(MockProvider):
    """Fails routing until `healthy` is set, like a provider hitting its quota."""

    healthy = False

    async def route(self, email):
        if not self.healthy:
            raise AIProviderError("Gemini rate limit or quota reached (429).", retryable=True)
        return await super().route(email)


async def test_retry_failed_reprocesses_everything_that_failed(sessionmaker):
    provider = FlakyRouter()
    async with make_client(sessionmaker, provider=provider) as c:
        for name in ("01_application_received.eml", "05_housing.eml"):
            await ingest(c, name)
        failed = (await c.get(f"{API}/emails", params={"processing_status": "failed"})).json()
        assert len(failed) == 2

        provider.healthy = True
        r = await c.post(f"{API}/emails/retry-failed")
        assert r.status_code == 202 and r.json() == {"queued": 2}
        emails = (await c.get(f"{API}/emails")).json()
        assert {e["processing_status"] for e in emails} == {"done"}
        assert len((await c.get(f"{API}/jobs")).json()) == 1
        assert (await c.post(f"{API}/emails/retry-failed")).json() == {"queued": 0}
