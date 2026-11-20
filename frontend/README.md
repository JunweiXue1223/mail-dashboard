# Job Tracker frontend

Next.js 16 (App Router), Tailwind v4 and shadcn/ui (`base-nova` style, on Base UI) for the FastAPI backend in `../backend`.

```bash
npm install
npm run dev          # http://localhost:3000; proxies /api/v1/* and /health to BACKEND_URL
npm run gen:api      # regenerate src/lib/api/schema.d.ts after backend API changes
npm run lint && npm run typecheck && npm run build
```

The backend must be running (default `http://localhost:8000`; override with `BACKEND_URL`). Next rewrites API calls to it, so the browser never makes cross-origin requests.

## Pages

| Route | What it does |
|---|---|
| `/board` | Kanban board (drag cards between columns) or table view (`?view=table`). Clicking a card opens the job drawer (`?job=<id>`) with the status, an edit form, linked emails, and interview prep. |
| `/emails` | Email log with category tabs and `.eml` import. Clicking a row opens the detail drawer (`?email=<id>`): extraction, cleaned text, retry or re-classify. |
| `/resume` | Paste the resume or upload a .pdf/.txt/.md file. Prep only cites text that appears verbatim here. |

## Layout

- `src/lib/api/`: `schema.d.ts` (generated, don't edit), `client.ts` (typed `openapi-fetch` client plus upload helper), `hooks.ts` (TanStack Query hooks; the email list polls while anything is processing).
- `src/components/jobs`, `emails`, `prep`: feature components. `src/components/ui` holds generated shadcn components.
- Practice notes autosave 800 ms after typing stops (and on blur or close) via `PATCH /api/v1/interview-preps/{id}/notes`.
