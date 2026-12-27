"""BR-26: customer sign-up for the Lumo website. Real test database, no Claude calls."""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import auth, config, db, portal
from app.main import app

PASSWORD = "longenough1"


@pytest.fixture(autouse=True)
def _clean(side_effect_cleanup):
    """Removes the accounts, sessions, tickets and sign-up attempts a test made, before and after it."""
    def wipe():
        """Deletes everything this file's tests create (all names start with zz_su)."""
        db.execute("DELETE FROM tickets WHERE customer_user_id IN (SELECT id FROM users WHERE username LIKE 'zz[_]su%')")
        db.execute("DELETE FROM users WHERE username LIKE 'zz[_]su%'")
        db.execute("DELETE FROM login_attempts WHERE username LIKE 'signup:%'")
    wipe()
    yield
    wipe()


def _body(**over):
    """A valid sign-up body with a fresh username and email."""
    n = uuid.uuid4().hex[:8]
    return {"name": "Pat Doe", "email": f"zz_su_{n}@example.com", "username": f"zz_su_{n}", "password": PASSWORD, **over}


def _row(username):
    """Reads one user row by username."""
    rows = db.query("SELECT * FROM users WHERE username=?", (username,))
    return rows[0] if rows else None


def test_signup_creates_a_customer_and_signs_them_in(anon_api):
    """201, role customer, a bcrypt hash of the password, the details stored (username lower-case), and the cookie works straight away."""
    body = _body(username=f"ZZ_SU_{uuid.uuid4().hex[:6]}")
    r = anon_api.post("/api/portal/signup", json=body)
    assert r.status_code == 201
    assert set(r.json()) == {"id", "username", "display_name", "role"} and r.json()["role"] == "customer"
    row = _row(body["username"].lower())
    assert row["role"] == "customer" and row["display_name"] == "Pat Doe" and row["email"] == body["email"] and row["is_active"]
    assert row["password_hash"].startswith("$2") and PASSWORD not in row["password_hash"] and auth._verify(PASSWORD, row["password_hash"])
    assert anon_api.get("/api/auth/me").json()["username"] == body["username"].lower()
    assert anon_api.get("/api/portal/tickets").json() == []


def test_signup_can_never_create_an_ops_account(anon_api):
    """A body that asks for a role is ignored: the account is a customer, and the support team's routes stay closed to it."""
    body = _body(role="ops_lead")
    assert anon_api.post("/api/portal/signup", json=body).status_code == 201
    assert _row(body["username"])["role"] == "customer"
    assert anon_api.get("/api/audit").status_code == 403 and anon_api.get("/api/tickets").status_code == 403


def test_a_new_account_can_raise_a_ticket(anon_api):
    """The signed-up customer raises a ticket through the existing portal route, with the account's own email."""
    body = _body()
    anon_api.post("/api/portal/signup", json=body)
    r = anon_api.post("/api/portal/tickets", data={"subject": "Languages", "body": "Which languages does live translation support?"})
    assert r.status_code == 201
    assert db.query("SELECT customer_email, created_via FROM tickets WHERE id=?", (r.json()["id"],))[0] == {"customer_email": body["email"], "created_via": "portal"}


def test_a_taken_username_or_email_gets_one_generic_message(anon_api, test_users):
    """Duplicates (any letter case, and ops usernames too) give 409 with the same wording, so nobody can learn who has an account."""
    first = _body()
    assert anon_api.post("/api/portal/signup", json=first).status_code == 201
    other = TestClient(app)
    same_user = other.post("/api/portal/signup", json=_body(username=first["username"].upper()))
    same_mail = other.post("/api/portal/signup", json=_body(email=first["email"].upper()))
    ops_name = other.post("/api/portal/signup", json=_body(username="zz_test_lead"))
    assert [r.status_code for r in (same_user, same_mail, ops_name)] == [409, 409, 409]
    assert len({r.json()["detail"] for r in (same_user, same_mail, ops_name)}) == 1
    assert "username" not in same_user.json()["detail"].lower().split("different")[0]
    assert db.query("SELECT COUNT(*) AS n FROM users WHERE username LIKE 'zz[_]su%'")[0]["n"] == 1


@pytest.mark.parametrize("over,words", [
    ({"password": "short7!"}, "at least 8"), ({"password": "x" * 129}, "password"), ({"password": ""}, "password"),
    ({"email": "not-an-email"}, "valid email"), ({"username": "ab"}, "username"), ({"username": "has space"}, "username"),
    ({"username": "x" * 33}, "username"), ({"name": "   "}, "name")])
def test_invalid_details_are_refused_and_nothing_is_saved(over, words, anon_api):
    """Short or over-long passwords, bad emails and usernames and a blank name give 422 and no account."""
    r = anon_api.post("/api/portal/signup", json=_body(**over))
    assert r.status_code == 422
    assert words in str(r.json()["detail"]).lower()
    assert db.query("SELECT COUNT(*) AS n FROM users WHERE username LIKE 'zz[_]su%'")[0]["n"] == 0


def test_signup_is_audited_without_the_password_or_email(anon_api):
    """One customer_signup audit row names the new user; neither the password nor the email is in it."""
    body = _body()
    anon_api.post("/api/portal/signup", json=body)
    rows = db.query("SELECT actor, detail, outcome FROM audit_log WHERE action='customer_signup' ORDER BY id DESC")
    assert rows[0]["actor"] == body["username"] and PASSWORD not in str(rows[0]) and body["email"] not in str(rows[0])


def test_too_many_attempts_from_one_address_are_refused_and_other_addresses_are_not():
    """The 6th attempt in the window gets 429 (refused attempts count too); a different address is unaffected."""
    one = TestClient(app, client=("203.0.113.7", 5000))
    codes = [one.post("/api/portal/signup", json=_body(password="x")).status_code for _ in range(6)]
    assert codes == [422] * 5 + [429]
    r = one.post("/api/portal/signup", json=_body())
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert db.query("SELECT COUNT(*) AS n FROM users WHERE username LIKE 'zz[_]su%'")[0]["n"] == 0
    other = TestClient(app, client=("203.0.113.8", 5000))
    assert other.post("/api/portal/signup", json=_body()).status_code == 201
    db.execute("DELETE FROM login_attempts WHERE username LIKE 'signup:%'")


def test_the_signup_limit_comes_from_config_and_the_default_is_unchanged(monkeypatch):
    """Default 30 an hour is 5 per 10 minutes (as before); a higher setting allows more attempts before the 429; bad values fall back to 30."""
    assert config.SIGNUP_RATE_LIMIT_PER_HOUR == 30 and portal.signup_tries() == 5
    assert [config.parse_signup_per_hour(v) for v in (None, "", "abc", "0", "-5", "10001", "120", " 60 ")] == [30, 30, 30, 30, 30, 30, 120, 60]
    monkeypatch.setattr(config, "SIGNUP_RATE_LIMIT_PER_HOUR", 120)
    assert portal.signup_tries() == 20
    one = TestClient(app, client=("203.0.113.21", 5000))
    codes = [one.post("/api/portal/signup", json=_body(password="x")).status_code for _ in range(21)]
    assert codes == [422] * 20 + [429]
    monkeypatch.setattr(config, "SIGNUP_RATE_LIMIT_PER_HOUR", 6)
    assert portal.signup_tries() == 1
    db.execute("DELETE FROM login_attempts WHERE username LIKE 'signup:%'")


def test_the_rate_limit_key_cannot_be_a_username():
    """Attempts are stored under 'signup:<address>', which the username rule can never produce, so signing in cannot be locked out by it."""
    assert not auth.BAD_LOGIN == "" and ":" not in "zz_su_abc"
    assert not portal._USERNAME.match("signup:203.0.113.7")


# ------------------------------------------------------------------ the website's origin
@pytest.mark.parametrize("origin,status", [("http://localhost:5174", 201), ("http://127.0.0.1:5174", 201), ("http://evil.example", 403), ("http://localhost:5199", 403)])
def test_the_website_origin_may_post_and_others_may_not(origin, status):
    """The origin guard accepts the Lumo website's origins (from config) and still refuses any other site."""
    r = TestClient(app).post("/api/portal/signup", json=_body(), headers={"Origin": origin})
    assert r.status_code == status


def test_the_allowed_origins_come_from_config_and_the_old_ones_stay():
    """auth.APP_ORIGINS holds the OpsPilot app's two origins plus every configured website origin; config holds the website's."""
    assert {"http://localhost:5173", "http://127.0.0.1:5173", *config.WEBSITE_ORIGINS} == auth.APP_ORIGINS
    assert {"http://localhost:5174", "http://127.0.0.1:5174"} <= set(config.WEBSITE_ORIGINS)


def test_the_browser_preflight_from_the_website_is_answered():
    """CORS lets the website's origin through for the sign-up call (a same-origin proxy normally avoids the preflight)."""
    r = TestClient(app).options("/api/portal/signup", headers={"Origin": "http://localhost:5174", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:5174"
