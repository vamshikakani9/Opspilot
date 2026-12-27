import pyodbc

from security import redaction

from .config import DB_CONN


def conn():
    return pyodbc.connect(DB_CONN, autocommit=False)


def query(sql: str, params: tuple = ()) -> list[dict]:
    with conn() as c:
        cur = c.cursor()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def execute(sql: str, params: tuple = ()) -> int | None:
    """Run a write; returns the new identity value if the statement inserted a row."""
    with conn() as c:
        cur = c.cursor()
        cur.execute(sql + "; SELECT CAST(SCOPE_IDENTITY() AS INT)", params)
        row = None
        while True:  # DML yields a row-count result before ours, DDL does not: take the last result set
            if cur.description:
                row = cur.fetchone()
            if not cur.nextset():
                break
        c.commit()
        return row[0] if row else None


def audit(actor: str, action: str, detail: str = "", ticket_id: int | None = None, outcome: str | None = None):
    """Append to audit_log. `ticket_id` ties the row to a ticket (shown as the agent's steps on the ticket page);
    `outcome` is a short result note. Card numbers and keys never reach the log."""
    execute("INSERT audit_log (actor, action, detail, ticket_id, outcome) VALUES (?,?,?,?,?)",
            (actor, action, redaction.redact(detail), ticket_id, redaction.scrub(outcome, 400) if outcome else None))
