"""The MCP server must reject anything but one read-only SELECT before touching the database."""
import pytest

import server


@pytest.mark.parametrize("sql", [
    "DELETE FROM tickets", "DROP TABLE tickets", "SELECT 1; SELECT 2", "UPDATE tickets SET status='x'",
    "TRUNCATE TABLE tickets", "SELECT * FROM audit_log", "EXEC sp_who", "SELECT * INTO copy FROM tickets",
    "SELECT 1 REVERT", "SELECT * FROM tickets WAITFOR DELAY '0:0:5'", "SELECT * FROM OPENQUERY(x, 'y')",
    "", "hello",
])
def test_rejected(sql):
    with pytest.raises(ValueError):
        server.run_select(sql)
