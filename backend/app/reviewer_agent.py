"""Reviewer agent (maker-checker): a second, independent AI checks every AI-written auto-reply before it can be sent.

It is a plug-in. The auto-reply code has one hook just before a reply becomes eligible; everything else lives here.
With the switch off nothing here runs: no AI call, no cost, no extra step. With it on, the reply is sent only when
the reviewer answers "send"; any failure (timeout, API error, bad JSON, unknown verdict, a crash) counts as "hold",
which routes the ticket to a person with the AI's reply saved as their pending draft. Customers never see any of it.
The reviewer is never given the triage analysis, confidence or reasoning, so its judgement stays independent."""
import json
import logging
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from llm import client as claude
from llm.errors import translate
from security import redaction, untrusted

from . import ask_docs, auth, config, db
from .prompts import render

log = logging.getLogger("opspilot")
router = APIRouter(prefix="/api", tags=["reviewer"])
LEAD_USER = Depends(auth.require_lead)
ACTOR = "reviewer"
SETTING_KEY = "reviewer_enabled"
MAX_REASON = 300
# Lines the system adds to a reply (the footer code appends; the portal shows the note). They are not the AI's claims, so the reviewer never sees them.
FIXED_LINES = (config.AUTO_REPLY_FOOTER, "Answered instantly by our AI assistant")
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


class SettingIn(BaseModel):
    """The reviewer switch."""
    enabled: bool


# ------------------------------------------------------------------ the switch
def enabled() -> bool:
    """Reads the lead's reviewer switch live (on unless the row says 0; a missing row counts as on)."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key=?", (SETTING_KEY,))
    return not rows or rows[0]["setting_value"].strip() != "0"


def _view() -> dict:
    """The reviewer switch as the Settings page shows it."""
    return {"enabled": enabled()}


@router.get("/settings/reviewer")
def get_setting(user: dict = LEAD_USER):
    """Shows the reviewer switch (ops lead only)."""
    return _view()


@router.put("/settings/reviewer")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns the reviewer on or off as the signed-in lead, audited with the old and new value; it applies from the next reply."""
    before = enabled()
    if before != body.enabled:
        value = "1" if body.enabled else "0"
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (SETTING_KEY,)):
            db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key=?",
                       (value, user["username"], SETTING_KEY))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?, ?, ?)", (SETTING_KEY, value, user["username"]))
        db.audit(user["username"], "settings_changed", f"{SETTING_KEY}: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"AI reviewer switched {'on' if body.enabled else 'off'}")
    return _view()


# ------------------------------------------------------------------ the review
def _cut(text: str, limit: int) -> str:
    """Shortens text to the limit at a word boundary and adds an ellipsis, so a reason never ends mid-word."""
    if len(text) <= limit:
        return text
    return text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:.") + "…"


def _hold(reason: str, issues: list[str] | None = None) -> dict:
    """Builds a hold verdict (also what every failure turns into)."""
    return {"verdict": "hold", "reason": _cut(reason, MAX_REASON), "issues": issues or []}


def parse(raw: str) -> dict:
    """Validates the reviewer's answer and returns it; anything unusable becomes a hold. A "send" that lists issues is also a hold."""
    try:
        data = json.loads(_FENCE.sub("", (raw or "").strip()))
    except ValueError:
        return _hold("the reviewer's answer could not be read")
    if not isinstance(data, dict) or data.get("verdict") not in ("send", "hold"):
        return _hold("the reviewer gave an unknown verdict")
    reason = data.get("reason")
    issues = data.get("issues", [])
    if not isinstance(reason, str) or not reason.strip() or not isinstance(issues, list) or not all(isinstance(i, str) for i in issues):
        return _hold("the reviewer's answer was incomplete")
    reason = _cut(redaction.redact_pii(reason).strip(), MAX_REASON)
    issues = [redaction.redact_pii(i).strip()[:MAX_REASON] for i in issues][:6]
    if data["verdict"] == "send" and issues:
        return _hold(reason, issues)
    return {"verdict": data["verdict"], "reason": reason, "issues": issues}


def strip_fixed(draft: str) -> str:
    """Removes the fixed system lines (the standard footer and the AI note) from a reply, so the reviewer judges only what the AI wrote."""
    for line in FIXED_LINES:
        draft = draft.replace(line, "")
    return draft.strip()


def review(ticket: dict, draft: str, snippets: list[dict], photo: bool = False) -> dict:
    """Asks the independent reviewer whether the draft is safe to send; never raises, any failure is a hold.
    It sees only the masked customer message, the draft and the snippets, never the triage analysis.
    A reply to a customer photo uses the photo-aware prompts; every other reply keeps the original ones."""
    try:
        question = f"{ticket['subject']}\n{ticket['body']}"
        shown = [{"title": d["title"], "content": ask_docs.excerpt(d["content"], question)} for d in snippets]
        name = "reviewer_photo" if photo else "reviewer"
        system, sv = render(f"{name}_system")
        user, uv = render(f"{name}_user", ticket=untrusted.wrap("ticket", redaction.redact_pii(question)),
                          draft=untrusted.wrap("draft_reply", strip_fixed(draft)), sources=untrusted.wrap_sources(shown))
        resp = claude.create("reviewer", system=system, messages=[{"role": "user", "content": user}], timeout=config.REVIEWER_TIMEOUT_S,
                            max_retries=config.REVIEWER_MAX_RETRIES)
        raw = "".join(b.text for b in resp.content if b.type == "text")
        return {**parse(raw), "prompts": f"{name}_system:{sv},{name}_user:{uv}"}
    except Exception as e:  # noqa: BLE001  (fail closed)
        log.warning("reviewer failed: %s: %s", type(e).__name__, e)
        try:
            why = translate(e).detail
        except Exception:  # noqa: BLE001
            why = type(e).__name__
        return _hold(f"the reviewer could not check this reply ({why})")


def _person(tid: int) -> str:
    """Names who the ticket is with, for the staff step."""
    rows = db.query("SELECT u.display_name FROM tickets t JOIN users u ON u.id=t.assigned_to WHERE t.id=?", (tid,))
    return rows[0]["display_name"] if rows else "the ops lead"


def snippets_for(docs: list[dict], sources: list[dict]) -> list[dict]:
    """Picks what the reviewer sees as sources: the cited documents plus any looked-up record, or all documents when none was cited.
    A looked-up record (the customer's order) has no id and is always a source."""
    cited = {s["id"] for s in sources}
    return [d for d in docs if d.get("id") is None or d.get("id") in cited] or docs


def holds(tid: int, ticket: dict, docs: list[dict], text: str, sources: list[dict], checks: list[dict], blocked) -> bool:
    """Reviews a finished AI reply for the auto-reply hook; True means it was held and the ticket is already with a person.
    On approval it records a passed check and a step and returns False, so the reply continues as before."""
    verdict = review(ticket, text, snippets_for(docs, sources))
    models = json.dumps({"ticket_id": tid, "model": config.REVIEWER_MODEL, "prompts": verdict.get("prompts"), "verdict": verdict["verdict"],
                         "issues": verdict["issues"]})
    if verdict["verdict"] == "send":
        say = f"Reviewer agent: approved – {verdict['reason'].rstrip('.')}"
        db.audit(ACTOR, "reviewer_approved", models, ticket_id=tid, outcome=say)
        checks.append({"key": "reviewer", "passed": True, "text": say})
        return False
    reason = f"Held by reviewer: {verdict['reason'].rstrip('.')}"
    rid = db.execute("INSERT replies (ticket_id, draft, sources, ai_original_draft) VALUES (?,?,?,?)", (tid, text, json.dumps([s["id"] for s in sources]), text))
    db.execute("UPDATE tickets SET status='drafted', auto_draft_state='drafted', auto_draft_reply_id=?, auto_draft_reason=NULL, "
               "auto_draft_at=SYSUTCDATETIME() WHERE id=?", (rid, tid))
    say = f"Reviewer agent: held – {verdict['reason'].rstrip('.')}. Sent to {_person(tid)} with the draft."
    db.audit(ACTOR, "reviewer_held", models, ticket_id=tid, outcome=say)
    checks.append({"key": "reviewer", "passed": False, "text": reason})
    blocked(tid, checks, reason, True)
    return True
