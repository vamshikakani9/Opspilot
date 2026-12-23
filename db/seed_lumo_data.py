"""DEMO ONLY: gives the 5 demo customers varied Lumo orders, an AI Pro plan and invoices, so every action has something to show.

Needs the demo users (seed_demo_users runs first) and refuses unless ENV=development. A customer who already has
orders is left exactly as they are, so it is safe to run twice. Called by `python db/migrate.py --seed`.
"""
from datetime import UTC, datetime, timedelta

import seed_demo_users

# username -> (order number, items, total, status, carrier, tracking, days since shipped or None, days until delivery (negative = late/past))
ORDERS = {
    "priya.cust": ("LUMO-20791", "Lumo Glasses (clear lenses)", 349, "shipped", "DHL", "DHL4471920038", 2, 3),
    "tom.cust": ("LUMO-20792", "Lumo Glasses (prescription lenses)", 349, "packed", None, None, None, 5),
    "lena.cust": ("LUMO-20793", "Lumo Glasses (sun lenses)", 349, "delayed", "UPS", "1Z88F4410312", 9, -4),
    "arjun.cust": ("LUMO-20794", "Lumo Glasses (clear lenses)", 349, "delivered", "DHL", "DHL4471920512", 8, -2),
    "maria.cust": ("LUMO-20795", "Lumo Glasses (clear lenses)", 349, "out_for_delivery", "UPS", "1Z88F4410877", 3, 0),
}
# username -> (plan, status) for the customers who have AI Pro
PLANS = {"priya.cust": ("ai_pro_yearly", "active"), "lena.cust": ("ai_pro_monthly", "active"), "maria.cust": ("ai_pro_monthly", "active")}


def seed(cur) -> int:
    """Adds the demo orders, plans and invoices for customers without orders and returns how many customers were filled."""
    seed_demo_users.require_development()
    now = datetime.now(UTC).replace(tzinfo=None)
    filled = 0
    for username, (number, items, total, status, carrier, tracking, shipped_days, eta_days) in ORDERS.items():
        row = cur.execute("SELECT id FROM dbo.users WHERE username=? AND role='customer'", (username,)).fetchone()
        if not row or cur.execute("SELECT 1 FROM dbo.orders WHERE customer_id=?", (row[0],)).fetchone():
            continue
        uid = row[0]
        shipped = now - timedelta(days=shipped_days) if shipped_days is not None else None
        delivered = now - timedelta(days=2) if status == "delivered" else None
        cur.execute("INSERT dbo.orders (order_number, customer_id, items, total, status, carrier, tracking_number, shipping_address, shipped_at, "
                    "estimated_delivery, delivered_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (number, uid, items, total, status, carrier, tracking, "12 Sample Street, Springfield", shipped,
                     (now + timedelta(days=eta_days)).date(), delivered, now - timedelta(days=(shipped_days or 0) + 2)))
        cur.execute("INSERT dbo.invoices (customer_id, order_number, description, amount) VALUES (?,?,?,?)", (uid, number, items, total))
        if username in PLANS:
            plan, plan_status = PLANS[username]
            renews = (now + timedelta(days=30)).date()
            sub = cur.execute("INSERT dbo.subscriptions (customer_id, plan_code, status, renews_at) OUTPUT inserted.id VALUES (?,?,?,?)",
                              (uid, plan, plan_status, renews)).fetchone()[0]
            cur.execute("INSERT dbo.invoices (customer_id, subscription_id, description, amount) VALUES (?,?,?,?)",
                        (uid, sub, "Lumo AI Pro, yearly" if plan.endswith("yearly") else "Lumo AI Pro, monthly", 90 if plan.endswith("yearly") else 9))
        filled += 1
    return filled
