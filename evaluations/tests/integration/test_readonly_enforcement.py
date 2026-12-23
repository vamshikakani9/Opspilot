"""The MCP server's queries must be read-only because SQL Server says so, not only because our regex does."""
import pyodbc
import pytest

import server


def _as_ro(sql):
    """Run `sql` under the opspilot_ro database user, like the MCP server; returns the first row (or None)."""
    with pyodbc.connect(server.CONN, autocommit=True) as c:
        cur = c.cursor()
        cur.execute("EXECUTE AS USER = 'opspilot_ro'")
        try:
            cur.execute(sql)
            return cur.fetchone() if cur.description else None
        finally:
            cur.execute("REVERT")  # never hand a still-impersonating connection back to the ODBC pool


def test_queries_run_as_the_read_only_user():
    cols, rows = server._run("SELECT USER_NAME() AS u")
    assert rows[0][0] == "opspilot_ro"


@pytest.mark.parametrize("sql", [
    "DELETE FROM tickets WHERE 1=0",
    "UPDATE tickets SET status='x' WHERE 1=0",
    "INSERT documents (title, content) VALUES ('a','b')",
    "SELECT * FROM audit_log",
    "SELECT * FROM users",
    "SELECT * FROM ops_profiles",
    "SELECT * FROM ops_expertise",
    "SELECT * FROM sessions",
    "SELECT * FROM login_attempts",
    "SELECT * FROM api_usage",
    "SELECT * FROM outbox",
])
def test_database_denies_everything_but_reading_the_analytics_tables(sql):
    with pytest.raises(pyodbc.Error) as ei:
        _as_ro(sql)
    assert "permission was denied" in str(ei.value)


def test_analytics_tables_are_readable():
    for table in ("tickets", "replies", "documents"):
        assert _as_ro(f"SELECT COUNT(*) FROM {table}")[0] >= 0


def test_fails_closed_when_the_read_only_user_is_missing(monkeypatch):
    monkeypatch.setattr(server, "RO_USER", "no_such_user_xyz")
    with pytest.raises(RuntimeError) as ei:
        server.run_select("SELECT 1 AS x")
    assert "004_readonly_user.sql" in str(ei.value)


def test_user_cannot_revert_out_of_the_restriction():
    for sql in ("SELECT 1 REVERT", "SELECT 1 WAITFOR DELAY '0:0:1'", "SELECT * FROM OPENQUERY(x, 'y')"):
        with pytest.raises(ValueError):
            server.run_select(sql)


def test_slow_queries_are_cut_off():
    assert server.QUERY_TIMEOUT_S <= 30


def test_the_team_names_view_has_only_id_name_and_role_and_no_customers():
    """team_members exposes no email, password, hash or token column, and lists only ops users."""
    cols, rows = server._run("SELECT * FROM team_members")
    assert cols == ["user_id", "display_name", "role"]
    assert {r[2] for r in rows} <= {"ops_specialist", "ops_lead"} and rows
    schema = [r[0] for r in server._run("SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME='team_members'")[1]]
    assert not [c for c in schema if any(w in c.lower() for w in ("email", "password", "hash", "token", "username"))]


def test_the_read_only_user_can_read_the_view_but_still_not_the_users_table_or_write_to_the_view():
    """Names come through the view only; users stays denied, and the view cannot be written."""
    assert _as_ro("SELECT COUNT(*) FROM team_members")[0] > 0
    for sql in ("SELECT * FROM users", "UPDATE team_members SET display_name='x' WHERE 1=0", "DELETE FROM team_members WHERE 1=0"):
        with pytest.raises(pyodbc.Error) as ei:
            _as_ro(sql)
        assert "permission was denied" in str(ei.value)


def test_a_write_statement_is_still_rejected_by_the_mcp_server():
    """run_select refuses writes and SQL Server would too."""
    for sql in ("UPDATE tickets SET status='x'", "DELETE FROM team_members", "INSERT documents (title, content) VALUES ('a','b')",
                "SELECT 1; DROP VIEW team_members"):
        with pytest.raises(ValueError):
            server.run_select(sql)
