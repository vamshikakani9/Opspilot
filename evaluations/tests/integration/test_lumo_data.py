"""BR-27 step A1: the mock Lumo data (orders, plan, invoices), ownership-checked lookups and the read-only customer pages."""
import json
import uuid

import pytest
import seed_lumo_data

from app import config, db, lumo
from app.auth import hash_password

SAFE_ORDER_KEYS = {"order_number", "items", "status", "carrier", "tracking_number", "shipped_at", "estimated_delivery", "delivered_at", "created_at"}
SECRET = "ZZ-SECRET-ADDRESS 99 Hidden Road"


@pytest.fixture
def two(test_users):
    """The test customer (A) and a second customer (B), each with one order; B is removed afterwards. Returns their ids and order numbers."""
    a = test_users["customer"]["id"]
    db.execute("DELETE FROM users WHERE username='zz_lumo_b'")
    b = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_lumo_b','Other Customer',?,'customer','zz_lumo_b@example.com')",
                   (hash_password("longenough1"),))
    db.execute("DELETE FROM orders WHERE customer_id=?", (a,))

    def order(cid, status="shipped"):
        """Inserts an order for a customer with a secret address and returns its number."""
        oid = db.execute("INSERT orders (customer_id, items, total, status, carrier, tracking_number, shipping_address, estimated_delivery) "
                         "VALUES (?, 'Lumo Glasses', 349, ?, 'DHL', 'TRK123', ?, '2027-01-05')", (cid, status, SECRET))
        return db.query("SELECT order_number FROM orders WHERE id=?", (oid,))[0]["order_number"]
    out = {"a": a, "b": b, "order_a": order(a), "order_b": order(b), "make": order}
    yield out
    db.execute("DELETE FROM users WHERE id=?", (b,))
    db.execute("DELETE FROM orders WHERE customer_id=?", (a,))
    db.execute("DELETE FROM invoices WHERE customer_id=?", (a,))
    db.execute("DELETE FROM subscriptions WHERE customer_id=?", (a,))


# ------------------------------------------------------------------ lookups
def test_an_own_order_comes_back_with_the_safe_fields_only(two):
    """Exactly the safe keys: no address, no total, no customer id."""
    r = lumo.get_order_status(two["a"], two["order_a"], "zz_test_customer")
    assert r["found"] is True and set(r) == SAFE_ORDER_KEYS | {"found"}
    assert r["status"] == "shipped" and r["carrier"] == "DHL" and r["tracking_number"] == "TRK123"
    assert SECRET not in json.dumps(r) and "total" not in r and "customer_id" not in r


def test_someone_elses_unknown_and_malformed_numbers_all_look_the_same(two):
    """Another customer's order, a number that does not exist and junk text each return exactly {"found": False}."""
    for number in (two["order_b"], "LUMO-99999", "LUMO-1", "'; DROP TABLE orders;--", "", None):
        assert lumo.get_order_status(two["a"], number, "zz_test_customer") == {"found": False}


def test_the_lookup_is_case_and_space_tolerant(two):
    """A lower-case number with spaces around it still finds the customer's own order."""
    assert lumo.get_order_status(two["a"], f"  {two['order_a'].lower()} ", "zz_test_customer")["found"] is True


def test_every_lookup_is_audited_with_the_actor_and_ticket(two, make_ticket, side_effect_cleanup):
    """One order_lookup row per call: who asked, which number, found or not, tied to the ticket; the address never appears."""
    tid = make_ticket("Where is it", "order please", "zz_lumo@example.com")
    lumo.get_order_status(two["a"], two["order_a"], "system", ticket_id=tid)
    lumo.get_order_status(two["a"], two["order_b"], "system", ticket_id=tid)
    rows = db.query("SELECT actor, detail, outcome FROM audit_log WHERE ticket_id=? AND action='order_lookup' ORDER BY id", (tid,))
    assert [r["actor"] for r in rows] == ["system", "system"]
    assert rows[0]["detail"] == f"order={two['order_a']} found=True" and rows[0]["outcome"] == f"Order looked up: {two['order_a']} · shipped"
    assert rows[1]["detail"].endswith("found=False") and rows[1]["outcome"].endswith("not found")
    assert SECRET not in json.dumps(rows)


def test_order_numbers_are_found_in_free_text():
    """LUMO-##### is pulled out by code, upper-cased, distinct, in order of appearance."""
    assert lumo.order_numbers_in("Where is lumo-20791? Also LUMO-20792 and LUMO-20791 again, not LUMO-123.") == ["LUMO-20791", "LUMO-20792"]
    assert lumo.order_numbers_in("") == [] and lumo.order_numbers_in(None) == []


# ------------------------------------------------------------------ the customer pages
def test_the_orders_page_lists_only_the_customers_own_orders(two, customer_api):
    """A sees their one order, with exactly the safe keys; B's order and the secret address are nowhere in the response."""
    r = customer_api.get("/api/portal/orders")
    assert r.status_code == 200
    (o,) = r.json()
    assert o["order_number"] == two["order_a"] and set(o) == SAFE_ORDER_KEYS | {"can_change_address", "address_undo", "warranty_until"}
    assert two["order_b"] not in r.text and SECRET not in r.text and "shipping_address" not in r.text and '"total"' not in r.text


def test_orders_are_newest_first(two, customer_api):
    """A second, later order is listed before the first."""
    later = two["make"](two["a"], "packed")
    assert [o["order_number"] for o in customer_api.get("/api/portal/orders").json()] == [later, two["order_a"]]


def test_the_account_page_shows_plan_and_invoices_and_nothing_else(two, customer_api):
    """Key sets of the plan and invoices; another customer's invoices never appear; a customer with no plan gets null."""
    assert customer_api.get("/api/portal/account").json() == {"plan": None, "invoices": [], "can_change": False, "plan_action": None, "email_hint": None}
    sub = db.execute("INSERT subscriptions (customer_id, plan_code, status, renews_at) VALUES (?, 'ai_pro_monthly', 'active', '2027-02-01')", (two["a"],))
    db.execute("INSERT invoices (customer_id, subscription_id, description, amount) VALUES (?,?, 'Lumo AI Pro, monthly', 9)", (two["a"], sub))
    db.execute("INSERT invoices (customer_id, description, amount) VALUES (?, 'Other customer invoice', 9)", (two["b"],))
    d = customer_api.get("/api/portal/account").json()
    assert set(d["plan"]) == {"plan", "plan_label", "status", "renews_at", "paused_until"}
    assert d["plan"]["plan_label"] == "Lumo AI Pro, monthly" and d["plan"]["status"] == "active"
    (inv,) = d["invoices"]
    assert set(inv) == {"invoice_number", "order_number", "description", "amount", "issued_at"} and inv["amount"] == 9.0
    assert "Other customer" not in json.dumps(d)


def test_ops_users_and_visitors_cannot_use_the_pages(api, lead_api, anon_api):
    """Ops users get 403 and a signed-out visitor 401 on both pages."""
    for client, code in ((api, 403), (lead_api, 403), (anon_api, 401)):
        for path in ("/api/portal/orders", "/api/portal/account"):
            assert client.get(path).status_code == code


# ------------------------------------------------------------------ sample data and the demo seed
def test_sample_data_gives_one_packed_order_one_active_plan_and_two_invoices(two):
    """create_sample_data adds exactly that, and a second call adds nothing."""
    db.execute("DELETE FROM orders WHERE customer_id=?", (two["a"],))
    lumo.create_sample_data(two["a"])
    lumo.create_sample_data(two["a"])
    (o,) = lumo.list_orders(two["a"])
    assert o["status"] == "packed" and o["order_number"].startswith("LUMO-")
    assert lumo.get_plan(two["a"])["status"] == "active"
    assert len(lumo.list_invoices(two["a"])) == 2


@pytest.mark.parametrize("env,expected", [("development", 1), ("production", 0), ("", 0)])
def test_sign_up_gets_sample_data_only_in_development(env, expected, anon_api, monkeypatch, side_effect_cleanup):
    """A new account has one order in development and none in any other environment."""
    monkeypatch.setattr(config, "ENV", env)
    n = uuid.uuid4().hex[:8]
    try:
        r = anon_api.post("/api/portal/signup", json={"name": "Pat Doe", "email": f"zz_lumo_{n}@example.com", "username": f"zz_lumo_{n}", "password": "longenough1"})
        assert r.status_code == 201
        assert db.query("SELECT COUNT(*) AS n FROM orders WHERE customer_id=?", (r.json()["id"],))[0]["n"] == expected
    finally:
        db.execute("DELETE FROM users WHERE username LIKE 'zz[_]lumo[_]%' AND username <> 'zz_lumo_b'")
        db.execute("DELETE FROM login_attempts WHERE username LIKE 'signup:%'")


def test_the_demo_customers_have_varied_orders():
    """The test database was seeded: Priya shipped, Tom packed, Lena delayed, Arjun delivered, Maria out for delivery; Priya, Lena and Maria have AI Pro."""
    want = {"priya.cust": "shipped", "tom.cust": "packed", "lena.cust": "delayed", "arjun.cust": "delivered", "maria.cust": "out_for_delivery"}
    for username, status in want.items():
        rows = db.query("SELECT o.status FROM orders o JOIN users u ON u.id = o.customer_id WHERE u.username=?", (username,))
        assert [r["status"] for r in rows] == [status], username
    assert db.query("SELECT COUNT(*) AS n FROM subscriptions s JOIN users u ON u.id = s.customer_id WHERE u.username IN ('priya.cust','lena.cust','maria.cust')")[0]["n"] == 3


def test_the_demo_seed_refuses_outside_development_and_is_safe_to_repeat(monkeypatch):
    """require_development stops it elsewhere; running it again fills nobody because every demo customer already has orders."""
    import pyodbc
    with pyodbc.connect(config.DB_CONN, autocommit=True) as c:
        assert seed_lumo_data.seed(c.cursor()) == 0
    monkeypatch.setattr(config, "ENV", "production")
    with pytest.raises(RuntimeError), pyodbc.connect(config.DB_CONN, autocommit=True) as c:
        seed_lumo_data.seed(c.cursor())


# ------------------------------------------------------------------ database rules
@pytest.mark.parametrize("table", ["orders", "subscriptions", "invoices", "password_resets", "pending_actions"])
def test_the_analytics_user_cannot_read_the_new_tables(table):
    """None of the Phase A tables is granted to opspilot_ro (the address and reset tokens live here)."""
    import pyodbc

    import server
    with pyodbc.connect(server.CONN, autocommit=True) as c:
        cur = c.cursor()
        cur.execute("EXECUTE AS USER = 'opspilot_ro'")
        try:
            with pytest.raises(pyodbc.Error):
                cur.execute(f"SELECT TOP 1 * FROM dbo.{table}")
        finally:
            cur.execute("REVERT")


def test_migration_017_is_safe_to_apply_again_and_deleting_a_customer_deletes_their_data(two):
    """Re-running the migrations keeps the tables; deleting a customer cascades to their orders."""
    import migrate
    migrate.run(conn=config.DB_CONN)
    assert db.query("SELECT COUNT(*) AS n FROM sys.tables WHERE name IN ('orders','subscriptions','invoices','password_resets','pending_actions')")[0]["n"] == 5
    db.execute("DELETE FROM users WHERE id=?", (two["b"],))
    assert db.query("SELECT COUNT(*) AS n FROM orders WHERE customer_id=?", (two["b"],))[0]["n"] == 0


def test_order_numbers_come_from_the_sequence_and_stay_unique(two):
    """Orders made without a number get LUMO-##### from the database, all different, never in the demo range below 20800."""
    nums = [two["make"](two["a"]) for _ in range(3)]
    assert len(set(nums)) == 3 and all(lumo.ORDER_NUMBER.match(n) and int(n[5:]) >= 20800 for n in nums)
