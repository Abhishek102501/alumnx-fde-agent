import io
import json

from conftest import make_client

from app.jobs import MCPClient, MCPError, parse_mcp_jobs, rerank_jobs
from app.resume import extract_skills, parse_profile

RESUME_TEXT = """Priya Sharma
priya.sharma@example.com
AI Engineer with 3 years of experience building LLM applications.
Skills: Python, FastAPI, React, TypeScript, PostgreSQL, Docker, RAG, LangChain, AWS, Git
Experience: AI Engineer, Example Labs, 2022 - Present. Built RAG chatbots with Python and FastAPI.
Education: B.Tech in Computer Science, Example Institute of Technology, 2022
"""


def make_pdf(text: str) -> bytes:
    lines = text.strip().split("\n")
    stream = "BT /F1 11 Tf 50 800 Td " + " ".join(
        f"({ln.replace('(', '').replace(')', '')}) Tj 0 -16 Td" for ln in lines) + " ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF").encode()
    return bytes(out)


def make_docx(text: str) -> bytes:
    import docx
    doc = docx.Document()
    for line in text.strip().split("\n"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_profile_parsing():
    profile = parse_profile(RESUME_TEXT)
    assert profile["name"] == "Priya Sharma"
    assert profile["email"] == "priya.sharma@example.com"
    assert profile["experience_years"] == 3
    for skill in ("Python", "FastAPI", "React", "RAG", "Docker"):
        assert skill in profile["skills"]
    assert any("B.Tech" in e for e in profile["education"])
    assert "Java" not in extract_skills("I write JavaScript and TypeScript")
    assert "JavaScript" in extract_skills("I write JavaScript")


def test_resume_upload_demo_jobs_labelled(client, conv):
    resp = client.post(
        f"/api/conversations/{conv}/resume",
        files={"file": ("resume.pdf", make_pdf(RESUME_TEXT), "application/pdf")})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["jobs_mode"] == "demo"
    assert body["profile"]["name"] == "Priya Sharma"
    assert body["jobs"], "expected demo jobs"
    for job in body["jobs"]:
        assert job["source"] == "demo"
        assert "[Demo]" in job["title"] and "demo" in job["description"].lower()
        assert 0 <= job["match_score"] <= 100 and job["match_reasons"]
    scores = [j["match_score"] for j in body["jobs"]]
    assert scores == sorted(scores, reverse=True)
    # Jobs are attached to the assistant message so history shows the cards.
    detail = client.get(f"/api/conversations/{conv}").json()
    assert detail["messages"][-1]["jobs"] == body["jobs"]
    stages = {s["stage"] for s in body["usage"]["stages"]}
    assert {"resume_parse", "job_search", "job_rerank"} <= stages


def test_resume_upload_docx(client, conv):
    resp = client.post(
        f"/api/conversations/{conv}/resume",
        files={"file": ("resume.docx", make_docx(RESUME_TEXT),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert resp.status_code == 200, resp.text
    assert "Python" in resp.json()["profile"]["skills"]


def test_resume_validation(client, conv):
    bad_ext = client.post(f"/api/conversations/{conv}/resume",
                          files={"file": ("resume.txt", b"hello", "text/plain")})
    assert bad_ext.status_code == 422
    bad_magic = client.post(f"/api/conversations/{conv}/resume",
                            files={"file": ("resume.pdf", b"not a pdf at all........",
                                            "application/pdf")})
    assert bad_magic.status_code == 422


def test_resume_oversize(tmp_path, monkeypatch):
    c, _ = make_client(tmp_path, monkeypatch, MAX_UPLOAD_MB="0.0001")
    cid = c.post("/api/conversations", json={}).json()["id"]
    resp = c.post(f"/api/conversations/{cid}/resume",
                  files={"file": ("resume.pdf", make_pdf(RESUME_TEXT), "application/pdf")})
    assert resp.status_code == 413


def test_rerank_order_and_reasons():
    profile = {"skills": ["Python", "FastAPI", "RAG"], "experience_years": 3}
    jobs = [
        {"title": "Java Developer", "company": "X", "location": None,
         "url": "https://example.com/1", "source": "mcp",
         "description": "Java, Spring Boot, MySQL. 5+ years."},
        {"title": "AI Engineer", "company": "Y", "location": None,
         "url": "https://example.com/2", "source": "mcp",
         "description": "Python, FastAPI and RAG systems. 2+ years."},
    ]
    ranked = rerank_jobs(jobs, profile)
    assert ranked[0]["title"] == "AI Engineer"
    assert ranked[0]["match_score"] > ranked[1]["match_score"]
    assert set(ranked[0]["matched_skills"]) == {"Python", "FastAPI", "RAG"}
    assert any("Matches 3" in r for r in ranked[0]["match_reasons"])
    assert any("Would need" in r for r in ranked[1]["match_reasons"])


# --- MCP client with a fake transport ----------------------------------------

def fake_transport_factory(calls):
    def transport(url, payload, headers):
        calls.append(payload)
        method = payload["method"]
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": payload["id"],
                    "result": {"protocolVersion": "2024-11-05"}}, {"mcp-session-id": "s1"}
        if method == "notifications/initialized":
            return None, {}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": payload["id"], "result": {"tools": [
                {"name": "post_job", "inputSchema": {"type": "object", "properties": {}}},
                {"name": "search_jobs_by_resume",
                 "inputSchema": {"type": "object",
                                 "properties": {"resume_text": {"type": "string"}}}},
            ]}}, {}
        if method == "tools/call":
            assert payload["params"]["name"] == "search_jobs_by_resume"  # never post_job
            jobs = [{"title": "AI Engineer", "company": "Acme", "location": "Hyderabad",
                     "url": "https://alumnx.com/jobs/1",
                     "description": "Python, FastAPI, RAG. 2+ years."}]
            return {"jsonrpc": "2.0", "id": payload["id"], "result": {
                "content": [{"type": "text", "text": json.dumps(jobs)}]}}, {}
        raise AssertionError(method)
    return transport


def test_mcp_client_allowlist_and_parsing():
    calls = []
    client = MCPClient("https://example.invalid/mcp", transport=fake_transport_factory(calls))
    jobs = client.search_jobs(RESUME_TEXT, parse_profile(RESUME_TEXT))
    assert len(jobs) == 1 and jobs[0]["source"] == "mcp" and jobs[0]["company"] == "Acme"
    called = [c["params"]["name"] for c in calls if c["method"] == "tools/call"]
    assert called == ["search_jobs_by_resume"]


def test_mcp_parse_structured_content():
    result = {"structuredContent": {"jobs": [
        {"job_title": "FDE", "company_name": "Beta", "apply_url": "https://x/2"}]}}
    jobs = parse_mcp_jobs(result)
    assert jobs[0]["title"] == "FDE" and jobs[0]["url"] == "https://x/2"


def test_mcp_error_is_honest_not_faked(tmp_path, monkeypatch):
    import app.main as main

    class BoomClient:
        def __init__(self, url):
            pass

        def search_jobs(self, text, profile):
            raise MCPError("Could not reach the Alumnx Jobs MCP server (URLError).")

    monkeypatch.setattr(main, "MCPClient", BoomClient)
    c, _ = make_client(tmp_path, monkeypatch, ALUMNX_MCP_URL="https://example.invalid/mcp-secret")
    assert c.get("/api/status").json()["jobs_mode"] == "mcp"
    cid = c.post("/api/conversations", json={}).json()["id"]
    resp = c.post(f"/api/conversations/{cid}/resume",
                  files={"file": ("resume.pdf", make_pdf(RESUME_TEXT), "application/pdf")})
    body = resp.json()
    assert body["jobs"] == [] and body["jobs_mode"] == "mcp"
    assert "jobs_error" in body and "mcp-secret" not in json.dumps(body)
