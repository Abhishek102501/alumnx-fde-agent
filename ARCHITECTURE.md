# Agent Architecture — Alumnx FDE Talent Hunt

**Participant:** Abhishek Dubey · MCA 2027, KIET Group of Institutions, Ghaziabad
**Customer:** Alumnx AI Labs · **Product:** WhatsApp-style AI agent (web) for program discovery + job matching

## What I am building

One deployable web app that replicates the WhatsApp chat experience for Alumnx AI Labs:

1. **Knowledge-based chat** — answers only from the Alumnx Knowledge Base document, with
   citations; says so honestly when the answer is not in the KB. Multi-turn context,
   persisted conversation history, per-query and per-conversation token/cost tracking.
2. **Resume → jobs** — upload a PDF/Word resume in chat; the agent extracts skills,
   calls the Alumnx Jobs MCP tools (`search_jobs_by_resume`, `search_jobs_by_keyword`),
   then **re-ranks** results with its own skill-overlap scoring and match reasons.
3. **Analytics dashboard** — question categories, token/cost analytics, and satisfaction
   with **Human Provided** feedback clearly separated from **AI Evaluated** sentiment.

## Architecture flowchart

```mermaid
flowchart TD
    U[User in browser<br/>WhatsApp-style React UI] -->|chat / resume upload / feedback| API[FastAPI backend<br/>single service]
    API --> RET[BM25 retrieval<br/>over chunked KB]
    RET --> KB[(Knowledge Base snapshot<br/>+ re-ingest from Google Doc)]
    API --> LLM{GEMINI_API_KEY set?}
    LLM -->|yes| GEM[Gemini generation<br/>grounded in retrieved chunks<br/>real usageMetadata tokens]
    LLM -->|no| EXT[Extractive fallback<br/>answers from KB chunks<br/>with citations]
    API --> RES[Resume parser<br/>pypdf / python-docx<br/>skills taxonomy]
    RES --> MCP{ALUMNX_MCP_URL set?}
    MCP -->|yes| JOBS[Alumnx Jobs MCP client<br/>JSON-RPC tools/call<br/>search only, never post_job]
    MCP -->|no| DEMO[Clearly labeled<br/>demo jobs]
    JOBS --> RANK[Re-ranking engine<br/>skill overlap + fit<br/>match reasons]
    DEMO --> RANK
    API --> DB[(SQLite<br/>conversations, messages,<br/>token logs, feedback,<br/>sentiment, profiles)]
    API --> SENT[Sentiment evaluator<br/>AI-inferred, stored<br/>separately from human]
    DB --> DASH[Analytics dashboard<br/>categories, costs,<br/>human vs AI sentiment]
    U --> DASH
```

## Key design decisions

| Decision | Why |
|---|---|
| **Single service** (FastAPI serves API + built React) | One deploy, one URL, no CORS, no two-service cold-start mismatch. SQLite keeps state with zero infra. |
| **BM25 retrieval, pure Python** | KB is one document (~30 KB). BM25 over heading-aware chunks is deterministic, explainable, dependency-free, and testable. Embeddings would add cost/latency without measurable gain at this corpus size; the retriever interface allows swapping later. |
| **Grounded-or-honest answering** | Retrieval relevance threshold gates generation. Below threshold the agent says the answer is not in the KB instead of hallucinating — answer quality is 25 marks. Every grounded answer carries section citations. |
| **Works without any API key** | Extractive fallback composes answers from retrieved KB sentences. The demo never breaks if credits/keys are delayed; Gemini upgrades fluency when the key arrives. |
| **Stage-wise token ledger** | Every stage (retrieval context, generation, sentiment, resume parse, job search, re-rank) logs input/output tokens + estimated cost. API-reported usage when available, documented chars/4 estimator otherwise, always labeled estimated. |
| **MCP via env-only secret** | Personal MCP link lives only in `ALUMNX_MCP_URL`. Client speaks JSON-RPC (initialize → tools/list → tools/call), allowlists only the two search tools, never `post_job`. No link → labeled demo mode, never fake-live results. |
| **Own re-ranking** | MCP results are re-scored by skill overlap, title relevance and experience fit, each job showing matched skills + reasons — not a raw passthrough. |
| **Human vs AI sentiment separation** | Feedback buttons write `source=human`; the sentiment evaluator writes `source=ai`. Dashboard renders them in separate panels with separate denominators. |
| **Resume privacy** | Type/size/magic-byte validation, parsed in memory, raw file not persisted, resume text never logged. Only the parsed profile is stored. |

## Tools the agent uses

- **Retriever** over the Alumnx KB (chunked, section-aware, re-ingestable)
- **Gemini** (optional, env key) for grounded generation
- **Alumnx Jobs MCP**: `search_jobs_by_resume`, `search_jobs_by_keyword`
- **Resume parser** + skills taxonomy
- **Sentiment evaluator** + feedback collector
- **Token/cost ledger** feeding chat chips and the dashboard

## Process flow (one chat turn)

User message → persist → classify category → expand query with conversation context →
BM25 retrieve KB chunks → relevance gate → generate (Gemini) or extract (fallback) →
attach citations + usage → AI sentiment on the user message → persist everything →
UI renders bubble, sources, token/cost chip, feedback buttons.

## Cost & security

- Secrets only in environment variables; `.env.example` documents them, `.env` is git-ignored.
- Costs are estimates from a configurable price table, labeled as such in UI and API.
- Upload validation, same-origin CORS, basic rate limiting, safe error messages.
- No telemetry, no external calls except Gemini (optional) and Alumnx Jobs MCP (optional).
