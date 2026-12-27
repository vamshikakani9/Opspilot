"""BR-27 step A2: Forgot password and Reset password (public routes, no AI), the notice outbox and the per-action switch."""
import re
import threading

import pyodbc
import pytest

from app import action_settings, config, db, outbox, password_reset
from app.auth import hash_password
from helpers import TEST_PASSWORD, signed_in_client

EMAIL = "zz_reset_user@example.com"
NEW = "brand-new-pass-1"
TOKEN_RE = re.compile(r"/reset-password\?token=([A-Za-z0-9_-]+)")


@pytest.fixture(autouse=True)
def _clean(side_effect_cleanup):
    """Clears the reset throttle counters and the notices before and after each test, and removes the users the test made."""
    def wipe():
        """Deletes throttle rows, reset notices, tokens and the extra users."""
        db.execute("DELETE FROM login_attempts WHERE username LIKE 'reset%'")
        db.execute("DELETE FROM outbox WHERE kind <> 'reply'")
        db.execute("DELETE FROM users WHERE username LIKE 'zz[_]reset[_]%'")
    wipe()
    yield
    wipe()


def _customer(name="zz_reset_user", email=EMAIL, active=1, role="customer"):
    """Creates a user with a known password and returns its id."""
    return db.execute("INSERT users (username, display_name, password_hash, role, email, is_active) VALUES (?,?,?,?,?,?)",
                      (name, "Reset Tester", hash_password(TEST_PASSWORD), role, email, active))


def _notice():
    """Returns the newest notice row of the outbox, or None."""
    rows = db.query("SELECT TOP 1 * FROM outbox WHERE kind='password_reset' ORDER BY id DESC")
    return rows[0] if rows else None


def _token_from(row) -> str:
    """Pulls the reset token out of a stored notice body (only readable in development)."""
    return TOKEN_RE.search(row["body"]).group(1)


def _ask(identifier=EMAIL, client=None):
    """Posts a Forgot password request as a visitor and returns the response."""
    return (client or signed_in_client()).post("/api/auth/forgot-password", json={"identifier": identifier})


def _reset(token, password=NEW, client=None):
    """Posts a Reset password request as a visitor and returns the response."""
    return (client or signed_in_client()).post("/api/auth/reset-password", json={"token": token, "password": password})


def _login(username, password):
    """Tries to sign in and returns the response."""
    return signed_in_client().post("/api/auth/login", json={"username": username, "password": password})


# ------------------------------------------------------------------ asking for a link
@pytest.mark.parametrize("identifier", [EMAIL, "ZZ_Reset_User", "  zz_reset_user@EXAMPLE.com "])
def test_a_known_customer_by_username_or_email_gets_one_email_and_a_hashed_token(identifier):
    """The answer is the neutral sentence; a notice is recorded for the account's email; only the SHA-256 of the token is stored."""
    uid = _customer()
    r = _ask(identifier)
    assert r.status_code == 200 and r.json()["message"] == password_reset.NEUTRAL
    n = _notice()
    assert n["to_email"] == EMAIL and n["status"] == "delivered" and n["reply_id"] is None and n["ticket_id"] is None
    token = _token_from(n)
    rows = db.query("SELECT token_hash, expires_at, used_at FROM password_resets WHERE user_id=?", (uid,))
    assert len(rows) == 1 and rows[0]["used_at"] is None and len(rows[0]["token_hash"]) == 64 and token not in rows[0]["token_hash"]
    from app.auth import _token_hash
    assert rows[0]["token_hash"] == _token_hash(token)
    assert TEST_PASSWORD not in n["body"] and "$2b$" not in n["body"]   # no password or hash in the email


def test_the_token_lives_thirty_minutes():
    """expires_at is 30 minutes after creation."""
    uid = _customer()
    _ask()
    mins = db.query("SELECT DATEDIFF(MINUTE, created_at, expires_at) AS m FROM password_resets WHERE user_id=?", (uid,))[0]["m"]
    assert mins == 30 == config.RESET_TOKEN_MINUTES


def test_an_unknown_and_a_known_account_get_the_same_answer_outside_development(monkeypatch):
    """With ENV not development the two responses are identical in status and body, so the form cannot reveal who has an account."""
    monkeypatch.setattr(config, "ENV", "production")
    _customer()
    known, unknown = _ask(EMAIL), _ask("nobody-here@example.com")
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json() == {"message": password_reset.NEUTRAL}


def test_in_development_only_a_matching_account_gets_the_demo_link(monkeypatch):
    """The demo link exists only in development, and it opens the same page the email links to."""
    _customer()
    assert _ask().json()["demo_link"].startswith("/reset-password?token=")
    assert "demo_link" not in _ask("nobody@example.com").json()
    monkeypatch.setattr(config, "ENV", "production")
    assert "demo_link" not in _ask().json()


def test_outside_development_the_stored_notice_hides_the_link(monkeypatch):
    """The outbox record, which the ops lead can read, never holds a working reset link in production."""
    monkeypatch.setattr(config, "ENV", "production")
    _customer()
    _ask()
    body = _notice()["body"]
    assert "[hidden]" in body and not TOKEN_RE.search(body)


@pytest.mark.parametrize("make", [
    lambda: _customer(role="ops_specialist"), lambda: _customer(active=0), lambda: _customer(email=None)],
    ids=["ops user", "inactive account", "no email on file"])
def test_ops_inactive_or_emailless_accounts_get_the_neutral_answer_and_nothing_is_created(make):
    """Same sentence, no token, no email."""
    make()
    r = _ask("zz_reset_user")
    assert r.status_code == 200 and r.json()["message"] == password_reset.NEUTRAL
    assert _notice() is None and db.query("SELECT COUNT(*) AS n FROM password_resets")[0]["n"] == 0


def test_a_new_request_cancels_the_earlier_link():
    """Only the newest token works."""
    _customer()
    _ask()
    first = _token_from(_notice())
    _ask()
    second = _token_from(_notice())
    assert _reset(first).status_code == 400
    assert _reset(second).status_code == 200


def test_the_sixth_request_from_one_address_is_refused_and_a_fourth_for_one_account_is_silent():
    """Per address: 429 with Retry-After. Per account: the same neutral answer but no new email (an attacker learns nothing)."""
    _customer()
    for _ in range(3):
        assert _ask().status_code == 200
    emails = db.query("SELECT COUNT(*) AS n FROM outbox WHERE kind='password_reset'")[0]["n"]
    assert emails == 3
    fourth = _ask()
    assert fourth.status_code == 200 and fourth.json()["message"] == password_reset.NEUTRAL and "demo_link" not in fourth.json()
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE kind='password_reset'")[0]["n"] == 3
    assert _ask().status_code == 200
    r = _ask()
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_a_failed_send_is_recorded_and_the_customer_is_told_nothing(monkeypatch):
    """The transport fails: the answer is still the neutral sentence, the outbox row says failed, no demo link."""
    def boom(*_a):
        """Fails like a broken mail server."""
        raise OSError("mail server down")
    monkeypatch.setitem(outbox.TRANSPORTS, "mock", boom)
    _customer()
    r = _ask()
    assert r.status_code == 200 and r.json() == {"message": password_reset.NEUTRAL}
    n = db.query("SELECT status, error FROM outbox WHERE kind='password_reset'")[0]
    assert n["status"] == "failed" and "mail server down" in n["error"]


# ------------------------------------------------------------------ using the link
def test_a_valid_token_sets_the_password_ends_every_session_and_does_not_sign_in():
    """New password works, old one does not, an earlier session cookie is dead, no cookie is set, the audit row names the customer."""
    uid = _customer()
    old_session = signed_in_client({"id": uid})
    assert old_session.get("/api/auth/me").status_code == 200
    db.execute("INSERT login_attempts (username, succeeded) VALUES ('zz_reset_user', 0)")
    _ask()
    r = _reset(_token_from(_notice()))
    assert r.status_code == 200 and r.json() == {"ok": True} and "set-cookie" not in r.headers
    assert old_session.get("/api/auth/me").status_code == 401
    assert _login("zz_reset_user", NEW).status_code == 200 and _login("zz_reset_user", TEST_PASSWORD).status_code == 401
    row = db.query("SELECT actor, action FROM audit_log WHERE action='password_reset_completed'")[0]
    assert row["actor"] == "zz_reset_user"


def test_a_used_an_expired_and_a_wrong_token_all_get_the_same_refusal():
    """One message for all three, nothing changes."""
    uid = _customer()
    _ask()
    token = _token_from(_notice())
    assert _reset(token).status_code == 200
    again = _reset(token)
    assert again.status_code == 400 and again.json()["detail"] == password_reset.BAD_TOKEN
    _ask()
    db.execute("UPDATE password_resets SET expires_at = DATEADD(MINUTE, -1, SYSUTCDATETIME()) WHERE user_id=? AND used_at IS NULL", (uid,))
    expired = _reset(_token_from(_notice()), "another-pass-22")
    wrong = _reset("not-a-token")
    assert expired.json() == wrong.json() == again.json() and expired.status_code == wrong.status_code == 400
    assert _login("zz_reset_user", "another-pass-22").status_code == 401


def test_a_short_password_is_refused_without_using_up_the_link():
    """422 for under 8 characters, and the same link still works afterwards."""
    _customer()
    _ask()
    token = _token_from(_notice())
    assert _reset(token, "short").status_code == 422
    assert _reset(token, "x" * 129).status_code == 422
    assert _reset(token).status_code == 200


def test_a_token_of_an_ops_user_or_an_inactive_account_never_works():
    """Even a stored token is refused unless the account is an active customer."""
    from app.auth import _token_hash
    for role, active in (("ops_specialist", 1), ("customer", 0)):
        db.execute("DELETE FROM users WHERE username='zz_reset_x'")
        uid = _customer("zz_reset_x", "zz_reset_x@example.com", active, role)
        db.execute("INSERT password_resets (user_id, token_hash, expires_at) VALUES (?,?,DATEADD(MINUTE,30,SYSUTCDATETIME()))", (uid, _token_hash(f"tok-{role}-{active}")))
        assert _reset(f"tok-{role}-{active}").status_code == 400
        assert _login("zz_reset_x", TEST_PASSWORD).status_code == (200 if active else 401)


def test_two_uses_at_the_same_moment_succeed_once():
    """The token is claimed in one UPDATE: exactly one of two simultaneous requests wins."""
    _customer()
    _ask()
    token = _token_from(_notice())
    codes = []
    clients = [signed_in_client(), signed_in_client()]

    def go(c):
        """Uses the token from one client."""
        codes.append(_reset(token, NEW, c).status_code)
    threads = [threading.Thread(target=go, args=(c,)) for c in clients]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 400]


def test_too_many_attempts_to_use_links_from_one_address_are_refused():
    """The eleventh attempt in the window is a 429."""
    codes = [_reset(f"guess-{i}").status_code for i in range(11)]
    assert codes[:10] == [400] * 10 and codes[10] == 429


# ------------------------------------------------------------------ the notice outbox and the table
def test_reply_outbox_stays_replies_only_and_notices_are_for_the_lead(api, lead_api):
    """/api/outbox lists replies only; the notices route is the lead's and shows the password reset email."""
    _customer()
    _ask()
    assert all(m["kind"] == "reply" for m in api.get("/api/outbox").json())
    assert api.get("/api/outbox/notices").status_code == 403
    notices = lead_api.get("/api/outbox/notices").json()
    assert notices and notices[0]["kind"] == "password_reset" and notices[0]["to_email"] == EMAIL


def test_the_outbox_still_allows_one_row_per_reply_and_many_notices(make_ticket):
    """The filtered unique index keeps 'never two deliveries of one reply' while notices have no reply."""
    tid = make_ticket()
    rid = db.execute("INSERT replies (ticket_id, draft, status) VALUES (?, 'x', 'sent')", (tid,))
    row = "INSERT outbox (reply_id, ticket_id, to_email, subject, body, transport, status) VALUES (?,?, 'a@b.c','s','b','mock','delivered')"
    db.execute(row, (rid, tid))
    with pytest.raises(pyodbc.IntegrityError):
        db.execute(row, (rid, tid))
    db.execute(row, (None, None))
    db.execute(row, (None, None))
    assert db.query("SELECT COUNT(*) AS n FROM outbox WHERE reply_id IS NULL")[0]["n"] >= 2


# ------------------------------------------------------------------ the per-action switch
def test_the_switch_defaults_to_on_in_development_and_off_elsewhere_and_is_set_by_the_lead(lead_api, api, monkeypatch):
    """No stored row: on in development, off in production. The lead flips it, audited with old and new; specialists get 403; unknown actions 404."""
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")
    assert action_settings.is_enabled("password_reset") is True
    monkeypatch.setattr(config, "ENV", "production")
    assert action_settings.is_enabled("password_reset") is False
    monkeypatch.setattr(config, "ENV", "development")
    assert api.put("/api/settings/actions/password_reset", json={"enabled": False}).status_code == 403
    assert lead_api.put("/api/settings/actions/nope", json={"enabled": False}).status_code == 404
    r = lead_api.put("/api/settings/actions/password_reset", json={"enabled": False})
    assert r.json()["password_reset"]["enabled"] is False and lead_api.get("/api/settings/actions").json()["password_reset"]["enabled"] is False
    a = db.query("SELECT actor, detail FROM audit_log WHERE action='settings_changed' ORDER BY id DESC")[0]
    assert a["actor"] == "zz_test_lead" and a["detail"] == "action_password_reset_enabled: on -> off"
    lead_api.put("/api/settings/actions/password_reset", json={"enabled": True})
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")


def test_the_forgot_password_page_works_even_when_the_switch_is_off(lead_api):
    """The switch controls only the AI reply, never the customer's own page."""
    lead_api.put("/api/settings/actions/password_reset", json={"enabled": False})
    _customer()
    assert _ask().status_code == 200 and _notice() is not None
    db.execute("DELETE FROM app_settings WHERE setting_key='action_password_reset_enabled'")
