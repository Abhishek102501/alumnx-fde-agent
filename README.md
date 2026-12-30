# Alumnx FDE Agent

A WhatsApp-style AI agent for **Alumnx AI Labs**, built by **Abhishek Dubey**
(MCA 2027, KIET Group of Institutions) for the **Alumnx FDE Talent Hunt**.

> Learn AI by building it. Get hired for it.

**Live demo:** [https://alumnx-fde-agent-jk0i.onrender.com](https://alumnx-fde-agent-jk0i.onrender.com) · Health: [https://alumnx-fde-agent-jk0i.onrender.com/api/health](https://alumnx-fde-agent-jk0i.onrender.com/api/health)

> Free Render tier: first load after inactivity may take ~30-50 seconds to wake.

The agent helps users explore Alumnx programs, discover relevant jobs from their
resume, and gives the Alumnx team an analytics view of what users ask, how
satisfied they are, and what each conversation costs.

## What it does

### 1. Knowledge-based chat
- Answers **only** from the Alumnx Knowledge Base document (snapshot bundled in
  `backend/data/`, re-ingestable from the source Google Doc).
- If the answer is not in the KB, it says so honestly instead of guessing.
- Every grounded answer carries **section citations** you can expand in the UI.
- Multi-turn context (follow-ups like *"what is its duration?"* work) and
  **persisted conversation history** — leave and return to previous chats.
- **Token + cost tracking** per query and per conversation, broken down by
  stage (retrieval, generation, sentiment, resume parse, job search, re-rank).

### 2. Resume analysis + job recommendations
- Upload a **PDF or Word** resume inside the chat.
- Extracts skills (curated ~90-skill taxonomy), experience and education.
- Fetches jobs from **Alumnx Jobs via MCP** (`search_jobs_by_resume`,
  `search_jobs_by_keyword`) and **re-ranks** them with its own scoring —
  skill overlap, title relevance, experience fit — each job card showing
  matched skills and *why* it matched, with the portal link.
- Without an MCP link configured, it runs in **clearly labeled demo mode**
  (sample jobs are badged as demo data, never presented as live).

### 3. Analytics dashboard
- Question categories, top questions, daily activity.
- Token consumption and estimated costs (totals, per stage, per conversation).
- Satisfaction with **🧑 Human Provided** feedback and **🤖 AI Evaluated**
  sentiment in **separate panels** — different sources, different denominators.
- Per-conversation analytics table.

## Architecture

```mermaid
flowchart TD
    U[Browser · WhatsApp-style React UI] -->|chat / resume / feedback| API[FastAPI · single service]
    API --> RET[BM25 retrieval over chunked KB]
    RET --> KB[(KB snapshot + re-ingest)]
    API --> LLM{GEMINI_API_KEY?}
    LLM -->|yes| GEM[Gemini, grounded in chunks]
    LLM -->|no| EXT[Extractive fallback with citations]
    API --> RES[Resume parser] --> MCP{ALUMNX_MCP_URL?}
    MCP -->|yes| JOBS[Alumnx Jobs MCP · search tools only]
    MCP -->|no| DEMO[Labeled demo jobs]
    JOBS --> RANK[Re-ranking + match reasons]
    DEMO --> RANK
    API --> DB[(SQLite: history, token ledger,<br/>feedback, sentiment, profiles)]
    DB --> DASH[Analytics dashboard]
```

Full rationale, flowchart and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md).

**Why one service?** FastAPI serves the API and the built React frontend from a
single process with SQLite persistence — one deploy, one URL, no CORS, no
two-service cold-start mismatch. BM25 (pure Python) fits a one-document KB:
deterministic, explainable, zero extra cost; the retriever can be swapped for
embeddings later without touching the API.

**Works with zero keys.** No Gemini key → extractive KB answers with citations.
No MCP link → labeled demo jobs. The demo never breaks; keys upgrade it.

## Run locally

Prerequisites: Python 3.12+, Node 20+.

```bash
# 1. Frontend build (served by the backend)
cd frontend && npm install && npm run build && cd ..

# 2. Backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --port 8000
```

Open http://localhost:8000 — chat UI, history sidebar, analytics tab.

Dev mode with hot reload: run the backend as above, then
`cd frontend && npm run dev` (Vite proxies `/api` to :8000).

Docker (single image, as deployed):

```bash
docker build -t alumnx-fde-agent .
docker run -p 8000:8000 --env-file .env alumnx-fde-agent
```

## Environment variables

Copy `.env.example` to `.env` locally, or set in your host's dashboard.
**Never commit real values.**

| Variable | Required | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | No | Enables Gemini grounded generation + real token usage. Without it: extractive fallback. |
| `GEMINI_MODEL` | No | Default `gemini-2.0-flash`. |
| `ALUMNX_MCP_URL` | No | Personal Alumnx Jobs MCP link (secret). Without it: labeled demo jobs. |
| `GEMINI_INPUT_PRICE_PER_1M` / `GEMINI_OUTPUT_PRICE_PER_1M` | No | Estimated pricing for cost reporting (USD/1M tokens). |
| `ADMIN_TOKEN` | No | When set, gates `POST /api/kb/reingest`. |
| `DATABASE_PATH`, `KB_SOURCE_URL`, `MAX_UPLOAD_MB`, `PORT` | No | Overrides with sensible defaults. |

## Deploy

`render.yaml` + `Dockerfile` are included (Render free tier, health check
`/api/health`). Set `GEMINI_API_KEY`, `ALUMNX_MCP_URL` and `ADMIN_TOKEN` in the
host dashboard. Note: free-tier disks are ephemeral — SQLite history resets on
redeploy/restart on such hosts; attach a persistent disk or point
`DATABASE_PATH` at one for durable history.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/health`, `GET /api/status` | Liveness; Gemini/MCP/KB mode |
| `POST/GET /api/conversations`, `GET/DELETE /api/conversations/{id}` | History |
| `POST /api/conversations/{id}/messages` | Chat turn (citations, usage, category) |
| `POST /api/conversations/{id}/resume` | Resume upload → profile + ranked jobs |
| `POST /api/messages/{id}/feedback` | Human feedback (happy/neutral/not_happy) |
| `GET /api/analytics/summary`, `GET /api/analytics/conversations` | Dashboard data |
| `GET /api/suggestions` | Suggested questions from KB topics |
| `POST /api/kb/reingest` | Refresh KB from source doc |

## Cost & security

- Secrets live **only** in environment variables; the MCP link and API keys
  never appear in code, logs, responses, or the demo video.
- The MCP client allowlists only the two search tools — it can never call
  `post_job`.
- Resume uploads are validated (type/size/magic bytes), parsed in memory, and
  the raw file/text is **not persisted or logged**; only the parsed profile is stored.
- Costs are **estimates** from a configurable price table, labeled as such;
  token counts are API-reported when Gemini is used, otherwise a documented
  chars/4 estimator.
- Same-origin CORS (localhost dev allowed), basic per-IP rate limiting,
  safe error messages, no telemetry.

## Tests

```bash
cd backend && .venv/bin/python -m pytest tests -q   # 26 tests, offline
cd frontend && npm run build                        # production build
```

Tests cover KB grounding + not-in-KB honesty, follow-up context, token/cost
calculation, resume parsing (PDF/DOCX), job re-ranking, human-vs-AI sentiment
separation, MCP client with a mocked transport (including `post_job` being
blocked), history persistence, and feedback flow.

## Evaluation mapping

| Criterion | Where it shows |
|---|---|
| Working product (30) | All three scopes end-to-end in one deployed URL; zero-key fallback so it never breaks |
| Answer & job-match quality (25) | Grounded-or-honest answers with citations; own re-ranking with match reasons |
| Technical decisions (20) | [ARCHITECTURE.md](ARCHITECTURE.md) — BM25 vs embeddings, single service, stage-wise cost ledger |
| Architecture & explanation (15) | Mermaid flowchart + this README + video script below |
| Cost & security (10) | Per-stage token/cost chips + dashboard; env-only secrets, upload validation, MCP allowlist |

## Demo video outline (2–3 minutes)

1. **0:00** — Problem: Alumnx as customer; WhatsApp-style agent, three scopes.
2. **0:20** — Ask a program/pricing question → grounded answer, expand Sources,
   show token/cost chip and stage breakdown.
3. **0:50** — Ask something outside the KB → honest "not in the knowledge
   base" reply. Follow-up question to show context + history sidebar.
4. **1:20** — Upload resume → extracted skills → ranked job cards with match
   scores/reasons and portal links (MCP live if configured).
5. **1:50** — Feedback button, then Analytics: categories, costs, and Human
   Provided vs AI Evaluated panels.
6. **2:20** — Architecture in one breath: single FastAPI service, BM25,
   Gemini-or-extractive, MCP allowlist, SQLite ledger. Close with trade-offs.

## Project structure

```
alumnx-fde-agent/
├── ARCHITECTURE.md        # architecture-form content + flowchart
├── Dockerfile, render.yaml, .env.example
├── backend/               # FastAPI app, KB snapshot, tests
│   ├── app/               # main, kb (BM25), jobs (MCP), resume, gemini, db, nlp
│   ├── data/              # knowledge_base.txt + SOURCE.md
│   └── tests/             # 26 offline tests
└── frontend/              # React + Vite WhatsApp-style UI + dashboard
    └── src/components/    # Sidebar, ChatView, MessageBubble, JobCard, Analytics
```

## Known limitations

- Gemini and live MCP paths are mock-tested until real keys are configured;
  verify `GEMINI_MODEL` availability and MCP tool schema on first live run
  (client builds arguments defensively from the discovered schema).
- Extractive fallback answers are accurate but plainer than Gemini mode.
- SQLite on ephemeral free-tier disks resets history on redeploy.
- Sentiment baseline is lexicon-based (Gemini classification optional via
  `SENTIMENT_WITH_GEMINI=true`).
