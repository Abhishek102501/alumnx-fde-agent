"""Job recommendations: Alumnx Jobs MCP client, demo fallback, re-ranking.

Safety: only the two read-only search tools are ever called. `post_job`
(or anything else) is hard-blocked by an allowlist, whatever the server
advertises in tools/list.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from .resume import extract_skills

ALLOWED_TOOLS = ("search_jobs_by_resume", "search_jobs_by_keyword")
MCP_TIMEOUT = 20.0


class MCPError(Exception):
    pass


# --- demo jobs (clearly labelled, only when MCP is not configured) -----------

DEMO_JOBS = [
    {"title": "[Demo] AI Engineer Intern", "company": "Demo Company",
     "location": "Hyderabad, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). Build LLM features "
                    "with Python, FastAPI, RAG and prompt engineering. Fresher friendly.",
     "source": "demo"},
    {"title": "[Demo] Forward Deployed Engineer", "company": "Demo Company",
     "location": "Bengaluru, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). Deploy AI agents "
                    "with customers using Python, LLMs, MCP, REST APIs and Docker. 2+ years.",
     "source": "demo"},
    {"title": "[Demo] Full Stack Developer", "company": "Demo Company",
     "location": "Remote, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). React, TypeScript, "
                    "Node.js, PostgreSQL and REST APIs. 1+ years.",
     "source": "demo"},
    {"title": "[Demo] Java Backend Developer", "company": "Demo Company",
     "location": "Pune, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). Java, Spring Boot, "
                    "MySQL, microservices and Docker. 1+ years.",
     "source": "demo"},
    {"title": "[Demo] ML Engineer", "company": "Demo Company",
     "location": "Hyderabad, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). Machine learning "
                    "with Python, PyTorch, scikit-learn, Pandas and AWS. 3+ years.",
     "source": "demo"},
    {"title": "[Demo] Data Analyst", "company": "Demo Company",
     "location": "Remote, India", "url": "https://alumnx.com/jobs",
     "description": "Sample/demo listing (not a real opening). SQL, Excel, "
                    "Power BI, Python and statistics. Fresher friendly.",
     "source": "demo"},
]


# --- re-ranking ---------------------------------------------------------------

_TITLE_HINTS = ("ai", "ml", "machine learning", "llm", "agent", "fde",
                "forward deployed", "backend", "full stack", "software",
                "developer", "engineer", "data")


def rerank_jobs(jobs: list[dict], profile: dict) -> list[dict]:
    """Score 0-100: skill overlap (60) + title relevance (25) + experience fit (15)."""
    profile_skills = set(profile.get("skills") or [])
    exp = profile.get("experience_years")
    ranked = []
    for job in jobs:
        text = f"{job.get('title','')} {job.get('description') or ''}"
        job_skills = set(extract_skills(text))
        matched = sorted(profile_skills & job_skills)
        missing = sorted(job_skills - profile_skills)

        overlap = (len(matched) / len(job_skills)) if job_skills else 0.0
        skill_points = overlap * 60

        title_low = (job.get("title") or "").lower()
        title_hits = sum(1 for s in profile_skills if s.lower() in title_low)
        hint_hits = sum(1 for h in _TITLE_HINTS if h in title_low)
        title_points = min(25.0, title_hits * 10 + hint_hits * 3)

        desc_low = (job.get("description") or "").lower()
        req = re.search(r"(\d+)\s*\+?\s*(?:years?|yrs?)", desc_low)
        if "fresher" in desc_low or "intern" in title_low:
            exp_points, exp_reason = 15.0, "Open to freshers/interns"
        elif req and exp is not None:
            need = int(req.group(1))
            if exp >= need:
                exp_points, exp_reason = 15.0, f"Experience fits ({exp:g} yrs vs {need}+ required)"
            elif exp >= need - 1:
                exp_points, exp_reason = 9.0, f"Close on experience ({exp:g} yrs vs {need}+ required)"
            else:
                exp_points, exp_reason = 3.0, f"Below stated experience ({exp:g} yrs vs {need}+ required)"
        else:
            exp_points, exp_reason = 8.0, "Experience requirement not stated"

        reasons = []
        if matched:
            reasons.append(f"Matches {len(matched)} of your skills: {', '.join(matched[:6])}")
        if missing:
            reasons.append(f"Would need: {', '.join(missing[:4])}")
        if title_points >= 10:
            reasons.append("Title aligns with your skill profile")
        reasons.append(exp_reason)

        ranked.append({
            "title": job.get("title") or "Untitled role",
            "company": job.get("company"),
            "location": job.get("location"),
            "url": job.get("url") or "https://alumnx.com/jobs",
            "description": job.get("description"),
            "match_score": int(round(min(100.0, skill_points + title_points + exp_points))),
            "match_reasons": reasons,
            "matched_skills": matched,
            "source": job.get("source") or "demo",
        })
    ranked.sort(key=lambda j: j["match_score"], reverse=True)
    return ranked


# --- MCP client (JSON-RPC over HTTP, streamable-HTTP style) -------------------

def _default_transport(url: str, payload: dict | None, headers: dict) -> tuple[dict | None, dict]:
    """POST JSON-RPC; parse JSON or SSE (text/event-stream) responses."""
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=MCP_TIMEOUT) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise MCPError(f"Could not reach the Alumnx Jobs MCP server ({type(exc).__name__}).") from exc
    if not body.strip():
        return None, resp_headers
    if "text/event-stream" in resp_headers.get("content-type", "") or body.lstrip().startswith("event:"):
        data_lines = [ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")]
        for line in reversed(data_lines):
            try:
                return json.loads(line), resp_headers
            except json.JSONDecodeError:
                continue
        raise MCPError("MCP server returned an unreadable event stream.")
    try:
        return json.loads(body), resp_headers
    except json.JSONDecodeError as exc:
        raise MCPError("MCP server returned invalid JSON.") from exc


class MCPClient:
    """Minimal MCP client. `transport` is injectable for tests."""

    def __init__(self, url: str, transport=None):
        self.url = url
        self.transport = transport or _default_transport
        self._id = 0
        self._session_id: str | None = None

    def _headers(self) -> dict:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _rpc(self, method: str, params: dict | None = None, notification: bool = False):
        self._id += 1
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if not notification:
            payload["id"] = self._id
        if params is not None:
            payload["params"] = params
        data, resp_headers = self.transport(self.url, payload, self._headers())
        if resp_headers.get("mcp-session-id"):
            self._session_id = resp_headers["mcp-session-id"]
        if notification:
            return None
        if not isinstance(data, dict):
            raise MCPError("MCP server returned an unexpected response.")
        if data.get("error"):
            msg = (data["error"] or {}).get("message") or "unknown error"
            raise MCPError(f"MCP error during {method}: {msg}")
        return data.get("result") or {}

    def _build_args(self, tool: dict, resume_text: str, profile: dict) -> dict:
        schema = tool.get("inputSchema") or {}
        props = schema.get("properties") or {}
        skills = profile.get("skills") or []
        args: dict = {}
        for name, spec in props.items():
            low = name.lower()
            typ = (spec or {}).get("type")
            if any(k in low for k in ("resume", "cv_text", "document", "content", "text")):
                args[name] = resume_text[:20000]
            elif "skill" in low:
                args[name] = skills if typ == "array" else ", ".join(skills[:15])
            elif any(k in low for k in ("keyword", "query", "search", "role", "title")):
                args[name] = " ".join(skills[:6]) or "AI engineer"
            elif low in ("limit", "count", "max_results", "top_k", "n"):
                args[name] = 10
        # If the schema is empty/unknown, send the most likely field names.
        if not args:
            if tool["name"] == "search_jobs_by_resume":
                args = {"resume_text": resume_text[:20000]}
            else:
                args = {"keyword": " ".join(skills[:6]) or "AI engineer"}
        return args

    def search_jobs(self, resume_text: str, profile: dict) -> list[dict]:
        self._rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "alumnx-fde-agent", "version": "1.0.0"},
        })
        self._rpc("notifications/initialized", {}, notification=True)
        tools_result = self._rpc("tools/list", {})
        tools = {t.get("name"): t for t in (tools_result.get("tools") or []) if isinstance(t, dict)}
        # Allowlist only — never post_job or anything else.
        chosen = next((tools[name] for name in ALLOWED_TOOLS if name in tools), None)
        if chosen is None:
            raise MCPError("Alumnx Jobs MCP server exposes no supported search tool.")
        result = self._rpc("tools/call", {
            "name": chosen["name"],
            "arguments": self._build_args(chosen, resume_text, profile),
        })
        if result.get("isError"):
            raise MCPError("Alumnx Jobs MCP search returned an error.")
        return parse_mcp_jobs(result)


def _normalise_job(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    title = raw.get("title") or raw.get("job_title") or raw.get("name") or raw.get("role")
    if not title:
        return None
    company = raw.get("company") or raw.get("company_name") or raw.get("organization")
    if isinstance(company, dict):
        company = company.get("name")
    return {
        "title": str(title),
        "company": str(company) if company else None,
        "location": str(raw["location"]) if raw.get("location") else None,
        "url": str(raw.get("url") or raw.get("link") or raw.get("apply_url")
                   or raw.get("job_url") or "https://alumnx.com/jobs"),
        "description": str(raw["description"])[:2000] if raw.get("description") else None,
        "source": "mcp",
    }


def parse_mcp_jobs(result: dict) -> list[dict]:
    """Defensively extract a job list from an MCP tools/call result."""
    candidates: list = []
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        candidates.append(structured.get("jobs") or structured.get("results") or structured)
    elif isinstance(structured, list):
        candidates.append(structured)
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            try:
                candidates.append(json.loads(text))
            except json.JSONDecodeError:
                continue
    jobs: list[dict] = []
    for cand in candidates:
        if isinstance(cand, dict):
            cand = cand.get("jobs") or cand.get("results") or cand.get("data") or []
        if isinstance(cand, list):
            for raw in cand:
                job = _normalise_job(raw)
                if job:
                    jobs.append(job)
        if jobs:
            break
    return jobs[:20]
