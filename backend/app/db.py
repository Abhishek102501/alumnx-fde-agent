"""SQLite persistence (stdlib sqlite3). History survives restarts."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user','assistant')),
    content TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE TABLE IF NOT EXISTS token_logs (
    id TEXT PRIMARY KEY,
    conversation_id TEXT,
    message_id TEXT,
    stage TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    estimated INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    conversation_id TEXT,
    rating TEXT NOT NULL CHECK (rating IN ('happy','neutral','not_happy')),
    source TEXT NOT NULL DEFAULT 'human',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sentiments (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    conversation_id TEXT,
    label TEXT NOT NULL CHECK (label IN ('positive','neutral','negative')),
    source TEXT NOT NULL DEFAULT 'ai',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS resume_profiles (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid.uuid4().hex


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # -- conversations ------------------------------------------------------
    def create_conversation(self, title: str) -> dict:
        cid, ts = new_id(), now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO conversations VALUES (?,?,?,?)", (cid, title, ts, ts))
            self._conn.commit()
        return self.get_conversation(cid)

    def get_conversation(self, cid: str) -> dict | None:
        row = self._conn.execute(
            """SELECT c.*,
                 (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS message_count,
                 (SELECT COALESCE(SUM(input_tokens+output_tokens),0) FROM token_logs t
                    WHERE t.conversation_id=c.id) AS total_tokens,
                 (SELECT COALESCE(SUM(cost_usd),0) FROM token_logs t
                    WHERE t.conversation_id=c.id) AS total_cost_usd
               FROM conversations c WHERE c.id=?""", (cid,)).fetchone()
        return self._conv_shape(row) if row else None

    def list_conversations(self) -> list[dict]:
        rows = self._conn.execute(
            """SELECT c.*,
                 (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=c.id) AS message_count,
                 (SELECT COALESCE(SUM(input_tokens+output_tokens),0) FROM token_logs t
                    WHERE t.conversation_id=c.id) AS total_tokens,
                 (SELECT COALESCE(SUM(cost_usd),0) FROM token_logs t
                    WHERE t.conversation_id=c.id) AS total_cost_usd
               FROM conversations c ORDER BY c.updated_at DESC, c.created_at DESC""").fetchall()
        return [self._conv_shape(r) for r in rows]

    @staticmethod
    def _conv_shape(row) -> dict:
        return {
            "id": row["id"], "title": row["title"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "message_count": row["message_count"],
            "total_tokens": row["total_tokens"],
            "total_cost_usd": round(row["total_cost_usd"], 8),
        }

    def touch_conversation(self, cid: str, title: str | None = None) -> None:
        with self._lock:
            if title:
                self._conn.execute(
                    "UPDATE conversations SET updated_at=?, title=? WHERE id=?",
                    (now_iso(), title, cid))
            else:
                self._conn.execute(
                    "UPDATE conversations SET updated_at=? WHERE id=?", (now_iso(), cid))
            self._conn.commit()

    def delete_conversation(self, cid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM conversations WHERE id=?", (cid,))
            # token_logs/feedback/sentiments have no FK cascade by design
            # (analytics history); remove conversation-scoped rows explicitly.
            for table in ("messages", "token_logs", "feedback", "sentiments", "resume_profiles"):
                self._conn.execute(f"DELETE FROM {table} WHERE conversation_id=?", (cid,))
            self._conn.commit()
            return cur.rowcount > 0

    # -- messages ------------------------------------------------------------
    def add_message(self, cid: str, role: str, content: str, metadata: dict) -> dict:
        mid, ts = new_id(), now_iso()
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages VALUES (?,?,?,?,?,?)",
                (mid, cid, role, content, json.dumps(metadata), ts))
            self._conn.commit()
        return self.get_message(mid)

    def get_message(self, mid: str) -> dict | None:
        row = self._conn.execute(
            """SELECT m.*,
                 (SELECT rating FROM feedback f WHERE f.message_id=m.id) AS feedback,
                 (SELECT label FROM sentiments s WHERE s.message_id=m.id) AS sentiment_label
               FROM messages m WHERE m.id=?""", (mid,)).fetchone()
        return self._msg_shape(row) if row else None

    def list_messages(self, cid: str) -> list[dict]:
        rows = self._conn.execute(
            """SELECT m.*,
                 (SELECT rating FROM feedback f WHERE f.message_id=m.id) AS feedback,
                 (SELECT label FROM sentiments s WHERE s.message_id=m.id) AS sentiment_label
               FROM messages m WHERE m.conversation_id=? ORDER BY m.created_at, m.rowid""",
            (cid,)).fetchall()
        return [self._msg_shape(r) for r in rows]

    @staticmethod
    def _msg_shape(row) -> dict:
        meta = json.loads(row["metadata"] or "{}")
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "role": row["role"],
            "content": row["content"],
            "created_at": row["created_at"],
            "category": meta.get("category"),
            "grounded": meta.get("grounded"),
            "citations": meta.get("citations", []),
            "jobs": meta.get("jobs"),
            "profile": meta.get("profile"),
            "usage": meta.get("usage"),
            "feedback": row["feedback"],
            "sentiment": ({"label": row["sentiment_label"], "source": "ai"}
                          if row["sentiment_label"] else None),
        }

    # -- token logs / feedback / sentiment / profiles -------------------------
    def log_stages(self, cid: str, message_id: str | None, stages: list[dict]) -> None:
        ts = now_iso()
        with self._lock:
            self._conn.executemany(
                "INSERT INTO token_logs VALUES (?,?,?,?,?,?,?,?,?)",
                [(new_id(), cid, message_id, s["stage"], s["input_tokens"],
                  s["output_tokens"], s["cost_usd"], 1 if s["estimated"] else 0, ts)
                 for s in stages])
            self._conn.commit()

    def set_feedback(self, message_id: str, cid: str, rating: str) -> None:
        ts = now_iso()
        with self._lock:
            self._conn.execute(
                """INSERT INTO feedback VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(message_id) DO UPDATE SET rating=excluded.rating,
                     updated_at=excluded.updated_at""",
                (new_id(), message_id, cid, rating, "human", ts, ts))
            self._conn.commit()

    def set_sentiment(self, message_id: str, cid: str, label: str) -> None:
        with self._lock:
            self._conn.execute(
                """INSERT INTO sentiments VALUES (?,?,?,?,?,?)
                   ON CONFLICT(message_id) DO UPDATE SET label=excluded.label""",
                (new_id(), message_id, cid, label, "ai", now_iso()))
            self._conn.commit()

    def save_profile(self, cid: str, profile: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO resume_profiles VALUES (?,?,?,?)",
                (new_id(), cid, json.dumps(profile), now_iso()))
            self._conn.commit()

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        return self._conn.execute(sql, params).fetchall()
