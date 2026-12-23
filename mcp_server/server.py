"""OpsPilot analytics MCP server (stdio). Read-only access to the support database."""
import os
import re

import pyodbc
from mcp.server.fastmcp import FastMCP

CONN = os.environ.get(
    "DB_CONN",
    r"DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\SQLEXPRESS;DATABASE=opspilot;"
    r"Trusted_Connection=yes;TrustServerCertificate=yes;ApplicationIntent=ReadOnly;",
)
FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|truncate|merge|exec|execute|grant|"
                       r"revoke|backup|restore|into|revert|waitfor|xp_\w+|sp_\w+|openrowset|opendatasource|openquery)\b", re.I)
ROW_LIMIT = 200

mcp = FastMCP("opspilot-analytics")


RO_USER = "opspilot_ro"
QUERY_TIMEOUT_S = 15


def _run(sql: str):
    """Run one query as the database user `opspilot_ro` (SELECT on tickets/replies/documents and the team_members view only).

    The regex checks in run_select are a first filter; this is the real guarantee, enforced by SQL
    Server. It fails closed: if the user is missing, nothing runs. Create it with `python db/migrate.py` (migration 004_readonly_user).
    """
    with pyodbc.connect(CONN, autocommit=True) as c:
        c.timeout = QUERY_TIMEOUT_S
        cur = c.cursor()
        try:
            cur.execute(f"EXECUTE AS USER = '{RO_USER}'")
        except pyodbc.Error as e:
            raise RuntimeError(f"read-only database user '{RO_USER}' is unavailable "
                               f"(run `python db/migrate.py`, migration 004_readonly_user.sql): {e}") from e
        try:
            cur.execute(sql)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(ROW_LIMIT)
            return cols, rows
        finally:
            # ODBC pools connections: returning one that is still impersonating poisons the pool
            # ("session is in the kill state" on its next use). Always leave the impersonation.
            try:
                cur.execute("REVERT")
            except pyodbc.Error:
                pass


@mcp.tool()
def get_schema() -> str:
    """List the tables and columns available for analytics queries, with a note on how to show team member names."""
    cols, rows = _run("SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
                      "WHERE TABLE_NAME IN ('tickets','replies','documents','team_members') ORDER BY TABLE_NAME, ORDINAL_POSITION")
    names = ("\n\nteam_members is a view of the support team (user_id, display_name, role). To show a person's name instead of an id, "
             "join it: tickets.assigned_to = team_members.user_id (LEFT JOIN when unassigned tickets matter), and select display_name.")
    return "\n".join(f"{r[0]}.{r[1]} ({r[2]})" for r in rows) + names


@mcp.tool()
def run_select(sql: str) -> str:
    """Run ONE read-only T-SQL SELECT against tickets/replies/documents/team_members (T-SQL: use TOP, not LIMIT).
    Join team_members on tickets.assigned_to = team_members.user_id to show names. Returns up to 200 rows as pipe-separated text."""
    s = sql.strip().rstrip(";")
    if ";" in s or not re.match(r"(?is)^\s*(select|with)\b", s) or FORBIDDEN.search(s):
        raise ValueError("Only a single read-only SELECT is allowed.")
    if re.search(r"\baudit_log\b", s, re.I):
        raise ValueError("audit_log is not available for analytics.")
    cols, rows = _run(s)
    return "\n".join([" | ".join(cols)] + [" | ".join(str(v) for v in r) for r in rows]) or "(no rows)"


@mcp.tool()
def ticket_summary() -> str:
    """Counts of tickets by status, category and priority, plus average hours to resolve."""
    out = []
    for label, col in (("status", "status"), ("category", "category"), ("priority", "priority")):
        _, rows = _run(f"SELECT ISNULL({col},'(untriaged)'), COUNT(*) FROM tickets GROUP BY {col}")
        out.append(f"{label}: " + ", ".join(f"{r[0]}={r[1]}" for r in rows))
    _, rows = _run("SELECT AVG(DATEDIFF(MINUTE, created_at, resolved_at))/60.0 FROM tickets WHERE resolved_at IS NOT NULL")
    out.append(f"avg_hours_to_resolve: {rows[0][0]}")
    return "\n".join(out)


if __name__ == "__main__":
    mcp.run()
