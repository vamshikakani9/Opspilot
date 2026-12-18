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


def audit(actor: str, action: str, detail: str = ""):
    # audit_log is read by people and by Claude-adjacent tooling: never let a card number or key into it
    execute("INSERT audit_log (actor, action, detail) VALUES (?,?,?)", (actor, action, redaction.redact(detail)))
