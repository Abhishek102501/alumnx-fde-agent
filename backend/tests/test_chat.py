from conftest import ask, make_client


def test_health_status_suggestions(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["kb_chunks"] > 10
    assert h["gemini_configured"] is False and h["mcp_configured"] is False
    s = client.get("/api/status").json()
    assert s["mode"] == "extractive-fallback" and s["jobs_mode"] == "demo"
    assert s["kb"]["chunks"] == h["kb_chunks"] and s["kb"]["source_url"]
    sug = client.get("/api/suggestions").json()["suggestions"]
    assert len(sug) >= 6 and any("Talent Hunt" in q for q in sug)


def test_grounded_answer_with_citations_and_usage(client, conv):
    r = ask(client, conv, "What is the price of the AI FDE Accelerator?")
    assert r["grounded"] is True
    assert r["category"] == "programs/pricing"
    content = r["assistant_message"]["content"]
    assert "₹20,060" in content  # real KB fact, not hallucinated
    citations = r["assistant_message"]["citations"]
    assert citations and all(c["chunk_id"] and c["section"] and c["snippet"] for c in citations)
    usage = r["usage"]
    assert usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"] > 0
    assert usage["estimated"] is True  # no Gemini key -> estimated
    stages = {s["stage"] for s in usage["stages"]}
    assert {"retrieval", "generation", "sentiment"} <= stages


def test_not_in_kb_is_honest(client, conv):
    r = ask(client, conv, "What is the capital of France?")
    assert r["grounded"] is False
    assert "don't have that in the Alumnx knowledge base" in r["assistant_message"]["content"]
    assert "support@alumnx.com" in r["assistant_message"]["content"]
    assert r["assistant_message"]["citations"] == []


def test_follow_up_uses_history(client, conv):
    ask(client, conv, "Tell me about the AI FDE Accelerator program")
    r = ask(client, conv, "What is its duration?")
    assert r["grounded"] is True
    assert "6-week" in r["assistant_message"]["content"]


def test_off_topic_after_on_topic_stays_ungrounded(client, conv):
    ask(client, conv, "What is the price of the AI FDE Accelerator?")
    r = ask(client, conv, "Do you offer cooking classes in Paris?")
    assert r["grounded"] is False


def test_categories(client, conv):
    cases = {
        "What is the FDE Talent Hunt?": "talent hunt",
        "How does the mentorship work?": "mentorship",
        "Who founded Alumnx AI Labs?": "company/founder",
        "How can I contact Alumnx?": "contact/logistics",
    }
    for q, expected in cases.items():
        assert ask(client, conv, q)["category"] == expected, q


def test_conversation_crud_and_auto_title(client):
    created = client.post("/api/conversations", json={})
    assert created.status_code == 201
    cid = created.json()["id"]
    ask(client, cid, "What programs does Alumnx offer?")
    detail = client.get(f"/api/conversations/{cid}").json()
    assert detail["conversation"]["title"].startswith("What programs")
    assert detail["conversation"]["message_count"] == 2
    assert detail["conversation"]["total_tokens"] > 0
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    listed = client.get("/api/conversations").json()["conversations"]
    assert listed[0]["id"] == cid
    assert client.delete(f"/api/conversations/{cid}").json() == {"deleted": True}
    assert client.get(f"/api/conversations/{cid}").status_code == 404
    assert client.delete(f"/api/conversations/{cid}").status_code == 404


def test_history_persists_across_restart(tmp_path, monkeypatch):
    c1, cfg = make_client(tmp_path, monkeypatch)
    cid = c1.post("/api/conversations", json={}).json()["id"]
    ask(c1, cid, "Who founded Alumnx AI Labs?")
    # New app instance on the same DB file = restart.
    from app.main import create_app
    from fastapi.testclient import TestClient
    c2 = TestClient(create_app(cfg))
    detail = c2.get(f"/api/conversations/{cid}").json()
    assert len(detail["messages"]) == 2
    assert "Vijender" in detail["messages"][1]["content"]


def test_gemini_path_uses_reported_usage(tmp_path, monkeypatch):
    import app.main as main
    c, _ = make_client(tmp_path, monkeypatch, GEMINI_API_KEY="test-key")
    monkeypatch.setattr(main.gemini_client, "generate", lambda cfg, sys_i, prompt: {
        "text": "The Standard plan is ₹20,060 incl. GST (section 3.1).",
        "input_tokens": 500, "output_tokens": 40})
    cid = c.post("/api/conversations", json={}).json()["id"]
    r = ask(c, cid, "What is the price of the AI FDE Accelerator?")
    assert "₹20,060" in r["assistant_message"]["content"]
    gen = next(s for s in r["usage"]["stages"] if s["stage"] == "generation")
    assert gen["input_tokens"] == 500 and gen["output_tokens"] == 40
    assert gen["estimated"] is False
    assert c.get("/api/status").json()["mode"] == "gemini"
