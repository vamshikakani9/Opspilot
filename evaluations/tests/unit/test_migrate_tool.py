import re
from pathlib import Path

import pytest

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
