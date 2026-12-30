"""Knowledge-base chunking + pure-python BM25 retrieval.

The KB is a plain-text snapshot (see data/SOURCE.md). Chunks keep their
section heading so answers can cite where a fact came from.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being", "am",
    "what", "which", "who", "whom", "when", "where", "why", "how", "do", "does",
    "did", "can", "could", "should", "would", "will", "shall", "may", "might",
    "i", "you", "he", "she", "it", "we", "they", "me", "my", "your", "his",
    "her", "its", "our", "their", "this", "that", "these", "those", "of", "in",
    "on", "at", "to", "for", "with", "by", "from", "about", "as", "and", "or",
    "but", "if", "then", "so", "than", "too", "very", "just", "please", "tell",
    "me", "give", "any", "some", "there", "here", "into", "over", "under",
}

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")
_HEADING_RE = re.compile(r"^(\d+(?:\.\d+)?)(?:\.|\s{2,})\s*([A-Z][^\n]{2,80})$")


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for raw in _TOKEN_RE.findall(text.lower()):
        t = raw.strip(".-")
        if not t:
            continue
        # Keep compound ("6-week", "one-on-one") and its parts ("week").
        for cand in [t, *t.split("-")]:
            if cand and cand not in STOPWORDS and len(cand) > 1:
                out.append(cand)
    return out


@dataclass
class Chunk:
    chunk_id: str
    section: str
    text: str
    tokens: list[str] = field(default_factory=list)


def _is_heading(line: str, next_line: str = "") -> str | None:
    line = line.strip()
    if not line or len(line) > 90:
        return None
    m = _HEADING_RE.match(line)
    if m and not line.endswith((".", ",", ";", ":")):
        return line
    # Short title-like lines without sentence punctuation, e.g. "Why we exist"
    if (len(line.split()) <= 6 and not line.endswith((".", ",", ";", ":", "?", "!"))
            and line[0].isupper() and not line.startswith(("*", "•", "-", "₹"))
            and not any(ch.isdigit() for ch in line)
            and (line == line.title() or line.isupper())):
        # Title-like line: most words capitalised AND followed by a real
        # paragraph (avoids treating table cells like "Rank" as sections).
        words = line.split()
        caps = sum(1 for w in words if w[:1].isupper())
        if words and caps / len(words) >= 0.6 and (line.isupper() or len(next_line) > 60):
            return line
    return None


def chunk_text(raw: str, target_words: int = 300, max_words: int = 400) -> list[Chunk]:
    raw = raw.replace("\ufeff", "").replace("\r\n", "\n")
    section = "Alumnx AI Labs overview"
    paragraphs: list[tuple[str, str]] = []  # (section, text)
    buf: list[str] = []

    def flush():
        if buf:
            text = "\n".join(buf).strip()
            if text:
                paragraphs.append((section, text))
            buf.clear()

    lines = raw.split("\n")
    for i, line in enumerate(lines):
        stripped = line.strip()
        nxt = next((ln.strip() for ln in lines[i + 1:] if ln.strip()), "")
        heading = _is_heading(stripped, nxt) if stripped else None
        if heading:
            flush()
            section = heading
            buf.append(stripped)
        elif not stripped:
            flush()
        else:
            buf.append(stripped)
    flush()

    chunks: list[Chunk] = []
    cur_section, cur_parts, cur_words = None, [], 0

    def emit():
        nonlocal cur_parts, cur_words
        if cur_parts:
            text = "\n".join(cur_parts).strip()
            if len(text.split()) >= 8:  # drop tiny fragments (table headers etc.)
                chunks.append(Chunk(f"chunk-{len(chunks)+1:03d}", cur_section or section, text))
        cur_parts, cur_words = [], 0

    for sec, para in paragraphs:
        words = len(para.split())
        if sec != cur_section and cur_words >= 120:
            emit()
        if words > max_words:  # split oversized paragraph by sentences/lines
            emit()
            cur_section = sec
            for piece in re.split(r"(?<=[.!?])\s+|\n", para):
                piece = piece.strip()
                if not piece:
                    continue
                cur_parts.append(piece)
                cur_words += len(piece.split())
                if cur_words >= target_words:
                    emit()
                    cur_section = sec
            continue
        if cur_words + words > max_words and cur_words >= 150:
            emit()
        cur_section = sec
        cur_parts.append(para)
        cur_words += words
        if cur_words >= target_words:
            emit()
    emit()
    for c in chunks:
        c.tokens = tokenize(c.section + " " + c.text)
    return chunks


class KnowledgeBase:
    """BM25 index over KB chunks with a grounding (relevance) threshold."""

    K1, B = 1.5, 0.75
    # A query counts as grounded only if the best chunk scores at least this
    # AND at least this fraction of the query's content terms appear in the
    # retrieved chunks. This keeps off-topic questions honestly ungrounded.
    MIN_SCORE = 1.2
    MIN_COVERAGE = 0.34

    def __init__(self, path: Path, source_url: str):
        self.path = Path(path)
        self.source_url = source_url
        self.chunks: list[Chunk] = []
        self.loaded_at: str | None = None
        self._df: Counter = Counter()
        self._avg_len = 0.0
        self.load()

    def load(self, text: str | None = None) -> int:
        if text is None:
            text = self.path.read_text(encoding="utf-8", errors="replace") if self.path.exists() else ""
        self.chunks = chunk_text(text)
        self._df = Counter()
        for c in self.chunks:
            self._df.update(set(c.tokens))
        self._avg_len = (sum(len(c.tokens) for c in self.chunks) / len(self.chunks)) if self.chunks else 0.0
        self.loaded_at = datetime.now(timezone.utc).isoformat()
        return len(self.chunks)

    def _idf(self, term: str) -> float:
        n, df = len(self.chunks), self._df.get(term, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5)) if df else 0.0

    def search(self, query: str, top_k: int = 4) -> list[tuple[Chunk, float]]:
        q_terms = tokenize(query)
        if not q_terms or not self.chunks:
            return []
        scored: list[tuple[Chunk, float]] = []
        for chunk in self.chunks:
            tf = Counter(chunk.tokens)
            dl = len(chunk.tokens) or 1
            score = 0.0
            q_counts = Counter(q_terms)
            for term in set(q_terms):
                f = tf.get(term, 0)
                if not f:
                    continue
                idf = self._idf(term)
                score += min(q_counts[term], 3) * idf * (f * (self.K1 + 1)) / (f + self.K1 * (1 - self.B + self.B * dl / (self._avg_len or 1)))
            if score > 0:
                scored.append((chunk, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def retrieve(self, query: str, top_k: int = 4,
                 grounding_query: str | None = None) -> tuple[list[tuple[Chunk, float]], bool]:
        """Return (results, grounded). Grounding coverage is judged on
        grounding_query (the user's own words) so history expansion for
        follow-ups cannot make an off-topic question look grounded."""
        results = self.search(query, top_k)
        if not results:
            return [], False
        q_terms = set(tokenize(grounding_query or query))
        if not q_terms:
            return results, False
        covered = set()
        for chunk, _ in results:
            covered |= q_terms & set(chunk.tokens)
        coverage = len(covered) / len(q_terms)
        grounded = results[0][1] >= self.MIN_SCORE and coverage >= self.MIN_COVERAGE
        return results, grounded


def citations_for(results: list[tuple[Chunk, float]], query: str, limit: int = 3, idf=None) -> list[dict]:
    q_terms = set(tokenize(query))
    out = []
    for chunk, score in results[:limit]:
        snippet = best_snippet(chunk.text, q_terms, idf=idf)
        out.append({
            "chunk_id": chunk.chunk_id,
            "section": chunk.section,
            "snippet": snippet[:300],
            "score": round(score, 3),
        })
    return out


def segments(text: str) -> list[str]:
    parts: list[str] = []
    for line in text.split("\n"):
        line = line.strip(" \t*•-")
        if not line:
            continue
        # Price lines in tables ("₹20,060 incl. GST") belong with the label
        # line above them ("AI FDE Accelerator (Standard)").
        if "₹" in line and len(line.split()) <= 6 and parts:
            parts[-1] = f"{parts[-1]} — {line}"
            continue
        for piece in re.split(r"(?<=[.!?])\s+", line):
            piece = piece.strip()
            if len(piece.split()) >= 4 or ("₹" in piece and len(piece.split()) >= 2):
                parts.append(piece)
    return parts


def best_snippet(text: str, q_terms: set[str], idf=None) -> str:
    segs = segments(text)
    if not segs:
        return text.strip()[:300]
    weight = idf or (lambda t: 1.0)
    return max(segs, key=lambda s: sum(weight(t) for t in q_terms & set(tokenize(s))))


def extractive_answer(query: str, results: list[tuple[Chunk, float]], idf=None) -> str:
    """Compose an answer only from sentences in the retrieved chunks."""
    q_terms = set(tokenize(query))
    picked: list[tuple[float, int, str, str]] = []  # (score, order, sentence, section)
    seen: set[str] = set()
    order = 0
    for chunk, chunk_score in results[:3]:
        for seg in segments(chunk.text):
            order += 1
            key = seg.lower()[:80]
            if key in seen:
                continue
            if len(seg.split()) < 7 and "₹" not in seg:
                continue  # title/fragment line, not an answer sentence
            matched = q_terms & set(tokenize(seg))
            if not matched:
                continue
            weight = idf or (lambda t: 1.0)
            q_counts = Counter(tokenize(query))
            overlap = sum(weight(t) * min(q_counts[t], 3) for t in matched)
            # Prefer high overlap; price/number-bearing segments get a boost
            # when the question asks about price/cost.
            boost = 0.0
            if q_terms & {"price", "pricing", "fee", "fees", "cost", "gst", "plan", "plans"}:
                if "₹" in seg or "gst" in seg.lower():
                    boost = 2.0
            picked.append((overlap + boost + chunk_score / 20, order, seg, chunk.section))
            seen.add(key)
    picked.sort(key=lambda x: (-x[0], x[1]))
    chosen = sorted(picked[:5], key=lambda x: x[1])
    if not chosen:
        top = results[0][0]
        return segments(top.text)[0] if segments(top.text) else top.text[:400]
    lines = [f"From the Alumnx knowledge base ({chosen[0][3]}):", ""]
    for _, _, seg, _sec in chosen:
        lines.append(f"• {seg if seg.endswith(('.', '!', '?')) else seg + '.'}")
    return "\n".join(lines)
