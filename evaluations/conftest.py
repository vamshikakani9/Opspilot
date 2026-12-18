import os
import sys
from pathlib import Path

import pytest
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "backend", ROOT / "mcp_server", ROOT / "db"):
    sys.path.insert(0, str(p))
load_dotenv(ROOT / ".env")


def _real_key() -> bool:
    k = os.getenv("ANTHROPIC_API_KEY", "")
    return k.startswith("sk-ant-") and "..." not in k and "placeholder" not in k


def pytest_collection_modifyitems(config, items):
    run_live = os.getenv("RUN_LIVE_EVALS") == "1" and _real_key()
    skip = pytest.mark.skip(reason="live eval: set RUN_LIVE_EVALS=1 and a real ANTHROPIC_API_KEY (spends money)")
    for item in items:
        parts = Path(str(item.fspath)).parts
        for kind in ("unit", "integration", "evaluation"):
            if kind in parts:
                item.add_marker(getattr(pytest.mark, kind))
        if "live" in item.keywords and not run_live:
            item.add_marker(skip)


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
    for tid in created:
        db.execute("DELETE FROM outbox WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM replies WHERE ticket_id=?", (tid,))
        db.execute("DELETE FROM tickets WHERE id=?", (tid,))


@pytest.fixture
def api():
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app)
