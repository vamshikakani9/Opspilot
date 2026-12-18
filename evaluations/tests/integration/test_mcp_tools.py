"""MCP analytics tools against the real database."""
import pytest

import server


def test_get_schema_lists_core_tables():
    out = server.get_schema()
    assert "tickets.subject" in out and "replies.draft" in out and "documents.title" in out
    assert "audit_log" not in out


def test_ticket_summary_reports_counts():
    out = server.ticket_summary()
    assert "status:" in out and "category:" in out and "avg_hours_to_resolve" in out


def test_run_select_returns_rows():
    out = server.run_select("SELECT TOP 2 id, subject FROM tickets ORDER BY id")
    lines = out.splitlines()
    assert lines[0] == "id | subject" and len(lines) == 3


def test_run_select_caps_rows():
    out = server.run_select("SELECT TOP 1000 a.id FROM tickets a CROSS JOIN tickets b CROSS JOIN tickets c "
                            "CROSS JOIN tickets d CROSS JOIN tickets e CROSS JOIN tickets f CROSS JOIN tickets g")
    assert len(out.splitlines()) <= server.ROW_LIMIT + 1


def test_audit_log_is_hidden():
    with pytest.raises(ValueError):
        server.run_select("SELECT * FROM audit_log")


def test_cte_select_is_allowed():
    assert server.run_select("WITH t AS (SELECT id FROM tickets) SELECT COUNT(*) AS n FROM t")
