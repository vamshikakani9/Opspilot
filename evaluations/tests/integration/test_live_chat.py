"""Live chat skeleton: the switch, the public config, the gates and the stored messages. No AI call is ever made here."""
import pytest

from app import auth, chat_pipeline, config, cost_cap, db, live_chat
from helpers import FakeClient, signed_in_client
from llm import client as llm_client

MSG = "/api/portal/chat/messages"
SWITCH = "/api/settings/live-chat"
PUBLIC_KEYS = {"id", "role", "body", "created_at"}
STUB = "A stubbed answer."


@pytest.fixture
def chat(test_users, monkeypatch):
    """Gives a second customer, a stubbed pipeline and a fake AI client that must stay unused, and removes the chat rows and the switch afterwards."""
    fake = FakeClient()
    monkeypatch.setattr(llm_client, "client", fake)
    monkeypatch.setattr(chat_pipeline, "answer", lambda user, text, turns, used: chat_pipeline._result("answer", STUB, "answered: stub", {}))
    b_id = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_chat_b', 'Bea Chat', ?, 'customer', 'zz_chat_b@example.com')",
                      (auth.hash_password("x"),))
    a = test_users["customer"]
    b = {"id": b_id, "username": "zz_chat_b", "role": "customer"}
    live_chat._busy.clear()
    yield {"a": a, "b": b, "fake": fake}
    assert fake.calls == [], "live chat made an AI call"
    live_chat._busy.clear()
    for uid in (a["id"], b_id):
        db.execute("DELETE FROM chat_sessions WHERE customer_user_id=?", (uid,))
    db.execute("DELETE FROM users WHERE id=?", (b_id,))
    db.execute("DELETE FROM app_settings WHERE setting_key=?", (live_chat.SETTING_KEY,))


def _turn(lead_api, on: bool) -> None:
    """Flips the live chat switch as the lead."""
    assert lead_api.put(SWITCH, json={"enabled": on}).status_code == 200


def _counts() -> tuple[int, int, int, int]:
    """Returns how many chat sessions, chat messages, tickets and outbox rows exist."""
    q = lambda t: db.query(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"]  # noqa: E731
    return q("chat_sessions"), q("chat_messages"), q("tickets"), q("outbox")


def _ai_answer(sid: int) -> None:
    """Adds one stored AI answer to a session, as the later pipeline will, to use up the daily limit."""
    db.execute("INSERT chat_messages (session_id, role, body) VALUES (?, 'ai', 'An answer.')", (sid,))


# ------------------------------------------------------------------ the switch and the config
def test_the_switch_is_off_by_default_and_the_config_says_so(chat, lead_api, anon_api):
    """A fresh database has no row, so live chat is off for the lead's screen and for the public config."""
    assert live_chat.enabled() is False
    assert lead_api.get(SWITCH).json() == {"enabled": False}
    assert anon_api.get("/api/portal/chat/config").json() == {"enabled": False}


def test_the_config_returns_only_enabled_and_needs_no_sign_in(chat, lead_api, anon_api):
    """The public config has exactly one key, whatever the switch says."""
    for on in (True, False):
        _turn(lead_api, on)
        r = anon_api.get("/api/portal/chat/config")
        assert r.status_code == 200 and r.json() == {"enabled": on}


def test_the_switch_flips_live_without_a_restart_and_is_audited(chat, lead_api, customer_api):
    """The next message after the lead flips the switch sees the new value; each change is audited with the lead's name."""
    assert customer_api.post(MSG, json={"message": "Hello there"}).status_code == 404
    _turn(lead_api, True)
    assert customer_api.post(MSG, json={"message": "Hello there"}).status_code == 200
    _turn(lead_api, False)
    assert customer_api.post(MSG, json={"message": "Hello again"}).status_code == 404
    rows = db.query("SELECT actor, detail FROM audit_log WHERE action='settings_changed' AND detail LIKE 'live_chat_enabled:%' ORDER BY id DESC")
    assert [r["detail"] for r in rows[:2]] == ["live_chat_enabled: on -> off", "live_chat_enabled: off -> on"]
    assert rows[0]["actor"] == "zz_test_lead"


def test_switching_to_the_same_value_writes_no_audit_row(chat, lead_api):
    """Setting the value it already has changes nothing and adds no audit row."""
    before = db.query("SELECT COUNT(*) AS n FROM audit_log WHERE detail LIKE 'live_chat_enabled:%'")[0]["n"]
    _turn(lead_api, False)
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE detail LIKE 'live_chat_enabled:%'")[0]["n"] == before


def test_only_the_lead_can_read_or_change_the_switch(chat, api, customer_api, anon_api, lead_api):
    """A specialist, a customer and a signed-out caller cannot use the switch routes, and nothing changes."""
    for client, code in ((api, 403), (customer_api, 403), (anon_api, 401)):
        assert client.get(SWITCH).status_code == code
        assert client.put(SWITCH, json={"enabled": True}).status_code == code
    assert lead_api.get(SWITCH).json() == {"enabled": False}


def test_with_the_switch_off_every_chat_route_is_404_and_nothing_is_written(chat, customer_api):
    """Off means no rows, no AI call and a 404 on the customer routes (the AI-call check runs in the fixture)."""
    before = _counts()
    assert customer_api.post(MSG, json={"message": "Hello there"}).status_code == 404
    assert customer_api.get("/api/portal/chat/session").status_code == 404
    assert customer_api.get("/api/portal/chat/sessions/1").status_code == 404
    assert _counts() == before


# ------------------------------------------------------------------ messages are stored
def test_a_message_is_stored_and_gets_the_pipeline_answer(chat, lead_api, customer_api):
    """The customer's text and the pipeline's answer are saved in order; the customer sees only the public fields and the AI label."""
    _turn(lead_api, True)
    r = customer_api.post(MSG, json={"message": "  Where is my order?  "})
    body = r.json()
    assert r.status_code == 200 and body["answered"] is True and body["offer_handoff"] is False and body["label"] == chat_pipeline.AI_LABEL
    assert [m["role"] for m in body["messages"]] == ["customer", "ai"]
    assert body["messages"][0]["body"] == "Where is my order?" and body["messages"][1]["body"] == STUB
    assert all(set(m) == PUBLIC_KEYS for m in body["messages"])
    assert "answered: stub" not in r.text and "outcome" not in r.text
    rows = db.query("SELECT role, body FROM chat_messages WHERE session_id=? ORDER BY id", (body["session_id"],))
    assert [(x["role"], x["body"]) for x in rows] == [("customer", "Where is my order?"), ("ai", STUB)]


def test_a_chat_creates_no_ticket_and_sends_nothing(chat, lead_api, customer_api):
    """Chatting creates no ticket and no outbox row; a session is created once and audited."""
    _turn(lead_api, True)
    s0, m0, t0, o0 = _counts()
    sid = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    assert _counts() == (s0 + 1, m0 + 2, t0, o0)
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='live_chat_started' AND detail=?", (f"session={sid}",))[0]["n"] == 1


def test_the_next_message_continues_the_same_chat(chat, lead_api, customer_api):
    """A second message joins the customer's open session, and the session route returns all four messages."""
    _turn(lead_api, True)
    first = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    second = customer_api.post(MSG, json={"message": "One more thing"}).json()["session_id"]
    assert first == second
    cur = customer_api.get("/api/portal/chat/session").json()
    assert cur["session_id"] == first and [m["role"] for m in cur["messages"]] == ["customer", "ai", "customer", "ai"]
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='live_chat_started' AND detail=?", (f"session={first}",))[0]["n"] == 1


def test_a_customer_cannot_read_or_write_another_customers_chat(chat, lead_api, customer_api):
    """Another customer gets the same 404 as for a chat that does not exist, for reading and for posting."""
    _turn(lead_api, True)
    sid = customer_api.post(MSG, json={"message": "Private question"}).json()["session_id"]
    other = signed_in_client(chat["b"])
    assert other.get(f"/api/portal/chat/sessions/{sid}").status_code == 404
    assert other.get("/api/portal/chat/sessions/99999999").status_code == 404
    assert other.post(MSG, json={"message": "Hi", "session_id": sid}).status_code == 404
    assert other.get("/api/portal/chat/session").json() == {"session_id": None, "messages": []}
    assert db.query("SELECT COUNT(*) AS n FROM chat_messages WHERE session_id=?", (sid,))[0]["n"] == 2


def test_the_owner_can_read_their_own_chat_by_id(chat, lead_api, customer_api):
    """The owner reads a chat by id in the public shape."""
    _turn(lead_api, True)
    sid = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    got = customer_api.get(f"/api/portal/chat/sessions/{sid}").json()
    assert got["session_id"] == sid and len(got["messages"]) == 2 and all(set(m) == PUBLIC_KEYS for m in got["messages"])


def test_a_chat_that_has_ended_refuses_messages_and_a_new_one_starts(chat, lead_api, customer_api):
    """A handed-off chat answers 409 with fixed words; without a session id the next message opens a new chat."""
    _turn(lead_api, True)
    sid = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    db.execute("UPDATE chat_sessions SET status='handed_off' WHERE id=?", (sid,))
    r = customer_api.post(MSG, json={"message": "More", "session_id": sid})
    assert r.status_code == 409 and r.json()["detail"] == live_chat.ENDED
    fresh = customer_api.post(MSG, json={"message": "A new question"}).json()["session_id"]
    assert fresh != sid


# ------------------------------------------------------------------ the gates
def test_the_daily_answer_limit_stops_with_a_safe_message_and_offers_the_team(chat, lead_api, customer_api, monkeypatch):
    """At the limit the customer gets one fixed message and the team offer; the reason is kept for staff and never shown."""
    _turn(lead_api, True)
    monkeypatch.setattr(config, "LIVE_CHAT_DAILY_CAP", 2)
    sid = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    _ai_answer(sid)
    _ai_answer(sid)
    r = customer_api.post(MSG, json={"message": "A third question"})
    body = r.json()
    assert r.status_code == 200 and body["answered"] is False and body["offer_handoff"] is True
    assert [m["body"] for m in body["messages"]] == ["A third question", live_chat.CANNOT_ANSWER]
    for word in ("limit", "cap", "cost", "daily", "daily_cap"):
        assert word not in r.text.lower().replace("a third question", "")
    row = db.query("SELECT TOP 1 outcome FROM chat_messages WHERE session_id=? AND role='system' ORDER BY id DESC", (sid,))[0]
    assert row["outcome"].startswith("daily_cap:")
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='live_chat_blocked' AND detail=?", (f"session={sid} gate=daily_cap",))[0]["n"] == 1


def test_the_default_limit_is_ten_and_other_customers_are_not_counted(chat, lead_api, customer_api, monkeypatch):
    """The configured limit is 10 answers a day per customer; another customer's answers do not count against this one."""
    assert config.LIVE_CHAT_DAILY_CAP == 10
    _turn(lead_api, True)
    monkeypatch.setattr(config, "LIVE_CHAT_DAILY_CAP", 1)
    other = signed_in_client(chat["b"])
    other_sid = other.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    _ai_answer(other_sid)
    assert customer_api.post(MSG, json={"message": "Hello there"}).json()["offer_handoff"] is False
    assert other.post(MSG, json={"message": "Again"}).json()["offer_handoff"] is True


def test_the_cost_cap_stops_with_the_same_customer_message(chat, lead_api, customer_api, monkeypatch):
    """The shared cost cap shows the customer exactly the same words as the daily limit; only the staff outcome differs."""
    _turn(lead_api, True)
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    r = customer_api.post(MSG, json={"message": "Hello there"})
    body = r.json()
    assert body["offer_handoff"] is True and body["messages"][1]["body"] == live_chat.CANNOT_ANSWER
    assert "cost" not in r.text.lower() and "cap" not in r.text.lower()
    row = db.query("SELECT TOP 1 outcome FROM chat_messages WHERE session_id=? AND role='system'", (body["session_id"],))[0]
    assert row["outcome"].startswith("cost_cap:")


def test_the_gates_run_in_order_limit_then_cost_cap_then_length(chat, lead_api, customer_api, monkeypatch):
    """With the limit and the cost cap both hit the limit is the reason; an over-long message at a gate is not stored."""
    _turn(lead_api, True)
    monkeypatch.setattr(config, "LIVE_CHAT_DAILY_CAP", 1)
    monkeypatch.setattr(cost_cap, "reached", lambda: True)
    sid = customer_api.post(MSG, json={"message": "x" * 1001}).json()["session_id"]   # the cost cap is hit first, so length is never judged
    _ai_answer(sid)
    r = customer_api.post(MSG, json={"message": "y" * 1001, "session_id": sid})
    assert r.status_code == 200 and r.json()["offer_handoff"] is True
    outcomes = [x["outcome"] for x in db.query("SELECT outcome FROM chat_messages WHERE session_id=? AND role='system' ORDER BY id", (sid,))]
    assert outcomes[0].startswith("cost_cap:") and outcomes[1].startswith("daily_cap:")
    assert db.query("SELECT COUNT(*) AS n FROM chat_messages WHERE session_id=? AND role='customer'", (sid,))[0]["n"] == 0


def test_a_message_over_the_length_limit_is_refused_and_not_stored(chat, lead_api, customer_api):
    """1001 characters get a 400 with the limit in plain words and no row; exactly 1000 is accepted; blank is refused."""
    _turn(lead_api, True)
    before = _counts()
    r = customer_api.post(MSG, json={"message": "x" * (config.LIVE_CHAT_MAX_MESSAGE + 1)})
    assert r.status_code == 400 and "1000" in r.json()["detail"]
    for blank in ("", "   \n "):
        assert customer_api.post(MSG, json={"message": blank}).status_code == 400
    assert _counts() == before
    assert customer_api.post(MSG, json={"message": "x" * config.LIVE_CHAT_MAX_MESSAGE}).status_code == 200


def test_one_request_at_a_time_per_session(chat, lead_api, customer_api):
    """A message sent while the session is busy gets 409 with fixed words and stores nothing; the session is freed afterwards."""
    _turn(lead_api, True)
    sid = customer_api.post(MSG, json={"message": "Hello there"}).json()["session_id"]
    assert sid not in live_chat._busy
    live_chat._busy.add(sid)
    before = _counts()
    r = customer_api.post(MSG, json={"message": "Quick follow up", "session_id": sid})
    assert r.status_code == 409 and r.json()["detail"] == live_chat.BUSY and _counts() == before
    live_chat._busy.discard(sid)
    assert customer_api.post(MSG, json={"message": "Quick follow up", "session_id": sid}).status_code == 200
    assert sid not in live_chat._busy


def test_a_signed_out_caller_gets_401_and_an_ops_user_gets_403(chat, lead_api, anon_api, api):
    """Only customers use the chat routes, whatever the switch says."""
    _turn(lead_api, True)
    for client, code in ((anon_api, 401), (api, 403), (lead_api, 403)):
        assert client.post(MSG, json={"message": "Hello there"}).status_code == code
        assert client.get("/api/portal/chat/session").status_code == code


@pytest.mark.parametrize("raw,expected", [(None, 10), ("", 10), ("5", 5), (" 20 ", 20), ("1", 1), ("100", 100), ("0", 10), ("101", 10), ("-3", 10), ("many", 10), ("2.5", 10)])
def test_the_daily_limit_setting_falls_back_to_ten_when_it_is_not_valid(raw, expected):
    """The limit is read from the environment as a whole number from 1 to 100; anything else means 10."""
    assert config.parse_chat_cap(raw) == expected
