"""Mock provider accuracy on fixtures, LLM schema adherence, and the Tavily client."""
import json

import httpx
import pytest

from app.schemas.enums import EmailCategory, ExtractedStatus
from app.schemas.llm import InterviewPrepContent, JobExtraction, RouterResult
from app.services.ai import EmailContent, MockProvider, PrepInput
from app.services.cleaner import clean_body
from app.services.email_parser import from_request
from app.services.search import SearchHit, TavilySearch, format_insights
from tests.conftest import RESUME, ingest_req

mock = MockProvider()


def content(name: str) -> EmailContent:
    p = from_request(ingest_req(name))
    return EmailContent(p.sender, p.subject, clean_body(p.body_text, p.body_html, 4000))


@pytest.mark.parametrize(
    ("name", "category"),
    [
        ("01_application_received.eml", EmailCategory.JOB_HUNT),
        ("02_interview_invite.eml", EmailCategory.JOB_HUNT),
        ("03_rejection_base64.eml", EmailCategory.JOB_HUNT),
        ("04_online_assessment.eml", EmailCategory.JOB_HUNT),
        ("05_housing.eml", EmailCategory.HOUSING),
        ("06_promo_html_qp.eml", EmailCategory.PROMOTIONAL),
        ("07_forwarded_offer.eml", EmailCategory.JOB_HUNT),
        ("08_no_message_id.eml", EmailCategory.PERSONAL),
    ],
)
async def test_mock_router(name, category):
    assert (await mock.route(content(name))).category is category


@pytest.mark.parametrize(
    ("name", "company", "title", "status"),
    [
        ("01_application_received.eml", "Acme", "Backend Engineer", ExtractedStatus.APPLIED),
        ("02_interview_invite.eml", "Acme Corp", "Backend Engineer",
         ExtractedStatus.INTERVIEW_INVITATION),
        ("03_rejection_base64.eml", "Acme", "Unknown", ExtractedStatus.REJECTED),
        ("04_online_assessment.eml", "Globex", "Data Engineer", ExtractedStatus.OA_RECEIVED),
        ("07_forwarded_offer.eml", "Initech", "Software Engineer II", ExtractedStatus.OFFER),
    ],
)
async def test_mock_extractor(name, company, title, status):
    ex = await mock.extract_job(content(name))
    assert (ex.company_name, ex.position_title, ex.status) == (company, title, status)
    # Schema adherence: what the provider returns survives a JSON round trip unchanged.
    assert JobExtraction.model_validate_json(ex.model_dump_json()) == ex


async def test_mock_extractor_deadline_and_action():
    ex = await mock.extract_job(content("04_online_assessment.eml"))
    assert ex.action_required and ex.deadline_or_interview_time.isoformat().startswith(
        "2026-11-20T23:59"
    )


async def test_mock_prep_is_grounded_in_resume():
    prep = await mock.interview_prep(PrepInput("Acme", "Backend Engineer", RESUME))
    assert 3 <= len(prep.behavioral_questions) <= 5
    assert prep.ungrounded(RESUME) == []
    # Bullet achievements, not the "Name - Title" header line.
    assert all(not q.resume_evidence.startswith("Jun Xue") for q in prep.behavioral_questions)
    assert prep.technical_questions[0].focus_area == "System design"


async def test_mock_embedding_is_unit_length_and_deterministic():
    a, b = await mock.embed("FastAPI Redis"), await mock.embed("FastAPI Redis")
    assert a == b and len(a) == 768 and abs(sum(x * x for x in a) - 1) < 1e-9


@pytest.mark.parametrize("schema", [RouterResult, JobExtraction, InterviewPrepContent])
def test_schemas_convert_to_gemini_response_schema(schema):
    transformers = pytest.importorskip("google.genai._transformers")
    assert transformers.t_schema(None, schema) is not None


async def test_tavily_parses_results_and_sends_bearer_key():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"results": [
            {"title": "Acme interview", "url": "https://x.com/a", "content": "System design" * 100},
        ]})

    hits = await TavilySearch("tvly-test", httpx.MockTransport(handler)).search("acme", 3)
    assert seen == {"auth": "Bearer tvly-test",
                    "body": {"query": "acme", "max_results": 3, "search_depth": "basic"}}
    assert hits[0].title == "Acme interview" and len(hits[0].snippet) == 600


async def test_tavily_failure_returns_no_hits():
    transport = httpx.MockTransport(lambda r: httpx.Response(500))
    assert await TavilySearch("k", transport).search("acme") == []


def test_format_insights_dedups_urls():
    hit = SearchHit("T", "https://x.com", "s")
    assert format_insights([hit, hit]) == "[T](https://x.com)\ns"


@pytest.mark.parametrize(
    ("code", "retryable", "phrase"),
    [(503, True, "overloaded"), (429, True, "rate limit"), (403, False, "GEMINI_API_KEY"),
     (400, False, "failed (400)")],
)
def test_gemini_errors_become_user_safe_messages(code, retryable, phrase):
    from google.genai import errors

    from app.services.ai import _gemini_error

    exc = errors.APIError(code, {"error": {"code": code, "message": "boom", "status": "X"}})
    err = _gemini_error(exc)
    assert err.retryable is retryable and phrase in str(err)


# --- Gemini pacing and retry (fake client, no network) -------------------------------


class _FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def generate_content(self, **kw):
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class _FakeClient:
    def __init__(self, outcomes):
        self.models = _FakeModels(outcomes)
        self.aio = self


class _Resp:
    def __init__(self, parsed):
        self.parsed, self.text = parsed, None


def _quota_error(delay: str | None):
    from google.genai import errors

    details = [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
                      "details": details if delay else []}}
    return errors.ClientError(429, body)


@pytest.fixture
def sleeps(monkeypatch):
    import app.services.ai as ai_mod

    recorded: list[float] = []

    async def fake_sleep(seconds):
        recorded.append(round(seconds, 3))

    monkeypatch.setattr(ai_mod.asyncio, "sleep", fake_sleep)
    return recorded


def _gemini(outcomes, rpm=0):
    from app.core.config import Settings
    from app.services.ai import GeminiProvider

    settings = Settings(_env_file=None, gemini_api_key="test", gemini_max_rpm=rpm)
    return GeminiProvider(settings, client=_FakeClient(outcomes))


async def test_gemini_waits_out_quota_using_retry_hint(sleeps):
    ok = RouterResult(category="housing", confidence=0.9)
    gemini = _gemini([_quota_error("54s"), _quota_error(None), _Resp(ok)])
    assert await gemini.route(EmailContent("a", "b", "c")) == ok
    assert sleeps == [54.0, 10.0]  # server hint, then exponential fallback (5 * 2**1)


async def test_gemini_gives_up_after_max_retries_with_clear_error(sleeps):
    from app.services.ai import AIProviderError

    gemini = _gemini([_quota_error("1s")] * 3)
    with pytest.raises(AIProviderError, match="rate limit") as exc:
        await gemini.route(EmailContent("a", "b", "c"))
    assert exc.value.retryable and sleeps == [1.0, 1.0]


async def test_rate_limiter_spaces_calls_per_model(sleeps, monkeypatch):
    import app.services.ai as ai_mod

    now = [1000.0]
    monkeypatch.setattr(ai_mod.time, "monotonic", lambda: now[0])
    limiter = ai_mod.RateLimiter(per_minute=12)  # one call per 5s
    for _ in range(3):
        await limiter.wait()
    assert sleeps == [5.0, 10.0]  # clock frozen: 2nd waits 5s, 3rd waits 10s
    assert ai_mod.RateLimiter(per_minute=0).interval == 0


@pytest.mark.parametrize(
    ("subject", "body", "kind"),
    [
        ("Your one-time code", "Your one-time password is 482913.", "account_notice"),
        ("Welcome", "Activate your Employment Hero account to continue.", "account_notice"),
        ("New jobs", "Jobs you may be interested in: Senior role at X", "job_alert"),
        ("Application received", "Thank you for applying for the Backend Engineer "
         "position at Acme.", "application_update"),
    ],
)
async def test_mock_extractor_decides_kind(subject, body, kind):
    ex = await mock.extract_job(EmailContent("Acme <hr@acme.com>", subject, body))
    assert ex.kind == kind
