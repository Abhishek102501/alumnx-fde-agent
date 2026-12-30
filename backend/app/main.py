"""Alumnx FDE Talent Hunt agent — FastAPI backend.

Run from backend/:  uvicorn app.main:app --host 0.0.0.0 --port $PORT

Scopes: (1) KB-grounded chat with token/cost tracking + persisted history,
(2) resume upload + Alumnx Jobs MCP recommendations with own re-ranking,
(3) analytics with human feedback vs AI sentiment kept separate.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import gemini as gemini_client
from .config import VERSION, Config
from .db import Store
from .jobs import DEMO_JOBS, MCPClient, MCPError, rerank_jobs
from .kb import KnowledgeBase, citations_for, extractive_answer, tokenize
from .nlp import (classify_category, estimate_tokens, lexicon_sentiment,
                  make_stage, make_usage)
from .resume import ResumeError, extract_text, parse_profile

logger = logging.getLogger("alumnx.backend")

SUGGESTIONS = [
    "What programs does Alumnx AI Labs offer?",
    "What is the price of the AI FDE Accelerator?",
    "What will I learn in the AI FDE Accelerator curriculum?",
    "What is a Forward Deployed Engineer (FDE)?",
    "How does the Personalised AI Mentorship work?",
    "What is the FDE Talent Hunt and what can I win?",
    "Who founded Alumnx AI Labs?",
    "How can I contact Alumnx AI Labs?",
]

NOT_IN_KB_ANSWER = (
    "I don't have that in the Alumnx knowledge base, so I don't want to guess. "
    "You can ask the Alumnx team at support@alumnx.com or visit alumnx.com. "
    "I can help with Alumnx programs, pricing, curriculum, mentorship, the FDE "
    "role, the FDE Talent Hunt, and job matching from your resume."
)

SYSTEM_INSTRUCTION = (
    "You are the Alumnx AI Labs assistant. Answer ONLY using the knowledge-base "
    "chunks provided in the prompt and the conversation history. Never invent "
    "facts, prices, dates or names. If the chunks do not contain the answer, say "
    "you don't have that in the Alumnx knowledge base and suggest "
    "support@alumnx.com. Mention the section name you used. Be concise and "
    "friendly, like a WhatsApp chat."
)


class ConversationCreate(BaseModel):
    title: str | None = None


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class FeedbackCreate(BaseModel):
    rating: str = Field(pattern="^(happy|neutral|not_happy)$")


def _is_follow_up(content: str) -> bool:
    """True only for genuinely referential questions ("what is its price?",
    "and the mentorship one?") — not merely short standalone questions."""
    low = content.lower().strip()
    words = [w.strip("?.,!") for w in low.split()]
    pronouns = {"it", "its", "that", "this", "them", "they", "those", "these"}
    if pronouns & set(words) and len(words) <= 8:
        return True
    return low.startswith(("and ", "what about", "how about")) and len(words) <= 8


_SYNONYMS = {
    "duration": "week weeks", "long": "week weeks",
    "price": "fee gst", "cost": "fee gst", "fees": "gst price",
    "contact": "support email whatsapp", "founded": "founder",
    "win": "internship referral prize", "location": "hyderabad address",
    "where": "hyderabad address", "salary": "lpa placement",
    "join": "enrol registration apply", "apply": "registration enrol",
}


def _synonym_expansion(content: str) -> str:
    words = set(w.strip("?.,!") for w in content.lower().split())
    extra = [v for k, v in _SYNONYMS.items() if k in words]
    return (" " + " ".join(extra)) if extra else ""


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or Config.from_env()
    store = Store(cfg.database_path)
    kb = KnowledgeBase(cfg.kb_path, cfg.kb_source_url)

    app = FastAPI(title="Alumnx FDE Agent", version=VERSION)
    app.state.cfg, app.state.store, app.state.kb = cfg, store, kb

    # Same-origin in production; localhost dev origins for the Vite frontend.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173", "http://127.0.0.1:5173",
            "http://localhost:3000", "http://127.0.0.1:3000",
        ],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type", "X-Admin-Token"],
    )

    # Basic per-IP rate limit (in-memory sliding window).
    hits: dict[str, deque] = defaultdict(deque)

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            ip = request.client.host if request.client else "unknown"
            now = time.monotonic()
            window = hits[ip]
            while window and window[0] < now - 60:
                window.popleft()
            if len(window) >= cfg.rate_limit_per_minute:
                return JSONResponse({"detail": "Rate limit exceeded. Please wait a minute."},
                                    status_code=429)
            window.append(now)
        return await call_next(request)

    def require_conversation(cid: str) -> dict:
        conv = store.get_conversation(cid)
        if not conv:
            raise HTTPException(404, "Conversation not found.")
        return conv

    # -- status ---------------------------------------------------------------
    @app.get("/api/health")
    def health():
        return {
            "status": "ok", "version": VERSION, "kb_chunks": len(kb.chunks),
            "gemini_configured": bool(cfg.gemini_api_key),
            "mcp_configured": bool(cfg.mcp_url),
        }

    @app.get("/api/status")
    def status():
        return {
            "gemini_configured": bool(cfg.gemini_api_key),
            "mcp_configured": bool(cfg.mcp_url),
            "mode": "gemini" if cfg.gemini_api_key else "extractive-fallback",
            "jobs_mode": "mcp" if cfg.mcp_url else "demo",
            "kb": {"chunks": len(kb.chunks), "source_url": cfg.kb_source_url,
                   "loaded_at": kb.loaded_at},
        }

    @app.get("/api/suggestions")
    def suggestions():
        return {"suggestions": SUGGESTIONS}

    # -- conversations ----------------------------------------------------------
    @app.post("/api/conversations", status_code=201)
    def create_conversation(body: ConversationCreate | None = None):
        title = (body.title.strip() if body and body.title and body.title.strip()
                 else "New conversation")
        return store.create_conversation(title[:120])

    @app.get("/api/conversations")
    def list_conversations():
        return {"conversations": store.list_conversations()}

    @app.get("/api/conversations/{cid}")
    def get_conversation(cid: str):
        return {"conversation": require_conversation(cid),
                "messages": store.list_messages(cid)}

    @app.delete("/api/conversations/{cid}")
    def delete_conversation(cid: str):
        if not store.delete_conversation(cid):
            raise HTTPException(404, "Conversation not found.")
        return {"deleted": True}

    # -- chat -------------------------------------------------------------------
    @app.post("/api/conversations/{cid}/messages")
    def post_message(cid: str, body: MessageCreate):
        conv = require_conversation(cid)
        content = body.content.strip()
        if not content:
            raise HTTPException(422, "Message content must not be empty.")
        history = store.list_messages(cid)
        category = classify_category(content)

        # Retrieval query expansion: follow-ups ("what is its price?") borrow
        # content terms from recent turns so retrieval stays on topic.
        query = content + _synonym_expansion(content)
        grounding_query = content
        if history and _is_follow_up(content):
            recent_user = [m["content"] for m in history if m["role"] == "user"][-2:]
            query = f"{content} {content}{_synonym_expansion(content)} {' '.join(recent_user)}"
            grounding_query = f"{content} {recent_user[-1] if recent_user else ''}"
        results, grounded = kb.retrieve(query, top_k=4, grounding_query=grounding_query)
        citations = citations_for(results, query, idf=kb._idf) if grounded else []

        stages = [make_stage("retrieval", 0, 0, cfg, estimated=False)]

        if not grounded:
            answer = NOT_IN_KB_ANSWER
            stages.append(make_stage(
                "generation", estimate_tokens(query), estimate_tokens(answer), cfg, True))
        elif cfg.gemini_api_key:
            chunks_text = "\n\n".join(
                f"[Section: {c.section}]\n{c.text}" for c, _ in results[:3])
            history_text = "\n".join(
                f"{m['role']}: {m['content']}" for m in history[-6:])
            prompt = (f"Knowledge-base chunks:\n{chunks_text}\n\n"
                      f"Conversation history:\n{history_text or '(none)'}\n\n"
                      f"User question: {content}")
            try:
                gen = gemini_client.generate(cfg, SYSTEM_INSTRUCTION, prompt)
                answer = gen["text"]
                real = gen["input_tokens"] is not None and gen["output_tokens"] is not None
                stages.append(make_stage(
                    "generation",
                    gen["input_tokens"] if real else estimate_tokens(prompt),
                    gen["output_tokens"] if real else estimate_tokens(answer),
                    cfg, estimated=not real))
            except gemini_client.GeminiError:
                logger.warning("Gemini generation failed; using extractive fallback")
                answer = extractive_answer(query, results, idf=kb._idf)
                stages.append(make_stage(
                    "generation", estimate_tokens(prompt), estimate_tokens(answer), cfg, True))
        else:
            answer = extractive_answer(query, results, idf=kb._idf)
            context = "\n".join(c.text for c, _ in results[:3])
            stages.append(make_stage(
                "generation", estimate_tokens(context + content),
                estimate_tokens(answer), cfg, True))

        # AI sentiment on the user message (lexicon by default; Gemini only
        # when explicitly enabled, to avoid an extra API call per message).
        sentiment_label = lexicon_sentiment(content)
        sentiment_estimated = True
        sentiment_in, sentiment_out = estimate_tokens(content), 1
        if cfg.gemini_api_key and cfg.sentiment_with_gemini:
            try:
                gen = gemini_client.generate(
                    cfg, "Classify sentiment. Reply with exactly one word: "
                         "positive, neutral, or negative.", content)
                label = gen["text"].strip().lower()
                if label in ("positive", "neutral", "negative"):
                    sentiment_label = label
                    sentiment_estimated = gen["input_tokens"] is None
                    sentiment_in = gen["input_tokens"] or sentiment_in
                    sentiment_out = gen["output_tokens"] or sentiment_out
            except gemini_client.GeminiError:
                logger.warning("Gemini sentiment failed; using lexicon label")
        stages.append(make_stage("sentiment", sentiment_in, sentiment_out, cfg,
                                 sentiment_estimated))

        usage = make_usage(stages)
        user_msg = store.add_message(cid, "user", content,
                                     {"category": category, "grounded": grounded})
        store.set_sentiment(user_msg["id"], cid, sentiment_label)
        assistant_msg = store.add_message(cid, "assistant", answer, {
            "category": category, "grounded": grounded,
            "citations": citations, "usage": usage,
        })
        store.log_stages(cid, assistant_msg["id"], stages)
        if conv["title"] == "New conversation" and not history:
            store.touch_conversation(cid, title=content[:60])
        else:
            store.touch_conversation(cid)

        return {
            "user_message": store.get_message(user_msg["id"]),
            "assistant_message": store.get_message(assistant_msg["id"]),
            "usage": usage, "category": category, "grounded": grounded,
        }

    # -- resume + jobs ------------------------------------------------------------
    @app.post("/api/conversations/{cid}/resume")
    async def upload_resume(cid: str, file: UploadFile = File(...)):
        conv = require_conversation(cid)
        filename = file.filename or ""
        if not filename.lower().endswith((".pdf", ".docx")):
            raise HTTPException(422, "Only PDF and DOCX resumes are supported.")
        max_bytes = int(cfg.max_upload_mb * 1024 * 1024)
        data = await file.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise HTTPException(413, f"Resume exceeds the {cfg.max_upload_mb:g} MB limit.")
        try:
            text = extract_text(filename, data)  # magic-byte validated inside
        except ResumeError as exc:
            raise HTTPException(422, str(exc)) from exc
        # Raw file/text are never persisted or logged; only the profile is.
        profile = parse_profile(text)
        store.save_profile(cid, profile)

        stages = [make_stage("resume_parse", estimate_tokens(text),
                             estimate_tokens(json.dumps(profile)), cfg, True)]
        jobs_error = None
        if cfg.mcp_url:
            jobs_mode = "mcp"
            try:
                raw_jobs = MCPClient(cfg.mcp_url).search_jobs(text, profile)
            except MCPError as exc:
                raw_jobs, jobs_error = [], str(exc)  # honest error, never faked
        else:
            jobs_mode = "demo"
            raw_jobs = [dict(j) for j in DEMO_JOBS]
        stages.append(make_stage(
            "job_search", estimate_tokens(" ".join(profile["skills"][:15])),
            estimate_tokens(json.dumps(raw_jobs)), cfg, True))
        jobs = rerank_jobs(raw_jobs, profile)
        stages.append(make_stage(
            "job_rerank", estimate_tokens(json.dumps(raw_jobs)),
            estimate_tokens(json.dumps(jobs)), cfg, True))
        usage = make_usage(stages)

        lines = [f"Thanks{', ' + profile['name'].split()[0] if profile['name'] else ''}! "
                 f"I parsed your resume. {profile['summary']}"]
        if profile["skills"]:
            lines.append("Top skills I found: " + ", ".join(profile["skills"][:10]) + ".")
        if jobs_error:
            lines.append(f"I couldn't fetch live jobs right now: {jobs_error} "
                         "Please try again in a bit.")
        elif jobs:
            label = "sample (demo) jobs — connect the Alumnx Jobs MCP for live listings" \
                if jobs_mode == "demo" else "jobs from the Alumnx Jobs board"
            lines.append(f"Here are the best-matching {label}, re-ranked for your profile:")
            for job in jobs[:5]:
                lines.append(f"• {job['title']} — {job['match_score']}% match")
        else:
            lines.append("No matching jobs came back for this profile yet.")
        assistant_msg = store.add_message(cid, "assistant", "\n".join(lines), {
            "category": "jobs/careers", "grounded": jobs_mode == "mcp" and not jobs_error,
            "citations": [], "jobs": jobs, "profile": profile, "usage": usage,
        })
        store.log_stages(cid, assistant_msg["id"], stages)
        if conv["title"] == "New conversation":
            store.touch_conversation(cid, title="Resume job matching")
        else:
            store.touch_conversation(cid)

        response = {
            "profile": profile, "jobs": jobs, "jobs_mode": jobs_mode,
            "assistant_message": store.get_message(assistant_msg["id"]),
            "usage": usage,
        }
        if jobs_error:
            response["jobs_error"] = jobs_error
        return response

    # -- feedback (human) ---------------------------------------------------------
    @app.post("/api/messages/{mid}/feedback")
    def post_feedback(mid: str, body: FeedbackCreate):
        msg = store.get_message(mid)
        if not msg:
            raise HTTPException(404, "Message not found.")
        store.set_feedback(mid, msg["conversation_id"], body.rating)
        return {"message_id": mid, "feedback": body.rating}

    # -- analytics ------------------------------------------------------------------
    @app.get("/api/analytics/summary")
    def analytics_summary():
        def one(sql, params=()):
            rows = store.query(sql, params)
            return rows[0] if rows else None

        totals_row = one(
            """SELECT (SELECT COUNT(*) FROM conversations) AS conversations,
                      (SELECT COUNT(*) FROM messages) AS messages,
                      (SELECT COUNT(*) FROM messages WHERE role='user') AS questions,
                      COALESCE(SUM(input_tokens),0) AS input_tokens,
                      COALESCE(SUM(output_tokens),0) AS output_tokens,
                      COALESCE(SUM(cost_usd),0) AS cost FROM token_logs""")
        questions = totals_row["questions"]
        categories = [
            {"category": r["category"], "count": r["n"]}
            for r in store.query(
                """SELECT COALESCE(json_extract(metadata,'$.category'),'other') AS category,
                          COUNT(*) AS n FROM messages WHERE role='user'
                   GROUP BY category ORDER BY n DESC""")]
        human = {"happy": 0, "neutral": 0, "not_happy": 0, "total": 0}
        for r in store.query(
                "SELECT rating, COUNT(*) AS n FROM feedback WHERE source='human' GROUP BY rating"):
            human[r["rating"]] = r["n"]
            human["total"] += r["n"]
        ai = {"positive": 0, "neutral": 0, "negative": 0, "total": 0}
        for r in store.query(
                "SELECT label, COUNT(*) AS n FROM sentiments WHERE source='ai' GROUP BY label"):
            ai[r["label"]] = r["n"]
            ai["total"] += r["n"]
        token_by_stage = [
            {"stage": r["stage"], "input_tokens": r["it"], "output_tokens": r["ot"],
             "cost_usd": round(r["cost"], 8)}
            for r in store.query(
                """SELECT stage, SUM(input_tokens) AS it, SUM(output_tokens) AS ot,
                          SUM(cost_usd) AS cost FROM token_logs GROUP BY stage ORDER BY stage""")]
        daily_map: dict[str, dict] = {}
        for r in store.query(
                """SELECT substr(created_at,1,10) AS date, COUNT(*) AS n FROM messages
                   WHERE role='user' GROUP BY date"""):
            daily_map.setdefault(r["date"], {"date": r["date"], "questions": 0,
                                             "tokens": 0, "cost_usd": 0.0})["questions"] = r["n"]
        for r in store.query(
                """SELECT substr(created_at,1,10) AS date,
                          SUM(input_tokens+output_tokens) AS tokens, SUM(cost_usd) AS cost
                   FROM token_logs GROUP BY date"""):
            entry = daily_map.setdefault(r["date"], {"date": r["date"], "questions": 0,
                                                     "tokens": 0, "cost_usd": 0.0})
            entry["tokens"] = r["tokens"]
            entry["cost_usd"] = round(r["cost"], 8)
        top_questions = [
            {"question": r["q"], "count": r["n"]}
            for r in store.query(
                """SELECT MIN(content) AS q, COUNT(*) AS n FROM messages WHERE role='user'
                   GROUP BY lower(trim(content)) ORDER BY n DESC, q LIMIT 10""")]
        total_cost = round(totals_row["cost"], 8)
        return {
            "totals": {
                "conversations": totals_row["conversations"],
                "messages": totals_row["messages"],
                "questions": questions,
                "total_tokens": totals_row["input_tokens"] + totals_row["output_tokens"],
                "input_tokens": totals_row["input_tokens"],
                "output_tokens": totals_row["output_tokens"],
                "total_cost_usd": total_cost,
                "avg_cost_per_question_usd": round(total_cost / questions, 8) if questions else 0.0,
            },
            "categories": categories,
            "human_feedback": human,
            "ai_sentiment": ai,
            "token_by_stage": token_by_stage,
            "daily": [daily_map[d] for d in sorted(daily_map)],
            "top_questions": top_questions,
        }

    @app.get("/api/analytics/conversations")
    def analytics_conversations():
        out = []
        for conv in store.list_conversations():
            cid = conv["id"]
            q = store.query(
                "SELECT COUNT(*) AS n FROM messages WHERE conversation_id=? AND role='user'",
                (cid,))[0]["n"]
            human = {"happy": 0, "neutral": 0, "not_happy": 0, "total": 0}
            for r in store.query(
                    """SELECT rating, COUNT(*) AS n FROM feedback
                       WHERE conversation_id=? AND source='human' GROUP BY rating""", (cid,)):
                human[r["rating"]] = r["n"]
                human["total"] += r["n"]
            ai = {"positive": 0, "neutral": 0, "negative": 0, "total": 0}
            for r in store.query(
                    """SELECT label, COUNT(*) AS n FROM sentiments
                       WHERE conversation_id=? AND source='ai' GROUP BY label""", (cid,)):
                ai[r["label"]] = r["n"]
                ai["total"] += r["n"]
            out.append({
                "id": cid, "title": conv["title"], "created_at": conv["created_at"],
                "message_count": conv["message_count"], "questions": q,
                "tokens": conv["total_tokens"], "cost_usd": conv["total_cost_usd"],
                "human_feedback": human, "ai_sentiment": ai,
            })
        return {"conversations": out}

    # -- KB re-ingest -----------------------------------------------------------------
    @app.post("/api/kb/reingest")
    def reingest(x_admin_token: str | None = Header(default=None)):
        # If ADMIN_TOKEN is unset, re-ingest is open (documented in README);
        # set ADMIN_TOKEN in any deployed environment.
        if cfg.admin_token and x_admin_token != cfg.admin_token:
            raise HTTPException(401, "Invalid or missing X-Admin-Token header.")
        req = urllib.request.Request(cfg.kb_source_url,
                                     headers={"User-Agent": "alumnx-fde-agent/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                text = resp.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise HTTPException(502, f"KB fetch failed ({type(exc).__name__}); "
                                     "keeping the previous knowledge base.") from exc
        if len(text.strip()) < 500:
            raise HTTPException(502, "Fetched KB looked empty; keeping the previous "
                                     "knowledge base.")
        tmp = cfg.kb_path.with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(cfg.kb_path)  # atomic snapshot swap
        chunks = kb.load(text)
        return {"chunks": chunks, "loaded_at": kb.loaded_at}

    # -- frontend static build (API routes above take precedence) ----------------------
    dist = Path(cfg.frontend_dist)
    if (dist / "index.html").exists():
        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(404, "Not found.")
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    else:
        @app.get("/", include_in_schema=False)
        def root():
            return {"status": "ok", "service": "alumnx-fde-agent-backend",
                    "version": VERSION, "docs": "/docs",
                    "frontend": "not built (frontend/dist missing)"}

    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=Config.from_env().port)
