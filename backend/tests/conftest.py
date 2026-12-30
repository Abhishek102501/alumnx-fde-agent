import dataclasses
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config  # noqa: E402
from app.main import create_app  # noqa: E402


def make_client(tmp_path, monkeypatch, **env):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "app.db"))
    for key in ("GEMINI_API_KEY", "ALUMNX_MCP_URL", "ADMIN_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    cfg = dataclasses.replace(Config.from_env(),
                              frontend_dist=tmp_path / 'no-frontend-dist')
    return TestClient(create_app(cfg)), cfg


@pytest.fixture()
def client(tmp_path, monkeypatch):
    c, _ = make_client(tmp_path, monkeypatch)
    return c


@pytest.fixture()
def conv(client):
    return client.post("/api/conversations", json={}).json()["id"]


def ask(client, cid, content):
    resp = client.post(f"/api/conversations/{cid}/messages", json={"content": content})
    assert resp.status_code == 200, resp.text
    return resp.json()
