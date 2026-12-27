"""Turns the text a run_select query returns into rows for the Analytics page's table and chart.

The numbers shown come from the query result itself, never from Claude's wording, so a chart cannot show
figures that were not in the database."""
from security import redaction

SEPARATOR = " | "
MAX_ROWS = 50  # rows sent to the page; the full result (at most 200 rows) was already given to Claude


def parse_table(text: str) -> dict | None:
    """Parses run_select's pipe-separated text into {columns, rows, total_rows}, or None when there is nothing to show.
    Gives up (None) if any row has a different number of cells than the header, which happens when a value itself
    contains the separator or a line break, because the cells can no longer be told apart reliably.
    A single value (for example a count) is left to the answer text. Cells are masked with redact() for card numbers and keys."""
    lines = (text or "").split("\n")
    if len(lines) < 2 or lines == ["(no rows)"]:
        return None
    columns = lines[0].split(SEPARATOR)
    rows = [line.split(SEPARATOR) for line in lines[1:]]
    if any(len(r) != len(columns) for r in rows):
        return None
    if len(rows) == 1 and len(columns) == 1:
        return None
    return {"columns": [redaction.redact(c) for c in columns],
            "rows": [[redaction.redact(v) for v in r] for r in rows[:MAX_ROWS]],
            "total_rows": len(rows)}
