"""Live chat answer pipeline: reads one customer message and decides what the customer is shown, reusing the ticket auto-reply code.

Steps: (1) the AI classifies the message (no ticket, roster or assignment), (2) auto_reply.run_checks and evaluate_reply run the
same checks and the same reply writer as for a ticket, (3) the reviewer agent checks the reply, with the same switch rules.
Only an answer that passes everything is shown; anything else becomes one fixed neutral message and the offer to create a ticket.
Nothing here writes to the database or sends anything: it returns a result and the chat code stores it. Any error is a hand-over."""
import logging
import re

from llm import client as claude
from llm.errors import translate
from security import redaction, untrusted

from . import action_settings, agent, auto_reply, billing_info, config, db, reviewer_agent, warranty_reply
from .prompts import render

log = logging.getLogger("opspilot")
TOOL_NAME = "record_chat_classification"
FIELDS = ("category", "priority", "sentiment", "intent", "intent_confidence", "action_intent", "is_english", "injection_suspected")
ACCOUNT_ACTIONS = ("password_reset", "plan_change", "address_change", "invoice_resend")
# The one message for every reason the AI does not answer; the real reason stays with the team.
HANDOFF = "I can't help with that here. Tap Create a ticket and our team will take it from here."
ACCOUNT_POINTER = "You can do that yourself on your Account page. Nothing is changed from this chat."
CHAT_ACTOR = "live_chat"
AI_LABEL = "Answered by our AI assistant"
_VENDOR = re.compile(r"\b(?:claude|anthropic)\b", re.I)
MAX_TURNS = 3


def _tool() -> dict:
    """Builds the classification tool from the triage tool's own field definitions, so the two never drift apart."""
    props = agent.TRIAGE_TOOL["input_schema"]["properties"]
    return {"name": TOOL_NAME, "description": "Record how a live chat message from a customer should be treated.", "strict": True,
            "input_schema": {"additionalProperties": False, "type": "object", "properties": {k: props[k] for k in FIELDS}, "required": list(FIELDS)}}


CHAT_CLASSIFY_TOOL = _tool()


def classify(text: str, turns: list[dict]) -> tuple[dict | None, str]:
    """Asks the AI to classify the latest message and returns (fields, prompt version); fields is None for an unusable answer.
    The message and the last turns are masked and wrapped as data; one paid call, never retried."""
    history = "\n\n".join(f"Customer: {t['customer']}" + (f"\nAssistant: {t['ai']}" if t["ai"] else "") for t in turns)
    prompt, version = render("chat_classify", history=untrusted.wrap("chat_history", redaction.redact_pii(history)) if turns else "",
                             message=untrusted.wrap("message", redaction.redact_pii(text)))
    resp = claude.create("chat_classify", tools=[CHAT_CLASSIFY_TOOL], messages=[{"role": "user", "content": prompt}])
    result = next((b.input for b in resp.content if b.type == "tool_use" and b.name == TOOL_NAME), None)
    props = agent.TRIAGE_TOOL["input_schema"]["properties"]
    if not result or any(result.get(k) not in props[k]["enum"] for k in ("category", "priority", "sentiment")):
        return None, version
    intent, confidence, english, injection = agent.intent_fields(result)
    return {"category": result["category"], "priority": result["priority"], "sentiment": result["sentiment"], "intent": intent,
            "intent_confidence": confidence, "action_intent": agent.action_intent_field(result), "is_english": english,
            "injection_suspected": injection}, version


def _ticket_like(user: dict, text: str, c: dict) -> dict:
    """Shapes the message like the ticket row the auto-reply checks read: no id, no subject, the customer's own account."""
    rows = db.query("SELECT email FROM users WHERE id=?", (user["id"],))
    return {"id": None, "subject": "", "body": text, "customer_user_id": user["id"], "customer_email": (rows[0]["email"] if rows else None) or "",
            "created_via": "portal", **c}


def _context(turns: list[dict]) -> str:
    """Writes the earlier answered turns as plain text for the write step; a turn whose customer text looks like an injection is left out."""
    kept = [t for t in turns if t["ai"] and not untrusted.scan(t["customer"])]
    return "Earlier in this chat:\n" + "\n".join(f"Customer: {t['customer']}\nAssistant: {t['ai']}" for t in kept) if kept else ""


def _result(kind: str, body: str, outcome: str, detail: dict, sources=None, held=None) -> dict:
    """Builds the result the chat code stores: what the customer sees, and the staff-only outcome, sources, held draft and audit detail."""
    return {"kind": kind, "body": body, "outcome": outcome, "sources": sources, "held_draft": held, "detail": detail}


def _handoff(reason: str, detail: dict | None = None, sources=None, held=None) -> dict:
    """Builds the hand-over result: the fixed message for the customer and the real reason for the team only."""
    return _result("handoff", HANDOFF, f"handoff: {reason}", {"reason": reason, **(detail or {})}, sources, held)


def _warranty(user: dict, text: str, info: dict) -> dict:
    """Answers a warranty question from the signed-in customer's own orders with the fixed reply; no order or any unusual case is a hand-over."""
    rows, result, why = warranty_reply.evaluate(user["id"], text, CHAT_ACTOR)
    if result is None:
        if why == "no order":
            return _result("handoff", warranty_reply.NO_ORDER_CHAT, f"handoff: {rows[0]['text']}", {**info, "reason": rows[0]["text"], "action": "warranty_lookup"})
        return _handoff(rows[-1]["text"], {**info, "action": "warranty_lookup"})
    return _result("pointer", result["body"], f"warranty_lookup: {len(result['orders'])} order(s)" + (", mentions damage" if result["damage"] else ""),
                   {**info, "action": "warranty_lookup", "orders": result["orders"]})


def answer(user: dict, text: str, turns: list[dict], answers_today: int) -> dict:
    """Takes one message through the AI auto-reply master switch (off means a hand-over, no AI call), classify, the auto-reply checks, the reply writer and the reviewer; never raises.
    Returns a result of kind answer, pointer (a fixed Account page message) or handoff. `turns` are the last answered or asked turns."""
    try:
        if not auto_reply.is_enabled():
            return _handoff("AI auto-reply is switched off")   # the master switch is read live on every message; no AI call at all
        c, version = classify(text, turns)
        if c is None:
            return _handoff("the AI did not return a usable classification")
        t = _ticket_like(user, text, c)
        info = {"intent": c["intent"], "category": c["category"], "confidence": c["intent_confidence"], "prompts": f"chat_classify:{version}"}
        if (c["action_intent"] in ACCOUNT_ACTIONS and c["intent_confidence"] >= config.AUTO_REPLY_THRESHOLD and c["is_english"]
                and not c["injection_suspected"] and c["sentiment"] != "negative" and not untrusted.scan(text)):
            return _result("pointer", ACCOUNT_POINTER, f"account_pointer: {c['action_intent']} ({c['intent_confidence']:.2f})", {**info, "action": c["action_intent"]})
        if (c["action_intent"] == warranty_reply.ACTION and action_settings.is_enabled(warranty_reply.ACTION) and c["intent_confidence"] >= config.AUTO_REPLY_THRESHOLD
                and c["is_english"] and not c["injection_suspected"] and c["sentiment"] != "negative" and not untrusted.scan(text)):
            return _warranty(user, text, info)   # a fixed reply from the customer's own orders: no AI wording, no daily AI answer used
        checks = auto_reply.run_checks(t, today=answers_today, cap=config.LIVE_CHAT_DAILY_CAP)
        failed = next((k for k in checks if not k["passed"]), None)
        if failed:
            return _handoff(failed["text"], info)
        reply, why = auto_reply.evaluate_reply(t, dict(t), checks, context=_context(turns))
        if reply is None:
            return _handoff(why, info)
        body = reviewer_agent.strip_fixed(reply["text"])
        sources = [*reply["sources"], *([{"id": None, "title": f"Order {reply['order']['order_number']}"}] if reply["order"] else [])]
        if _VENDOR.search(body):
            return _handoff("the reply names the AI vendor", info, sources, body)
        forced = t["category"] in billing_info.CATEGORIES and reply["order"] is None   # BR-29: the reviewer is always on for billing and account replies
        review = "skipped (switch off)"
        if forced or reviewer_agent.enabled():
            verdict = reviewer_agent.review({"subject": t["subject"], "body": text}, reply["text"], reviewer_agent.snippets_for(reply["docs"], reply["sources"]))
            info = {**info, "reviewer": {"verdict": verdict["verdict"], "reason": verdict["reason"], "issues": verdict["issues"], "prompts": verdict.get("prompts")}}
            if verdict["verdict"] != "send":
                return _handoff(f"held by the reviewer: {verdict['reason'].rstrip('.')}", info, sources, body)
            review = f"approved – {verdict['reason'].rstrip('.')}"
        detail = {**info, "documents": [s["id"] for s in reply["sources"]], "model": config.MODEL, "answer_prompts": reply["prompts"]}
        return _result("answer", body, f"answered: confidence {c['intent_confidence']:.2f}; {len(reply['docs'])} sources; reviewer {review}", detail, sources)
    except Exception as e:  # noqa: BLE001  (any failure is a hand-over, never an error page for the customer)
        log.warning("live chat pipeline failed: %s: %s", type(e).__name__, e)
        try:
            why = translate(e).detail
        except Exception:  # noqa: BLE001
            why = type(e).__name__
        return _handoff(f"the AI could not answer ({why})")
