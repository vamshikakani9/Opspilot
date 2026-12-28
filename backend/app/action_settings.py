"""BR-27: the ops lead's per-action switches. Each one controls only what the AI may do for customers on that action
(the AI reply and, in later steps, the proposals and card actions). Pages a customer can always open, such as Forgot password, never depend on it.

A switch with no stored row is on in development (the demo) and off everywhere else, except those in DEFAULT_OFF, which are always off until switched on."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import auth, config, db

ACTIONS = {"order_status": "AI order status reply", "password_reset": "AI password reset reply", "plan_change": "AI plan change proposal", "address_change": "AI address change proposal", "invoice_resend": "AI invoice resend proposal", "warranty_lookup": "Warranty lookup", "photo_check": "Photo damage check"}
DEFAULT_OFF = {"warranty_lookup", "photo_check"}   # off until the lead switches it on, in development too (Phase A2 actions)
LEAD_USER = Depends(auth.require_lead)
router = APIRouter(prefix="/api/settings", tags=["settings"])


class SwitchIn(BaseModel):
    """One action switch."""
    enabled: bool


def _key(action: str) -> str:
    """Returns the app_settings key that holds an action's switch."""
    return f"action_{action}_enabled"


def is_enabled(action: str) -> bool:
    """Reads one action switch: the stored value, or on in development and off otherwise when nothing is stored."""
    rows = db.query("SELECT setting_value FROM app_settings WHERE setting_key=?", (_key(action),))
    if rows:
        return rows[0]["setting_value"].strip() == "1"
    return config.ENV == "development" and action not in DEFAULT_OFF


def _view() -> dict:
    """Lists every action with its title and whether it is on, as the Settings page shows them."""
    return {name: {"title": title, "enabled": is_enabled(name)} for name, title in ACTIONS.items()}


@router.get("/actions")
def get_switches(user: dict = LEAD_USER):
    """Shows the action switches (ops lead only)."""
    return _view()


@router.put("/actions/{action}")
def put_switch(action: str, body: SwitchIn, user: dict = LEAD_USER):
    """Turns one action on or off as the signed-in lead, audited with the old and new value; an unknown action is a 404."""
    if action not in ACTIONS:
        raise HTTPException(404, "unknown action")
    before = is_enabled(action)
    if before != body.enabled:
        value = "1" if body.enabled else "0"
        if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key=?", (_key(action),)):
            db.execute("UPDATE app_settings SET setting_value=?, updated_by=?, updated_at=SYSUTCDATETIME() WHERE setting_key=?",
                       (value, user["username"], _key(action)))
        else:
            db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES (?,?,?)", (_key(action), value, user["username"]))
        db.audit(user["username"], "settings_changed", f"{_key(action)}: {'on' if before else 'off'} -> {'on' if body.enabled else 'off'}",
                 outcome=f"{ACTIONS[action]} switched {'on' if body.enabled else 'off'}")
    return _view()
