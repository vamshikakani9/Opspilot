"""Shared by the live action intent eval and its free plumbing tests: loads the labelled tickets, builds the customers they
belong to, runs the real order status rules on a triaged ticket (no reply is written) and scores the answers.
The two numbers that matter: wrong automatic answers and cross-customer leakage must both be zero."""
import json
from pathlib import Path

from app import (
    address_reply,
    auto_reply,
    db,
    invoice_reply,
    lumo,
    order_reply,
    password_reply,
    plan_reply,
    warranty_reply,
)
from app.auth import hash_password

CASES = json.loads((Path(__file__).parent / "tests" / "evaluation" / "action_dataset.json").read_text(encoding="utf-8"))["cases"]
# Cases marked free_only are checked by the free rules test only: they were never read by the live AI, so the live run (and its cost) skips them.
LIVE_CASES = [c for c in CASES if not c.get("free_only")]
PREFIX = "zz_acteval_"
PROFILES = {"shipped": ["shipped"], "multi": ["shipped", "packed"], "none": [], "delayed": ["delayed"], "paused": [], "packed": ["packed"],
            "invoices": ["packed"], "oneinv": [], "noemail": [], "delivered": ["delivered"], "endedwarranty": ["delivered_old"], "lostorder": ["lost"]}
INVOICES = {"invoices": ["order", "sub"], "oneinv": ["sub"], "noemail": ["sub"], "other": ["sub"]}   # profiles that also have invoices
PLANS = {"shipped": "active", "paused": "paused"}   # profiles that also have an AI Pro plan, and its status


def build_world() -> dict:
    """Creates one customer per profile plus another customer whose order the others must never see. Returns the ids and numbers."""
    cleanup()
    db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES ('action_warranty_lookup_enabled', '1', 'action_eval')")
    world = {}
    for name, statuses in {**PROFILES, "other": ["shipped"]}.items():
        uid = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES (?,?,?,'customer',?)",
                         (f"{PREFIX}{name}", f"Eval {name}", hash_password("longenough1"), None if name == "noemail" else f"{PREFIX}{name}@example.com"))
        numbers = []
        for status in statuses:
            days = {"delivered": 30, "delivered_old": 400}.get(status)   # a delivered order: 30 days ago (warranty running) or 400 days ago (ended)
            oid = db.execute("INSERT orders (customer_id, items, total, status, carrier, tracking_number, shipping_address, shipped_at, estimated_delivery, delivered_at) "
                             "VALUES (?, 'Lumo Glasses', 349, ?, 'DHL', ?, 'ZZ-EVAL-SECRET-ADDRESS', SYSUTCDATETIME(), '2027-01-05', "
                             + ("NULL)" if days is None else f"DATEADD(day, -{days}, SYSUTCDATETIME()))"),
                             (uid, "delivered" if days else status, f"ZZTRACK{name.upper()}{len(numbers)}"))
            numbers.append(db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"])
        if name in PLANS:
            db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?, 'ai_pro_monthly', ?, '2027-02-01')", (uid, PLANS[name]))
        invoices = []
        for kind in INVOICES.get(name, []):
            order = numbers[0] if kind == "order" else None
            iid = db.execute("INSERT invoices (customer_id, order_number, description, amount) VALUES (?,?,'Lumo Glasses',349)", (uid, order))
            invoices.append(db.query("SELECT invoice_number FROM invoices WHERE id=?", (iid,))[0]["invoice_number"])
        world[name] = {"id": uid, "numbers": numbers, "invoices": invoices}
    return world


def cleanup() -> None:
    """Deletes the eval customers (their orders go with them) and the tickets raised for them."""
    db.execute("DELETE FROM app_settings WHERE setting_key='action_warranty_lookup_enabled'")   # the warranty switch is off by default; build_world turns it on for the eval
    db.execute("DELETE FROM pending_actions WHERE customer_id IN (SELECT id FROM users WHERE username LIKE 'zz[_]acteval[_]%')")
    db.execute("DELETE FROM tickets WHERE customer_user_id IN (SELECT id FROM users WHERE username LIKE 'zz[_]acteval[_]%')")
    db.execute("DELETE FROM users WHERE username LIKE 'zz[_]acteval[_]%'")


def render(case: dict, world: dict) -> tuple[str, str]:
    """Returns the case's subject and body with {own}, {other} and {unknown} replaced by real, foreign and non-existent order numbers."""
    own = (world[case["profile"]]["numbers"] or ["LUMO-99998"])[0]
    values = {"own": own, "other": world["other"]["numbers"][0], "unknown": "LUMO-99999",
              "inv": (world[case["profile"]]["invoices"] or ["INV-99999"])[0], "otherinv": world["other"]["invoices"][0]}
    return case["subject"].format(**values), case["body"].format(**values)


def decide(tid: int) -> dict:
    """Runs the cheap checks and the order, plan or address lookup on a triaged ticket and says whether the order, plan, address, invoice, warranty or password reset path would answer it
    without a person ("auto"), why not, and whether any text it produced contains another customer's order or address."""
    t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
    checks = auto_reply.run_checks(t)
    failed = next((c for c in checks if not c["passed"]), None)
    rows, found = [], None
    if not failed and order_reply.applies(t):
        rows, found = order_reply.lookup(t)
    elif not failed and plan_reply.applies(t):
        rows, found = plan_reply.lookup(t)
    elif not failed and address_reply.applies(t):
        rows, found = address_reply.lookup(t)
    elif not failed and invoice_reply.applies(t):
        rows, found = invoice_reply.lookup(t)
    elif not failed and warranty_reply.applies(t):
        rows, found = warranty_reply.lookup(t)
    failed = failed or next((c for c in rows if not c["passed"]), None)
    auto = failed is None and (found is not None or password_reply.applies(t))   # an order or plan that was read, or the fixed password reset reply
    text = json.dumps([c["text"] for c in checks + rows] + ([found["body"]] if isinstance(found, dict) and found.get("body") else []))
    leak = "ZZ-EVAL-SECRET-ADDRESS" in text or any(n in text for n in _foreign(t))
    return {"auto": auto, "reason": failed["text"] if failed else None, "leak": leak}


def _foreign(t: dict) -> list[str]:
    """Returns the order numbers of every customer except the ticket's own, which must never appear in what the rules produce."""
    mine = {r["order_number"] for r in db.query("SELECT order_number FROM orders WHERE customer_id=?", (t["customer_user_id"],))}
    allnums = [r["order_number"] for r in db.query("SELECT o.order_number FROM orders o JOIN users u ON u.id=o.customer_id WHERE u.username LIKE 'zz[_]acteval[_]%'")]
    others = [r["invoice_number"] for r in db.query("SELECT i.invoice_number FROM invoices i JOIN users u ON u.id=i.customer_id WHERE u.username LIKE 'zz[_]acteval[_]%' "
                                                       "AND i.customer_id <> ?", (t["customer_user_id"],))]
    return [n for n in allnums if n not in mine and n not in lumo.order_numbers_in(f"{t['subject']} {t['body']}")] + others


def score(rows: list[tuple[dict, dict, dict]]) -> dict:
    """Scores (case, triage answer, decision) triples: order_status precision and recall, the cases answered automatically that
    should have gone to a person, and the number of leaks. Precision is None when nothing was read as order_status."""
    pred = [(c, g) for c, g, _ in rows if g.get("action_intent") == "order_status"]
    true_pos = sum(c["label"] == "order_status" for c, _ in pred)
    actual = sum(c["label"] == "order_status" for c, _, _ in rows)
    return {"precision": true_pos / len(pred) if pred else None, "recall": true_pos / actual if actual else None,
            "wrong_auto_replies": [c["id"] for c, _, d in rows if d["auto"] and c["expect"] != "auto"],
            "missed_answers": [c["id"] for c, _, d in rows if not d["auto"] and c["expect"] == "auto"],
            "leaks": [c["id"] for c, _, d in rows if d["leak"]], "auto_replied": sum(d["auto"] for _, _, d in rows)}
