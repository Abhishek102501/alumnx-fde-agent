"""Small pure-python NLP helpers: token estimation, cost, category, sentiment."""
from __future__ import annotations

import math
import re

# --- token / cost estimation -------------------------------------------------
# Estimator: ~4 characters per token (standard rough heuristic for English).
# Used only when the Gemini API does not report real usage; such figures are
# always flagged estimated=true in API responses.

def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def cost_usd(input_tokens: int, output_tokens: int, cfg) -> float:
    return round(
        input_tokens / 1_000_000 * cfg.input_price_per_1m
        + output_tokens / 1_000_000 * cfg.output_price_per_1m,
        8,
    )


def make_stage(stage: str, input_tokens: int, output_tokens: int, cfg, estimated: bool) -> dict:
    return {
        "stage": stage,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "cost_usd": cost_usd(input_tokens, output_tokens, cfg),
        "estimated": bool(estimated),
    }


def make_usage(stages: list[dict]) -> dict:
    return {
        "input_tokens": sum(s["input_tokens"] for s in stages),
        "output_tokens": sum(s["output_tokens"] for s in stages),
        "total_tokens": sum(s["input_tokens"] + s["output_tokens"] for s in stages),
        "cost_usd": round(sum(s["cost_usd"] for s in stages), 8),
        "estimated": any(s["estimated"] for s in stages),
        "stages": stages,
    }


# --- category classification (rule-based, ordered) ---------------------------

_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("talent hunt", ("talent hunt", "talent-hunt", "internship challenge", "hackathon")),
    ("mentorship", ("mentor", "mentorship", "one-on-one", "one on one", "1:1")),
    ("programs/pricing", ("price", "pricing", "fee", "fees", "cost", "gst", "plan",
                          "plans", "program", "programme", "accelerator", "course",
                          "enrol", "enroll", "admission", "discount", "payment", "pay")),
    ("curriculum", ("curriculum", "syllabus", "week", "learn", "topic", "module",
                    "project", "capstone", "workshop", "session", "schedule",
                    "duration", "timing", "hours")),
    ("jobs/careers", ("job", "jobs", "career", "placement", "hiring", "hire",
                      "fde role", "forward deployed", "resume", "interview",
                      "salary", "lpa", "referral")),
    ("company/founder", ("founder", "vijender", "ceo", "who founded", "about alumnx",
                         "company", "iit")),
    ("contact/logistics", ("contact", "email", "phone", "whatsapp", "address",
                           "location", "where", "support", "reach", "hyderabad")),
]


def classify_category(text: str) -> str:
    low = f" {text.lower()} "
    for category, keywords in _CATEGORY_RULES:
        if any(k in low for k in keywords):
            return category
    return "other"


# --- sentiment (lexicon baseline, source="ai") -------------------------------

_POSITIVE = {
    "great", "good", "excellent", "amazing", "awesome", "love", "loved", "happy",
    "thanks", "thank", "helpful", "perfect", "nice", "best", "excited", "glad",
    "wonderful", "fantastic", "useful", "clear", "impressed", "brilliant",
}
_NEGATIVE = {
    "bad", "terrible", "awful", "hate", "angry", "frustrated", "frustrating",
    "disappointed", "disappointing", "useless", "worst", "poor", "confusing",
    "confused", "annoying", "broken", "wrong", "expensive", "slow", "unhappy",
    "sad", "problem", "issue", "fail", "failed",
}
_NEGATORS = {"not", "no", "never", "isn't", "don't", "doesn't", "can't", "won't"}


def lexicon_sentiment(text: str) -> str:
    words = re.findall(r"[a-z']+", text.lower())
    score = 0
    for i, w in enumerate(words):
        negated = i > 0 and words[i - 1] in _NEGATORS
        if w in _POSITIVE:
            score += -1 if negated else 1
        elif w in _NEGATIVE:
            score += 1 if negated else -1
    if score > 0:
        return "positive"
    if score < 0:
        return "negative"
    return "neutral"
