"""BR-24: decides whether a new, plain-question ticket may get an AI reply, and writes and checks that reply.

Step 2 only decides and records. Nothing here holds, queues, delivers or sends anything, and the AI has no tool for it.
Each ticket is decided once (an atomic claim on tickets.auto_reply_state), so it can never be considered twice.
Cheap checks run first and are all listed in words; the paid steps run only when every cheap check passed."""
import json
import logging
import re

from llm import client as claude
from llm.errors import translate
from security import redaction, untrusted
from usage_tracking import usage_context

from . import (
    address_actions,
    address_reply,
    ask_docs,
    billing_info,
    config,
    cost_cap,
    db,
    invoice_actions,
    invoice_reply,
    lumo,
    order_reply,
    password_reply,
    plan_actions,
    plan_reply,
    search,
    topics,
    warranty_reply,
)
from .prompts import render

log = logging.getLogger("opspilot")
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


def run_checks(t: dict, today: int | None = None, cap: int | None = None) -> list[dict]:
    """Runs every check that needs no AI and no cost, in order, and returns all of them (a failure does not hide the rest).
    The injection hint can only block: no hint proves nothing, and nothing here ever allows a send by itself.
    `today` and `cap` let another channel (live chat) bring its own daily count and limit; by default the ticket limit applies."""
    text = f"{t['subject']}\n{t['body']}"
    order_q = order_reply.applies(t)   # an order status question: read-only, answered from the customer's own order
    reset_q = password_reply.applies(t)   # a password reset request: answered with a fixed message, never by the AI
    plan_q = plan_reply.applies(t)   # a request to pause or cancel the plan: answered with a fixed message that points to the confirm button
    address_q = address_reply.applies(t)   # a request to change an order's delivery address: a fixed message; the customer types it on Lumo
    invoice_q = invoice_reply.applies(t)   # a request to resend an invoice: a fixed message; the customer confirms on Lumo
    warranty_q = warranty_reply.applies(t)   # a warranty question: a fixed reply built from the customer's own orders; read-only
    special = order_q or reset_q or plan_q or address_q or invoice_q or warranty_q
    fixed = reset_q or plan_q or address_q or invoice_q or warranty_q   # fixed replies (no AI) never count toward the daily limit of AI-written replies
    bill = not special and billing_info.applies(t, is_action(t))   # BR-29: a general billing or account question, only with the lead's switch on
    need = config.BILLING_INFO_THRESHOLD if bill else config.AUTO_REPLY_THRESHOLD
    intent_ok = (special or t["intent"] == "informational") and (t["intent_confidence"] or 0) >= need
    if order_reply.intent(t) and not order_q:
        intent_fail = "Not sent automatically: the order status reply is switched off"
    elif password_reply.intent(t) and not reset_q:
        intent_fail = "Not sent automatically: the password reset reply is switched off"
    elif plan_reply.intent(t) and not plan_q:
        intent_fail = "Not sent automatically: the plan change proposal is switched off"
    elif address_reply.intent(t) and not address_q:
        intent_fail = "Not sent automatically: the address change proposal is switched off"
    elif invoice_reply.intent(t) and not invoice_q:
        intent_fail = "Not sent automatically: the invoice resend proposal is switched off"
    elif not special and t["intent"] != "informational":
        intent_fail = "Not sent automatically: the AI did not read it as a plain question"
    else:
        kind = ("an order status question" if order_q else "a password reset request" if reset_q
                else "a plan change request" if plan_q else "an address change request" if address_q else "an invoice request" if invoice_q
                else "a warranty question" if warranty_q else "only a question")
        intent_fail = (f"Not sent automatically: the AI was not sure enough it is {kind} "
                       f"({(t['intent_confidence'] or 0):.2f}, {need:.2f} needed)")
    flags = untrusted.scan(text)
    phrase = topics.blocked_phrase(text, password_reply.ALLOWED_PHRASES if reset_q else plan_reply.ALLOWED_PHRASES if plan_q
                                   else billing_info.ALLOWED_PHRASES if bill else ())
    bill_ok, bill_text = billing_info.category_check(t, text) if bill else (False, "")
    files = db.query("SELECT COUNT(*) AS n FROM ticket_attachments WHERE ticket_id=?", (t["id"],))[0]["n"]
    today = _customer_count_today(t) if today is None else today
    cap = config.AUTO_REPLY_PER_CUSTOMER_PER_DAY if cap is None else cap
    return [
        _check("portal", t["created_via"] == "portal", "Raised by the customer in the portal",
               "Not sent automatically: the ticket was not raised by the customer in the portal"),
        _check("intent", intent_ok, "Read as an order status question" if order_q else "Read as a password reset request" if reset_q
               else "Read as a plan change request" if plan_q
               else "Read as an address change request" if address_q
               else "Read as an invoice resend request" if invoice_q else "Read as a plain question", intent_fail),
        _check("english", t["is_english"] is True, "Written in English", "Not sent automatically: not in English"),
        _check("priority", t["priority"] not in ("high", "urgent"), "Priority is not high", f"Not sent automatically: {t['priority']} priority"),
        _check("sentiment", t["sentiment"] != "negative", "The customer does not sound upset", "Not sent automatically: customer sounds upset"),
        _check("category", special or bill_ok or t["category"] not in ("billing", "account"),
               "An order, password, plan, address or invoice question (its category is allowed)" if special else bill_text if bill else "Not a billing or account ticket",
               f"Not sent automatically: {bill_text}" if bill else f"Not sent automatically: {t['category']} tickets are always handled by a person"),
        _check("attachments", files == 0, "No attachments", "Not sent automatically: the ticket has attachments"),
        _check("injection", not flags and t["injection_suspected"] is False, "No signs of instructions aimed at the AI",
               "Not sent automatically: the text looks like it is trying to instruct the AI"),
        _check("topic", phrase is None, "No blocked topic", f"Not sent automatically: it mentions a blocked topic (\"{(phrase or '').strip()}\")"),
        _check("limit", fixed or today < cap,
               "Fixed action replies have their own limits" if fixed else "Under the customer's daily limit",
               f"Not sent automatically: this customer already has {today} automatic replies today"),
    ]


def is_action(t: dict) -> bool:
    """Tells whether a ticket (or a note) asks for something Lumo does for the customer: an order lookup, password reset, plan, address or invoice change,
    or a warranty lookup (only while its switch is on: with it off such a message is handled exactly as before)."""
    return any(m.intent(t) for m in (order_reply, password_reply, plan_reply, address_reply, invoice_reply)) or warranty_reply.applies(t)


def _customer_count_today(t: dict) -> int:
    """Counts this customer's AI-written automatic replies today (UTC) that are eligible, held or sent, by account or else by email. Fixed action replies are not counted."""
    who, param = ("customer_user_id = ?", t["customer_user_id"]) if t["customer_user_id"] else ("customer_email = ?", t["customer_email"])
    return db.query(f"SELECT COUNT(*) AS n FROM tickets WHERE {who} AND id <> ? AND auto_reply_state IN ('eligible','held','sent') "
                    "AND ISNULL(auto_reply_prompt, '') NOT LIKE 'fixed:%' AND auto_reply_at >= CAST(CAST(SYSUTCDATETIME() AS DATE) AS DATETIME2)", (param, t["id"]))[0]["n"]


# ------------------------------------------------------------------ the reply
def write_reply(t: dict, docs: list[dict], system_name: str = "auto_reply_system") -> tuple[str, str]:
    """Asks the AI for a reply from the numbered documents only and returns (raw text, prompt versions).
    Ticket text is masked and wrapped as data; the customer's email is never sent. Order replies use their own system prompt."""
    shown = [{"title": d["title"], "content": ask_docs.excerpt(d["content"], f"{t['subject']} {t['body']}")} for d in docs]
    ticket = untrusted.wrap("ticket", redaction.redact_pii(f"{t['subject']}\n{t['body']}"))
    system, sv = render(system_name)
    user, uv = render("auto_reply_user", ticket=ticket, documents=untrusted.wrap_sources(shown))
    resp = claude.create("auto_reply", system=system, messages=[{"role": "user", "content": user}])
    raw = "".join(b.text for b in resp.content if b.type == "text")
    return raw, f"{system_name}:{sv},auto_reply_user:{uv}"


def check_reply(raw: str, docs: list[dict], customer_email: str, order: dict | None = None) -> tuple[str | None, list[int], str | None]:
    """Checks the AI's reply and returns (customer text, cited document numbers, blocked reason).
    On success the text has no citation markers and ends with the footer; on failure the text is None.
    For an order reply the dates written in the order facts are allowed, and any other order number is refused."""
    answer, cited, found = ask_docs.check_answer(raw, len(docs))
    if not found:
        return None, [], "the documents did not fully answer the question"
    if not cited:
        return None, [], "the reply cites no document"
    reason = _reply_problem(answer, [docs[n - 1]["content"] for n in cited], customer_email, order)
    if reason:
        return None, cited, reason
    plain = _CITATION.sub("", answer).strip()
    return f"{plain}\n\n{config.AUTO_REPLY_FOOTER}", cited, None


def _reply_problem(answer: str, cited_texts: list[str], customer_email: str, order: dict | None = None) -> str | None:
    """Returns why a reply may not go out, or None: blocked topic, promise, time frame no cited document gives, own email, masked data, length.
    With an order, its own dates are removed before the promise patterns run (any other date still blocks) and another order's number blocks."""
    answer = answer.replace("\u2019", "'")  # curly apostrophes must not hide "we'll" from the patterns
    if order:
        other = [n for n in lumo.order_numbers_in(answer) if n != order["order_number"]]
        if other:
            return f"the reply mentions a different order ({other[0]})"
        for d in order_reply.allowed_dates(order):
            answer = answer.replace(d, "")
        if re.search(r"\b(?:will|should|shall)\b", answer, re.I):   # a prediction about the parcel is a promise: only the stored dates may be stated
            return "the reply makes a promise (\"will\" or \"should\")"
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
def evaluate_reply(t: dict, note_ticket: dict, checks: list[dict], followup: dict | None = None, context: str | None = None) -> tuple[dict | None, str | None]:
    """Runs the paid part of the decision for a plain question: cost cap, order lookup, document search, the AI's reply and its checks.
    Appends each check to `checks` and returns (parts, None), or (None, why it was blocked); it writes nothing. `context` (earlier chat turns) reaches only the write step."""
    if cost_cap.reached():
        checks.append(_check("cost_cap", False, "", "Not sent automatically: the daily automatic cost cap is reached"))
        return None, checks[-1]["text"]
    checks.append(_check("cost_cap", True, "Under the daily cost cap", ""))
    order = None
    if not followup and order_reply.applies(t):   # the one AI follow-up is only ever for a plain question, never an order lookup
        order_checks, order = order_reply.lookup(t)
        checks += order_checks
        if order is None:
            return None, next(c for c in order_checks if not c["passed"])["text"]
    docs = search.search(f"{t['subject']} {note_ticket['body']}", limit=ask_docs.MAX_DOCS - (1 if order else 0))
    if order:
        docs = [order_reply.facts_document(order), *docs]   # source 1 is always the customer's own order
    if not docs:
        checks.append(_check("documents", False, "", "Not sent automatically: no document matches the question"))
        return None, checks[-1]["text"]
    checks.append(_check("documents", True, f"{len(docs)} matching {'sources' if order else 'documents'} found", ""))
    if followup:   # the AI answers the note, and sees the original question and the reply the customer already got as context
        note_ticket["body"] = (f"{followup['note']}\n\nThe customer's original question was: {t['body']}\n"
                               f"The reply they already received: {followup['earlier']}")
    if context:   # live chat: the earlier turns are given to the write step only, after the search and every check on the latest message
        note_ticket["body"] = f"{context}\n\nThe customer's latest message: {note_ticket['body']}"
    raw, prompts = write_reply(note_ticket, docs, "auto_reply_order_system" if order else "auto_reply_system")
    text, cited, problem = check_reply(raw, docs, t["customer_email"], order)
    if problem:
        checks.append(_check("reply", False, "", f"Not sent automatically: {problem}"))
        return None, checks[-1]["text"]
    checks.append(_check("reply", True, "The reply is built from the order details and the documents and passed its checks" if order else "The reply is built from the documents and passed its checks", ""))
    sources = [{"id": docs[n - 1]["id"], "title": docs[n - 1]["title"]} for n in cited if docs[n - 1]["id"] is not None]
    return {"docs": docs, "text": text, "sources": sources, "prompts": prompts, "order": order}, None


def _blocked(tid: int, checks: list[dict], reason: str, audited: bool, confidence=None) -> None:
    """Records a blocked decision on the ticket, and in the audit log when the switch was on."""
    _finish(tid, "blocked", reason[:400], checks)
    if audited:
        db.audit(ACTOR, "auto_reply_blocked", f"ticket={tid} confidence={confidence}", ticket_id=tid, outcome=reason)


@usage_context.for_ticket("tid")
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
        if password_reply.applies(t):   # no AI call and no cost: the fixed message that points to the Forgot password page
            checks.append(_check("reply", True, "The reply is a fixed message pointing to Forgot password (the AI wrote none of it)", ""))
            _finish(tid, "eligible", None, checks, auto_reply_text=password_reply.text(), auto_reply_sources="[]",
                    auto_reply_confidence=t["intent_confidence"], auto_reply_model=None, auto_reply_prompt="fixed:password_reset_reply")
            db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed_reply": "password_reset", "confidence": t["intent_confidence"]}),
                     ticket_id=tid, outcome="Eligible: a fixed password reset message (not sent; no email is triggered)")
            return
        if plan_reply.applies(t):   # no AI call and no cost: a fixed message; the offer is recorded and only the customer can act on it
            plan_checks, plan = plan_reply.lookup(t)
            checks += plan_checks
            if plan is None:
                return _blocked(tid, checks, next(c for c in plan_checks if not c["passed"])["text"], True, t["intent_confidence"])
            checks.append(_check("reply", True, "The reply is a fixed message pointing to the plan buttons (the AI wrote none of it)", ""))
            aid = plan_actions.propose(tid, t["customer_user_id"], plan, plan_actions.highlight(f"{t['subject']} {t['body']}"))
            _finish(tid, "eligible", None, checks, auto_reply_text=plan_reply.text(plan), auto_reply_sources="[]",
                    auto_reply_confidence=t["intent_confidence"], auto_reply_model=None, auto_reply_prompt="fixed:plan_change_reply")
            db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed_reply": "plan_change", "action": aid, "confidence": t["intent_confidence"]}),
                     ticket_id=tid, outcome="Eligible: a fixed plan change message (not sent; only the customer can confirm the change)")
            return
        if address_reply.applies(t):   # no AI call and no cost: a fixed message; the offer holds only the order number, never an address
            address_checks, address_order = address_reply.lookup(t)
            checks += address_checks
            if address_order is None:
                return _blocked(tid, checks, next(c for c in address_checks if not c["passed"])["text"], True, t["intent_confidence"])
            checks.append(_check("reply", True, "The reply is a fixed message pointing to the address form (the AI wrote none of it)", ""))
            aid = address_actions.propose(tid, t["customer_user_id"], address_order["order_number"])
            _finish(tid, "eligible", None, checks, auto_reply_text=address_reply.text(address_order), auto_reply_sources="[]",
                    auto_reply_confidence=t["intent_confidence"], auto_reply_model=None, auto_reply_prompt="fixed:address_change_reply")
            db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed_reply": "address_change", "action": aid, "confidence": t["intent_confidence"]}),
                     ticket_id=tid, outcome="Eligible: a fixed address change message (not sent; only the customer can change the address)")
            return
        if invoice_reply.applies(t):   # no AI call and no cost: a fixed message; the offer holds only the invoice number
            invoice_checks, invoice = invoice_reply.lookup(t)
            checks += invoice_checks
            if invoice is None:
                return _blocked(tid, checks, next(c for c in invoice_checks if not c["passed"])["text"], True, t["intent_confidence"])
            checks.append(_check("reply", True, "The reply is a fixed message pointing to the send button (the AI wrote none of it)", ""))
            aid = invoice_actions.propose(tid, t["customer_user_id"], invoice["invoice_number"])
            _finish(tid, "eligible", None, checks, auto_reply_text=invoice_reply.text(invoice), auto_reply_sources="[]",
                    auto_reply_confidence=t["intent_confidence"], auto_reply_model=None, auto_reply_prompt="fixed:invoice_resend_reply")
            db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed_reply": "invoice_resend", "action": aid, "confidence": t["intent_confidence"]}),
                     ticket_id=tid, outcome="Eligible: a fixed invoice message (not sent; only the customer can ask for the copy)")
            return
        if warranty_reply.applies(t):   # no AI call and no cost: a fixed reply from the customer's own orders; every date is computed in code
            warranty_checks, warranty = warranty_reply.lookup(t)
            checks += warranty_checks
            if warranty is None:
                return _blocked(tid, checks, next(c for c in warranty_checks if not c["passed"])["text"], True, t["intent_confidence"])
            checks.append(_check("reply", True, "The reply is a fixed message built from the customer's own orders (the AI wrote none of it)", ""))
            _finish(tid, "eligible", None, checks, auto_reply_text=warranty_reply.text(warranty), auto_reply_sources="[]",
                    auto_reply_confidence=t["intent_confidence"], auto_reply_model=None, auto_reply_prompt="fixed:warranty_lookup_reply")
            db.audit(ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed_reply": "warranty_lookup", "orders": warranty["orders"], "confidence": t["intent_confidence"]}),
                     ticket_id=tid, outcome="Eligible: a fixed warranty message from the customer's own orders (not sent; nothing is changed)")
            return
        reply, why = evaluate_reply(t, note_ticket, checks, followup)
        if reply is None:
            return _blocked(tid, checks, why, True, t["intent_confidence"])
        docs, text, sources, prompts, order = reply["docs"], reply["text"], reply["sources"], reply["prompts"], reply["order"]
        billing = t["category"] in billing_info.CATEGORIES and order is None   # BR-29: a billing/account reply that got here passed the switch; the reviewer is always on for it
        if _reviewer_holds(tid, note_ticket, docs, text, sources, checks, forced=billing):   # reviewer agent hook: a held reply is already with a person
            return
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


def _reviewer_holds(tid: int, ticket: dict, docs: list[dict], text: str, sources: list[dict], checks: list[dict], forced: bool = False) -> bool:
    """Runs the reviewer agent on a finished AI reply; True means it was held for a person, and with the switch off it does nothing.
    `forced` (general billing/account replies) runs it whatever the switch says, and a reviewer that cannot load or crashes holds the reply."""
    try:
        from . import reviewer_agent  # imported here so a broken plug-in can never affect the flow with the switch off
        if forced and not reviewer_agent.enabled():
            log.info("reviewer forced on for ticket %s: general billing/account reply", tid)
            checks.append(_check("reviewer_forced", True, "The reviewer is always on for billing and account replies, so it checked this one", ""))
        elif not reviewer_agent.enabled():
            return False
        return reviewer_agent.holds(tid, ticket, docs, text, sources, checks, _blocked)
    except Exception as e:  # noqa: BLE001
        try:
            if not forced and db.query("SELECT 1 AS x FROM app_settings WHERE setting_key='reviewer_enabled' AND setting_value='0'"):
                return False
            checks.append(_check("reviewer", False, "", "Held by reviewer: the reviewer could not check this reply"))
            _blocked(tid, checks, checks[-1]["text"], True)
            return True
        finally:
            log.warning("reviewer hook failed for ticket %s: %s: %s", tid, type(e).__name__, e)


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
