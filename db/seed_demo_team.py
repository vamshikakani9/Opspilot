"""DEMO ONLY: gives the 5 demo ops users their expertise and capacity, and the 5 demo customers a few past tickets.

Needs the demo users to exist (seed_demo_users runs first) and refuses unless ENV=development, like the users seed.
Past tickets are idempotent by (customer email, subject); resolved ones name the ops user who handled them, so
the history and similar-ticket checks have something to find. Called by `python db/migrate.py --seed`.
"""
from datetime import UTC, datetime, timedelta

import seed_demo_users

# username -> (max open tickets, main categories, also-handles categories); the lead covers every category
TEAM = {
    "anita.ops": (8, ("billing",), ("account",)),
    "rahul.ops": (8, ("technical",), ("account",)),
    "meera.ops": (8, ("account",), ("technical",)),
    "vikram.ops": (8, ("shipping",), ("billing",)),
    "sara.lead": (5, ("other",), ("billing", "account", "shipping", "technical")),
}

# (customer email, subject, body, category, priority, sentiment, summary, handled by, days since created, days since resolved or None if still open)
PAST_TICKETS = [
    ("priya@northwind.example", "Invoice INV-20512 shows the wrong tax rate", "Our invoice INV-20512 charges 20% tax but we are exempt. Please correct it and reissue.",
     "billing", "medium", "neutral", "Invoice INV-20512 has the wrong tax rate; wants it corrected and reissued.", "anita.ops", 30, 27),
    ("priya@northwind.example", "Checkout API returns 502 intermittently", "Our payment call to your API fails with a 502 about once in twenty requests since Monday.",
     "technical", "high", "negative", "Checkout API call returns 502 about 5% of the time since Monday.", "rahul.ops", 14, 12),
    ("tom@tailspin.example", "Order #88213 arrived with items missing", "Order #88213 arrived today but two of the four items are missing from the box.",
     "shipping", "medium", "negative", "Order #88213 arrived with two of four items missing.", "vikram.ops", 12, 8),
    ("lena@fabrikam.example", "Add a second admin to our account", "How do I make a colleague an admin on our company account?",
     "account", "low", "neutral", "Asks how to add a second admin to the company account.", "meera.ops", 20, 19),
    ("lena@fabrikam.example", "Webhook deliveries arrive late", "Webhook events reach our server up to ten minutes after they happen. They used to be instant.",
     "technical", "medium", "neutral", "Webhook events arrive up to ten minutes late.", "rahul.ops", 9, 6),
    ("lena@fabrikam.example", "Dashboard export is very slow", "Exporting the monthly dashboard takes over five minutes and sometimes times out.",
     "technical", "medium", "neutral", "Monthly dashboard export takes over five minutes and sometimes times out.", "rahul.ops", 3, None),
    ("arjun@contoso.example", "Cannot enable single sign-on", "The single sign-on switch under Settings is greyed out for our admin account.",
     "account", "high", "negative", "Single sign-on switch is greyed out for the admin account.", "meera.ops", 25, 23),
    ("arjun@contoso.example", "Duplicate charge on our last invoice", "We were charged twice for our November invoice. Please refund one payment.",
     "billing", "high", "negative", "Charged twice for the November invoice; wants one payment refunded.", "anita.ops", 2, None),
    ("maria@adatum.example", "Two-factor codes rejected for two users", "Two of our users get 'invalid code' on every two-factor attempt since yesterday.",
     "account", "high", "negative", "Two users' two-factor codes are rejected on every attempt.", "anita.ops", 16, 15),
    ("maria@adatum.example", "Package for order #66010 never arrived", "Order #66010 shows as delivered but nobody here received it.",
     "shipping", "medium", "negative", "Order #66010 is marked delivered but was not received.", "vikram.ops", 40, 35),
]


def seed(cur) -> int:
    """Adds the team profiles and the past tickets that are missing, links tickets to customer accounts, and returns how many tickets were added."""
    seed_demo_users.require_development()
    ids = {r[0]: r[1] for r in cur.execute("SELECT username, id FROM dbo.users").fetchall()}
    for username, (max_open, main, also) in TEAM.items():
        if username not in ids:
            continue
        uid = ids[username]
        if not cur.execute("SELECT 1 FROM dbo.ops_profiles WHERE user_id=?", (uid,)).fetchone():
            cur.execute("INSERT dbo.ops_profiles (user_id, max_open) VALUES (?,?)", (uid, max_open))
        for level, cats in (("main", main), ("also", also)):
            for cat in cats:
                if not cur.execute("SELECT 1 FROM dbo.ops_expertise WHERE user_id=? AND category=?", (uid, cat)).fetchone():
                    cur.execute("INSERT dbo.ops_expertise (user_id, category, level) VALUES (?,?,?)", (uid, cat, level))
    now, added = datetime.now(UTC).replace(tzinfo=None), 0
    for email, subject, body, cat, prio, sent, summary, who, age, resolved_age in PAST_TICKETS:
        if who not in ids or cur.execute("SELECT 1 FROM dbo.tickets WHERE customer_email=? AND subject=?", (email, subject)).fetchone():
            continue
        created = now - timedelta(days=age)
        resolved = now - timedelta(days=resolved_age) if resolved_age is not None else None
        cur.execute("INSERT dbo.tickets (customer_email, subject, body, category, priority, sentiment, summary, status, created_at, resolved_at, "
                    "assigned_to, assignment_reason, assignment_source, assigned_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (email, subject, body, cat, prio, sent, summary, "resolved" if resolved else "triaged", created, resolved, ids[who],
                     f"Demo history: handled by {who}", "manual", created))
        added += 1
    # Link tickets to the customer account with the same email (the same backfill as migration 011; safe to repeat).
    cur.execute("UPDATE t SET customer_user_id = u.id FROM dbo.tickets t JOIN dbo.users u ON u.role = 'customer' AND u.email = t.customer_email "
                "WHERE t.customer_user_id IS NULL")
    return added
