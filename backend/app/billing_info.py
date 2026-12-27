"""BR-29: lets the AI auto-answer GENERAL billing and account questions (prices, plans, payment methods, how to change a setting).

It is a plug-in with one switch (default off, read live per ticket). With the switch off nothing here changes any decision.
When on, a billing or account ticket may pass the category check only if it is a plain question about how things work,
is read with at least 90% confidence, and says nothing about this customer's own money or account state.
Action requests never come here (they use the self-service actions), and the reviewer agent always checks these replies."""
import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from . import auth, config, db

router = APIRouter(prefix="/api", tags=["billing-info"])
LEAD_USER = Depends(auth.require_lead)
SETTING_KEY = "billing_info_enabled"
CATEGORIES = ("billing", "account")
# A plain how-to question about changing the email is allowed on this path (it is blocked everywhere else).
ALLOWED_PHRASES = ("change my email",)
ALLOWED_TEXT = "General {kind} question – allowed by the billing/account switch"
PERSON_TEXT = "Billing ticket about the customer's own payment – a person answers"
# Anything that is about this customer's own money or account state. When in doubt a person answers, so the list is wide.
_OWN = re.compile(
    r"\brefund(?:s|ed|ing)?\b|\bcharge[sd]?\b|\bcharging\b|\bcharged\b|\bdouble\b|\bdispute[sd]?\b|\bchargeback\b|\bfraud\w*|\bunauthori[sz]ed\b"
    r"|\bpayment (?:failed|declined|didn'?t|did not|was declined|issue|problem)\b|\bdeclined\b|\bovercharg\w*|\bmoney back\b|\bbilled (?:twice|wrong|incorrectly)\b"
    r"|\bINV-?\d+|\bORD-?\d+|\binvoice\s*#?\s*\d+|\border\s*#?\s*\d+|[$£€]\s?\d|\b\d+(?:\.\d\d)?\s?(?:usd|eur|gbp|dollars|pounds|euros)\b"
    r"|\b(?:my|our) (?:account|profile|login)\b.{0,30}\b(?:locked|hacked|compromised|stolen|suspended|blocked|disabled|breached)\b"
    r"|\b(?:locked|hacked|compromised|stolen|suspended)\b.{0,30}\b(?:my|our) account\b|\bsomeone (?:else )?(?:used|accessed|logged)\b"
    r"|\bmy (?:payment|card|bank|invoice|bill|statement|order|transaction)s?\b|\bwrong (?:amount|charge|invoice|bill)\b|\bnot (?:received|working) .{0,20}\bpayment\b",
    re.I)


class SettingIn(BaseModel):
    """The billing and account switch."""
    enabled: bool


# ------------------------------------------------------------------ the switch
def enabled() -> bool:
    """Reads the lead's billing/account switch live (off unless the row says 1, also when the row is missing)."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key=?", (SETTING_KEY,))
    return bool(rows) and rows[0]["setting_value"].strip() == "1"


def _view() -> dict:
    """The switch as the Settings page shows it, with the higher confidence this path needs."""
    return {"enabled": enabled(), "threshold": config.BILLING_INFO_THRESHOLD}


@router.get("/settings/billing-info")
def get_setting(user: dict = LEAD_USER):
    """Shows the billing/account switch (ops lead only)."""
    return _view()


@router.put("/settings/billing-info")
def put_setting(body: SettingIn, user: dict = LEAD_USER):
    """Turns the switch on or off as the signed-in lead, audited with the old and new value; it applies from the next ticket."""
    before = enabled()
    if before != body.enabled:
        value = "1" if body.enabled else "0"
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (SETTING_KEY,)):
            db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key=?",
                       (value, user["username"], SETTING_KEY))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?, ?, ?)", (SETTING_KEY, value, user["username"]))
        db.audit(user["username"], "settings_changed", f"{SETTING_KEY}: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"AI answers to general billing and account questions switched {'on' if body.enabled else 'off'}")
    return _view()


# ------------------------------------------------------------------ the decision helpers
def applies(t: dict, is_action: bool) -> bool:
    """Tells whether this ticket takes the billing/account path: the switch is on, it is a billing or account ticket, and it is not an action request."""
    return t["category"] in CATEGORIES and not is_action and enabled()


def own_term(text: str) -> str | None:
    """Returns the first sign that the text is about the customer's own money or account state, or None for a general question."""
    m = _OWN.search(text.replace("\u2019", "'"))
    return m.group(0) if m else None


def category_check(t: dict, text: str) -> tuple[bool, str]:
    """Returns (passed, words ops sees) for a ticket on this path: a general question passes, anything about the customer's own payment or account does not."""
    if own_term(text):
        return False, PERSON_TEXT
    return True, ALLOWED_TEXT.format(kind=t["category"])
