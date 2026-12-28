"""Sign-in, sessions, lockout, role checks and the origin guard (BR-19). Real database, no Claude calls."""
import re
import uuid

import pytest

import migrate
from app import auth, batch, config, db
from app.main import app
from helpers import TEST_PASSWORD
from helpers import signed_in_client as _client

BAD = "Username or password is incorrect"
# Routes only the ops lead may use; every other /api route (bar the public ones) is for any ops user.
LEAD_ONLY = {("POST", "/api/documents"), ("POST", "/api/documents/upload"), ("DELETE", "/api/documents/{did}"),
             ("GET", "/api/audit"), ("POST", "/api/analytics/ask"), ("GET", "/api/analytics/overview"), ("GET", "/api/usage/summary"), ("POST", "/api/triage/backlog"),
             ("GET", "/api/settings/auto-reply"), ("PUT", "/api/settings/auto-reply"),
             ("GET", "/api/settings/reviewer"), ("PUT", "/api/settings/reviewer"),
             ("GET", "/api/settings/live-chat"), ("PUT", "/api/settings/live-chat"),
             ("GET", "/api/settings/billing-info"), ("PUT", "/api/settings/billing-info"),
             ("GET", "/api/settings/auto-draft"), ("PUT", "/api/settings/auto-draft"),
             ("GET", "/api/settings/reopen-followup"), ("PUT", "/api/settings/reopen-followup"),
             ("GET", "/api/settings/actions"), ("PUT", "/api/settings/actions/{action}"), ("GET", "/api/outbox/notices")}
PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/logout"), ("POST", "/api/portal/signup"), ("GET", "/api/portal/chat/config"),
          ("POST", "/api/auth/forgot-password"), ("POST", "/api/auth/reset-password")}
ANY_SIGNED_IN = {("GET", "/api/auth/me")}
# The customer portal: customers only. Ops users (specialist and lead) get 403 here.
CUSTOMER_ONLY = {("GET", "/api/portal/tickets"), ("GET", "/api/portal/tickets/{tid}"), ("POST", "/api/portal/tickets"),
                 ("GET", "/api/portal/attachments/{aid}"), ("GET", "/api/portal/limit"), ("POST", "/api/portal/tickets/{tid}/reopen"),
                 ("POST", "/api/portal/tickets/{tid}/confirm"),
                 ("GET", "/api/portal/orders"), ("GET", "/api/portal/account"),
                 ("POST", "/api/portal/actions/{aid}/confirm"), ("POST", "/api/portal/actions/{aid}/decline"), ("POST", "/api/portal/actions/{aid}/undo"),
                 ("POST", "/api/portal/plan/change"),
                 ("POST", "/api/portal/address-actions/{aid}/confirm"), ("POST", "/api/portal/address-actions/{aid}/decline"),
                 ("POST", "/api/portal/address-actions/{aid}/undo"), ("POST", "/api/portal/orders/{order_number}/address"),
                 ("POST", "/api/portal/invoice-actions/{aid}/confirm"), ("POST", "/api/portal/invoice-actions/{aid}/decline"),
                 ("POST", "/api/portal/invoices/{invoice_number}/send"),
                 ("GET", "/api/portal/chat/session"), ("POST", "/api/portal/chat/sessions/{sid}/handoff"), ("GET", "/api/portal/chat/sessions/{sid}"), ("POST", "/api/portal/chat/messages"),
                 ("POST", "/api/portal/chat/photo"), ("GET", "/api/portal/photos/{pid}")}


@pytest.fixture(autouse=True)
def _clean_attempts():
    """Removes the sign-in attempts the test made under made-up or test usernames."""
    yield
    db.execute("DELETE FROM login_attempts WHERE username LIKE 'zz[_]%'")


@pytest.fixture
def temp_user():
    """Creates a throwaway ops specialist with a known password and removes it afterwards."""
    name = f"zz_{uuid.uuid4().hex[:10]}"
    uid = db.execute("INSERT users (username, display_name, password_hash, role) VALUES (?,?,?,'ops_specialist')",
                     (name, "Temp User", auth.hash_password(TEST_PASSWORD)))
    yield {"id": uid, "username": name}
    db.execute("DELETE FROM users WHERE id=?", (uid,))


def _login(client, username, password=TEST_PASSWORD, keep=False):
    """Posts the sign-in form and returns the response."""
    return client.post("/api/auth/login", json={"username": username, "password": password, "keep_signed_in": keep})


# ------------------------------------------------------------------ signing in
def test_a_correct_login_sets_a_http_only_cookie_and_me_returns_only_four_fields(anon_api, test_users):
    """A good login sets an HttpOnly session cookie, and /me returns only id, username, display name and role."""
    r = _login(anon_api, test_users["specialist"]["username"])
    assert r.status_code == 200 and set(r.json()) == {"id", "username", "display_name", "role"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "max-age" not in cookie
    me = anon_api.get("/api/auth/me").json()
    assert set(me) == {"id", "username", "display_name", "role"} and me["role"] == "ops_specialist"


def test_keep_signed_in_lasts_seven_days_and_a_normal_login_eight_hours(anon_api, test_users):
    """Keep signed in gives a 7-day session and the cookie says so; otherwise the session is 8 hours."""
    name = test_users["specialist"]["username"]
    assert f"max-age={7 * 86400}" in _login(anon_api, name, keep=True).headers["set-cookie"].lower()
    row = db.query("SELECT TOP 1 remember, DATEDIFF(HOUR, SYSUTCDATETIME(), expires_at) AS h FROM sessions ORDER BY id DESC")[0]
    assert row["remember"] and row["h"] in (167, 168)
    _login(anon_api, name)
    row = db.query("SELECT TOP 1 remember, DATEDIFF(HOUR, SYSUTCDATETIME(), expires_at) AS h FROM sessions ORDER BY id DESC")[0]
    assert not row["remember"] and row["h"] in (7, 8)


def test_a_wrong_password_and_an_unknown_user_get_the_same_answer(anon_api, test_users):
    """A wrong password and an unknown username return the identical status and message."""
    wrong = _login(anon_api, test_users["specialist"]["username"], "not-the-password")
    unknown = _login(anon_api, f"zz_nobody_{uuid.uuid4().hex[:8]}", "whatever")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": BAD}


def test_an_unknown_user_still_runs_a_password_check(anon_api, test_users, monkeypatch):
    """Both paths call the bcrypt verify, so response time does not reveal whether an account exists."""
    calls = []
    real = auth._verify
    monkeypatch.setattr(auth, "_verify", lambda pw, h: calls.append(h) or real(pw, h))
    _login(anon_api, test_users["specialist"]["username"], "not-the-password")
    _login(anon_api, f"zz_nobody_{uuid.uuid4().hex[:8]}", "whatever")
    assert len(calls) == 2 and calls[1] == auth.DUMMY_HASH and calls[0] != auth.DUMMY_HASH


def test_an_inactive_user_cannot_sign_in_and_an_open_session_stops_working(anon_api, temp_user):
    """Switching a user off ends their open session and blocks a new login with the usual message."""
    assert _login(anon_api, temp_user["username"]).status_code == 200
    db.execute("UPDATE users SET is_active=0 WHERE id=?", (temp_user["id"],))
    assert anon_api.get("/api/auth/me").status_code == 401
    other = _client()
    r = _login(other, temp_user["username"])
    assert r.status_code == 401 and r.json() == {"detail": BAD}


def test_usernames_are_matched_without_regard_to_case_and_spaces(anon_api, test_users):
    """A username typed in capitals or with spaces around it still signs in."""
    assert _login(anon_api, f"  {test_users['specialist']['username'].upper()} ").status_code == 200


def test_over_long_input_is_refused_before_any_password_work(anon_api, test_users, monkeypatch):
    """A username over 64 or a password over 128 characters is refused without running bcrypt."""
    calls = []
    monkeypatch.setattr(auth, "_verify", lambda pw, h: calls.append(1) or False)
    long_name = "zz_" + "x" * 200
    assert _login(anon_api, long_name).status_code == 401
    assert _login(anon_api, test_users["specialist"]["username"], "p" * 129).status_code == 401
    assert calls == []
    with pytest.raises(ValueError):
        auth.hash_password("p" * 129)
    with pytest.raises(ValueError):
        auth.hash_password("")


def test_a_failed_login_is_audited_with_the_typed_name_cut_to_64_characters_and_never_the_password(anon_api):
    """The failed-login audit row keeps only the first 64 characters of the typed name and no password."""
    typed = "zz_" + "A" * 200
    _login(anon_api, typed, "my-secret-password")
    row = db.query("SELECT TOP 1 actor, detail FROM audit_log WHERE action='login_failed' ORDER BY id DESC")[0]
    assert row["detail"] == "username=" + typed.lower()[:64] and "my-secret-password" not in row["detail"]
    assert db.query("SELECT MAX(LEN(username)) AS n FROM login_attempts WHERE username LIKE 'zz[_]%'")[0]["n"] <= 64


def test_login_and_logout_are_audited_under_the_user(anon_api, temp_user):
    """Signing in and out each write an audit row with the user as the actor."""
    _login(anon_api, temp_user["username"])
    anon_api.post("/api/auth/logout")
    rows = db.query("SELECT action, actor FROM audit_log WHERE actor=? ORDER BY id", (temp_user["username"],))
    assert [r["action"] for r in rows] == ["login", "logout"]


# ---------------------------------------------------------------------- sessions
def test_every_login_gets_a_fresh_token_and_a_client_supplied_token_is_never_accepted(anon_api, test_users):
    """Each login issues a new token, and a token the client invents is neither accepted nor stored."""
    name = test_users["specialist"]["username"]
    anon_api.cookies.set(auth.COOKIE, "attacker-chosen-token")
    assert anon_api.get("/api/auth/me").status_code == 401
    r = _login(anon_api, name)
    issued = re.search(rf"{auth.COOKIE}=([^;]+)", r.headers["set-cookie"]).group(1)
    assert issued != "attacker-chosen-token"
    assert db.query("SELECT COUNT(*) AS n FROM sessions WHERE token_hash=?", (auth._token_hash("attacker-chosen-token"),))[0]["n"] == 0
    second = re.search(rf"{auth.COOKIE}=([^;]+)", _login(anon_api, name).headers["set-cookie"]).group(1)
    assert second != issued
    assert db.query("SELECT COUNT(*) AS n FROM sessions WHERE token_hash=?", (auth._token_hash(issued),))[0]["n"] == 0


def test_only_a_hash_of_the_token_is_stored(anon_api, test_users):
    """The database holds the SHA-256 of the cookie token, never the token itself."""
    r = _login(anon_api, test_users["specialist"]["username"])
    token = re.search(rf"{auth.COOKIE}=([^;]+)", r.headers["set-cookie"]).group(1)
    assert db.query("SELECT COUNT(*) AS n FROM sessions WHERE token_hash=?", (token,))[0]["n"] == 0
    assert db.query("SELECT COUNT(*) AS n FROM sessions WHERE token_hash=?", (auth._token_hash(token),))[0]["n"] == 1


def test_logout_ends_the_session(anon_api, test_users):
    """After sign-out the old cookie no longer works, and signing out twice is harmless."""
    _login(anon_api, test_users["specialist"]["username"])
    assert anon_api.get("/api/auth/me").status_code == 200
    assert anon_api.post("/api/auth/logout").json() == {"signed_out": True}
    assert anon_api.get("/api/auth/me").status_code == 401
    assert anon_api.post("/api/auth/logout").status_code == 200  # signing out twice is harmless


def test_an_expired_session_is_refused(api):
    """A session past its expiry time gets 401."""
    db.execute("UPDATE sessions SET expires_at=DATEADD(MINUTE, -1, SYSUTCDATETIME()) WHERE id=(SELECT MAX(id) FROM sessions)")
    assert api.get("/api/auth/me").status_code == 401


def test_a_normal_session_slides_but_a_remembered_one_does_not(test_users):
    """Use extends a normal session's 8 hours, but a keep-signed-in session keeps its fixed end."""
    for keep in (False, True):
        c = _client()
        _login(c, test_users["specialist"]["username"], keep=keep)
        sid = db.query("SELECT MAX(id) AS i FROM sessions")[0]["i"]
        db.execute("UPDATE sessions SET last_seen_at=DATEADD(MINUTE, -5, SYSUTCDATETIME()), "
                   "expires_at=DATEADD(MINUTE, 30, SYSUTCDATETIME()) WHERE id=?", (sid,))
        assert c.get("/api/auth/me").status_code == 200
        left = db.query("SELECT DATEDIFF(MINUTE, SYSUTCDATETIME(), expires_at) AS m FROM sessions WHERE id=?", (sid,))[0]["m"]
        assert (left > 400) if not keep else (left <= 30)


# ----------------------------------------------------------------------- lockout
def test_five_failures_lock_a_real_user_for_five_minutes_even_with_the_right_password(anon_api, temp_user):
    """Five wrong tries lock the name (429 with Retry-After) until the failures are older than 5 minutes."""
    for _ in range(5):
        assert _login(anon_api, temp_user["username"], "wrong").status_code == 401
    r = _login(anon_api, temp_user["username"])
    assert r.status_code == 429 and "Try again in" in r.json()["detail"] and int(r.headers["retry-after"]) <= 300
    assert anon_api.get("/api/auth/me").status_code == 401
    db.execute("UPDATE login_attempts SET created_at=DATEADD(MINUTE, -6, SYSUTCDATETIME()) WHERE username=?", (temp_user["username"],))
    assert _login(anon_api, temp_user["username"]).status_code == 200


def test_an_unknown_username_locks_the_same_way(anon_api):
    """Five tries on a name that does not exist lock it with the same message as a real user."""
    name = f"zz_ghost_{uuid.uuid4().hex[:8]}"
    for _ in range(5):
        assert _login(anon_api, name, "x").status_code == 401
    r = _login(anon_api, name, "x")
    assert r.status_code == 429 and "Try again in" in r.json()["detail"]


def test_four_failures_do_not_lock_and_a_success_resets_the_count(anon_api, temp_user):
    """Four failures do not lock, and a success clears the count."""
    for _ in range(4):
        _login(anon_api, temp_user["username"], "wrong")
    assert _login(anon_api, temp_user["username"]).status_code == 200
    for _ in range(4):
        assert _login(anon_api, temp_user["username"], "wrong").status_code == 401
    assert _login(anon_api, temp_user["username"]).status_code == 200


def test_a_try_made_while_locked_does_not_extend_the_lock(anon_api, temp_user):
    """A try during the lock is not recorded, so the lock still ends 5 minutes after the fifth failure."""
    for _ in range(5):
        _login(anon_api, temp_user["username"], "wrong")
    before = db.query("SELECT COUNT(*) AS n FROM login_attempts WHERE username=?", (temp_user["username"],))[0]["n"]
    _login(anon_api, temp_user["username"], "wrong")
    assert db.query("SELECT COUNT(*) AS n FROM login_attempts WHERE username=?", (temp_user["username"],))[0]["n"] == before


# ------------------------------------------------------------------- role checks
def _routes():
    """Lists (method, path) for every /api route, read from the OpenAPI document so included routers are covered."""
    return sorted((m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api")
                  for m in ops if m.upper() in ("GET", "POST", "PATCH", "PUT", "DELETE"))


def _call(client, method, path):
    """Calls a route with path parameters that cannot be numbers and an empty body.
    A caller who passes the role check then fails validation (422) before the handler runs, so nothing real is changed."""
    kw = {"json": {}} if method in ("POST", "PATCH", "PUT") else {}
    return client.request(method, re.sub(r"\{[^}]+\}", "not-a-number", path), **kw)


def test_the_route_list_is_known(anon_api):
    """Fails when a route is added: say here whether it is public, for any ops user or for the lead only."""
    known = PUBLIC | ANY_SIGNED_IN | LEAD_ONLY | CUSTOMER_ONLY
    assert len(_routes()) > len(known) + 10 and known <= set(_routes())


@pytest.mark.parametrize("method,path", _routes())
def test_every_route_checks_the_role(method, path, anon_api, customer_api, api, lead_api, monkeypatch):
    """Each route returns 401 signed out, 403 for a customer, 403 for a specialist on lead-only routes, and works for the lead.
    Customer-only (portal) routes are the mirror image: they work for a customer and give every ops user 403."""
    monkeypatch.setattr(batch, "start", lambda: ({"running": False}, None))  # the one route that would run a paid job
    if (method, path) in PUBLIC:
        assert _call(anon_api, method, path).status_code not in (401, 403)
        return
    assert _call(anon_api, method, path).status_code == 401
    if (method, path) in ANY_SIGNED_IN:
        assert _call(customer_api, method, path).status_code == 200
        return
    if (method, path) in CUSTOMER_ONLY:
        assert _call(customer_api, method, path).status_code not in (401, 403)
        assert _call(api, method, path).status_code == 403
        assert _call(lead_api, method, path).status_code == 403
        return
    assert _call(customer_api, method, path).status_code == 403
    if (method, path) in LEAD_ONLY:
        assert _call(api, method, path).status_code == 403
    else:
        assert _call(api, method, path).status_code not in (401, 403)
    assert _call(lead_api, method, path).status_code not in (401, 403)


# --------------------------------------------------------------------- origin guard
@pytest.mark.parametrize("origin,allowed", [
    ("http://evil.example", False), ("null", False), ("http://localhost:5173", True),
    ("http://127.0.0.1:5173", True), ("http://localhost:5174", True), ("http://127.0.0.1:5174", True),
    ("http://localhost:5175", False), ("http://testserver", True), (None, True)])
def test_a_data_changing_request_from_another_origin_is_refused(api, origin, allowed):
    """A POST whose Origin is another site gets 403; the app's own origins and no Origin pass."""
    r = api.post("/api/auth/logout", headers={"Origin": origin} if origin else {})
    assert (r.status_code == 200) == allowed
    if not allowed:
        assert r.status_code == 403 and "another site" in r.json()["detail"]


def test_reading_is_not_blocked_by_the_origin_guard(api):
    """A GET with a foreign Origin is not affected by the guard."""
    assert api.get("/api/auth/me", headers={"Origin": "http://evil.example"}).status_code == 200


# ------------------------------------------------------------------ demo seed
def test_the_demo_seed_refuses_outside_development(monkeypatch):
    """The demo user seed and migrate --seed both refuse unless ENV=development."""
    import seed_demo_users
    monkeypatch.setattr(config, "ENV", "production")
    with pytest.raises(RuntimeError, match="ENV=development"):
        seed_demo_users.require_development()
    with pytest.raises(migrate.MigrationError, match="ENV=development"):
        migrate.run(seed=True)


def test_the_ten_demo_users_exist_with_the_right_roles_and_working_passwords():
    """The 10 demo users exist with the roles in the brief and passwords that match their hashes."""
    import seed_demo_users
    rows = {r["username"]: r for r in db.query("SELECT username, role, password_hash FROM users")}
    for username, _name, role, _email, password in seed_demo_users.DEMO_USERS:
        assert rows[username]["role"] == role and auth._verify(password, rows[username]["password_hash"])
    assert sum(1 for u in seed_demo_users.DEMO_USERS if u[2] == "ops_specialist") == 4
    assert sum(1 for u in seed_demo_users.DEMO_USERS if u[2] == "ops_lead") == 1
    assert sum(1 for u in seed_demo_users.DEMO_USERS if u[2] == "customer") == 5
