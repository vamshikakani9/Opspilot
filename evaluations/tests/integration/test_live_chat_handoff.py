"""Live chat hand-over (the one-click "Create a ticket" button): one normal ticket from the triggering message, closed to auto-reply, the held reply as its draft."""
import json

import pytest

from app import auth, chat_pipeline, db, live_chat, main, portal
from helpers import FakeClient, message, signed_in_client, text, tool_use
from llm import client as llm_client

MSG = "/api/portal/chat/messages"
FIRST = "Where can I find the zzchatdesk opening hours?"
HELD = "The zzchatdesk is open Monday to Friday, 9am to 5pm."
DOC = ("ZZ Chat desk hours", "The zzchatdesk is open Monday to Friday, from 9am to 5pm.")
TRIAGE = message(tool_use("record_triage", {"category": "other", "priority": "low", "sentiment": "neutral", "summary": "Asks about the desk hours.",
                                             "similar_ticket_id": None, "assignee": None, "reason": "Rule based.", "intent": "informational",
                                             "intent_confidence": 0.99, "action_intent": "none", "is_english": True, "injection_suspected": False}))
DRAFT = message(tool_use("draft_reply", {"draft": "Hello, the desk is open on weekdays.", "source_doc_ids": []}, "tu_d"))
HOLD = json.dumps({"verdict": "hold", "reason": "The reply states hours that are not in the document.", "issues": ["hours"]})
LEAKS = ("claude", "anthropic", "confidence", "verdict", "reviewer", "outcome", "held_draft", "sources", "SECRETOUTCOME", live_chat.HANDOFF_REASON, "auto_reply")


class Scripted(FakeClient):
    """A fake client whose scripted items may also be exceptions, which are raised instead of returned."""

    def with_options(self, **options):
        """Records nothing and returns itself, as the reviewer's per-call options need."""
        return self

    def create(self, **kwargs):
        """Records the request and returns or raises the next scripted item."""
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        item = self.scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def world(test_users, monkeypatch):
    """Switches live chat on, gives the customer an email and a second customer, and removes chats, tickets and the switches afterwards."""
    a = test_users["customer"]
    db.execute("UPDATE users SET email='zz_handoff@example.com' WHERE id=?", (a["id"],))
    b_id = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_handoff_b', 'Bea', ?, 'customer', 'zz_handoff_b@example.com')",
                      (auth.hash_password("x"),))
    for row in [(live_chat.SETTING_KEY, "1")]:
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (row[0],)):
            db.execute("UPDATE app_settings SET setting_value=? WHERE setting_key=?", (row[1], row[0]))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?,?,'test')", row)
    monkeypatch.setattr(main, "AUTO_TRIAGE", False)
    live_chat._busy.clear()
    yield {"a": a, "b": {"id": b_id, "username": "zz_handoff_b", "role": "customer"}, "client": signed_in_client(a)}
    live_chat._busy.clear()
    for uid in (a["id"], b_id):
        db.execute("DELETE FROM chat_sessions WHERE customer_user_id=?", (uid,))
        for t in db.query("SELECT id FROM tickets WHERE customer_user_id=?", (uid,)):
            db.execute("DELETE FROM outbox WHERE ticket_id=?", (t["id"],))
            db.execute("DELETE FROM replies WHERE ticket_id=?", (t["id"],))
            db.execute("DELETE FROM tickets WHERE id=?", (t["id"],))
    db.execute("DELETE FROM users WHERE id=?", (b_id,))
    db.execute("DELETE FROM documents WHERE title LIKE 'ZZ%'")
    db.execute("DELETE FROM app_settings WHERE setting_key=?", (live_chat.SETTING_KEY,))
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key IN ('auto_reply_enabled', 'reviewer_enabled')")
    db.execute("UPDATE users SET email=NULL WHERE id=?", (a["id"],))


def _chat(uid, rows):
    """Creates a chat for a customer from (role, body, held_draft or None, sources or None) rows, with a staff-only outcome on each; returns its id."""
    sid = db.execute("INSERT chat_sessions (customer_user_id) VALUES (?)", (uid,))
    for role, body, held, sources in rows:
        db.execute("INSERT chat_messages (session_id, role, body, outcome, held_draft, sources) VALUES (?,?,?,?,?,?)",
                   (sid, role, body, "SECRETOUTCOME", held, json.dumps(sources) if sources is not None else None))
    return sid


BASIC = [("customer", FIRST, None, None), ("ai", "The desk opens at 9am.", None, None), ("customer", "Thanks, and on Sundays?", None, None),
         ("system", chat_pipeline.HANDOFF, None, None)]


def _go(world, sid):
    """Presses the Create a ticket button for a chat as the test customer."""
    return world["client"].post(f"/api/portal/chat/sessions/{sid}/handoff")


def _tickets(uid):
    """Lists the customer's ticket rows."""
    return db.query("SELECT * FROM tickets WHERE customer_user_id=? ORDER BY id", (uid,))


# ------------------------------------------------------------------ the ticket
def test_the_hand_over_creates_one_ticket_from_the_triggering_message_and_nothing_staff_only(world):
    """One portal ticket: subject and short body from the latest customer message, linked to the chat, the chat marked handed off."""
    sid = _chat(world["a"]["id"], BASIC)
    r = _go(world, sid)
    body = r.json()
    t = _tickets(world["a"]["id"])
    assert r.status_code == 200 and len(t) == 1 and body["ticket_id"] == t[0]["id"]
    assert t[0]["created_via"] == "portal" and t[0]["customer_email"] == "zz_handoff@example.com" and t[0]["subject"] == "Thanks, and on Sundays?"
    assert t[0]["body"] == "Thanks, and on Sundays?\n\nCame from live chat \u2014 the full conversation is in the Live chat panel."
    assert FIRST not in t[0]["subject"] + t[0]["body"] and "SECRETOUTCOME" not in t[0]["body"]
    s = db.query("SELECT status, ticket_id FROM chat_sessions WHERE id=?", (sid,))[0]
    assert (s["status"], s["ticket_id"]) == ("handed_off", t[0]["id"])
    created = db.query("SELECT detail FROM audit_log WHERE action='ticket_created' AND ticket_id=?", (t[0]["id"],))
    handed = db.query("SELECT detail, outcome FROM audit_log WHERE action='live_chat_handed_off' AND ticket_id=?", (t[0]["id"],))
    assert len(created) == 1 and len(handed) == 1 and json.loads(handed[0]["detail"])["session_id"] == sid


def test_the_customer_gets_the_ticket_number_and_nothing_internal(world):
    """The answer has the ticket number, the fixed reply promise and the My tickets link; the ticket page shows no internal field."""
    sid = _chat(world["a"]["id"], BASIC)
    body = _go(world, sid).json()
    assert set(body) == {"ticket_id", "message", "my_tickets_path", "ticket_path"} and body["message"] == f"Ticket #{body['ticket_id']} created – our team will reply by email and in your tickets."
    assert body["my_tickets_path"] == "/tickets" and body["ticket_path"] == f"/tickets/{body['ticket_id']}"
    detail = world["client"].get(f"/api/portal/tickets/{body['ticket_id']}")
    seen = (json.dumps(body) + detail.text).lower()
    assert detail.status_code == 200 and not [w for w in LEAKS if w.lower() in seen]
    assert detail.json()["pending_message"] == "Thanks, our team will reply."


def test_one_click_creates_one_ticket_with_the_chat_attached_and_a_second_click_adds_none(world):
    """One click gives exactly one ticket whose AI context holds the chat transcript; clicking again returns the same answer and no second ticket."""
    from app import chat_transcript
    sid = _chat(world["a"]["id"], BASIC)
    assert _tickets(world["a"]["id"]) == []
    first = _go(world, sid)
    assert first.status_code == 200 and len(_tickets(world["a"]["id"])) == 1
    tid = first.json()["ticket_id"]
    transcript = chat_transcript.for_ticket(tid)
    assert f"Customer: {FIRST}" in transcript and "AI assistant: The desk opens at 9am." in transcript and "Customer: Thanks, and on Sundays?" in transcript
    again = _go(world, sid)
    assert again.status_code == 200 and again.json() == first.json() and len(_tickets(world["a"]["id"])) == 1
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='ticket_created' AND ticket_id=?", (tid,))[0]["n"] == 1


def test_the_link_in_the_answer_opens_the_customers_own_ticket_and_nobody_elses(world):
    """ticket_path ends in the new ticket's id; the owner can open it through the portal and another customer gets a 404."""
    sid = _chat(world["a"]["id"], BASIC)
    body = _go(world, sid).json()
    assert body["ticket_path"] == f"/tickets/{body['ticket_id']}" and f"#{body['ticket_id']} created" in body["message"]
    assert world["client"].get(f"/api/portal{body['ticket_path']}").status_code == 200
    assert signed_in_client(world["b"]).get(f"/api/portal{body['ticket_path']}").status_code == 404


def test_every_customer_message_that_hands_over_offers_create_a_ticket_not_talk_to_a_team(world):
    """The fixed hand-over message and the no-order warranty message point at Create a ticket and never at a talk-to-the-team button."""
    from app import warranty_reply
    for line in (chat_pipeline.HANDOFF, warranty_reply.NO_ORDER_CHAT):
        assert "Create a ticket" in line and "talk to our team" not in line.lower()


def test_a_long_triggering_message_is_trimmed_to_a_one_line_subject(world):
    """The subject is the latest customer message on one line within the limit; the body keeps the whole message and the pointer line."""
    long = "How do I do this?\n" + "word " * 100
    sid = _chat(world["a"]["id"], [("customer", FIRST, None, None), ("ai", "Sure.", None, None), ("customer", long, None, None)])
    _go(world, sid)
    t = _tickets(world["a"]["id"])[0]
    assert len(t["subject"]) <= portal.MAX_SUBJECT and t["subject"].endswith("...") and "\n" not in t["subject"] and t["subject"].startswith("How do I do this? word")
    assert t["body"].startswith(long) and t["body"].endswith("the full conversation is in the Live chat panel.")


def test_the_whole_chat_is_given_to_triage_and_the_draft_writer_as_context(world):
    """The text the AI reads for the ticket holds the full chat (masked, as data), while the ticket's own body stays short."""
    from app import agent
    sid = _chat(world["a"]["id"], BASIC + [("customer", "My card 4111 1111 1111 1111 was used", None, None)])
    tid = _go(world, sid).json()["ticket_id"]
    seen = agent._ticket_for_claude(tid)
    for line in (f"Customer: {FIRST}", "AI assistant: The desk opens at 9am.", "Customer: Thanks, and on Sundays?", f"Automatic message: {chat_pipeline.HANDOFF}"):
        assert line in seen
    assert "4111 1111 1111 1111" not in seen and "SECRETOUTCOME" not in seen
    assert FIRST not in db.query("SELECT body FROM tickets WHERE id=?", (tid,))[0]["body"]


def test_a_ticket_without_a_chat_gets_no_chat_context(world, make_ticket):
    """An ordinary ticket's AI text has no live chat section."""
    from app import agent
    assert "live chat" not in agent._ticket_for_claude(make_ticket()).lower()


def test_a_very_long_chat_keeps_the_newest_messages_in_the_ai_context_only(world):
    """The context stays within its size limit, says how many earlier messages were left out and ends with the newest; the subject is the latest customer message."""
    from app import agent, chat_transcript
    rows = [("customer" if i % 2 == 0 else "ai", f"Message number {i} " + "x" * 900, None, None) for i in range(20)]
    sid = _chat(world["a"]["id"], rows)
    tid = _go(world, sid).json()["ticket_id"]
    ctx = chat_transcript.for_ticket(tid)
    t = _tickets(world["a"]["id"])[0]
    assert len(ctx) <= chat_transcript.MAX_TRANSCRIPT + 100 and "earlier messages left out" in ctx and "Message number 19" in ctx and "Message number 0 " not in ctx
    assert t["subject"].startswith("Message number 18") and "earlier messages left out" not in t["body"]
    assert "Message number 19" in agent._ticket_for_claude(tid)


def test_the_ticket_starts_closed_to_auto_reply_with_the_reason_ops_sees(world, api):
    """auto_reply_state is blocked from the start with the plain reason and one check line; ops sees both on the ticket."""
    sid = _chat(world["a"]["id"], BASIC)
    tid = _go(world, sid).json()["ticket_id"]
    t = db.query("SELECT auto_reply_state, auto_reply_reason, auto_reply_checks FROM tickets WHERE id=?", (tid,))[0]
    assert (t["auto_reply_state"], t["auto_reply_reason"]) == ("blocked", "Came from live chat: a person answers")
    assert json.loads(t["auto_reply_checks"]) == [{"key": "live_chat", "passed": False, "text": "Came from live chat: a person answers"}]
    view = api.get(f"/api/tickets/{tid}").json()
    assert view["auto_reply_reason"] == "Came from live chat: a person answers"


# ------------------------------------------------------------------ the normal pipeline then runs
def test_the_normal_analysis_assignment_and_draft_run_but_auto_reply_never_does(world, monkeypatch):
    """Triage and the draft are the only AI calls; even with auto-reply on and a perfect question nothing is held, sent or written by auto-reply."""
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    fake = FakeClient(TRIAGE, DRAFT)
    monkeypatch.setattr(llm_client, "client", fake)
    sid = _chat(world["a"]["id"], BASIC)
    before = db.query("SELECT ISNULL(MAX(id),0) AS m FROM api_usage")[0]["m"]
    tid = _go(world, sid).json()["ticket_id"]
    t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
    assert len(fake.calls) == 2 and "record_triage" in json.dumps(fake.calls[0]["tools"])
    assert {r["feature"] for r in db.query("SELECT feature FROM api_usage WHERE id>?", (before,))} == {"auto_triage", "auto_draft"}
    assert t["status"] == "drafted" and t["category"] == "other"
    assert t["assigned_to"] is not None or t["assignment_source"] is not None
    assert (t["auto_reply_state"], t["auto_reply_reason"]) == ("blocked", live_chat.HANDOFF_REASON)
    replies = db.query("SELECT status, draft FROM replies WHERE ticket_id=?", (tid,))
    assert [r["status"] for r in replies] == ["pending"] and t["auto_draft_state"] == "drafted"
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action LIKE 'auto_reply%'", (tid,))[0]["n"] == 0


def test_a_reviewer_held_chat_reply_becomes_the_draft_instead_of_a_new_one(world, monkeypatch):
    """The held reply is the one pending draft (so the AI writes no second one), the ticket shows as drafted, and the customer never sees it."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    fake = FakeClient(TRIAGE)
    monkeypatch.setattr(llm_client, "client", fake)
    sid = _chat(world["a"]["id"], [("customer", FIRST, None, None), ("system", chat_pipeline.HANDOFF, HELD, [{"id": 7, "title": "ZZ"}, {"id": None, "title": "Order X"}])])
    body = _go(world, sid).json()
    tid = body["ticket_id"]
    t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
    replies = db.query("SELECT id, status, draft, sources FROM replies WHERE ticket_id=?", (tid,))
    assert len(fake.calls) == 1 and len(replies) == 1 and replies[0]["status"] == "pending" and replies[0]["draft"] == HELD and json.loads(replies[0]["sources"]) == [7]
    assert t["status"] == "drafted" and t["auto_draft_state"] == "drafted" and t["auto_draft_reply_id"] == replies[0]["id"]
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE ticket_id=? AND action='live_chat_draft_attached'", (tid,))[0]["n"] == 1
    assert HELD not in json.dumps(body) + world["client"].get(f"/api/portal/tickets/{tid}").text


def test_the_held_reply_is_never_sent_by_itself_and_only_the_assignee_or_lead_can_approve_it(world, monkeypatch, lead_api):
    """The draft is an ordinary pending reply: nothing is sent until the lead approves it, and then it goes through the normal route."""
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    monkeypatch.setattr(llm_client, "client", FakeClient(TRIAGE))
    sid = _chat(world["a"]["id"], [("customer", FIRST, None, None), ("system", chat_pipeline.HANDOFF, HELD, [])])
    tid = _go(world, sid).json()["ticket_id"]
    rid = db.query("SELECT id FROM replies WHERE ticket_id=?", (tid,))[0]["id"]
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE ticket_id=?", (tid,))[0]["n"] == 0
    assert signed_in_client(world["a"]).post(f"/api/replies/{rid}/approve", json={}).status_code == 403
    assert lead_api.post(f"/api/replies/{rid}/approve", json={}).status_code == 200


def test_a_chat_held_by_the_real_pipeline_then_handed_over_uses_that_draft(world, monkeypatch):
    """End to end with scripted AI: classify, write, reviewer hold in the chat; then the hand-over's triage, with no second draft written."""
    for title, content in (DOC,):
        db.execute("INSERT documents (title, content) VALUES (?,?)", (title, content))
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='reviewer_enabled'")
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    fields = {"category": "other", "priority": "low", "sentiment": "neutral", "intent": "informational", "intent_confidence": 0.95,
              "action_intent": "none", "is_english": True, "injection_suspected": False}
    chat_fake = Scripted(message(tool_use(chat_pipeline.TOOL_NAME, fields)), message(text("The zzchatdesk is open Monday to Friday, 9am to 5pm [1]."), stop_reason="end_turn"),
                         message(text(HOLD), stop_reason="end_turn"))
    monkeypatch.setattr(llm_client, "client", chat_fake)
    r = world["client"].post(MSG, json={"message": "What are the zzchatdesk opening hours?"}).json()
    assert r["offer_handoff"] is True
    monkeypatch.setattr(main, "AUTO_TRIAGE", True)
    monkeypatch.setattr(main, "HAS_API_KEY", True)
    triage_fake = Scripted(TRIAGE)
    monkeypatch.setattr(llm_client, "client", triage_fake)
    tid = _go(world, r["session_id"]).json()["ticket_id"]
    replies = db.query("SELECT status, draft FROM replies WHERE ticket_id=?", (tid,))
    assert len(triage_fake.calls) == 1 and [x["status"] for x in replies] == ["pending"] and "9am to 5pm" in replies[0]["draft"] and config_footer_absent(replies[0]["draft"])
    assert db.query("SELECT status FROM tickets WHERE id=?", (tid,))[0]["status"] == "drafted"


def config_footer_absent(draft):
    """Tells whether the AI's footer line was left out of the draft a person will approve."""
    return "Answered instantly" not in draft


# ------------------------------------------------------------------ safety
def test_pressing_the_button_twice_returns_the_same_ticket(world):
    """A second call creates nothing new: same ticket, one ticket row, one hand-over audit row."""
    sid = _chat(world["a"]["id"], BASIC)
    first = _go(world, sid).json()
    second = _go(world, sid).json()
    assert first == second and len(_tickets(world["a"]["id"])) == 1
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='live_chat_handed_off' AND ticket_id=?", (first["ticket_id"],))[0]["n"] == 1


def test_a_chat_that_was_handed_over_accepts_no_more_ai_messages(world, monkeypatch):
    """After the hand-over a message to that chat is refused with fixed words and makes no AI call; a new message starts a new chat."""
    fake = Scripted()
    monkeypatch.setattr(llm_client, "client", fake)
    sid = _chat(world["a"]["id"], BASIC)
    _go(world, sid)
    r = world["client"].post(MSG, json={"message": "One more thing", "session_id": sid})
    assert r.status_code == 409 and r.json()["detail"] == live_chat.ENDED and fake.calls == []
    assert world["client"].get("/api/portal/chat/session").json() == {"session_id": None, "messages": []}
    assert db.query("SELECT COUNT(*) AS n FROM chat_messages WHERE session_id=? AND body='One more thing'", (sid,))[0]["n"] == 0


def test_another_customers_chat_is_a_404_and_creates_nothing(world):
    """Handing over someone else's chat (or one that does not exist) gives the same 404 and no ticket."""
    sid = _chat(world["a"]["id"], BASIC)
    other = signed_in_client(world["b"])
    assert other.post(f"/api/portal/chat/sessions/{sid}/handoff").status_code == 404
    assert other.post("/api/portal/chat/sessions/99999999/handoff").status_code == 404
    assert _tickets(world["a"]["id"]) == [] and _tickets(world["b"]["id"]) == []
    assert db.query("SELECT ticket_id FROM chat_sessions WHERE id=?", (sid,))[0]["ticket_id"] is None


def test_the_daily_ticket_limit_applies_and_a_refused_hand_over_changes_nothing(world, monkeypatch):
    """Over the limit the answer is 429 with the reset time; no ticket, no link, the chat stays open for another try."""
    monkeypatch.setattr(portal, "DAILY_LIMIT", 1)
    first = _chat(world["a"]["id"], BASIC)
    second = _chat(world["a"]["id"], BASIC)
    assert _go(world, first).status_code == 200
    r = _go(world, second)
    assert r.status_code == 429 and "limit of 1 tickets" in r.json()["detail"] and r.json()["resets_at"]
    assert len(_tickets(world["a"]["id"])) == 1
    s = db.query("SELECT status, ticket_id FROM chat_sessions WHERE id=?", (second,))[0]
    assert (s["status"], s["ticket_id"]) == ("open", None)


def test_with_the_switch_off_the_hand_over_is_a_404(world, lead_api):
    """Switching live chat off turns the hand-over route off too, for an existing chat; no ticket is made."""
    sid = _chat(world["a"]["id"], BASIC)
    assert lead_api.put("/api/settings/live-chat", json={"enabled": False}).status_code == 200
    assert _go(world, sid).status_code == 404 and _tickets(world["a"]["id"]) == []


def test_an_empty_closed_busy_or_emailless_case_is_refused_without_a_ticket(world):
    """No message yet, a closed chat, a busy chat and an account with no email each give a plain 409 and no ticket."""
    empty = _chat(world["a"]["id"], [])
    assert _go(world, empty).status_code == 409
    closed = _chat(world["a"]["id"], BASIC)
    db.execute("UPDATE chat_sessions SET status='closed' WHERE id=?", (closed,))
    assert _go(world, closed).json()["detail"] == live_chat.ENDED
    busy = _chat(world["a"]["id"], BASIC)
    live_chat._busy.add(busy)
    assert _go(world, busy).json()["detail"] == live_chat.BUSY
    live_chat._busy.discard(busy)
    db.execute("UPDATE users SET email=NULL WHERE id=?", (world["a"]["id"],))
    assert _go(world, busy).status_code == 409
    assert _tickets(world["a"]["id"]) == []


def test_only_customers_can_use_the_hand_over(world, api, lead_api, anon_api):
    """A signed-out caller gets 401 and ops users 403."""
    sid = _chat(world["a"]["id"], BASIC)
    for client, code in ((anon_api, 401), (api, 403), (lead_api, 403)):
        assert client.post(f"/api/portal/chat/sessions/{sid}/handoff").status_code == code


# ------------------------------------------------------------------ the ops page
OUTCOMES = [("customer", FIRST), ("ai", "The desk opens at 9am."), ("customer", "Refund my money"), ("system", chat_pipeline.HANDOFF)]


def _escalated(world):
    """Makes a chat with a staff-only outcome on each non-customer turn, hands it over and returns the ticket id."""
    sid = db.execute("INSERT chat_sessions (customer_user_id) VALUES (?)", (world["a"]["id"],))
    for role, body in OUTCOMES:
        db.execute("INSERT chat_messages (session_id, role, body, outcome) VALUES (?,?,?,?)",
                   (sid, role, body, {"ai": "answered: confidence 0.95; 1 sources; reviewer approved", "system": "handoff: own-money question"}.get(role)))
    return _go(world, sid).json()["ticket_id"]


def test_the_staff_ticket_api_returns_the_chat_with_each_turns_outcome(world, api):
    """Ops sees every message in order with role, text, time and the team-only outcome, and when it was handed over."""
    tid = _escalated(world)
    chat = api.get(f"/api/tickets/{tid}").json()["live_chat"]
    assert [(m["role"], m["body"]) for m in chat["messages"]] == OUTCOMES
    assert [m["outcome"] for m in chat["messages"]] == [None, "answered: confidence 0.95; 1 sources; reviewer approved", None, "handoff: own-money question"]
    assert all(m["created_at"] for m in chat["messages"]) and chat["handed_off_at"] and chat["session_id"]


def test_the_portal_never_returns_the_staff_only_outcomes_or_the_chat(world):
    """The customer's ticket list and page carry no outcome text, no chat object and no staff-only keys."""
    tid = _escalated(world)
    seen = (world["client"].get(f"/api/portal/tickets/{tid}").text + world["client"].get("/api/portal/tickets").text).lower()
    assert not [w for w in ("live_chat", "outcome", "own-money", "reviewer approved", "confidence", "handoff:") if w in seen]


def test_a_ticket_without_a_chat_has_no_chat_in_the_staff_api(world, api, make_ticket):
    """An ordinary ticket returns live_chat as null."""
    assert api.get(f"/api/tickets/{make_ticket()}").json()["live_chat"] is None


def test_the_steps_list_has_the_hand_over_row_with_the_ticket_id(world, api):
    """The Agent steps list holds the hand-over audit row for the ticket (the screen words it as Came from live chat: a person answers)."""
    tid = _escalated(world)
    assert "live_chat_handed_off" in [s["action"] for s in api.get(f"/api/tickets/{tid}/steps").json()]
