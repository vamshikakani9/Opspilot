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


def test_get_schema_describes_team_members_and_how_to_join_for_names():
    """The schema the AI sees lists the names view and says to join it on assigned_to; no secret columns appear."""
    out = server.get_schema()
    assert "team_members.display_name" in out and "tickets.assigned_to = team_members.user_id" in out
    lines = [ln for ln in out.splitlines() if ln.startswith("team_members.")]
    assert len(lines) == 3 and not any(w in ln.lower() for ln in lines for w in ("email", "password", "hash", "token"))


def test_names_can_be_selected_by_joining_tickets_to_the_view():
    """A join of tickets to team_members returns display names, not just ids."""
    out = server.run_select("SELECT TOP 5 t.id, m.display_name FROM tickets t JOIN team_members m ON m.user_id = t.assigned_to")
    assert out.splitlines()[0] == "id | display_name"
