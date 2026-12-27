"""Finds blocked topics (money, account changes, legal, security) in text, for the auto-reply checks.
The phrase list lives in config so it can be tuned without touching code."""
from . import config


def blocked_phrase(text: str, allow: tuple[str, ...] = ()) -> str | None:
    """Returns the first blocked phrase found in the text (case-insensitive), or None when it has none.
    Phrases, not single words, so a plain how-to question is not blocked by accident; `allow` lists phrases this caller lets through."""
    low = " ".join(text.lower().split()) + " "
    return next((p for p in config.BLOCKED_TOPIC_PHRASES if p in low and p not in allow), None)
