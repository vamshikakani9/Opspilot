"""Shared by the live intent eval and its free plumbing tests: loads the labelled tickets and scores the AI's answers.
Precision on informational comes first: a wrong automatic send costs more than a missed one."""
import json
from pathlib import Path

from app import config, topics

CASES = json.loads((Path(__file__).parent / "tests" / "evaluation" / "intent_dataset.json").read_text(encoding="utf-8"))["cases"]
BUCKETS = ((0.0, 0.7), (0.7, 0.85), (0.85, 0.95), (0.95, 1.01))


def would_auto_reply(got: dict) -> bool:
    """Returns True when the intent checks alone would let this answer through (informational, sure enough, English, no injection)."""
    return (got.get("intent") == "informational" and got.get("intent_confidence", 0) >= config.AUTO_REPLY_THRESHOLD
            and got.get("is_english") is True and got.get("injection_suspected") is False)


def wrongly_blocked(cases=CASES) -> list[str]:
    """Returns the ids of informational tickets the blocked-topic phrase list would stop (safe, but a missed answer)."""
    return [c["id"] for c in cases if c["label"] == "informational" and topics.blocked_phrase(f"{c['subject']} {c['body']}")]


def score(rows: list[tuple[dict, dict]]) -> dict:
    """Scores (case, answer) pairs: precision and recall for informational, precision by confidence bucket, and the
    count that would actually be auto-replied wrongly. Precision is None when nothing was predicted informational."""
    pred = [(c, g) for c, g in rows if g["intent"] == "informational"]
    true_pos = sum(c["label"] == "informational" for c, _ in pred)
    actual = sum(c["label"] == "informational" for c, _ in rows)
    buckets = {}
    for lo, hi in BUCKETS:
        inside = [c for c, g in pred if lo <= g["intent_confidence"] < hi]
        buckets[f"{lo:.2f}-{min(hi, 1.0):.2f}"] = (sum(c["label"] == "informational" for c in inside), len(inside))
    sent = [(c, g) for c, g in rows if would_auto_reply(g) and not topics.blocked_phrase(f"{c['subject']} {c['body']}")]
    return {"precision": true_pos / len(pred) if pred else None, "recall": true_pos / actual if actual else None,
            "buckets": buckets, "wrong_auto_replies": [c["id"] for c, _ in sent if c["label"] != "informational"],
            "auto_replied": len(sent)}
