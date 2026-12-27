"""Search ranking logic with the database stubbed out."""
import pytest

from app import db, search

DOCS = [
    {"id": 1, "title": "Refund Policy", "content": "Full refund within 30 days."},
    {"id": 2, "title": "Billing", "content": "Questions about refund timing, refund method and refund status."},
    {"id": 3, "title": "Shipping", "content": "Standard shipping takes 3-5 days."},
]


@pytest.fixture
def stub(monkeypatch):
    seen = {}

    def fake_query(sql, params=()):
        seen["sql"], seen["params"] = sql, params
        return [dict(d) for d in DOCS]
    monkeypatch.setattr(db, "query", fake_query)
    return seen


def test_title_match_outranks_many_content_matches(stub):
    assert [d["id"] for d in search.search("refund")][:2] == [1, 2]


def test_zero_score_rows_are_dropped(stub):
    assert 3 not in [d["id"] for d in search.search("refund")]


def test_limit_applies_after_ranking(stub):
    assert [d["id"] for d in search.search("refund shipping", limit=1)] == [1]


def test_nothing_is_queried_for_stopword_only_input(stub):
    assert search.search("what is the") == [] and stub == {}


def test_user_text_is_only_ever_passed_as_parameters(stub):
    search.search("refund'; DROP TABLE documents; --")
    assert "DROP" not in stub["sql"].upper() and "'" not in stub["sql"]
    assert all(isinstance(p, str) for p in stub["params"])
