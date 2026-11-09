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

## Roadmap (from README)

Job tracker that merges emails into application records with a board view; incremental sync via the Gmail History API on a schedule; a daily brief.
