"""Apply pending SQL migrations from db/migrations/ (NNN_name.sql) in order.

    python db/migrate.py            apply pending migrations
    python db/migrate.py --status   list applied / pending
    python db/migrate.py --seed     also load demo data from db/seed.sql and the DEMO ONLY users (needs ENV=development)

Applied migrations are recorded in dbo.schema_migrations with a checksum. Editing a migration after it was
applied is an error: add a new numbered file instead. Migrations are split on lines containing only GO.
The connection comes from DB_CONN (see .env / backend/app/config.py). Scripts say `USE opspilot`, so the
database name must stay `opspilot`.
"""
import argparse
import hashlib
import re
import sys
from pathlib import Path

import pyodbc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.config import DB_CONN  # noqa: E402  (also loads .env)

MIGRATIONS = Path(__file__).parent / "migrations"
SEED = Path(__file__).parent / "seed.sql"
_GO = re.compile(r"^\s*GO\s*$", re.I | re.M)
_NAME = re.compile(r"^\d{3}_[a-z0-9_]+\.sql$")

TRACKING = """
IF OBJECT_ID('dbo.schema_migrations') IS NULL
CREATE TABLE dbo.schema_migrations (
    version NVARCHAR(100) NOT NULL PRIMARY KEY,
    checksum CHAR(64) NOT NULL,
    applied_at DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME()
)"""


class MigrationError(RuntimeError):
    pass


def split_batches(sql: str) -> list[str]:
    return [b.strip() for b in _GO.split(sql) if b.strip()]


def _checksum(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def _db_name(conn: str) -> str:
    m = re.search(r"(?i)DATABASE=([^;]+)", conn)
    name = m.group(1) if m else "opspilot"
    if not re.fullmatch(r"\w+", name):
        raise MigrationError(f"unsafe database name {name!r}")
    return name


def _ensure_database(conn: str) -> None:
    master = re.sub(r"(?i)DATABASE=[^;]*", "DATABASE=master", conn)
    with pyodbc.connect(master, autocommit=True) as c:
        c.cursor().execute(f"IF DB_ID('{_db_name(conn)}') IS NULL CREATE DATABASE [{_db_name(conn)}]")


def _files(directory: Path) -> list[Path]:
    files = sorted(p for p in directory.glob("*.sql"))
    bad = [p.name for p in files if not _NAME.match(p.name)]
    if bad:
        raise MigrationError(f"migration files must be named NNN_name.sql: {bad}")
    return files


def _run_script(cur, sql: str) -> None:
    for batch in split_batches(sql):
        cur.execute(batch)


def status(directory: Path = MIGRATIONS, conn: str = DB_CONN) -> dict:
    """Return {"applied": [...], "pending": [...]} without changing anything."""
    names = [p.name for p in _files(directory)]
    try:
        with pyodbc.connect(conn, autocommit=True) as c:
            rows = c.cursor().execute("SELECT version FROM dbo.schema_migrations").fetchall()
        applied = {r[0] for r in rows}
    except pyodbc.Error:
        applied = set()
    return {"applied": [n for n in names if n in applied], "pending": [n for n in names if n not in applied]}


def run(directory: Path = MIGRATIONS, conn: str = DB_CONN, seed: bool = False) -> list[str]:
    """Apply pending migrations. Returns the names applied (empty if already up to date)."""
    if seed:
        import seed_demo_users  # refuses unless ENV=development; checked first so nothing is half seeded
        try:
            seed_demo_users.require_development()
        except RuntimeError as e:
            raise MigrationError(str(e)) from e
    _ensure_database(conn)
    applied_now = []
    with pyodbc.connect(conn, autocommit=True) as c:
        cur = c.cursor()
        cur.execute(TRACKING)
        done = {v: ck for v, ck in cur.execute("SELECT version, checksum FROM dbo.schema_migrations").fetchall()}
        for path in _files(directory):
            text = path.read_text(encoding="utf-8")
            ck = _checksum(text)
            if path.name in done:
                if done[path.name] != ck:
                    raise MigrationError(f"{path.name} was modified after it was applied; add a new migration instead")
                continue
            _run_script(cur, text)
            cur.execute(f"USE [{_db_name(conn)}]")  # scripts may have switched databases
            cur.execute("INSERT dbo.schema_migrations (version, checksum) VALUES (?, ?)", (path.name, ck))
            applied_now.append(path.name)
        if seed:
            _run_script(cur, SEED.read_text(encoding="utf-8"))
            cur.execute(f"USE [{_db_name(conn)}]")
            seed_demo_users.seed(cur)
    return applied_now


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--status", action="store_true", help="show applied and pending migrations")
    ap.add_argument("--seed", action="store_true", help="also load demo data")
    args = ap.parse_args()
    try:
        if args.status:
            s = status()
            print("applied:", ", ".join(s["applied"]) or "-")
            print("pending:", ", ".join(s["pending"]) or "-")
            return 0
        done = run(seed=args.seed)
        print("applied:", ", ".join(done) if done else "nothing to do (up to date)")
        if args.seed:
            print("seed data loaded")
        return 0
    except (MigrationError, pyodbc.Error) as e:
        print(f"migration failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
