"""Ranked keyword search over the documents table.

SQL Server Express here has no Full-Text Search installed, so candidates are
fetched with LIKE and ranked in Python: title hits weigh 3x, repeated content
hits count, and trailing plurals are stemmed. Swap this module out for
embeddings or Full-Text Search later without touching callers.
"""
import re

from . import db

STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "your", "can", "how", "what", "when", "where", "why",
    "who", "does", "did", "has", "have", "had", "was", "were", "will", "with", "this", "that", "from",
    "about", "into", "than", "then", "there", "their", "they", "its", "our", "out", "any", "all", "get",
    "got", "per", "via", "please", "thanks", "hello", "need", "want", "would", "could", "should",
}
TITLE_WEIGHT = 3


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def terms(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", query.lower())
    return list(dict.fromkeys(_stem(w) for w in words if len(w) > 2 and w not in STOPWORDS))


def search(query: str, limit: int = 3) -> list[dict]:
    ts = terms(query)
    if not ts:
        return []
    where = " OR ".join(["title LIKE ? OR content LIKE ?"] * len(ts))
    params = tuple(p for t in ts for p in (f"%{t}%", f"%{t}%"))
    rows = db.query(f"SELECT id, title, content FROM documents WHERE {where}", params)

    def score(r):
        title, content = r["title"].lower(), r["content"].lower()
        return sum(TITLE_WEIGHT * title.count(t) + content.count(t) for t in ts)

    ranked = sorted(rows, key=score, reverse=True)
    return [r for r in ranked if score(r) > 0][:limit]
