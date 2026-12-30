"""Gemini generateContent REST client via stdlib urllib.

The API key is sent in the x-goog-api-key header (never in the URL, never
logged). Returns real usageMetadata token counts when available.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class GeminiError(Exception):
    pass


def generate(cfg, system_instruction: str, prompt: str, timeout: float = 30.0) -> dict:
    """Return {text, input_tokens, output_tokens} or raise GeminiError."""
    url = f"{API_BASE}/{cfg.gemini_model}:generateContent"
    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": cfg.gemini_api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise GeminiError(f"Gemini request failed: {type(exc).__name__}") from exc
    try:
        text = "".join(
            part.get("text", "")
            for part in data["candidates"][0]["content"]["parts"]
        ).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise GeminiError("Gemini returned no usable candidate") from exc
    if not text:
        raise GeminiError("Gemini returned empty text")
    usage = data.get("usageMetadata") or {}
    return {
        "text": text,
        "input_tokens": usage.get("promptTokenCount"),
        "output_tokens": usage.get("candidatesTokenCount"),
    }
