import re
from pathlib import Path

import pytest
import testdb

import migrate


def test_split_batches_on_go_lines():
    sql = "USE x;\nGO\nCREATE TABLE a (id INT);\ngo\n\nSELECT 1;\n  GO  \n"
    assert migrate.split_batches(sql) == ["USE x;", "CREATE TABLE a (id INT);", "SELECT 1;"]


def test_go_inside_a_word_or_string_is_not_a_separator():
    sql = "SELECT 'GOOD' AS a, category AS GOAL FROM t"
    assert migrate.split_batches(sql) == [sql]


def test_empty_batches_are_dropped():
    assert migrate.split_batches("GO\n\nGO\n") == []


def test_checksum_ignores_line_endings_but_not_content():
    assert migrate._checksum("a\r\nb") == migrate._checksum("a\nb")
    assert migrate._checksum("a") != migrate._checksum("b")


def test_database_name_is_extracted_and_validated():
    assert migrate._db_name("DRIVER={x};SERVER=.;DATABASE=opspilot;Trusted_Connection=yes;") == "opspilot"
    with pytest.raises(migrate.MigrationError):
        migrate._db_name("SERVER=.;DATABASE=a];DROP--;")


def test_repo_migrations_are_numbered_contiguously_and_named_correctly():
    files = migrate._files(migrate.MIGRATIONS)
    numbers = [int(re.match(r"(\d{3})_", p.name).group(1)) for p in files]
    assert numbers == list(range(1, len(files) + 1))


def test_bad_file_names_are_rejected(tmp_path: Path):
    (tmp_path / "create_stuff.sql").write_text("SELECT 1")
    with pytest.raises(migrate.MigrationError):
        migrate._files(tmp_path)


def test_every_migration_is_idempotent_by_construction():
    """Re-running must be safe: each CREATE is guarded."""
    for p in migrate._files(migrate.MIGRATIONS):
        text = p.read_text(encoding="utf-8")
        for stmt in re.findall(r"CREATE\s+(?:TABLE|USER|DATABASE)\s+[\w.\[\]]+", text, re.I):
            assert re.search(r"IF\s+(?:NOT\s+EXISTS|OBJECT_ID|DB_ID|USER_ID)", text, re.I), f"{p.name}: unguarded {stmt}"


def test_localise_points_every_database_line_at_the_given_name_and_leaves_the_read_only_user_alone():
    """Rewrites USE, DB_ID and CREATE DATABASE for the test database without touching opspilot_ro."""
    sql = "IF DB_ID('opspilot') IS NULL CREATE DATABASE opspilot;\nGO\nUSE opspilot;\nCREATE USER opspilot_ro WITHOUT LOGIN;"
    out = migrate.localise(sql, "opspilot_test")
    assert "DB_ID('opspilot_test')" in out and "CREATE DATABASE [opspilot_test]" in out and "USE [opspilot_test]" in out
    assert "opspilot_ro" in out and "USE opspilot;" not in out


def test_no_repo_script_still_names_the_dev_database_after_localising():
    """Every migration and the seed must be fully redirected, or the test database build would touch the dev one."""
    scripts = [*migrate._files(migrate.MIGRATIONS), migrate.SEED]
    for p in scripts:
        out = migrate.localise(p.read_text(encoding="utf-8"), "opspilot_test")
        assert not re.search(r"(?i)\b(USE|DATABASE)\s+\[?opspilot\]?\s*;", out), p.name
        assert "DB_ID('opspilot')" not in out, p.name


def test_the_test_connection_always_names_a_database_ending_in_test():
    """A dev connection gets _test added, a test one is kept, and a missing name falls back to opspilot_test."""
    dev = r"DRIVER={x};SERVER=.;DATABASE=opspilot;Trusted_Connection=yes;"
    assert testdb.database_name(testdb.test_conn(dev)) == "opspilot_test"
    assert testdb.test_conn(testdb.test_conn(dev)) == testdb.test_conn(dev)
    assert testdb.database_name(testdb.test_conn("DRIVER={x};SERVER=.;")) == "opspilot_test"
    assert testdb.is_test_database(testdb.test_conn(None)) and not testdb.is_test_database(dev)


def test_the_default_connection_matches_the_apps_default():
    """testdb keeps its own copy of the default connection string so it can run before the app loads."""
    import ast
    tree = ast.parse((migrate.ROOT / "backend/app/config.py").read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and n.targets[0].id == "DB_CONN")
    assert ast.literal_eval(node.value.args[1]) == testdb.DEFAULT_CONN
