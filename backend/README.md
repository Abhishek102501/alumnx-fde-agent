# Alumnx FDE Agent — Backend

FastAPI + SQLite backend for the WhatsApp-style Alumnx agent: KB-grounded chat
with token/cost tracking, resume upload + Alumnx Jobs MCP recommendations with
own re-ranking, and analytics with human feedback vs AI sentiment separated.

## Run

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}
```

If `../frontend/dist` exists it is served at `/` (SPA fallback); the API under
`/api` always takes precedence. Without a frontend build, `/` returns JSON
status. Interactive API docs at `/docs`.

Tests (fully offline — no Gemini/MCP keys needed):

```bash
.venv/bin/python -m pytest tests/ -q
```

## Environment variables

| Variable | Default | Notes |
|---|---|---|
| `GEMINI_API_KEY` | — | Optional. Without it, answers are extractive from KB chunks (`mode: extractive-fallback`). |
| `GEMINI_MODEL` | `gemini-2.0-flash` | Gemini model for generation. |
| `ALUMNX_MCP_URL` | — | Optional, **secret** personal MCP link. Without it, jobs are clearly-labelled demo listings (`jobs_mode: demo`). Never logged or returned. |
| `DATABASE_PATH` | `backend/data/app.db` | SQLite file; history survives restarts. |
| `KB_PATH` | `backend/data/knowledge_base.txt` | KB snapshot (see `data/SOURCE.md`). |
| `KB_SOURCE_URL` | Google Doc export URL | Fetched by `POST /api/kb/reingest`. |
| `GEMINI_INPUT_PRICE_PER_1M` | `0.10` | **Estimated** USD per 1M input tokens (Flash list price at build time). |
| `GEMINI_OUTPUT_PRICE_PER_1M` | `0.40` | **Estimated** USD per 1M output tokens. |
| `ADMIN_TOKEN` | — | If set, `POST /api/kb/reingest` requires header `X-Admin-Token`. **If unset, re-ingest is open** — always set it when deployed. |
| `MAX_UPLOAD_MB` | `5` | Resume upload size cap. |
| `SENTIMENT_WITH_GEMINI` | `false` | If `true` (and a key is set), sentiment uses Gemini instead of the lexicon; cost is tracked either way. |
| `RATE_LIMIT_PER_MINUTE` | `120` | Per-IP API rate limit. |
| `PORT` | `8000` | Used when running `python -m app.main`. |

## Architecture notes

- **Retrieval** (`app/kb.py`): KB chunked by headings/paragraphs (~200–400
  words, section titles kept), pure-python BM25. A question is *grounded* only
  if the best chunk clears a score threshold **and** enough of the user's own
  content terms appear in retrieved chunks; otherwise the assistant says the
  answer isn't in the Alumnx knowledge base and points to support@alumnx.com —
  it never invents facts. Follow-ups ("what is its price?") expand the
  retrieval query with recent user turns.
- **Generation**: with `GEMINI_API_KEY`, Gemini `generateContent` (stdlib
  urllib, key in header) is instructed to answer only from the retrieved
  chunks + history and cite sections; real `usageMetadata` token counts are
  used. Without a key (or on Gemini failure), an extractive answer is composed
  from the most relevant chunk sentences, with citations.
- **Token/cost** (`app/nlp.py`): every stage (`retrieval`, `generation`,
  `sentiment`, `resume_parse`, `job_search`, `job_rerank`) is logged to
  `token_logs` and returned in the message `usage`. Non-API-reported figures
  use a chars/4 estimator and are flagged `estimated: true`; cost uses the
  env price table above.
- **Sentiment**: AI sentiment (lexicon baseline) is stored per user message
  with `source="ai"`; human emoji feedback via `POST /api/messages/{id}/feedback`
  is stored with `source="human"`. Analytics reports them as separate series.
- **Resume** (`app/resume.py`): PDF/DOCX only, extension + size + magic-byte
  validated, parsed with pypdf/python-docx. Skills matched against a curated
  ~90-skill taxonomy with aliases; experience/education/name/email heuristics.
  The raw file is never persisted and resume text is never logged — only the
  parsed profile JSON is stored.
- **Jobs** (`app/jobs.py`): MCP JSON-RPC client (initialize →
  notifications/initialized → tools/list → tools/call). Only
  `search_jobs_by_resume` / `search_jobs_by_keyword` are allowlisted —
  `post_job` is never called. Arguments are built from the discovered tool
  schema; results (structured or text JSON, JSON or SSE transport) are parsed
  defensively. On MCP error the response carries `jobs_error` with empty
  `jobs` (never faked). All jobs are re-ranked locally: skill overlap (60) +
  title relevance (25) + experience fit (15), with `match_score`,
  `match_reasons`, `matched_skills`.
- **Persistence** (`app/db.py`): SQLite tables `conversations`, `messages`
  (metadata JSON incl. citations/jobs/usage), `token_logs`, `feedback`,
  `sentiments`, `resume_profiles`.
- **Security**: CORS limited to localhost dev origins (same-origin in
  production), per-IP rate limit, upload validation, secrets only via env and
  never in logs/responses, safe error messages.
