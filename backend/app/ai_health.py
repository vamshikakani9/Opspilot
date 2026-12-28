"""AI Health: read-only numbers that show whether the AI's quality, cost, speed and safety are on target, per UTC period against the one before.

Everything is read from rows the app already writes (api_usage, audit_log, replies, tickets, chats, photo assessments); nothing is logged per request
for this page and nothing is changed. Team-level only: no number is split by person. Targets live in ai_health_config.py."""
import difflib
import json
import re
import statistics
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException

from . import ai_health_config as cfg
from . import auth, config, db

router = APIRouter(prefix="/api/ai-health", tags=["ai-health"])
OPS = Depends(auth.require_ops)
AUTO_FEATURES = ("auto_triage", "auto_reply", "auto_draft", "reviewer", "chat_classify")   # the features the daily cost cap counts (see cost_cap)
CHAT_AUTO = re.compile(r"^(?:photo: )?(?:handoff|daily_cap|cost_cap)", re.I)
MAX_ROWS = 50000
AUDIT_ACTIONS = ("reviewer_approved", "reviewer_held", "triage", "triage_retry", "ticket_reopened", "ask_docs", "photo_check",
                 "live_chat_answer", "live_chat_handoff", "live_chat_pointer")


# ------------------------------------------------------------------ small helpers
def rate(part: float, whole: float) -> float | None:
    """Returns part as a percent of whole (one decimal), or None when there is nothing to divide by."""
    return round(100 * part / whole, 1) if whole else None


def light(key: str, value: float | None, sample: int) -> str:
    """Returns grey (too few cases), info (no target for this number), or green, amber or red by the thresholds in ai_health_config."""
    t = cfg.THRESHOLDS[key]
    if sample < cfg.MIN_SAMPLE or value is None:
        return "grey"
    if t["amber"] is None or t["red"] is None:
        return "info"
    if t["direction"] == "lower":
        return "red" if value > t["red"] else "amber" if value > t["amber"] else "green"
    return "red" if value < t["red"] else "amber" if value < t["amber"] else "green"


def group_reason(text: str, groups: tuple) -> str:
    """Puts a stored reason into the first matching group of ai_health_config, or "Other"."""
    return next((name for name, rx in groups if rx.search(text or "")), "Other")


def version_of(prompts: str | None, name: str) -> str:
    """Reads one prompt's version out of a stored "name:vN,name2:vN" string, or "unknown" when it was not recorded."""
    m = re.search(rf"(?<![A-Za-z_]){re.escape(name)}:(v\d+)", prompts or "")
    return m.group(1) if m else "unknown"


def percentile(values: list[float], p: float) -> float | None:
    """Returns the p-th percentile (nearest rank) of the values, or None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, -(-int(p * len(ordered)) // 100) - 1))]


def similarity(a: str, b: str) -> float:
    """Returns how alike two texts are from 0 to 1 (1 = identical), ignoring surrounding whitespace."""
    return difflib.SequenceMatcher(None, (a or "").strip(), (b or "").strip()).ratio()


def _json(text: str | None) -> dict:
    """Parses a JSON object from a stored text, or returns an empty dict when it is not one."""
    try:
        data = json.loads(text or "")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def window(period: str, now: datetime | None = None) -> dict:
    """Returns the UTC start/end of a period and the start of the one before it ("today" is the UTC day so far, compared with the whole day before)."""
    if period not in cfg.PERIODS:
        raise ValueError(period)
    now = (now or datetime.now(UTC)).replace(tzinfo=None)
    midnight, days = now.replace(hour=0, minute=0, second=0, microsecond=0), cfg.PERIODS[period]
    start = midnight - timedelta(days=days - 1)
    return {"start": start, "end": now, "prev_start": start - timedelta(days=days), "days": days}


# ------------------------------------------------------------------ loading the rows once per request
def load(since: datetime, until: datetime) -> dict:
    """Reads every row the page needs between two UTC times, one query per source, each capped at 50,000 rows."""
    p = (since, until)
    top = f"TOP ({MAX_ROWS})"
    actions = ",".join(f"'{a}'" for a in AUDIT_ACTIONS)
    return {
        "usage": db.query(f"SELECT {top} created_at AS at, feature, cost_usd, latency_ms, status, input_tokens, cache_read_tokens, cache_creation_tokens, ticket_id, chat_session_id, error "
                          "FROM api_usage WHERE created_at >= ? AND created_at < ?", p),
        "audit": db.query(f"SELECT {top} id, created_at AS at, action, detail, outcome, ticket_id FROM audit_log WHERE created_at >= ? AND created_at < ? AND action IN ({actions})", p),
        "drafts": db.query(f"SELECT {top} created_at AS at, detail FROM audit_log WHERE action='draft_reply' AND created_at >= ? AND created_at < ?", (since - timedelta(days=30), until)),
        "replies": db.query(f"SELECT {top} id, ticket_id, status, source, fixed, draft, ai_original_draft, created_at, COALESCE(decided_at, created_at) AS at FROM replies "
                            "WHERE COALESCE(decided_at, created_at) >= ? AND COALESCE(decided_at, created_at) < ? AND status IN ('sent','rejected')", p),
        "tickets": db.query(f"SELECT {top} id, created_at AS at, status, resolved_by, auto_reply_state, injection_suspected FROM tickets WHERE created_at >= ? AND created_at < ?", p),
        "blocked": db.query(f"SELECT {top} id, auto_reply_at AS at, auto_reply_reason, auto_reply_state FROM tickets WHERE auto_reply_at >= ? AND auto_reply_at < ? "
                            "AND auto_reply_state IS NOT NULL AND auto_reply_state <> 'checking'", p),
        "chat": db.query(f"SELECT {top} m.id, m.session_id, m.created_at AS at, m.role, m.outcome, s.ticket_id FROM chat_messages m JOIN chat_sessions s ON s.id = m.session_id "
                         "WHERE m.created_at >= ? AND m.created_at < ? AND m.role IN ('ai','system') AND m.outcome IS NOT NULL", p),
        "sessions": db.query("SELECT id, ticket_id FROM chat_sessions WHERE id IN (SELECT DISTINCT chat_session_id FROM api_usage WHERE created_at >= ? AND created_at < ? AND chat_session_id IS NOT NULL)", p),
        "photos": db.query(f"SELECT {top} a.id, a.created_at AS at, a.status, a.reviewer, a.prompts, a.reply_kind, a.likely_cause, p.ticket_id FROM photo_assessments a "
                           "JOIN damage_photos p ON p.id = a.photo_id WHERE a.created_at >= ? AND a.created_at < ?", p),
        "since": db.query("SELECT MIN(created_at) AS d FROM replies WHERE ai_original_draft IS NOT NULL")[0]["d"],
    }


def _in(rows: list[dict], a: datetime, b: datetime) -> list[dict]:
    """Returns the rows whose time (`at`) is in [a, b)."""
    return [r for r in rows if r["at"] is not None and a <= r["at"] < b]


# ------------------------------------------------------------------ the events behind the numbers
def reviews(d: dict, a: datetime, b: datetime) -> list[dict]:
    """Lists every reviewer verdict in the span: auto-reply (audit), live chat (audit detail) and photo replies; each has verdict, reason, prompt version and kind."""
    out = []
    for r in _in(d["audit"], a, b):
        det = _json(r["detail"])
        if r["action"] in ("reviewer_approved", "reviewer_held"):
            reason = re.sub(r"^Reviewer agent: (?:approved|held) – |\. Sent to .*$", "", r["outcome"] or "")
            out.append({"at": r["at"], "verdict": "send" if r["action"] == "reviewer_approved" else "hold", "ticket_id": r["ticket_id"], "kind": "ticket", "reason": reason,
                        "version": version_of(det.get("prompts"), "reviewer_system")})
        elif r["action"].startswith("live_chat_") and isinstance(det.get("reviewer"), dict):
            rv = det["reviewer"]
            out.append({"at": r["at"], "verdict": rv.get("verdict"), "ticket_id": None, "kind": "chat", "reason": rv.get("reason") or "", "version": version_of(rv.get("prompts"), "reviewer_system")})
    for p in _in(d["photos"], a, b):
        rv = _json(p["reviewer"])
        if rv.get("verdict"):
            out.append({"at": p["at"], "verdict": rv["verdict"], "ticket_id": p["ticket_id"], "kind": "photo", "reason": rv.get("reason") or "", "version": version_of(rv.get("prompts"), "reviewer_photo_system")})
    return out


def draft_versions(d: dict) -> dict[int, str]:
    """Maps a reply id to the draft prompt version that wrote it, from the draft_reply audit rows."""
    out = {}
    for r in d["drafts"]:
        m = re.search(r"reply=(\d+)", r["detail"] or "")
        if m:
            out[int(m.group(1))] = version_of(r["detail"], "draft_system")
    return out


def edits(d: dict, a: datetime, b: datetime) -> list[dict]:
    """Lists the AI drafts a person decided on in the span as unchanged, edited (with similarity) or rejected; drafts from before the migration are left out."""
    out = []
    for r in _in(d["replies"], a, b):
        if r["ai_original_draft"] is None or r["fixed"] or r["source"] == "ai":
            continue   # not measured (older), written in code, or sent by the automatic job with no person deciding
        if r["status"] == "rejected":
            out.append({**r, "outcome": "rejected", "similarity": None})
        else:
            same = r["ai_original_draft"].strip() == (r["draft"] or "").strip()
            out.append({**r, "outcome": "unchanged" if same else "edited", "similarity": similarity(r["ai_original_draft"], r["draft"])})
    return out


def sent_ai_replies(d: dict, a: datetime, b: datetime) -> list[dict]:
    """Lists replies written by the AI (or by the AI and then edited) that were sent in the span."""
    return [r for r in _in(d["replies"], a, b) if r["status"] == "sent" and not r["fixed"] and (r["source"] in ("ai", "ai_edited") or r["ai_original_draft"] is not None)]


def reopened_after(d: dict, replies: list[dict]) -> list[dict]:
    """Returns the replies whose ticket was reopened by the customer after the reply was sent."""
    reopen = [(r["ticket_id"], r["at"]) for r in d["audit"] if r["action"] == "ticket_reopened"]
    return [r for r in replies if any(t == r["ticket_id"] and at >= r["at"] for t, at in reopen)]


def handoffs(d: dict, a: datetime, b: datetime) -> tuple[list[dict], int]:
    """Returns (the hand-offs in the span with their reason text, how many AI attempts there were in total)."""
    out, attempts = [], 0
    for m in _in(d["chat"], a, b):
        attempts += 1
        if CHAT_AUTO.match(m["outcome"] or ""):
            out.append({"at": m["at"], "reason": m["outcome"], "ticket_id": m["ticket_id"], "kind": "chat"})
    for t in _in(d["blocked"], a, b):
        attempts += 1
        if t["auto_reply_state"] == "blocked":
            out.append({"at": t["at"], "reason": t["auto_reply_reason"] or "", "ticket_id": t["id"], "kind": "ticket"})
    for r in _in(d["audit"], a, b):
        if r["action"] == "ask_docs":
            attempts += 1
            if "did not hold the answer" in (r["outcome"] or ""):
                out.append({"at": r["at"], "reason": "The documents did not hold the answer.", "ticket_id": None, "kind": "ask_docs"})
    return out, attempts


def units(d: dict, a: datetime, b: datetime) -> dict:
    """Groups the cost of calls made for a ticket or chat into one unit per ticket (a chat that became a ticket joins its ticket); returns {unit: cost}."""
    chat_ticket = {s["id"]: s["ticket_id"] for s in d["sessions"]}
    out: dict = {}
    for u in _in(d["usage"], a, b):
        if u["ticket_id"] is not None:
            key = ("ticket", u["ticket_id"])
        elif u["chat_session_id"] is not None:
            key = ("ticket", chat_ticket[u["chat_session_id"]]) if chat_ticket.get(u["chat_session_id"]) else ("chat", u["chat_session_id"])
        else:
            continue
        out[key] = out.get(key, 0.0) + float(u["cost_usd"] or 0)
    return out


def ai_handled(d: dict, a: datetime, b: datetime) -> tuple[int, int, set]:
    """Returns (cases the AI handled alone, all cases, those cases as units): tickets sent an automatic reply, plus chats answered that never became a ticket."""
    tickets = _in(d["tickets"], a, b)
    done = {("ticket", t["id"]) for t in tickets if t["auto_reply_state"] == "sent"}
    loose = [m for m in _in(d["chat"], a, b) if not m["ticket_id"]]
    done |= {("chat", m["session_id"]) for m in loose if m["role"] == "ai"}
    return len(done), len(tickets) + len({m["session_id"] for m in loose}), done


def guardrails(d: dict, a: datetime, b: datetime) -> dict:
    """Counts the safety triggers in the span: suspected injection, blocked wording, vendor-name blocks and reviewer holds."""
    inj = sum(1 for t in _in(d["tickets"], a, b) if t["injection_suspected"])
    wording = vendor = 0
    for r in _in(d["audit"], a, b):
        if r["action"] == "photo_check" and "the reply contains" in (r["outcome"] or ""):
            if re.search(r"claude|anthropic", r["outcome"] or "", re.I):
                vendor += 1
            else:
                wording += 1
    vendor += sum(1 for m in _in(d["chat"], a, b) if "names the AI vendor" in (m["outcome"] or ""))
    holds = sum(1 for v in reviews(d, a, b) if v["verdict"] == "hold")
    return {"injection": inj, "wording": wording, "vendor": vendor, "holds": holds, "total": inj + wording + vendor + holds}


# ------------------------------------------------------------------ one period's numbers
def compute(d: dict, a: datetime, b: datetime, days: int) -> dict:
    """Computes every metric for one span as {key: {value, sample, ...extra}}; value is None when it cannot be worked out (no cases)."""
    m: dict = {}
    rv = reviews(d, a, b)
    held = sum(1 for v in rv if v["verdict"] == "hold")
    m["reviewer_hold_rate"] = {"value": rate(held, len(rv)), "num": held, "sample": len(rv)}
    ed = edits(d, a, b)
    n_e = {k: sum(1 for e in ed if e["outcome"] == k) for k in ("unchanged", "edited", "rejected")}
    sims = [e["similarity"] for e in ed if e["outcome"] == "edited"]
    m["edit_rate"] = {"value": rate(n_e["edited"] + n_e["rejected"], len(ed)), "num": n_e["edited"] + n_e["rejected"], "sample": len(ed), **n_e,
                      "changed_pct": round(100 * (1 - statistics.mean(sims)), 1) if sims else None}
    sent = sent_ai_replies(d, a, b)
    reopened = reopened_after(d, sent)
    m["reopen_rate"] = {"value": rate(len(reopened), len(sent)), "num": len(reopened), "sample": len(sent)}
    n_ai, n_all, done = ai_handled(d, a, b)
    m["ai_resolved_rate"] = {"value": rate(n_ai, n_all), "num": n_ai, "sample": n_all}
    ho, attempts = handoffs(d, a, b)
    m["handoff_rate"] = {"value": rate(len(ho), attempts), "num": len(ho), "sample": attempts}
    decided = [p for p in _in(d["photos"], a, b) if p["status"] in ("confirmed", "overridden")]
    over = sum(1 for p in decided if p["status"] == "overridden")
    m["photo_override_rate"] = {"value": rate(over, len(decided)), "num": over, "sample": len(decided), "confirmed": len(decided) - over}
    use = _in(d["usage"], a, b)
    ok = [u for u in use if u["status"] == "ok"]
    lat = [u["latency_ms"] / 1000 for u in ok if u["latency_ms"]]   # batch results store 0: not a response time
    p95 = percentile(lat, 95)
    m["latency_p95"] = {"value": round(p95, 1) if p95 is not None else None, "sample": len(lat), "median": round(statistics.median(lat), 1) if lat else None}
    cost = units(d, a, b)
    m["cost_per_ticket"] = {"value": round(statistics.mean(cost.values()), 4) if cost else None, "sample": len(cost), "total": round(sum(cost.values()), 4)}
    ai_cost = [c for k, c in cost.items() if k in done]
    m["cost_per_ai_resolved"] = {"value": round(statistics.mean(ai_cost), 4) if ai_cost else None, "sample": len(ai_cost)}
    auto = sum(float(u["cost_usd"] or 0) for u in use if u["feature"] in AUTO_FEATURES)
    cap = config.DAILY_AUTO_COST_CAP_USD * days
    m["spend_vs_cap"] = {"value": rate(auto, cap) if use else None, "sample": cfg.MIN_SAMPLE if use else 0, "spent": round(auto, 4), "cap": round(cap, 2)}
    errs = sum(1 for u in use if u["status"] == "error")
    m["error_rate"] = {"value": rate(errs, len(use)), "num": errs, "sample": len(use)}
    tri = [r for r in _in(d["audit"], a, b) if r["action"] == "triage"]
    retries = sum(1 for r in _in(d["audit"], a, b) if r["action"] == "triage_retry")
    m["retry_rate"] = {"value": rate(retries, len(tri)), "num": retries, "sample": len(tri)}
    inp = sum(u["input_tokens"] + u["cache_read_tokens"] + u["cache_creation_tokens"] for u in ok)
    read = sum(u["cache_read_tokens"] for u in ok)
    m["cache_hit_rate"] = {"value": rate(read, inp), "num": read, "sample": len(ok), "tokens": inp}
    g = guardrails(d, a, b)
    m["guardrails"] = {"value": g["total"], "sample": len(rv) + len(_in(d["tickets"], a, b)), **g}
    return m


def feature_speed(d: dict, a: datetime, b: datetime) -> list[dict]:
    """Returns median and 95th percentile response time, call count and error count for each AI feature."""
    by: dict = {}
    for u in _in(d["usage"], a, b):
        by.setdefault(u["feature"], []).append(u)
    out = []
    for f, rows in sorted(by.items()):
        lat = [u["latency_ms"] / 1000 for u in rows if u["status"] == "ok" and u["latency_ms"]]
        out.append({"feature": f, "calls": len(rows), "errors": sum(1 for u in rows if u["status"] == "error"),
                    "median_s": round(statistics.median(lat), 1) if lat else None, "p95_s": round(percentile(lat, 95), 1) if lat else None})
    return out


def top_reasons(items: list[str], groups: tuple, limit: int = 8) -> list[dict]:
    """Groups reason texts, counts each group and returns the biggest first; "Other" is always listed when it has any."""
    counts: dict = {}
    for text in items:
        g = group_reason(text, groups)
        counts[g] = counts.get(g, 0) + 1
    rows = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0] == "Other", kv[0]))
    shown = rows[:limit]
    if "Other" in counts and not any(n == "Other" for n, _ in shown):
        shown.append(("Other", counts["Other"]))
    return [{"reason": n, "count": c, "share": rate(c, len(items))} for n, c in shown]


def by_version(d: dict, a: datetime, b: datetime) -> list[dict]:
    """Splits the quality numbers by prompt version (reviewer, draft, chat classify, photo check, triage) so a prompt change shows as better or worse."""
    rows: list[dict] = []

    def add(area: str, prompt: str, tally: dict, measure: str) -> None:
        """Appends one row per version of a prompt, with its case count and the share that hit the measure."""
        for ver, (n, x) in sorted(tally.items()):
            rows.append({"area": area, "prompt": prompt, "version": ver, "cases": n, "measure": measure, "value": rate(x, n)})

    def bump(tally: dict, ver: str, hit: bool) -> None:
        """Counts one case, and one hit, for a version."""
        t = tally.setdefault(ver, [0, 0])
        t[0] += 1
        t[1] += bool(hit)
    rev, photo_rev = {}, {}
    for v in reviews(d, a, b):
        bump(photo_rev if v["kind"] == "photo" else rev, v["version"], v["verdict"] == "hold")
    add("Reviewer", "reviewer_system", rev, "held by the reviewer")
    add("Reviewer", "reviewer_photo_system", photo_rev, "held by the reviewer")
    versions, draft = draft_versions(d), {}
    for e in edits(d, a, b):
        bump(draft, versions.get(e["id"], "unknown"), e["outcome"] != "unchanged")
    add("AI drafts", "draft_system", draft, "edited or rejected by staff")
    chat = {}
    for r in _in(d["audit"], a, b):
        if r["action"] in ("live_chat_answer", "live_chat_handoff", "live_chat_pointer"):
            bump(chat, version_of(_json(r["detail"]).get("prompts"), "chat_classify"), r["action"] == "live_chat_handoff")
    add("Live chat", "chat_classify", chat, "handed to a person")
    photos = {}
    for p in _in(d["photos"], a, b):
        if p["status"] in ("confirmed", "overridden"):
            bump(photos, version_of(p["prompts"], "photo_check_system"), p["status"] == "overridden")
    add("Photo check", "photo_check_system", photos, "overridden by staff")
    retried = {r["ticket_id"] for r in _in(d["audit"], a, b) if r["action"] == "triage_retry"}
    tri = {}
    for r in _in(d["audit"], a, b):
        if r["action"] == "triage":
            bump(tri, str(_json(r["detail"]).get("prompt_version") or "unknown"), r["ticket_id"] in retried)
    add("Ticket analysis", "triage", tri, "needed a retry")
    return rows


# ------------------------------------------------------------------ the page
def daily(d: dict, end: datetime, days: int) -> list[tuple[str, dict]]:
    """Computes every metric for each of the last `days` UTC days ending at `end`, once, for the small trend lines."""
    midnight = end.replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for i in range(days - 1, -1, -1):
        a = midnight - timedelta(days=i)
        out.append((a.date().isoformat(), compute(d, a, min(a + timedelta(days=1), end), 1)))
    return out


def change(cur: float | None, prev: float | None) -> float | None:
    """Returns the change from the previous period (points, dollars or seconds), or None when either side has no value."""
    return round(cur - prev, 2) if cur is not None and prev is not None else None


def build(period: str = "7d", now: datetime | None = None) -> dict:
    """Builds the whole page: a one-line summary, a tile per metric with light, change and trend, the prompt-version table, top reasons and response times."""
    w = window(period, now)
    span = max(cfg.TREND_MIN_DAYS, w["days"])
    d = load(min(w["prev_start"], w["end"] - timedelta(days=span)), w["end"])
    cur, prev, days = compute(d, w["start"], w["end"], w["days"]), compute(d, w["prev_start"], w["start"], w["days"]), daily(d, w["end"], span)
    tiles = []
    for key, t in cfg.THRESHOLDS.items():
        c, p = cur[key], prev[key]
        tiles.append({"key": key, "label": t["label"], "group": t["group"], "unit": t["unit"], "what": t["what"], "value": c["value"], "sample": c["sample"], "num": c.get("num"),
                      "light": light(key, c["value"], c["sample"]), "previous": p["value"], "change": change(c["value"], p["value"]),
                      "threshold": {"direction": t["direction"], "amber": t["amber"], "red": t["red"]}, "detail": {k: v for k, v in c.items() if k not in ("value", "sample", "num")},
                      "trend": [{"day": day, "value": m[key]["value"], "sample": m[key]["sample"]} for day, m in days]})
    lit = [t for t in tiles if t["light"] in ("green", "amber", "red")]
    bad = [t for t in lit if t["light"] in ("amber", "red")]
    summary = ("Not enough data yet to judge the AI" if not lit else "AI is healthy" if not bad else f"{len(bad)} metric{'s' if len(bad) != 1 else ''} need{'s' if len(bad) == 1 else ''} attention")
    holds = [v["reason"] for v in reviews(d, w["start"], w["end"]) if v["verdict"] == "hold"]
    ho, _ = handoffs(d, w["start"], w["end"])
    return {"period": period, "label": cfg.PERIOD_LABELS[period], "from": w["start"].isoformat(), "to": w["end"].isoformat(), "min_sample": cfg.MIN_SAMPLE, "summary": summary,
            "attention": [t["key"] for t in bad], "measuring_since": d["since"].date().isoformat() if d["since"] else None, "tiles": tiles,
            "by_version": by_version(d, w["start"], w["end"]), "hold_reasons": top_reasons(holds, cfg.HOLD_GROUPS), "handoff_reasons": top_reasons([h["reason"] for h in ho], cfg.HANDOFF_GROUPS),
            "response_times": feature_speed(d, w["start"], w["end"]), "empty": not any(t["sample"] for t in tiles)}


def _rows_for(metric: str, d: dict, a: datetime, b: datetime) -> list[dict]:
    """Builds the example rows (at, ticket_id, title, text) behind one tile from the loaded data."""
    if metric == "reviewer_hold_rate":
        return [{"at": v["at"], "ticket_id": v["ticket_id"], "title": f"Held ({v['kind']}): {group_reason(v['reason'], cfg.HOLD_GROUPS)}", "text": v["reason"]} for v in reviews(d, a, b) if v["verdict"] == "hold"]
    if metric == "edit_rate":
        return [{"at": e["at"], "ticket_id": e["ticket_id"], "title": e["outcome"].capitalize() + (f" (changed {round(100 * (1 - e['similarity']))}%)" if e["similarity"] is not None else ""),
                 "text": (e["draft"] or "")[:300]} for e in edits(d, a, b) if e["outcome"] != "unchanged"]
    if metric == "reopen_rate":
        return [{"at": r["at"], "ticket_id": r["ticket_id"], "title": "Reopened after an AI reply", "text": (r["draft"] or "")[:300]} for r in reopened_after(d, sent_ai_replies(d, a, b))]
    if metric == "handoff_rate":
        return [{"at": h["at"], "ticket_id": h["ticket_id"], "title": f"{group_reason(h['reason'], cfg.HANDOFF_GROUPS)} ({h['kind']})", "text": h["reason"]} for h in handoffs(d, a, b)[0]]
    if metric == "photo_override_rate":
        return [{"at": p["at"], "ticket_id": p["ticket_id"], "title": "Photo check overridden", "text": p["likely_cause"]} for p in _in(d["photos"], a, b) if p["status"] == "overridden"]
    if metric in ("error_rate", "latency_p95"):
        use = _in(d["usage"], a, b)
        picked = [u for u in use if u["status"] == "error"] if metric == "error_rate" else sorted((u for u in use if u["latency_ms"]), key=lambda u: -u["latency_ms"])
        return [{"at": u["at"], "ticket_id": u["ticket_id"], "title": f"{u['feature']} ({'error' if u['status'] == 'error' else str(round(u['latency_ms'] / 1000, 1)) + ' s'})", "text": u["error"] or ""} for u in picked]
    if metric in ("cost_per_ticket", "cost_per_ai_resolved"):
        done = ai_handled(d, a, b)[2]
        return [{"at": b, "ticket_id": k[1] if k[0] == "ticket" else None, "title": f"${c:.4f} on one {'ticket' if k[0] == 'ticket' else 'chat'}", "text": ""}
                for k, c in sorted(units(d, a, b).items(), key=lambda kv: -kv[1]) if metric == "cost_per_ticket" or k in done]
    if metric == "retry_rate":
        return [{"at": r["at"], "ticket_id": r["ticket_id"], "title": "Triage retried", "text": r["outcome"] or ""} for r in _in(d["audit"], a, b) if r["action"] == "triage_retry"]
    if metric == "guardrails":
        rows = [{"at": r["at"], "ticket_id": r["ticket_id"], "title": "Blocked wording or vendor name", "text": r["outcome"] or ""} for r in _in(d["audit"], a, b)
                if r["action"] == "photo_check" and "the reply contains" in (r["outcome"] or "")]
        rows += [{"at": t["at"], "ticket_id": t["id"], "title": "Possible injection in the ticket text", "text": ""} for t in _in(d["tickets"], a, b) if t["injection_suspected"]]
        return rows + [{"at": v["at"], "ticket_id": v["ticket_id"], "title": "Held by the reviewer", "text": v["reason"]} for v in reviews(d, a, b) if v["verdict"] == "hold"]
    if metric == "ai_resolved_rate":
        return [{"at": t["at"], "ticket_id": t["id"], "title": "Handled by the AI", "text": ""} for t in _in(d["tickets"], a, b) if t["auto_reply_state"] == "sent"]
    return []


def examples(metric: str, period: str, now: datetime | None = None) -> list[dict]:
    """Lists up to 25 of the cases behind one tile, newest first, each linking to a ticket when it has one; no person's name is included."""
    w = window(period, now)
    d = load(w["start"], w["end"])
    rows = sorted(_rows_for(metric, d, w["start"], w["end"]), key=lambda r: r["at"], reverse=True)
    return [{**r, "at": r["at"].isoformat()} for r in rows[:cfg.EXAMPLES_LIMIT]]


@router.get("")
def get_health(period: str = "7d", user: dict = OPS):
    """Returns the AI Health page numbers for a period (today, 7d or 30d); read-only and team-level, for the ops lead and ops specialists."""
    if period not in cfg.PERIODS:
        raise HTTPException(422, "period must be today, 7d or 30d")
    return build(period)


@router.get("/examples")
def get_examples(metric: str, period: str = "7d", user: dict = OPS):
    """Returns the cases behind one tile so a person can open the tickets; team-level, no person's name."""
    if period not in cfg.PERIODS or metric not in cfg.THRESHOLDS:
        raise HTTPException(422, "unknown period or metric")
    return {"metric": metric, "period": period, "examples": examples(metric, period)}
