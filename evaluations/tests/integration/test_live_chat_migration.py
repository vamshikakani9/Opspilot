"""Migration 025 (live chat tables): the columns, the analytics user cannot read them, and no existing table is changed."""
import re
from pathlib import Path

import pyodbc
import pytest

from app import config, db

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "025_live_chat.sql"


def _columns(table: str) -> dict[str, dict]:
    """Returns the columns of a table by name with their type and whether they accept NULL."""
    rows = db.query("SELECT c.name, t.name AS type, c.is_nullable AS nullable FROM sys.columns c "
                    "JOIN sys.types t ON t.user_type_id = c.user_type_id WHERE c.object_id = OBJECT_ID(?)", (f"dbo.{table}",))
    return {r["name"]: r for r in rows}


def test_chat_sessions_has_the_planned_columns():
    """The session table has id, owner, status, the ticket link (null until handed over) and both times, and the photo-consent flag."""
    cols = _columns("chat_sessions")
    assert set(cols) == {"id", "customer_user_id", "status", "ticket_id", "created_at", "last_at", "photo_consent"}
    assert [n for n, c in cols.items() if c["nullable"]] == ["ticket_id"]


def test_chat_messages_has_the_planned_columns():
    """The message table has the public columns and the three staff-only ones and the optional photo link, all of which accept NULL."""
    cols = _columns("chat_messages")
    assert set(cols) == {"id", "session_id", "role", "body", "created_at", "outcome", "held_draft", "sources", "photo_id"}
    assert {n for n, c in cols.items() if c["nullable"]} == {"outcome", "held_draft", "sources", "photo_id"}


def test_status_and_role_only_accept_the_allowed_words():
    """A bad status or role is refused by the database; every allowed word is accepted."""
    uid = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_chat_mig', 'Chat Mig', 'x', 'customer', 'zz_chat_mig@example.com')")
    try:
        for status in ("open", "answered", "handed_off", "closed"):
            db.execute("INSERT chat_sessions (customer_user_id, status) VALUES (?, ?)", (uid, status))
        with pytest.raises(pyodbc.IntegrityError):
            db.execute("INSERT chat_sessions (customer_user_id, status) VALUES (?, 'bogus')", (uid,))
        sid = db.query("SELECT TOP 1 id FROM chat_sessions WHERE customer_user_id = ?", (uid,))[0]["id"]
        for role in ("customer", "ai", "system"):
            db.execute("INSERT chat_messages (session_id, role, body) VALUES (?, ?, 'hello')", (sid, role))
        with pytest.raises(pyodbc.IntegrityError):
            db.execute("INSERT chat_messages (session_id, role, body) VALUES (?, 'agent', 'hello')", (sid,))
    finally:
        db.execute("DELETE FROM users WHERE id = ?", (uid,))
    assert db.query("SELECT COUNT(*) AS n FROM chat_sessions WHERE customer_user_id = ?", (uid,))[0]["n"] == 0


def test_deleting_a_customer_deletes_their_chats():
    """The messages and sessions go with the customer, and a new session starts open with no ticket."""
    uid = db.execute("INSERT users (username, display_name, password_hash, role, email) VALUES ('zz_chat_mig2', 'Chat Mig', 'x', 'customer', 'zz_chat_mig2@example.com')")
    sid = db.execute("INSERT chat_sessions (customer_user_id) VALUES (?)", (uid,))
    db.execute("INSERT chat_messages (session_id, role, body) VALUES (?, 'customer', 'hi')", (sid,))
    row = db.query("SELECT status, ticket_id FROM chat_sessions WHERE id = ?", (sid,))[0]
    assert row["status"] == "open" and row["ticket_id"] is None
    db.execute("DELETE FROM users WHERE id = ?", (uid,))
    assert db.query("SELECT COUNT(*) AS n FROM chat_messages WHERE session_id = ?", (sid,))[0]["n"] == 0


@pytest.mark.parametrize("table", ["chat_sessions", "chat_messages"])
def test_the_analytics_user_cannot_read_the_chat_tables(table):
    """Neither chat table is granted to opspilot_ro, so analytics can never read a conversation."""
    with pyodbc.connect(config.DB_CONN, autocommit=True) as c:
        cur = c.cursor()
        cur.execute("EXECUTE AS USER = 'opspilot_ro'")
        try:
            with pytest.raises(pyodbc.Error):
                cur.execute(f"SELECT TOP 1 * FROM dbo.{table}")
        finally:
            cur.execute("REVERT")


def test_the_migration_only_adds_new_tables():
    """The file creates the two tables and indexes and never alters, drops or grants anything else."""
    sql = MIGRATION.read_text(encoding="utf-8")
    code = "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())
    assert not re.search(r"(?i)\b(ALTER\s+TABLE|DROP|GRANT|TRUNCATE|UPDATE|DELETE\s+FROM)\b", code)
    assert sorted(re.findall(r"(?i)CREATE\s+TABLE\s+dbo\.(\w+)", code)) == ["chat_messages", "chat_sessions"]


def test_the_tickets_table_has_no_chat_columns_and_the_link_is_one_way():
    """Tickets gained nothing for chat; only chat_sessions points at tickets, never the reverse."""
    assert not [n for n in _columns("tickets") if "chat" in n]
    refs = db.query("SELECT OBJECT_NAME(parent_object_id) AS child FROM sys.foreign_keys WHERE referenced_object_id = OBJECT_ID('dbo.tickets') "
                    "AND OBJECT_NAME(parent_object_id) IN ('chat_sessions', 'chat_messages')")
    assert [r["child"] for r in refs] == ["chat_sessions"]
    assert not db.query("SELECT 1 FROM sys.foreign_keys WHERE parent_object_id = OBJECT_ID('dbo.tickets') AND referenced_object_id IN "
                        "(OBJECT_ID('dbo.chat_sessions'), OBJECT_ID('dbo.chat_messages'))")


def test_migration_025_is_applied_and_safe_to_run_again():
    """It is recorded once, and running every migration again changes nothing."""
    import migrate
    assert db.query("SELECT COUNT(*) AS n FROM schema_migrations WHERE version = '025_live_chat.sql'")[0]["n"] == 1
    assert migrate.run(conn=config.DB_CONN) == []
