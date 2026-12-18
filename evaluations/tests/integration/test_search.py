"""Ranked document search against the seeded knowledge base."""
import pytest

from app import db, search


@pytest.mark.parametrize("query,expected_title", [
    ("Can I get a refund?", "Refund Policy"),
    ("my password reset email never arrives", "Password Reset"),
    ("how long does international shipping take", "Shipping Times"),
    ("upgrade my plan, will I be charged twice", "Plan Upgrades"),
])
def test_best_match_is_first(query, expected_title):
    assert search.search(query)[0]["title"] == expected_title


def test_unrelated_query_returns_nothing():
    assert search.search("quantum chromodynamics lattice") == []


def test_limit_is_respected():
    assert len(search.search("days", limit=1)) <= 1


def test_title_hits_outrank_content_hits(side_effect_cleanup):
    db.execute("INSERT documents (title, content) VALUES (?,?)",
               ("EVAL Warranty", "Hardware is covered. See details."))
    db.execute("INSERT documents (title, content) VALUES (?,?)",
               ("EVAL Misc", "A note that mentions warranty once."))
    try:
        titles = [d["title"] for d in search.search("warranty")]
        assert titles.index("EVAL Warranty") < titles.index("EVAL Misc")
    finally:
        db.execute("DELETE FROM documents WHERE title LIKE 'EVAL %'")


def test_new_document_is_immediately_searchable(side_effect_cleanup):
    db.execute("INSERT documents (title, content) VALUES (?,?)", ("EVAL Gizmo", "The gizmo ships with a zorblax."))
    try:
        assert search.search("zorblax")[0]["title"] == "EVAL Gizmo"
    finally:
        db.execute("DELETE FROM documents WHERE title='EVAL Gizmo'")


def test_search_is_safe_with_sql_wildcards_and_quotes():
    # Terms are reduced to [a-z0-9] before reaching SQL, so nothing here can act as a wildcard or injection.
    assert search.search("100% ' OR 1=1 -- [a]") == []
    assert db.query("SELECT COUNT(*) AS n FROM documents")[0]["n"] >= 4
