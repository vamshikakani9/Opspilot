"""BR-27 A2: Forgot password and Reset password for Lumo customers (public routes, no AI involved).

The reset email's link is the customer's click. A token is random, lives 30 minutes, works once, and only its SHA-256 is stored.
Whether an account exists is never revealed: the answer to a request is always the same sentence, and every limit that
depends on an account is silent. Only customer accounts can reset here; ops users cannot."""
import secrets

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import auth, config, db, outbox
from .portal import SIGNUP_MIN_PASSWORD

TOKEN_MINUTES = config.RESET_TOKEN_MINUTES
ASK_TRIES, ASK_WINDOW_MINUTES = 5, 10        # requests one address may make
ACCOUNT_TRIES, ACCOUNT_WINDOW_MINUTES = 3, 60   # emails one account may be sent
USE_TRIES = 10                                # reset attempts one address may make in the window
NEUTRAL = (f"If that account exists, we have sent a link to the email address on it. The link works for {TOKEN_MINUTES} minutes. "
           "If nothing arrives, check your spam folder.")
BAD_TOKEN = "This reset link is not valid or has expired. Ask for a new one."
router = APIRouter(prefix="/api/auth", tags=["auth"])


class ForgotIn(BaseModel):
    """The Forgot password form: the username or email the customer remembers."""
    identifier: str = Field(max_length=200)


class ResetIn(BaseModel):
    """The Reset password form: the token from the link and the new password."""
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=auth.MAX_PASSWORD)


def _count_and_record(key: str, minutes: int) -> int:
    """Counts earlier attempts under a key (colon in it, so no username can collide) in the window, then records this one."""
    used = db.query("SELECT COUNT(*) AS n FROM login_attempts WHERE username = ? AND created_at > DATEADD(MINUTE, ?, SYSUTCDATETIME())",
                    (key, -minutes))[0]["n"]
    db.execute("INSERT login_attempts (username, succeeded) VALUES (?, 0)", (key,))
    return used


def _host(request: Request) -> str:
    """Returns the caller's address for rate limiting."""
    return request.client.host if request.client else "unknown"


def _body(link: str, name: str) -> str:
    """Writes the reset email: the link, how long it works and what to do if the customer did not ask; no password, no account data."""
    return (f"Hello {name},\n\nSomeone asked to reset the password of your Lumo account. To choose a new password, open this link:\n\n{link}\n\n"
            f"The link works for {TOKEN_MINUTES} minutes and can be used once. If you did not ask for this, ignore this email: "
            "your password stays as it is.\n\nLumo support")


@router.post("/forgot-password")
def forgot_password(body: ForgotIn, request: Request):
    """Starts a reset for a customer account and always answers with the same sentence, whether or not the account exists.
    Per-address overuse is a 429; per-account overuse, an inactive or non-customer account and a failed send are silent."""
    if _count_and_record(f"reset:{_host(request)}"[:64], ASK_WINDOW_MINUTES) >= ASK_TRIES:
        raise HTTPException(429, "Too many requests. Please try again in a few minutes.", headers={"Retry-After": str(ASK_WINDOW_MINUTES * 60)})
    who = body.identifier.strip().lower()
    rows = db.query("SELECT id, username, display_name, email FROM users WHERE role='customer' AND is_active=1 AND (username=? OR LOWER(email)=?)",
                    (who, who)) if who else []
    token = secrets.token_urlsafe(32)   # made for every request so an unknown account costs about the same
    out = {"message": NEUTRAL}
    if len(rows) != 1 or not rows[0]["email"]:
        db.audit("anonymous", "password_reset_requested", "no matching customer account", outcome="Nothing sent")
        return out
    user = rows[0]
    if _count_and_record(f"resetfor:{user['id']}", ACCOUNT_WINDOW_MINUTES) >= ACCOUNT_TRIES:
        db.audit("anonymous", "password_reset_requested", f"user={user['id']} too many requests", outcome="Not sent: too many requests for this account")
        return out
    db.execute("UPDATE password_resets SET used_at=SYSUTCDATETIME() WHERE user_id=? AND used_at IS NULL", (user["id"],))
    db.execute("INSERT password_resets (user_id, token_hash, expires_at) VALUES (?,?,DATEADD(MINUTE, ?, SYSUTCDATETIME()))",
               (user["id"], auth._token_hash(token), TOKEN_MINUTES))
    path = f"/reset-password?token={token}"
    link = f"{config.WEBSITE_URL}{path}"
    hidden = link if config.ENV == "development" else f"{config.WEBSITE_URL}/reset-password?token=[hidden]"
    try:
        outbox.deliver_notice("password_reset", user["email"], "Reset your Lumo password", _body(link, user["display_name"]),
                              stored_body=_body(hidden, user["display_name"]))
        db.audit("anonymous", "password_reset_requested", f"user={user['id']}", outcome="Reset email sent")
    except Exception:  # noqa: BLE001  (a failed send is recorded in the outbox; the customer is not told whether it worked)
        db.audit("anonymous", "password_reset_requested", f"user={user['id']}", outcome="The reset email could not be sent")
        return out
    if config.ENV == "development":   # the demo has no real inbox: the page offers the link itself (never outside development)
        out["demo_link"] = path
    return out


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request):
    """Sets a new password when the token is valid, unused and unexpired, then ends every session of that account.
    The token is claimed in one UPDATE, so it works once even if used twice at the same moment. It does not sign anyone in."""
    if _count_and_record(f"resetuse:{_host(request)}"[:64], ASK_WINDOW_MINUTES) >= USE_TRIES:
        raise HTTPException(429, "Too many attempts. Please try again in a few minutes.", headers={"Retry-After": str(ASK_WINDOW_MINUTES * 60)})
    if len(body.password) < SIGNUP_MIN_PASSWORD:   # checked before the token is touched, so a short password does not burn the link
        raise HTTPException(422, f"Choose a password of at least {SIGNUP_MIN_PASSWORD} characters.")
    hashed = auth.hash_password(body.password)
    claimed = db.query(
        "UPDATE password_resets SET used_at=SYSUTCDATETIME() OUTPUT inserted.user_id AS user_id "
        "WHERE token_hash=? AND used_at IS NULL AND expires_at > SYSUTCDATETIME() "
        "AND user_id IN (SELECT id FROM users WHERE role='customer' AND is_active=1)", (auth._token_hash(body.token),))
    if not claimed:
        db.audit("anonymous", "password_reset_failed", "invalid, used or expired token", outcome="Refused")
        raise HTTPException(400, BAD_TOKEN)
    uid = claimed[0]["user_id"]
    username = db.query("SELECT username FROM users WHERE id=?", (uid,))[0]["username"]
    db.execute("UPDATE users SET password_hash=? WHERE id=?", (hashed, uid))
    db.execute("UPDATE password_resets SET used_at=SYSUTCDATETIME() WHERE user_id=? AND used_at IS NULL", (uid,))
    db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    db.execute("DELETE FROM login_attempts WHERE username=?", (username,))   # a lock from earlier wrong tries must not block the new password
    db.audit(username, "password_reset_completed", f"user={uid}", outcome="Password changed, all sessions ended")
    return {"ok": True}
