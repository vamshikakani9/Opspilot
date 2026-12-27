"""Sign-in, sessions and role checks (BR-19).

Passwords are bcrypt hashes. The cookie holds a random token; only its SHA-256 is stored in `sessions`.
Roles: ops_specialist, ops_lead (people on the support team) and customer. Routes use `require_ops` / `require_lead`.
"""
import hashlib
import logging
import secrets

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import db
from .config import COOKIE_SECURE, WEBSITE_ORIGINS

log = logging.getLogger("opspilot")

COOKIE = "opspilot_session"
BCRYPT_COST = 12
MAX_PASSWORD = 128
MAX_USERNAME = 64
LOCK_AFTER = 5            # failed tries in the window that lock a username
LOCK_SECONDS = 300        # window and lock length: 5 minutes
SESSION_HOURS = 8         # sliding
REMEMBER_DAYS = 7         # fixed from sign-in
TOUCH_SECONDS = 60        # a sliding session is extended at most this often
OPS_ROLES = ("ops_specialist", "ops_lead")
BAD_LOGIN = "Username or password is incorrect"
# Origins the browser apps are served from (the OpsPilot and Lumo website Vite servers, the latter from config); a request
# from anywhere else that changes data is refused.
APP_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173", *WEBSITE_ORIGINS}

router = APIRouter(prefix="/api/auth", tags=["auth"])


def hash_password(password: str) -> str:
    """Returns the bcrypt hash of a password (cost 12). Refuses empty or over-long passwords before hashing."""
    if not password or len(password) > MAX_PASSWORD:
        raise ValueError(f"password must be 1 to {MAX_PASSWORD} characters")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(BCRYPT_COST)).decode("ascii")


# Checked when the username does not exist, so an unknown name costs the same time as a wrong password.
DUMMY_HASH = hash_password("opspilot-dummy-password")


def _verify(password: str, hashed: str) -> bool:
    """Checks a password against a bcrypt hash; a malformed hash counts as a mismatch."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        return False


def _token_hash(token: str) -> str:
    """Returns the SHA-256 hex of a session token, the only form that is stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(user_id: int, remember: bool = False) -> str:
    """Stores a new session with a fresh random token and returns the token.
    Always new: a token the client sends is never reused or accepted as a new session."""
    token = secrets.token_urlsafe(32)
    expires = "DATEADD(DAY, ?, SYSUTCDATETIME())" if remember else "DATEADD(HOUR, ?, SYSUTCDATETIME())"
    db.execute(f"INSERT sessions (token_hash, user_id, remember, expires_at) VALUES (?,?,?,{expires})",
               (_token_hash(token), user_id, 1 if remember else 0, REMEMBER_DAYS if remember else SESSION_HOURS))
    return token


def _lock_remaining(username: str) -> int:
    """Returns the seconds a typed username stays locked (0 if not locked).
    Locked means LOCK_AFTER failures within the window since its last success; unknown names count too."""
    rows = db.query(
        "SELECT TOP (?) DATEDIFF(SECOND, created_at, SYSUTCDATETIME()) AS age FROM login_attempts "
        "WHERE username=? AND succeeded=0 AND created_at > DATEADD(SECOND, -?, SYSUTCDATETIME()) "
        "AND created_at > ISNULL((SELECT MAX(created_at) FROM login_attempts WHERE username=? AND succeeded=1), '2000-01-01') "
        "ORDER BY id DESC", (LOCK_AFTER, username, LOCK_SECONDS, username))
    return max(1, LOCK_SECONDS - rows[-1]["age"]) if len(rows) >= LOCK_AFTER else 0


class LoginIn(BaseModel):
    """The sign-in form: the typed username and password, and whether to keep the session for 7 days."""
    username: str = Field(max_length=1000)
    password: str = Field(max_length=1000)
    keep_signed_in: bool = False


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    """Signs a person in and sets the session cookie. A wrong username and a wrong password look identical;
    5 failed tries lock the typed username for 5 minutes."""
    typed = body.username.strip().lower()
    key = typed[:MAX_USERNAME]
    wait = _lock_remaining(key)
    if wait:
        db.audit("anonymous", "login_locked", f"username={key}")
        minutes = -(-wait // 60)
        raise HTTPException(429, f"Too many failed attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
                            headers={"Retry-After": str(wait)})
    too_long = len(typed) > MAX_USERNAME or len(body.password) > MAX_PASSWORD
    rows = [] if too_long or not typed else db.query(
        "SELECT id, username, display_name, role, password_hash, is_active FROM users WHERE username=?", (typed,))
    user = rows[0] if rows else None
    # Over-long input is refused before any bcrypt work. Every other miss (unknown or inactive account) still runs one
    # bcrypt check against a dummy hash, so response time does not reveal whether the account exists.
    ok = not too_long and _verify(body.password, user["password_hash"] if user and user["is_active"] else DUMMY_HASH)
    if not (ok and user and user["is_active"]):
        db.execute("INSERT login_attempts (username, succeeded) VALUES (?, 0)", (key,))
        db.audit("anonymous", "login_failed", f"username={key}")
        raise HTTPException(401, BAD_LOGIN)
    db.execute("INSERT login_attempts (username, succeeded) VALUES (?, 1)", (key,))
    db.execute("DELETE FROM sessions WHERE expires_at < SYSUTCDATETIME()")
    db.execute("DELETE FROM login_attempts WHERE created_at < DATEADD(DAY, -1, SYSUTCDATETIME())")
    old = request.cookies.get(COOKIE)
    if old:
        db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(old),))
    token = create_session(user["id"], body.keep_signed_in)
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=COOKIE_SECURE, path="/",
                        max_age=REMEMBER_DAYS * 86400 if body.keep_signed_in else None)
    db.audit(user["username"], "login", "keep_signed_in" if body.keep_signed_in else "")
    return {k: user[k] for k in ("id", "username", "display_name", "role")}


@router.post("/logout")
def logout(request: Request, response: Response):
    """Ends the current session and clears the cookie; harmless when nobody is signed in."""
    token = request.cookies.get(COOKIE)
    if token:
        who = db.query("SELECT u.username FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",
                       (_token_hash(token),))
        db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))
        if who:
            db.audit(who[0]["username"], "logout")
    response.delete_cookie(COOKIE, path="/")
    return {"signed_out": True}


def current_user(request: Request) -> dict:
    """Returns the signed-in person (id, username, display_name, role) or raises 401.
    A browser-session login slides its 8 hours forward while in use; a remembered one does not."""
    token = request.cookies.get(COOKIE)
    rows = db.query(
        "SELECT u.id, u.username, u.display_name, u.role, s.id AS sid, s.remember, "
        "DATEDIFF(SECOND, s.last_seen_at, SYSUTCDATETIME()) AS idle FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token_hash=? AND s.expires_at > SYSUTCDATETIME() AND u.is_active=1", (_token_hash(token),)) if token else []
    if not rows:
        raise HTTPException(401, "Sign in required")
    r = rows[0]
    if not r["remember"] and r["idle"] >= TOUCH_SECONDS:
        db.execute("UPDATE sessions SET last_seen_at=SYSUTCDATETIME(), expires_at=DATEADD(HOUR, ?, SYSUTCDATETIME()) "
                   "WHERE id=?", (SESSION_HOURS, r["sid"]))
    return {k: r[k] for k in ("id", "username", "display_name", "role")}


CURRENT_USER = Depends(current_user)


def require_ops(user: dict = CURRENT_USER) -> dict:
    """Allows ops specialists and the ops lead; a customer gets 403."""
    if user["role"] not in OPS_ROLES:
        raise HTTPException(403, "This is only available to the support team.")
    return user


def require_customer(user: dict = CURRENT_USER) -> dict:
    """Allows only customers (the portal); an ops user gets 403."""
    if user["role"] != "customer":
        raise HTTPException(403, "This is only available to customers.")
    return user


def require_lead(user: dict = CURRENT_USER) -> dict:
    """Allows only the ops lead; everyone else signed in gets 403."""
    if user["role"] != "ops_lead":
        raise HTTPException(403, "Only the ops lead can do this.")
    return user


@router.get("/me")
def me(user: dict = CURRENT_USER):
    """Returns who is signed in: id, username, display name and role, nothing more."""
    return user


async def origin_guard(request: Request, call_next):
    """Refuses a data-changing request whose Origin header names another site (a cheap CSRF guard beside SameSite=Lax).
    A request with no Origin header (scripts, tests) passes; the cookie rules still apply."""
    origin = request.headers.get("origin")
    if request.method in ("POST", "PATCH", "PUT", "DELETE") and origin is not None:
        own = f"{request.url.scheme}://{request.headers.get('host', '')}"
        if origin not in APP_ORIGINS and origin != own:
            return JSONResponse({"detail": "Request blocked: it came from another site."}, status_code=403)
    return await call_next(request)
