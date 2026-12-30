import dataclasses

from conftest import make_client
from fastapi.testclient import TestClient

from app.kb import KnowledgeBase
from app.main import create_app


def test_kb_chunking_and_grounding(tmp_path):
    kb_file = tmp_path / "kb.txt"
    kb_file.write_text(
        "1.  Programs\n" + "The AI FDE Accelerator is a live 6-week program. " * 30 + "\n\n"
        "2.  Pricing\n" + "The Standard plan fee is 20060 rupees including GST. " * 30,
        encoding="utf-8")
    kb = KnowledgeBase(kb_file, "https://example.invalid/kb")
    assert len(kb.chunks) >= 2
    assert all(c.section for c in kb.chunks)
    _, grounded = kb.retrieve("What is the accelerator fee?")
    assert grounded is True
    _, grounded = kb.retrieve("What is the capital of France?")
    assert grounded is False


def test_reingest_admin_gate_and_failure_keeps_kb(tmp_path, monkeypatch):
    import app.main as main

    c, cfg = make_client(tmp_path, monkeypatch, ADMIN_TOKEN="secret-token",
                         KB_PATH=str(tmp_path / "kb.txt"))
    (tmp_path / "kb.txt").write_text("1.  Programs\n" + "Alumnx program details here. " * 40)
    # Rebuild app now that the KB file exists.
    c = TestClient(create_app(cfg))
    assert c.post("/api/kb/reingest").status_code == 401
    assert c.post("/api/kb/reingest",
                  headers={"X-Admin-Token": "wrong"}).status_code == 401

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return ("1.  Programs\n" + "Fresh Alumnx knowledge base content. " * 40).encode()

    monkeypatch.setattr(main.urllib.request, "urlopen", lambda req, timeout=0: FakeResp())
    ok = c.post("/api/kb/reingest", headers={"X-Admin-Token": "secret-token"})
    assert ok.status_code == 200 and ok.json()["chunks"] >= 1
    assert "Fresh Alumnx" in (tmp_path / "kb.txt").read_text()

    def boom(req, timeout=0):
        raise OSError("network down")

    monkeypatch.setattr(main.urllib.request, "urlopen", boom)
    fail = c.post("/api/kb/reingest", headers={"X-Admin-Token": "secret-token"})
    assert fail.status_code == 502
    assert "Fresh Alumnx" in (tmp_path / "kb.txt").read_text()  # old KB kept


def test_static_frontend_and_api_precedence(tmp_path, monkeypatch):
    _, cfg = make_client(tmp_path, monkeypatch)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>alumnx app</html>")
    cfg = dataclasses.replace(cfg, frontend_dist=dist)
    c = TestClient(create_app(cfg))
    assert "alumnx app" in c.get("/").text
    assert "alumnx app" in c.get("/chat/some-id").text  # SPA fallback
    assert c.get("/api/health").json()["status"] == "ok"  # API wins
    assert c.get("/api/unknown").status_code == 404


def test_root_json_when_no_frontend(client):
    body = client.get("/").json()
    assert body["status"] == "ok" and "frontend" in body
