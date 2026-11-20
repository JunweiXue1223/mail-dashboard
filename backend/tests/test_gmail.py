"""Gmail sync, offline: a fake mailbox built from the fixture .eml files."""
from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import httplib2
import httpx
import pytest
from googleapiclient.errors import HttpError
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.models import EmailLog, Job
from app.main import create_app
from app.schemas.enums import EmailCategory, JobStatus, ProcessingStatus
from app.services.ai import MockProvider
from app.services.gmail import GmailMessage, GmailNotConnected, GoogleGmailSource, HistoryExpired
from app.services.gmail_sync import sync_gmail
from app.services.ingest import ingest_email
from app.services.pipeline import PipelineDeps
from app.services.search import NoSearch
from tests.conftest import EMAILS, ingest_req

T0 = datetime(2026, 11, 1, tzinfo=UTC)


class FakeGmail:
    """Messages keyed by Gmail id; `receive` simulates new mail arriving later."""

    def __init__(self):
        self.messages: dict[str, tuple[bytes, tuple[str, ...]]] = {}
        self.newest_first: list[str] = []
        self.history_id = 100
        self.added_after: dict[int, list[str]] = {}
        self.history_expired = False
        self.fetched: list[str] = []
        self.queries: list[str] = []

    def receive(self, gid: str, fixture: str, labels=("INBOX",)) -> None:
        self.messages[gid] = ((EMAILS / fixture).read_bytes(), tuple(labels))
        self.newest_first.insert(0, gid)
        for cursor in list(self.added_after) + [self.history_id]:
            self.added_after.setdefault(cursor, []).append(gid)
        self.history_id += 1

    async def current_history_id(self) -> str:
        return str(self.history_id)

    async def list_message_ids(self, query: str, limit: int) -> list[str]:
        self.queries.append(query)
        return self.newest_first[:limit]

    async def added_since(self, history_id: str) -> tuple[list[str], str]:
        if self.history_expired:
            raise HistoryExpired(history_id)
        return list(self.added_after.get(int(history_id), [])), str(self.history_id)

    async def get_message(self, gid: str) -> GmailMessage | None:
        self.fetched.append(gid)
        if gid not in self.messages:
            return None
        raw, labels = self.messages[gid]
        index = len(self.newest_first) - self.newest_first.index(gid)
        return GmailMessage(gid, raw, labels, T0 + timedelta(hours=index))


class CountingProvider(MockProvider):
    def __init__(self):
        self.routed = 0

    async def route(self, email):
        self.routed += 1
        return await super().route(email)


SETTINGS = Settings(_env_file=None, gemini_api_key=None, gmail_initial_days=14)


async def count(session, model, *where) -> int:
    return await session.scalar(select(func.count()).select_from(model).where(*where))


@pytest.fixture
def deps():
    return PipelineDeps(CountingProvider(), NoSearch())


async def test_first_sync_lists_window_stores_and_processes(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("g1", "01_application_received.eml")
    gmail.receive("g2", "02_interview_invite.eml")
    gmail.receive("g3", "05_housing.eml")

    r = await sync_gmail(session, user, gmail, deps, SETTINGS)

    assert (r.mode, r.listed, r.new, r.processed, r.failed) == ("window", 3, 3, 3, 0)
    assert gmail.queries == ["newer_than:14d -in:sent -in:drafts -in:chats"]
    assert gmail.fetched == ["g1", "g2", "g3"]  # oldest first
    assert user.gmail_history_id == "103" and user.gmail_synced_at is not None
    [job] = await session.scalars(select(Job))
    assert job.current_status is JobStatus.INTERVIEW
    rows = {e.gmail_id: e for e in await session.scalars(select(EmailLog))}
    assert rows["g3"].category is EmailCategory.HOUSING
    # Gmail's internalDate wins over the Date header.
    assert rows["g1"].received_at.replace(tzinfo=UTC) == T0 + timedelta(hours=1)


async def test_next_sync_is_incremental_and_never_refetches(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("g1", "01_application_received.eml")
    await sync_gmail(session, user, gmail, deps, SETTINGS)
    gmail.fetched.clear()

    gmail.receive("g2", "03_rejection_base64.eml")
    r = await sync_gmail(session, user, gmail, deps, SETTINGS)

    assert (r.mode, r.listed, r.new) == ("incremental", 1, 1)
    assert gmail.fetched == ["g2"] and len(gmail.queries) == 1
    [job] = await session.scalars(select(Job))
    assert job.current_status is JobStatus.REJECTED

    r = await sync_gmail(session, user, gmail, deps, SETTINGS)  # nothing new
    assert (r.listed, r.new) == (0, 0)


async def test_gmail_labels_skip_the_router(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("p", "06_promo_html_qp.eml", labels=("INBOX", "CATEGORY_PROMOTIONS"))
    gmail.receive("s", "08_no_message_id.eml", labels=("SPAM",))
    gmail.receive("j", "04_online_assessment.eml", labels=("INBOX", "CATEGORY_UPDATES"))

    await sync_gmail(session, user, gmail, deps, SETTINGS)

    cats = {e.gmail_id: e.category for e in await session.scalars(select(EmailLog))}
    assert cats == {"p": EmailCategory.PROMOTIONAL, "s": EmailCategory.SPAM,
                    "j": EmailCategory.JOB_HUNT}
    assert deps.provider.routed == 1  # only the unlabeled one cost an LLM call


async def test_sent_drafts_and_deleted_messages_are_skipped(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("sent", "01_application_received.eml", labels=("SENT",))
    gmail.receive("draft", "05_housing.eml", labels=("DRAFT",))
    gmail.newest_first.insert(0, "gone")  # listed, then deleted before fetch

    r = await sync_gmail(session, user, gmail, deps, SETTINGS)
    assert (r.new, r.skipped) == (0, 3)
    assert await count(session, EmailLog) == 0


async def test_expired_history_falls_back_to_window_without_refetching(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("g1", "01_application_received.eml")
    await sync_gmail(session, user, gmail, deps, SETTINGS)
    gmail.receive("g2", "02_interview_invite.eml")
    gmail.history_expired = True
    gmail.fetched.clear()

    r = await sync_gmail(session, user, gmail, deps, SETTINGS)
    assert (r.mode, r.listed, r.already_had, r.new) == ("window", 2, 1, 1)
    assert gmail.fetched == ["g2"]


async def test_email_imported_as_eml_is_linked_not_duplicated(session, user, deps):
    await ingest_email(session, user, ingest_req("02_interview_invite.eml"), 4000)
    gmail = FakeGmail()
    gmail.receive("g2", "02_interview_invite.eml")

    r = await sync_gmail(session, user, gmail, deps, SETTINGS)
    assert (r.new, r.already_had) == (0, 1)
    [row] = await session.scalars(select(EmailLog))
    assert row.gmail_id == "g2"


async def test_store_only_leaves_emails_pending(session, user, deps):
    gmail = FakeGmail()
    gmail.receive("g1", "01_application_received.eml")
    r = await sync_gmail(session, user, gmail, deps, SETTINGS, process=False)
    assert (r.new, r.processed) == (1, 0)
    assert await count(session, EmailLog,
                       EmailLog.processing_status == ProcessingStatus.PENDING) == 1


# --- the real API wrapper, against a fake googleapiclient service ----------------


class _Req:
    def __init__(self, result):
        self.result = result

    def execute(self, num_retries=0):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeService:
    def __init__(self, pages=None, message=None):
        self.pages = pages or []
        self.message = message
        self.calls = []

    def users(self):
        return self

    def history(self):
        return self

    def messages(self):
        return self

    def list(self, **kw):
        self.calls.append(kw)
        return _Req(self.pages.pop(0))

    def get(self, **kw):
        return _Req(self.message)


def http_error(status: int) -> HttpError:
    return HttpError(httplib2.Response({"status": status}), b"{}")


async def test_wrapper_pages_history_and_dedups():
    svc = FakeService(pages=[
        {"history": [{"messagesAdded": [{"message": {"id": "a"}}, {"message": {"id": "b"}}]}],
         "historyId": "7", "nextPageToken": "p2"},
        {"history": [{"messagesAdded": [{"message": {"id": "b"}}, {"message": {"id": "c"}}]}],
         "historyId": "9"},
    ])
    ids, cursor = await GoogleGmailSource(svc).added_since("5")
    assert (ids, cursor) == (["a", "b", "c"], "9")
    assert svc.calls[1]["pageToken"] == "p2" and svc.calls[0]["historyTypes"] == ["messageAdded"]


async def test_wrapper_maps_404s():
    with pytest.raises(HistoryExpired):
        await GoogleGmailSource(FakeService(pages=[http_error(404)])).added_since("1")
    assert await GoogleGmailSource(FakeService(message=http_error(404))).get_message("x") is None
    with pytest.raises(HttpError):
        await GoogleGmailSource(FakeService(pages=[http_error(500)])).added_since("1")


async def test_wrapper_decodes_unpadded_base64url_raw():
    raw = (EMAILS / "03_rejection_base64.eml").read_bytes()
    encoded = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    msg = await GoogleGmailSource(FakeService(message={
        "raw": encoded, "labelIds": ["INBOX"], "internalDate": "1794000000000",
    })).get_message("m1")
    assert msg.raw == raw and msg.label_ids == ("INBOX",)
    assert msg.internal_date == datetime.fromtimestamp(1794000000, UTC)


# --- HTTP endpoints -------------------------------------------------------------------


def client_for(sessionmaker, factory, tmp_path, *, token=True) -> httpx.AsyncClient:
    creds, tok = tmp_path / "credentials.json", tmp_path / "token.json"
    creds.write_text("{}")
    if token:
        tok.write_text("{}")
    app = create_app(
        settings=Settings(_env_file=None, gemini_api_key=None, tavily_api_key=None,
                          gmail_credentials_path=creds, gmail_token_path=tok),
        sessionmaker=sessionmaker,
        pipeline_deps=PipelineDeps(MockProvider(), NoSearch()),
        gmail_source_factory=factory,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_sync_endpoint_runs_and_reports(sessionmaker, tmp_path):
    gmail = FakeGmail()
    gmail.receive("g1", "02_interview_invite.eml")

    async def factory(_settings):
        return gmail

    async with client_for(sessionmaker, factory, tmp_path) as c:
        before = (await c.get("/api/v1/gmail/status")).json()
        assert before["authorized"] and before["last_synced_at"] is None and not before["running"]

        assert (await c.post("/api/v1/gmail/sync")).status_code == 202
        status = (await c.get("/api/v1/gmail/status")).json()
        assert status["last_result"]["new"] == 1 and status["last_result"]["error"] is None
        assert status["last_synced_at"] and not status["running"]

        [email] = (await c.get("/api/v1/emails")).json()
        assert email["gmail_id"] == "g1" and email["processing_status"] == "done"
        assert (await c.post("/api/v1/gmail/sync")).status_code == 202  # lock was released


async def test_sync_without_sign_in_is_a_clear_409(sessionmaker, tmp_path):
    async def factory(_settings):
        raise GmailNotConnected("Gmail is not connected; run gmail-auth.")

    async with client_for(sessionmaker, factory, tmp_path, token=False) as c:
        status = (await c.get("/api/v1/gmail/status")).json()
        assert not status["authorized"] and "gmail-auth" in status["hint"]
        r = await c.post("/api/v1/gmail/sync")
        assert r.status_code == 409 and "gmail-auth" in r.json()["detail"]
        assert not (await c.get("/api/v1/gmail/status")).json()["running"]


async def test_status_times_carry_utc_offset(sessionmaker, tmp_path):
    gmail = FakeGmail()

    async def factory(_settings):
        return gmail

    async with client_for(sessionmaker, factory, tmp_path) as c:
        await c.post("/api/v1/gmail/sync")
        status = (await c.get("/api/v1/gmail/status")).json()
        assert status["last_synced_at"].endswith(("Z", "+00:00"))


def test_refreshed_token_save_is_best_effort(tmp_path):
    """Cloud Run mounts the token read-only; a failed write must not fail the sync."""
    from app.services.gmail import _save_refreshed

    _save_refreshed(tmp_path / "no-such-dir" / "token.json", "{}")  # OSError swallowed
    ok = tmp_path / "token.json"
    _save_refreshed(ok, '{"token": "new"}')
    assert ok.read_text() == '{"token": "new"}'
