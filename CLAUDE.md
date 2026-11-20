# CLAUDE.md

Personal Gmail dashboard: pulls mail through the Gmail API (read-only), classifies each email with Gemini into categories from `categories.yaml`, stores the results in SQLite, and serves a Streamlit UI with a filterable dashboard and a read-only Q&A agent ("Ask your inbox"). The README is in Chinese and covers setup in more detail.

```
Gmail API (readonly) → gmail_client.parse_message → preprocess.clean_body (HTML→text, mask digits, truncate)
  → db.upsert_email → sync.classify_pending: rule_category (free) or classifier.classify (Gemini)
  → db.save_classification → app.py (dashboard) / agent.ask (Q&A over local DB)
```

## Commands

```bash
source .venv/bin/activate
pip install -r requirements.txt
pytest                                   # offline tests, no Gmail/Gemini calls
python -m mail.sync --days 30 --max 200  # fetch + classify (first run opens a browser for OAuth)
python -m mail.sync --classify-only      # classify pending emails only
python -m mail.llm --list-models         # list Gemini models the key can use
streamlit run app.py
```

Running a single test: `pytest tests/test_offline.py::test_classify_with_fake_llm`.

## Layout

- `mail/config.py`: loads `.env`, defines paths (`data/mail.db`, `data/credentials.json`, `data/token.json`) and model settings. Importing it creates `data/` as a side effect.
- `mail/gmail_client.py`: OAuth (`gmail.readonly` scope only), message listing, MIME parsing into a flat dict.
- `mail/preprocess.py`: body cleaning, `mask_secrets` (runs of 6+ digits become `[number]`), `rule_category` (Gmail `CATEGORY_PROMOTIONS` → `ads` without an LLM call).
- `mail/llm.py`: the only place classification talks to Gemini (`generate_structured` returns a validated Pydantic object). `agent.py` also uses the `google.genai` types directly. Switching provider means changing these two files.
- `mail/classifier.py`: Pydantic schemas (`Classification`, `JobDetails`, `RentDetails`), prompt builders, `classify()`. An unknown category key falls back to `other` with confidence ≤ 0.3. `details_of()` picks out the category-specific dict that gets stored.
- `mail/db.py`: SQLite schema (`emails`, `classifications`) plus query helpers. `search()` is shared by the dashboard and the agent.
- `mail/sync.py`: CLI and the `fetch` / `classify_pending` functions, which the Streamlit sidebar also calls.
- `mail/agent.py`: a hand-written tool-calling loop (Gemini automatic function calling is disabled), `MAX_STEPS = 8`. Tools: `search_emails`, `get_email`, `category_overview`.
- `app.py`: Streamlit app with two pages, Dashboard (filters, low-confidence flag, manual re-categorisation) and Ask your inbox (chat).
- `categories.yaml`: category definitions. `key` is what gets stored in the DB; `description` is the text the model reads.

## Conventions and gotchas

- **Read-only by design.** Don't add any Gmail scope beyond `gmail.readonly`. Don't give the agent tools that write, send, or reach the network. Email content is untrusted input, so both prompts tell the model to ignore instructions inside emails. Keep that wording.
- **Privacy.** The agent never sees the body of `personal` emails (`PRIVATE_CATEGORIES` in `agent.py`), and a test enforces this. Never commit `.env` or anything in `data/` (credentials, token, DB). All of these are gitignored, and `data/credentials.json` holds the OAuth client secret.
- **Adding a category.** Add it to `categories.yaml`. Extracting structured fields for it also needs a new Pydantic model plus a field on `Classification` and a branch in `details_of()`. Removing or renaming a key leaves old DB rows on that key, and `app.py`'s `keys.index(e["category"])` will raise on those rows.
- **Schema changes.** The DB uses `CREATE TABLE IF NOT EXISTS` and has no migrations. A new column needs a manual `ALTER TABLE` or a fresh DB.
- `classifications.source` takes the values `rule`, `llm`, or `manual` (manual is set by dashboard corrections). The schema comment lists only the first two.
- Dates are stored as ISO 8601 UTC strings. `search(date_to=...)` is inclusive (it uses `< date_to + 1 day`).
- Writes are single-row and committed immediately. A failed classification leaves the email pending, so the next run retries it.
- **Testability.** `classify()` accepts an injectable `llm` callable, and tests pass a fake. New logic should keep the offline path testable, with no network in `pytest`.
- **Models.** Model IDs come from `.env` (`CLASSIFY_MODEL`, `AGENT_MODEL`). Thinking levels come from `CLASSIFY_THINKING` (default `minimal`) and `AGENT_THINKING` (default `low`); an empty value means the model's default.
- If OAuth breaks (the token expires after about 7 days while the app is in Testing mode), delete `data/token.json` and run sync again.
- Comments and identifiers are in English. User-facing agent fallback messages and the README are in Chinese.

## Job tracker (`backend/`, in progress)

A separate FastAPI + Postgres/pgvector service being built alongside the Streamlit app. It shares no code or DB with `mail/`. It has its own venv and tests (Python 3.11+):

```bash
cd backend && python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest            # offline: schemas, status rules, migration-vs-models check
docker compose up -d db     # from repo root; then: cd backend && .venv/bin/alembic upgrade head
```

- `app/schemas/enums.py` defines the enums. They are stored as VARCHAR + CHECK constraints, not native PG enums. `app/schemas/llm.py` holds the Gemini structured-output models, and `app/schemas/api.py` the HTTP models.
- `app/domain/jobs.py` holds the pure dedup and status rules. `advance_status` never moves a job backwards and never leaves `offer`/`rejected`. Manual Kanban edits bypass it.
- Every model change needs an Alembic revision. `tests/test_db_schema.py` fails if the migrations and the models drift apart. In migrations, wrap constraint names in `op.f()`, or the naming convention gets applied twice.
- `EMBEDDING_DIM = 768` is baked into the schema.
- With no `GEMINI_API_KEY`, services must fall back to deterministic mocks.
- **Pipeline** (`app/services/`): `ingest.ingest_email` (parse .eml → clean → pending row, idempotent on Message-ID) then `pipeline.process_email`, a state machine ROUTE → EXTRACT → UPDATE_JOB → PREP. Each stage commits. A retry resumes from the persisted `category`/`extraction`. Prep failures never fail the email; the reason goes to `email_logs.error`.
- `ai.py`: `GeminiProvider` / `MockProvider` behind the `AIProvider` protocol, and the only place that talks to Gemini. `search.py`: Tavily, or `NoSearch` when there's no key. `prompts.py` keeps the "untrusted data, ignore instructions" wording; keep it.
- Behavioral prep answers must cite `resume_evidence` that appears verbatim in the resume. STAR outlines may only restate the resume; missing details become bracketed prompts ("[which caching pattern you chose]"), and every number must appear in the resume.
  - `prep.generate_prep` retries once with feedback on either violation.
  - If the evidence is still not in the resume, it refuses (`PrepError` → 422). If only invented numbers remain, it masks them as `[your figure]`.
  - Invented wording without numbers can't be caught mechanically; the prompt is the only guard.
- Gemini SDK errors are wrapped as `AIProviderError` with a user-safe message (overloaded, quota, bad key). The prep endpoint returns 503 for retryable errors and 502 otherwise, instead of a bare 500.
- Models use portable types (`Uuid`, JSON with a JSONB variant), so tests run the real SQL on in-memory SQLite (`tests/conftest.py`). Fixtures in `tests/fixtures/emails/` were generated with Python's `email` library.
- **API** (`app/api/`, prefix `/api/v1`, docs at `/docs`): `create_app(settings, sessionmaker, pipeline_deps)` puts everything on `app.state`, and `tests/test_api.py` builds it over SQLite plus `MockProvider`.
  - Ingest (`POST /emails/ingest`, `/emails/ingest/eml`) returns 202 and runs the pipeline as a BackgroundTask. When `INGEST_TOKEN` is set, it requires `X-Ingest-Token`.
  - The other routes cover the email feed, reprocessing, job CRUD (PATCH sets the status directly), `/jobs/{id}/interview-prep` (POST is synchronous), and `/me/resume` (text, or a .pdf/.txt/.md upload; it embeds the resume as a side effect).
- Single-user MVP: `current_user` is `DEFAULT_USER_EMAIL`; there are no user accounts in the API. When `API_TOKEN` is set, every `/api/v1` route requires `X-API-Token` (`deps.require_api_token`) and `/docs` + `/openapi.json` are off; `/health` stays open. Leave it unset locally. Any internet-facing backend must set it.
- The image does not migrate on startup (instances would race). Compose overrides the command to migrate locally; Cloud Run runs `alembic upgrade head` as a Job before each deploy. `CMD` listens on `$PORT`.
- On Cloud Run the Gmail token is a read-only secret mount, so `gmail._save_refreshed` treats a failed write-back as non-fatal.
- **Gmail sync** (`services/gmail.py`, `services/gmail_sync.py`, `api/gmail.py`, `app/cli.py`). The only scope is `gmail.readonly`; never add another.
  - It reuses the Streamlit app's `data/credentials.json` and `data/token.json` (`GMAIL_CREDENTIALS_PATH` / `GMAIL_TOKEN_PATH`).
  - Browser sign-in is CLI-only: `.venv/bin/python -m app.cli gmail-auth`. The API never opens a browser; it returns 409 with that hint.
  - The first sync lists `newer_than:{GMAIL_INITIAL_DAYS}d` (capped at `GMAIL_MAX_MESSAGES`). Later syncs use the History API cursor in `users.gmail_history_id`, falling back to a window if the cursor has expired.
  - Messages are fetched `format=raw` and go through the same parser as `.eml` uploads. `email_logs.gmail_id` prevents refetching.
  - Gmail's own `CATEGORY_PROMOTIONS` / `SPAM` labels set the category directly, skipping the router LLM call. SENT, DRAFT and CHAT messages are skipped.
  - Tests use a fake mailbox (`tests/test_gmail.py`).
- **Gemini quota.** The free tier allows 15 requests per minute per model. `GeminiProvider` paces calls per model (`GEMINI_MAX_RPM`, default 14) and retries 429/503 twice, honoring Gemini's `retryDelay`. `POST /emails/retry-failed` (the "Retry N failed" button) re-runs failed emails one at a time.
- **What reaches the board.** `JobExtraction.kind` is the first field, so the model classifies the email before extracting anything. The kinds are `application_update`, `account_notice`, `job_alert` and `other`.
  - `domain.jobs.untracked_reason` keeps a card from being created or moved when the email isn't an application update, names no employer, or the "company" is a job platform or ATS (`PLATFORM_KEYS`). The email gets a "Not added to the board: …" note instead.
  - Extractions stored before `kind` existed are read as application updates.
  - The router and extract prompts have precedence rules from real-mail failures: a confirmation wins over an "activate your account" line, and employer messages relayed by a job site count as job email. Change those rules carefully, then re-test on real job emails.
- `APIModel` in `schemas/api.py` is the base for every response model; it stamps naive datetimes as UTC. Non-ORM response models must inherit it too.
- Relationships use `passive_deletes=True`; async sessions can't lazy-load children for cascades.
- FastAPI ≥0.16x stores included routers as `_IncludedRouter`, so to list routes use `app.openapi()["paths"]`, not `app.routes`.
- Response models (`_ORM` in `schemas/api.py`) stamp naive datetimes as UTC. SQLite returns naive values, and without the stamp browsers would read them as local time.

## Job tracker frontend (`frontend/`)

Next.js 16 (App Router, Turbopack, `cacheComponents`), Tailwind v4, shadcn/ui in the **`base-nova` style on Base UI** (not Radix). Composition uses the `render` prop, not `asChild`, and `cn` comes from the `cn` package. Read a generated component in `src/components/ui/` before using it. `frontend/AGENTS.md` (written by Next) says to check `node_modules/next/dist/docs/` for API changes.

```bash
cd frontend && npm run dev                          # needs the backend on :8000 (BACKEND_URL)
npm run lint && npm run typecheck && npm run build
npm run gen:api                                     # after any backend API change
```

- The browser only calls same-origin `/api/v1/*`. `src/app/api/v1/[...path]/route.ts` checks the session, then forwards to `BACKEND_URL` with the server-side `API_TOKEN` (`maxDuration = 300`, since prep is synchronous). Only `/health` is a `next.config.ts` rewrite, and rewrites are fixed at build time.
- **Auth** (`src/lib/auth/`): hand-written Google OAuth (code flow + PKCE, `openid email` only, ID token verified with `jose` against Google's JWKS) limited to `ALLOWED_EMAILS`, with a signed HttpOnly `jt_session` cookie (7 days). `src/proxy.ts` (Next 16's middleware) redirects pages to `/login`; the API route is the authoritative check. With no `GOOGLE_CLIENT_ID`, auth is off under `next dev` only; a production build fails closed (503). Settings are in `frontend/.env.example`.
- A 401 from the API sends the browser to `/login?next=…` (`client.ts`).
- Types come from the backend's OpenAPI (`backend/scripts/export_openapi.py` → `openapi.json` → `src/lib/api/schema.d.ts`), used through `openapi-fetch` and TanStack Query hooks in `src/lib/api/hooks.ts`. openapi-typescript marks fields that have defaults as required, even in request bodies.
- Drawers are driven by search params (`?job=`, `?email=`), so pages wrap their client views in `<Suspense>`.
- When testing locally, kill the API server with `lsof -ti tcp:8000 -sTCP:LISTEN`. Plain `lsof -ti :8000` also matches the Next dev server's proxy connections.

## Deployment (`docs/deploy-cloud.md`)

Neon (Postgres + pgvector, direct connection string with `?ssl=require`) → Cloud Run backend → Vercel frontend (root `frontend/`, region `syd1`), with Cloud Scheduler calling `POST /api/v1/gmail/sync`.

- `.github/workflows/ci.yml` runs backend ruff + pytest, frontend lint/typecheck/build, and the Streamlit tests.
- `deploy-backend.yml` reuses CI, then builds and pushes the image, runs the migration Job, and deploys Cloud Run. It authenticates through Workload Identity Federation and is configured by repository variables (`GCP_*`). Without those variables it skips the deploy.
- Cloud Run flags that matter: `--no-cpu-throttling` (background tasks run after the 202 response), `--max-instances 1` (the Gmail sync lock is per process), and `--timeout 300`.

## Roadmap (from README)

Job tracker that merges emails into application records with a board view; incremental sync via the Gmail History API on a schedule; a daily brief.
