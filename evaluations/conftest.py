import json
import os
import sys
from pathlib import Path

import pytest
from dotenv import load_dotenv

import features
from helpers import TEST_PASSWORD, signed_in_client

os.environ.setdefault("AUTO_REPLY_POLLER", "0")  # tests call auto_send.send_due() themselves
os.environ["AUTO_TRIAGE"] = "0"  # forced, not defaulted: run_report passes on the user's settings. Tests that want it monkeypatch app.main.AUTO_TRIAGE; set before app.config is imported
# The demo settings (1-minute hold, 1-minute auto-close) must not change what the tests see: force the defaults, like AUTO_TRIAGE.
os.environ["AUTO_CLOSE_MINUTES"] = "4320"
os.environ["REOPEN_DAYS"] = "7"
os.environ["AUTO_REPLY_HOLD_MINUTES"] = "5"
# Without RUN_LIVE_EVALS=1 the tests must never hold a real key: with one, tests that create tickets (and their background
# analysis) would make paid Claude calls. A placeholder is read as "no key" by app.config.
if os.environ.get("RUN_LIVE_EVALS") != "1":
    os.environ["ANTHROPIC_API_KEY"] = "sk-ant-placeholder..."

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "backend", ROOT / "mcp_server", ROOT / "db"):
    sys.path.insert(0, str(p))
load_dotenv(ROOT / ".env")

import testdb  # noqa: E402  (db/ is on the path above; pure string handling, safe before the app loads)

# The tests never touch the dev database: DB_CONN is replaced by the _test one before app.config is imported.
os.environ["DB_CONN"] = testdb.test_conn(os.environ.get("TEST_DB_CONN") or os.environ.get("DB_CONN"))
os.environ["ENV"] = "development"  # lets the test database get the DEMO ONLY users; only reached for a _test database
os.environ["AUTO_REPLY_HOLD_MINUTES"] = "5"  # a hold set in a developer's own settings must not change what the tests expect
os.environ["SIGNUP_RATE_LIMIT_PER_HOUR"] = "30"  # likewise for the sign-up limit
if not testdb.is_test_database(os.environ["DB_CONN"]):
    pytest.exit(f"Refusing to run: the test database name must end in {testdb.SUFFIX}, got {testdb.database_name(os.environ['DB_CONN'])!r}.", returncode=3)


def _build_test_database() -> None:
    """Creates, migrates and seeds the _test database (a no-op when it is up to date) and checks it is the one in use.
    Stops the run if the connection does not really point at a _test database."""
    import migrate
    from app import config, db
    if not testdb.is_test_database(config.DB_CONN):
        pytest.exit("Refusing to run: the app is not connected to a _test database.", returncode=3)
    migrate.run(conn=config.DB_CONN, seed=True)
    name = db.query("SELECT DB_NAME() AS n")[0]["n"]
    if not name.lower().endswith(testdb.SUFFIX):
        pytest.exit(f"Refusing to run: connected to database {name!r}, not a {testdb.SUFFIX} one.", returncode=3)


def _real_key() -> bool:
    k = os.getenv("ANTHROPIC_API_KEY", "")
    return k.startswith("sk-ant-") and "..." not in k and "placeholder" not in k


def pytest_configure(config):
    """Registers the feature markers and builds the _test database before any test runs."""
    for name, description in features.FEATURES.items():
        config.addinivalue_line("markers", f"{name}: feature: {description}")
    _build_test_database()


def pytest_addoption(parser):
    parser.addoption("--results-json", default=None,
                     help="write one record per test (feature, layer, outcome, message) to this JSON file")


# nodeid -> {"feature", "layer", "live"}, filled at collection and read by the results recorder below
_INFO: dict[str, dict] = {}
_RESULTS: dict[str, dict] = {}


def pytest_collection_modifyitems(config, items):
    run_live = os.getenv("RUN_LIVE_EVALS") == "1" and _real_key()
    skip = pytest.mark.skip(reason="live eval: set RUN_LIVE_EVALS=1 and a real ANTHROPIC_API_KEY (spends money)")
    unmapped = []
    for item in items:
        path = Path(str(item.fspath))
        layer = next((k for k in ("unit", "integration", "evaluation") if k in path.parts), "other")
        if layer != "other":
            item.add_marker(getattr(pytest.mark, layer))
        feature = features.feature_for(path.name, item.name)
        if feature is None:
            unmapped.append(path.name)
        else:
            item.add_marker(getattr(pytest.mark, feature))
        _INFO[item.nodeid] = {"feature": feature, "layer": layer, "live": item.get_closest_marker("live") is not None}
        if "live" in item.keywords and not run_live:
            item.add_marker(skip)
    if unmapped:
        raise pytest.UsageError(
            "Test file(s) not assigned to a feature: " + ", ".join(sorted(set(unmapped)))
            + ". Add them to FILE_FEATURE in evaluations/features.py.")


def _short_message(report) -> str:
    crash = getattr(report.longrepr, "reprcrash", None)
    if crash is not None:
        return crash.message.strip().splitlines()[0][:500] if crash.message.strip() else ""
    return str(report.longrepr)[:500] if report.longrepr else ""


def pytest_runtest_logreport(report):
    info = _INFO.get(report.nodeid, {"feature": None, "layer": "other", "live": False})
    base = {"nodeid": report.nodeid, **info}
    if report.when == "call":
        _RESULTS[report.nodeid] = {**base, "outcome": report.outcome, "duration": report.duration,
                                   "message": _short_message(report) if report.failed else "",
                                   "detail": report.longreprtext[-3000:] if report.failed else ""}
    elif report.when == "setup" and report.outcome != "passed":
        if report.skipped:
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
            _RESULTS[report.nodeid] = {**base, "outcome": "skipped", "duration": report.duration,
                                       "message": reason.removeprefix("Skipped: "), "detail": ""}
        else:
            _RESULTS[report.nodeid] = {**base, "outcome": "error", "duration": report.duration,
                                       "message": "setup failed: " + _short_message(report),
                                       "detail": report.longreprtext[-3000:]}
    elif report.when == "teardown" and report.failed:
        prior = _RESULTS.get(report.nodeid, {**base, "duration": 0.0})
        _RESULTS[report.nodeid] = {**prior, "outcome": "error", "message": "teardown failed: " + _short_message(report),
                                   "detail": report.longreprtext[-3000:]}


def pytest_sessionfinish(session):
    out = session.config.getoption("--results-json")
    if out:
        Path(out).write_text(json.dumps(list(_RESULTS.values()), indent=1), encoding="utf-8")


@pytest.fixture
def side_effect_cleanup():
    """Remove audit_log / api_usage rows created by a test (and nothing else)."""
    from app import db
    a = db.query("SELECT ISNULL(MAX(id),0) AS m FROM audit_log")[0]["m"]
    u = db.query("SELECT ISNULL(MAX(id),0) AS m FROM api_usage")[0]["m"]
    yield
    db.execute("DELETE FROM audit_log WHERE id > ?", (a,))
    db.execute("DELETE FROM api_usage WHERE id > ?", (u,))


@pytest.fixture
def make_ticket(side_effect_cleanup):
    """Insert a temporary ticket; it and its replies are deleted after the test."""
    from app import db
    created = []

    def _make(subject="EVAL temp ticket", body="temporary body", email="eval@example.com"):
        tid = db.execute("INSERT tickets (customer_email, subject, body) VALUES (?,?,?)", (email, subject, body))
        created.append(tid)
        return tid

    yield _make
    for tid in created:   # a ticket that another test ticket points to as "similar" cannot be deleted first
        db.execute("UPDATE tickets SET similar_ticket_id=NULL WHERE similar_ticket_id=?", (tid,))
    for tid in created:
        db.execute("DELETE FROM outbox WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM replies WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM tickets WHERE id=?", (tid,))


@pytest.fixture(scope="session", autouse=True)
def _reviewer_off_for_older_tests():
    """Switches the AI reviewer off for the whole run, so tests written before it existed see no extra AI call; its own tests switch it on."""
    from app import db
    if db.query("SELECT 1 AS x FROM app_settings WHERE setting_key='reviewer_enabled'"):
        db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='reviewer_enabled'")
    else:
        db.execute("INSERT app_settings (setting_key, setting_value, updated_by) VALUES ('reviewer_enabled', '0', 'tests')")
    yield
    db.execute("DELETE FROM app_settings WHERE setting_key='reviewer_enabled'")


@pytest.fixture(scope="session")
def test_users():
    """Creates one temporary user per role for the whole run and deletes them (and their sessions) at the end."""
    from app import db
    from app.auth import hash_password
    pw, users = hash_password(TEST_PASSWORD), {}
    for key, role in (("specialist", "ops_specialist"), ("lead", "ops_lead"), ("customer", "customer")):
        name = f"zz_test_{key}"
        db.execute("DELETE FROM users WHERE username=?", (name,))
        uid = db.execute("INSERT users (username, display_name, password_hash, role) VALUES (?,?,?,?)",
                         (name, f"Test {key}", pw, role))
        users[key] = {"id": uid, "username": name, "role": role}
    yield users
    for u in users.values():
        db.execute("DELETE FROM users WHERE id=?", (u["id"],))


@pytest.fixture
def api(test_users):
    """A client signed in as an ops specialist, the usual caller of the ops routes."""
    return signed_in_client(test_users["specialist"])


@pytest.fixture
def lead_api(test_users):
    """A client signed in as the ops lead."""
    return signed_in_client(test_users["lead"])


@pytest.fixture
def customer_api(test_users):
    """A client signed in as a customer."""
    return signed_in_client(test_users["customer"])


@pytest.fixture
def anon_api():
    """A client that is not signed in."""
    return signed_in_client()
