"""Environment-driven configuration. Secrets are read from env only and are
never logged or returned by the API (only *_configured booleans are exposed)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEFAULT_KB_SOURCE_URL = (
    "https://docs.google.com/document/d/"
    "12lz4L7rbOod86ouZ_ir5pd_uwySbnuw6uUKwNaZcd84/export?format=txt"
)
VERSION = "1.0.0"


@dataclass
class Config:
    gemini_api_key: str | None
    gemini_model: str
    mcp_url: str | None
    database_path: Path
    kb_path: Path
    kb_source_url: str
    # Estimated Gemini Flash list prices (USD per 1M tokens). These are
    # defaults for cost estimation only; override via env when pricing changes.
    input_price_per_1m: float
    output_price_per_1m: float
    admin_token: str | None
    max_upload_mb: float
    port: int
    sentiment_with_gemini: bool
    rate_limit_per_minute: int
    frontend_dist: Path

    @classmethod
    def from_env(cls) -> "Config":
        def _float(name: str, default: float) -> float:
            try:
                return float(os.environ.get(name, "") or default)
            except ValueError:
                return default

        db = os.environ.get("DATABASE_PATH") or str(BACKEND_DIR / "data" / "app.db")
        kb = os.environ.get("KB_PATH") or str(BACKEND_DIR / "data" / "knowledge_base.txt")
        return cls(
            gemini_api_key=os.environ.get("GEMINI_API_KEY") or None,
            gemini_model=os.environ.get("GEMINI_MODEL") or "gemini-2.0-flash",
            mcp_url=os.environ.get("ALUMNX_MCP_URL") or None,
            database_path=Path(db),
            kb_path=Path(kb),
            kb_source_url=os.environ.get("KB_SOURCE_URL") or DEFAULT_KB_SOURCE_URL,
            input_price_per_1m=_float("GEMINI_INPUT_PRICE_PER_1M", 0.10),
            output_price_per_1m=_float("GEMINI_OUTPUT_PRICE_PER_1M", 0.40),
            admin_token=os.environ.get("ADMIN_TOKEN") or None,
            max_upload_mb=_float("MAX_UPLOAD_MB", 5),
            port=int(os.environ.get("PORT") or 8000),
            sentiment_with_gemini=(os.environ.get("SENTIMENT_WITH_GEMINI") or "").lower() == "true",
            rate_limit_per_minute=int(os.environ.get("RATE_LIMIT_PER_MINUTE") or 120),
            frontend_dist=BACKEND_DIR.parent / "frontend" / "dist",
        )
