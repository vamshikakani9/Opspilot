"""DEMO ONLY: seeds the 10 demo accounts (5 ops users, 5 customers) with passwords printed in the requirement brief.

These passwords are public. The seed refuses to run unless ENV=development, so it can never create them on a real
system by accident. Existing usernames are left exactly as they are (no password reset).
Called by `python db/migrate.py --seed`.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import config  # noqa: E402
from app.auth import hash_password  # noqa: E402

# (username, display name, role, email, password)
DEMO_USERS = [
    ("anita.ops", "Anita Rao", "ops_specialist", None, "Anita@Ops26"),
    ("rahul.ops", "Rahul Verma", "ops_specialist", None, "Rahul@Ops26"),
    ("meera.ops", "Meera Iyer", "ops_specialist", None, "Meera@Ops26"),
    ("vikram.ops", "Vikram Singh", "ops_specialist", None, "Vikram@Ops26"),
    ("sara.lead", "Sara Thomas", "ops_lead", None, "Sara@Lead26"),
    ("priya.cust", "Priya Raman", "customer", "priya@northwind.example", "Priya@Cust26"),
    ("tom.cust", "Tom Becker", "customer", "tom@tailspin.example", "Tom@Cust26"),
    ("lena.cust", "Lena Fischer", "customer", "lena@fabrikam.example", "Lena@Cust26"),
    ("arjun.cust", "Arjun Mehta", "customer", "arjun@contoso.example", "Arjun@Cust26"),
    ("maria.cust", "Maria Lopez", "customer", "maria@adatum.example", "Maria@Cust26"),
]


def require_development() -> None:
    """Raises RuntimeError unless ENV=development, because the demo passwords are public."""
    if config.ENV != "development":
        raise RuntimeError("Refusing to create the demo users: set ENV=development to allow DEMO ONLY accounts.")


def seed(cur) -> int:
    """Inserts the demo users that do not exist yet and returns how many were added."""
    require_development()
    added = 0
    for username, name, role, email, password in DEMO_USERS:
        if cur.execute("SELECT 1 FROM dbo.users WHERE username=?", (username,)).fetchone():
            continue
        cur.execute("INSERT dbo.users (username, display_name, password_hash, role, email) VALUES (?,?,?,?,?)",
                    (username, name, hash_password(password), role, email))
        added += 1
    return added
