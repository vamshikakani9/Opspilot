"""BR-24: decides whether a new, plain-question ticket may get an AI reply, and writes and checks that reply.

Step 2 only decides and records. Nothing here holds, queues, delivers or sends anything, and the AI has no tool for it.
Each ticket is decided once (an atomic claim on tickets.auto_reply_state), so it can never be considered twice.
Cheap checks run first and are all listed in words; the paid steps run only when every cheap check passed."""
import json
import re

from llm import client as claude
from llm.errors import translate
from security import redaction, untrusted

from . import ask_docs, config, cost_cap, db, search, topics
from .prompts import render

ACTOR = "auto_reply"
OFF_REASON = "Not sent automatically: auto-reply is switched off"
_CITATION = re.compile(r"\s*\[\d+\]")
_DASHES = re.compile(r"[\u2012\u2013\u2014\u2212]")
_MONTH = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
# Commitments are always blocked. A time frame ("within 3-5 working days") is allowed only when a cited document says the same.
_PROMISES = [
    (re.compile(r"\bwe(?:'ll| will| shall)\b|\bi(?:'ll| will)\b", re.I), "makes a promise (\"we will\")"),
    (re.compile(r"\bguarantee[sd]?\b", re.I), "gives a guarantee"),
    (re.compile(r"\bpromis(?:e|es|ed|ing)\b", re.I), "makes a promise"),
    (re.compile(r"\bby (?:tomorrow|tonight)\b", re.I), "gives a deadline (\"by tomorrow\")"),
    (re.compile(rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b\d{{1,2}}[/.]\d{{1,2}}[/.]\d{{2,4}}\b|\b\d{{1,2}}/\d{{1,2}}\b"
                rf"|\b{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}\b", re.I), "names a calendar date"),
]
# A [PRICE]-style gap left in a help article: a reply that copies one would show it to the customer, so it is blocked.
_PLACEHOLDER = re.compile(r"\[[A-Z][A-Z0-9 ]{0,30}\]")
_TIMEFRAME = re.compile(r"\bwithin\s+\d+(?:\s*-\s*\d+)?\s+(?:calendar\s+|working\s+|business\s+)?(?:minutes?|hours?|days?|weeks?)\b", re.I)


# ------------------------------------------------------------------ settings and the claim
def is_enabled() -> bool:
    """Reads the lead's on/off switch (off unless the row says 1, also when the row is missing)."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key='auto_reply_enabled'")
    return bool(rows) and rows[0]["setting_value"].strip() == "1"


def _norm(text: str) -> str:
    """Lower-cases text and unifies dashes and spaces so a time frame can be compared with a document's wording."""
    return " ".join(_DASHES.sub("-", text).lower().replace(" - ", "-").split())


def _claim(tid: int) -> bool:
    """Marks the ticket as being decided; False when it was decided before (or is being decided now).
    The single UPDATE is the lock: only one caller can move the state from NULL."""
    return bool(db.query("UPDATE tickets SET auto_reply_state='checking', auto_reply_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                         "WHERE id=? AND auto_reply_state IS NULL", (tid,)))


def _finish(tid: int, state: str, reason: str | None, checks: list[dict], **fields) -> None:
    """Stores the outcome on the ticket: state, reason, the check list and, when eligible, the reply details."""
    cols = {"auto_reply_state": state, "auto_reply_reason": reason, "auto_reply_checks": json.dumps(checks), **fields}
    sets = ", ".join(f"{k}=?" for k in cols)
    db.execute(f"UPDATE tickets SET {sets}, auto_reply_at=SYSUTCDATETIME() WHERE id=?", (*cols.values(), tid))


# ------------------------------------------------------------------ the cheap checks
def _check(key: str, passed: bool, ok: str, fail: str) -> dict:
    """Builds one check row: its key, whether it passed, and the sentence ops sees."""
    return {"key": key, "passed": passed, "text": ok if passed else fail}


def run_checks(t: dict) -> list[dict]:
    """Runs every check that needs no AI and no cost, in order, and returns all of them (a failure does not hide the rest).
    The injection hint can only block: no hint proves nothing, and nothing here ever allows a send by itself."""
    text = f"{t['subject']}\n{t['body']}"
    intent_ok = t["intent"] == "informational" and (t["intent_confidence"] or 0) >= config.AUTO_REPLY_THRESHOLD
    if t["intent"] != "informational":
        intent_fail = "Not sent automatically: the AI did not read it as a plain question"
    else:
        intent_fail = (f"Not sent automatically: the AI was not sure enough it is only a question "
                       f"({(t['intent_confidence'] or 0):.2f}, {config.AUTO_REPLY_THRESHOLD:.2f} needed)")
    flags = untrusted.scan(text)
    phrase = topics.blocked_phrase(text)
    files = db.query("SELECT COUNT(*) AS n FROM ticket_attachments WHERE ticket_id=?", (t["id"],))[0]["n"]
    today = _customer_count_today(t)
    return [
        _check("portal", t["created_via"] == "portal", "Raised by the customer in the portal",
               "Not sent automatically: the ticket was not raised by the customer in the portal"),
        _check("intent", intent_ok, "Read as a plain question", intent_fail),
        _check("english", t["is_english"] is True, "Written in English", "Not sent automatically: not in English"),
        _check("priority", t["priority"] not in ("high", "urgent"), "Priority is not high", f"Not sent automatically: {t['priority']} priority"),
        _check("sentiment", t["sentiment"] != "negative", "The customer does not sound upset", "Not sent automatically: customer sounds upset"),
        _check("category", t["category"] not in ("billing", "account"), "Not a billing or account ticket",
               f"Not sent automatically: {t['category']} tickets are always handled by a person"),
        _check("attachments", files == 0, "No attachments", "Not sent automatically: the ticket has attachments"),
        _check("injection", not flags and t["injection_suspected"] is False, "No signs of instructions aimed at the AI",
               "Not sent automatically: the text looks like it is trying to instruct the AI"),
        _check("topic", phrase is None, "No blocked topic", f"Not sent automatically: it mentions a blocked topic (\"{(phrase or '').strip()}\")"),
        _check("limit", today < config.AUTO_REPLY_PER_CUSTOMER_PER_DAY, "Under the customer's daily limit",
               f"Not sent automatically: this customer already has {today} automatic replies today"),
    ]


def _customer_count_today(t: dict) -> int:
    """Counts this customer's automatic replies today (UTC) that are eligible, held or sent, by account or else by email."""
    who, param = ("customer_user_id = ?", t["customer_user_id"]) if t["customer_user_id"] else ("customer_email = ?", t["customer_email"])
    return db.query(f"SELECT COUNT(*) AS n FROM tickets WHERE {who} AND id <> ? AND auto_reply_state IN ('eligible','held','sent') "
                    "AND auto_reply_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (param, t["id"]))[0]["n"]


# ------------------------------------------------------------------ the reply
def write_reply(t: dict, docs: list[dict]) -> tuple[str, str]:
    """Asks the AI for a reply from the numbered documents only and returns (raw text, prompt versions).
    Ticket text is masked and wrapped as data; the customer's email is never sent."""
    shown = [{"title": d["title"], "content": ask_docs.excerpt(d["content"], f"{t['subject']} {t['body']}")} for d in docs]
    ticket = untrusted.wrap("ticket", redaction.redact_pii(f"{t['subject']}\n{t['body']}"))
    system, sv = render("auto_reply_system")
    user, uv = render("auto_reply_user", ticket=ticket, documents=untrusted.wrap_sources(shown))
    resp = claude.create("auto_reply", system=system, messages=[{"role": "user", "content": user}])
    raw = "".join(b.text for b in resp.content if b.type == "text")
    return raw, f"auto_reply_system:{sv},auto_reply_user:{uv}"


def check_reply(raw: str, docs: list[dict], customer_email: str) -> tuple[str | None, list[int], str | None]:
    """Checks the AI's reply and returns (customer text, cited document numbers, blocked reason).
    On success the text has no citation markers and ends with the footer; on failure the text is None."""
    answer, cited, found = ask_docs.check_answer(raw, len(docs))
    if not found:
        return None, [], "the documents did not fully answer the question"
    if not cited:
        return None, [], "the reply cites no document"
    reason = _reply_problem(answer, [docs[n - 1]["content"] for n in cited], customer_email)
    if reason:
        return None, cited, reason
    plain = _CITATION.sub("", answer).strip()
    return f"{plain}\n\n{config.AUTO_REPLY_FOOTER}", cited, None


def _reply_problem(answer: str, cited_texts: list[str], customer_email: str) -> str | None:
    """Returns why a reply may not go out, or None: blocked topic, promise, time frame no cited document gives, own email, masked data, length."""
    answer = answer.replace("\u2019", "'")  # curly apostrophes must not hide "we'll" from the patterns
    phrase = topics.blocked_phrase(answer)
    if phrase:
        return f"the reply mentions a blocked topic (\"{phrase.strip()}\")"
    for pattern, what in _PROMISES:
        if pattern.search(answer):
            return f"the reply {what}"
    sources = _norm(" ".join(cited_texts))
    for m in _TIMEFRAME.finditer(answer):
        if _norm(m.group(0)) not in sources:
            return f"the reply gives a time frame (\"{m.group(0)}\") that no cited document states"
    if _PLACEHOLDER.search(answer):
        return f"the reply contains an unfilled placeholder (\"{_PLACEHOLDER.search(answer).group(0)}\")"
    if customer_email and customer_email.lower() in answer.lower():
        return "the reply contains the customer's email address"
    if redaction.redact_pii(answer) != answer:
        return "the reply contains a card number, secret or other personal data"
    if len(answer) > config.AUTO_REPLY_MAX_CHARS:
        return "the reply is too long"
    return None


# ------------------------------------------------------------------ the decision
def _blocked(tid: int, checks: list[dict], reason: str, audited: bool, confidence=None) -> None:
    """Records a blocked decision on the ticket, and in the audit log when the switch was on."""
    _finish(tid, "blocked", reason[:400], checks)
    if audited:
        db.audit(ACTOR, "auto_reply_blocked", f"ticket={tid} confidence={confidence}", ticket_id=tid, outcome=reason)


def consider(tid: int, followup: dict | None = None) -> None:
    """Decides once whether a freshly analysed ticket is eligible for an automatic reply, and stores the outcome. Never raises.
    With the switch off it stores the state and reason only (no audit row, no other check); nothing is ever sent from here.
    `followup` ({"note", "earlier"}) is the one AI follow-up after a reopen: the checks and the reply use the customer's note, with the earlier reply as context."""
    try:
        if not is_enabled():
            db.execute("UPDATE tickets SET auto_reply_state='blocked', auto_reply_reason=?, auto_reply_checks=?, auto_reply_at=SYSUTCDATETIME() "
                       "WHERE id=? AND auto_reply_state IS NULL", (OFF_REASON, json.dumps([_check("switch", False, "", OFF_REASON)]), tid))
            return
        if not _claim(tid):
            return
    except Exception:  # noqa: BLE001  (a database failure here must not affect the ticket)
        return
    checks: list[dict] = [_check("switch", True, "Auto-reply is switched on", "")]
    try:
        t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
        note_ticket = {**t, "body": followup["note"] or ""} if followup else t
        checks += run_checks(note_ticket)
        failed = next((c for c in checks if not c["passed"]), None)
        if failed:
            return _blocked(tid, checks, failed["text"], True, t["intent_confidence"])
        if cost_cap.reached():
            checks.append(_check("cost_cap", False, "", "Not sent automatically: the daily automatic cost cap is reached"))
            return _blocked(tid, checks, checks[-1]["text"], True, t["intent_confidence"])
        checks.append(_check("cost_cap", True, "Under the daily cost cap", ""))
        docs = search.search(f"{t['subject']} {note_ticket['body']}", limit=ask_docs.MAX_DOCS)
        if not docs:
            checks.append(_check("documents", False, "", "Not sent automatically: no document matches the question"))
            return _blocked(tid, checks, checks[-1]["text"], True, t["intent_confidence"])
        checks.append(_check("documents", True, f"{len(docs)} matching documents found", ""))
        if followup:   # the AI answers the note, and sees the original question and the reply the customer already got as context
            note_ticket["body"] = (f"{followup['note']}\n\nThe customer's original question was: {t['body']}\n"
                                   f"The reply they already received: {followup['earlier']}")
        raw, prompts = write_reply(note_ticket, docs)
        text, cited, problem = check_reply(raw, docs, t["customer_email"])
        if problem:
            checks.append(_check("reply", False, "", f"Not sent automatically: {problem}"))
            return _blocked(tid, checks, checks[-1]["text"], True, t["intent_confidence"])
        checks.append(_check("reply", True, "The reply is built from the documents and passed its checks", ""))
        sources = [{"id": docs[n - 1]["id"], "title": docs[n - 1]["title"]} for n in cited]
        _finish(tid, "eligible", None, checks, auto_reply_text=text, auto_reply_sources=json.dumps(sources),
                auto_reply_confidence=t["intent_confidence"], auto_reply_model=config.MODEL, auto_reply_prompt=prompts)
        db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "documents": [s["id"] for s in sources],
                 "confidence": t["intent_confidence"], "model": config.MODEL, "prompts": prompts}), ticket_id=tid,
                 outcome="Eligible: every check passed and the reply is built from the documents (not sent)")
    except Exception as e:  # noqa: BLE001
        try:
            _blocked(tid, checks, f"Not sent automatically: the AI reply could not be written ({translate(e).detail})"[:400], True)
        except Exception:  # noqa: BLE001
            pass  # the database itself is down: the claim goes stale and recover_interrupted closes it at the next start


def recover_interrupted() -> int:
    """Closes decisions left in 'checking' for over 10 minutes (the server stopped mid-decision) as blocked, with an audit row each.
    Returns how many were closed; runs at startup and never raises."""
    try:
        rows = db.query("UPDATE tickets SET auto_reply_state='blocked', auto_reply_reason=?, auto_reply_at=SYSUTCDATETIME() OUTPUT inserted.id AS id "
                        "WHERE auto_reply_state='checking' AND auto_reply_at < DATEADD(MINUTE, ?, SYSUTCDATETIME())",
                        ("Not sent automatically: the check was interrupted", -config.AUTO_REPLY_CHECKING_STALE_MINUTES))
        for r in rows:
            db.audit(ACTOR, "auto_reply_blocked", f"ticket={r['id']}", ticket_id=r["id"], outcome="Not sent automatically: the check was interrupted")
        return len(rows)
    except Exception:  # noqa: BLE001
        return 0
