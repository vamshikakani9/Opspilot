import pyodbc
import pytest

import migrate
from app import db

TMP = "900_eval_tmp.sql"


def _cleanup():
    db.execute("IF OBJECT_ID('dbo.eval_tmp') IS NOT NULL DROP TABLE dbo.eval_tmp")
    db.execute("DELETE FROM schema_migrations WHERE version=?", (TMP,))


def test_all_repo_migrations_are_applied_and_rerun_is_a_noop():
    s = migrate.status()
    assert s["pending"] == [] and len(s["applied"]) >= 4
    assert migrate.run() == []


def test_checksums_are_recorded():
    rows = db.query("SELECT version, checksum FROM schema_migrations")
    assert rows and all(len(r["checksum"]) == 64 for r in rows)


def test_new_migration_applies_once_and_tampering_is_detected(tmp_path):
    f = tmp_path / TMP
    f.write_text("IF OBJECT_ID('dbo.eval_tmp') IS NULL CREATE TABLE dbo.eval_tmp (id INT);\nGO\n")
    try:
        assert migrate.run(directory=tmp_path) == [TMP]
        assert db.query("SELECT OBJECT_ID('dbo.eval_tmp') AS o")[0]["o"] is not None
        assert migrate.run(directory=tmp_path) == []
        f.write_text("-- edited after being applied\nSELECT 1;\n")
        with pytest.raises(migrate.MigrationError, match="modified"):
            migrate.run(directory=tmp_path)
    finally:
        _cleanup()


def test_failed_migration_is_not_recorded(tmp_path):
    (tmp_path / TMP).write_text("SELECT * FROM table_that_does_not_exist_xyz;\n")
    try:
        with pytest.raises(pyodbc.Error):
            migrate.run(directory=tmp_path)
        assert db.query("SELECT COUNT(*) AS n FROM schema_migrations WHERE version=?", (TMP,))[0]["n"] == 0
    finally:
        _cleanup()


def test_status_reports_pending_for_an_unapplied_file(tmp_path):
    (tmp_path / TMP).write_text("SELECT 1;\n")
    assert migrate.status(directory=tmp_path) == {"applied": [], "pending": [TMP]}


def test_seed_is_idempotent():
    """Running the seed again adds no tickets or documents."""
    before = (db.query("SELECT COUNT(*) AS n FROM tickets")[0]["n"], db.query("SELECT COUNT(*) AS n FROM documents")[0]["n"])
    migrate.run(seed=True)
    after = (db.query("SELECT COUNT(*) AS n FROM tickets")[0]["n"], db.query("SELECT COUNT(*) AS n FROM documents")[0]["n"])
    assert before == after and after[0] >= 10 and after[1] >= 10


def test_the_tests_run_against_a_database_ending_in_test():
    """The run is connected to the _test database, never the dev one."""
    from app import config
    assert db.query("SELECT DB_NAME() AS n")[0]["n"].lower().endswith("_test")
    assert "_test" in config.DB_CONN.lower()
