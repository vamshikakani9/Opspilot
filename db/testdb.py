"""Picks the database the tests use: always a separate one whose name ends in _test, never the dev database.

Pure string handling with no imports from backend/app, so conftest can use it before the app reads DB_CONN.
"""
import re

SUFFIX = "_test"
# Same as the default in backend/app/config.py (a unit test keeps them equal).
DEFAULT_CONN = (
    r"DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\SQLEXPRESS;DATABASE=opspilot;"
    r"Trusted_Connection=yes;TrustServerCertificate=yes;"
)


def database_name(conn: str) -> str:
    """Returns the DATABASE= value of a connection string, or an empty string when there is none."""
    m = re.search(r"(?i)DATABASE=([^;]+)", conn)
    return m.group(1).strip() if m else ""


def is_test_database(conn: str) -> bool:
    """Tells whether the connection points at a database whose name ends in _test."""
    return database_name(conn).lower().endswith(SUFFIX)


def test_conn(conn: str | None = None) -> str:
    """Returns the connection string for the test database: the given one with _test added to its database name.
    A string that already names a _test database is returned unchanged."""
    conn = conn or DEFAULT_CONN
    if is_test_database(conn):
        return conn
    name = database_name(conn) or "opspilot"
    if re.search(r"(?i)DATABASE=", conn):
        return re.sub(r"(?i)DATABASE=[^;]*", f"DATABASE={name}{SUFFIX}", conn)
    return f"{conn.rstrip(';')};DATABASE={name}{SUFFIX};"
