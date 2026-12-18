"""Parsing a run_select result into table rows (BR-11). No database."""
from app import result_table
from app.result_table import MAX_ROWS, parse_table


def test_a_label_and_count_result_becomes_columns_and_rows():
    """The header line gives the columns and every other line is a row of strings."""
    t = parse_table("category | n\nbilling | 41\ntechnical | 29")
    assert t == {"columns": ["category", "n"], "rows": [["billing", "41"], ["technical", "29"]], "total_rows": 2}


def test_no_rows_a_header_only_result_and_empty_text_give_nothing():
    """There is nothing to show for these."""
    assert parse_table("(no rows)") is None and parse_table("category | n") is None
    assert parse_table("") is None and parse_table(None) is None


def test_a_single_value_is_left_to_the_answer_text():
    """A lone count such as "n / 13" does not need a table."""
    assert parse_table("n\n13") is None


def test_one_column_with_several_rows_is_a_table():
    """A plain list still shows."""
    assert parse_table("subject\nA\nB")["rows"] == [["A"], ["B"]]


def test_a_row_with_a_different_number_of_cells_gives_up_instead_of_guessing():
    """A value that contains the separator or a line break cannot be split reliably, so no table is shown."""
    assert parse_table("subject | n\nA | B | 1\nC | 2") is None
    assert parse_table("subject | n\nline one\nline two | 3") is None


def test_only_the_first_rows_are_sent_but_the_total_is_kept():
    """A 200 row result is cut to MAX_ROWS for the page and total_rows says how many there were."""
    text = "id | n\n" + "\n".join(f"{i} | {i}" for i in range(200))
    t = parse_table(text)
    assert len(t["rows"]) == MAX_ROWS and t["total_rows"] == 200 and t["rows"][-1] == [str(MAX_ROWS - 1)] * 2


def test_card_numbers_and_keys_are_masked_in_cells_and_column_names():
    """Stored ticket text may hold them, and the page must not show them."""
    t = parse_table("subject | k4111 1111 1111 1111\ncard 4111 1111 1111 1111 | sk-ant-abcdefghijklmnop1234")
    flat = " ".join(t["columns"] + t["rows"][0])
    assert "4111 1111 1111 1111" not in flat and "sk-ant-abcdefghijklmnop1234" not in flat


def test_the_separator_is_the_one_run_select_writes():
    """parse_table and the MCP server must agree on " | "."""
    from pathlib import Path
    server = (Path(result_table.__file__).resolve().parents[2] / "mcp_server" / "server.py").read_text(encoding="utf-8")
    assert result_table.SEPARATOR == " | " and '" | ".join' in server
