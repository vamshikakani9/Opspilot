"""BR-26: the Lumo help articles, their loader into OpsPilot Documents, and what auto-reply makes of them. Test database, scripted AI."""
import json

import load_help_articles as loader  # noqa: E402  (db/ is on the path, like migrate)
import pytest

from app import auto_reply, config, db, search
from helpers import FakeClient, message, text
from llm import client as llm_client
from security import untrusted

PREFIX = loader.TITLE_PREFIX
EMAIL = "zz_lumo_help@example.com"


@pytest.fixture(autouse=True)
def _clean(side_effect_cleanup):
    """Removes the loaded help documents and puts the auto-reply switch back to off."""
    db.execute("DELETE FROM documents WHERE title LIKE 'Lumo Help:%'")
    yield
    db.execute("DELETE FROM documents WHERE title LIKE 'Lumo Help:%'")
    db.execute("UPDATE app_settings SET setting_value='0' WHERE setting_key='auto_reply_enabled'")


def _others():
    """Returns (id, title) of every document that is not a help article, so a test can prove they were left alone."""
    return [(r["id"], r["title"]) for r in db.query("SELECT id, title FROM documents WHERE title NOT LIKE 'Lumo Help:%' ORDER BY id")]


def _help_count():
    """Counts the loaded help documents."""
    return db.query("SELECT COUNT(*) AS n FROM documents WHERE title LIKE 'Lumo Help:%'")[0]["n"]


# ------------------------------------------------------------------ the files
def test_there_are_8_to_20_articles_with_a_title_topic_and_body():
    """The folder holds 8 to 20 parsed articles, each with the fields the website and the loader need."""
    arts = loader.load_articles()
    assert 8 <= len(arts) <= 20 and len({a["slug"] for a in arts}) == len(arts)
    assert all(a["title"] and a["topic"] and len(a["body"]) > 80 for a in arts)


def test_a_file_without_a_header_is_refused(tmp_path):
    """An article file must start with a --- header with a title."""
    (tmp_path / "bad.md").write_text("no header here", encoding="utf-8")
    with pytest.raises(ValueError, match="header"):
        loader.load_articles(tmp_path)
    (tmp_path / "bad.md").write_text("---\ntopic: x\n---\nbody", encoding="utf-8")
    with pytest.raises(ValueError, match="title"):
        loader.load_articles(tmp_path)


@pytest.mark.parametrize("article", loader.load_articles(), ids=lambda a: a["slug"])
def test_every_article_is_safe_for_auto_reply_to_quote(article):
    """No blocked topic, promise, date, unfilled gap, personal data or hidden instruction: copying any sentence passes the reply checks."""
    body = article["body"]
    assert auto_reply._reply_problem(body, [body], "") is None
    assert untrusted.scan(body) == []


# ------------------------------------------------------------------ the loader
def test_loading_twice_adds_nothing_the_second_time(lead_api):
    """First run adds every article; the second finds them unchanged: same count, same ids, no other document touched."""
    others = _others()
    arts = loader.load_articles()
    first = loader.sync(lead_api, arts)
    ids = [r["id"] for r in db.query("SELECT id FROM documents WHERE title LIKE 'Lumo Help:%' ORDER BY id")]
    second = loader.sync(lead_api, arts)
    assert first == {"added": len(arts), "updated": 0, "unchanged": 0}
    assert second == {"added": 0, "updated": 0, "unchanged": len(arts)}
    assert _help_count() == len(arts) and ids == [r["id"] for r in db.query("SELECT id FROM documents WHERE title LIKE 'Lumo Help:%' ORDER BY id")]
    assert _others() == others


def test_a_changed_article_replaces_only_itself(lead_api):
    """Editing one article's text updates exactly that document; the others keep their ids."""
    arts = loader.load_articles()
    loader.sync(lead_api, arts)
    before = {r["title"]: r["id"] for r in db.query("SELECT id, title FROM documents WHERE title LIKE 'Lumo Help:%'")}
    changed = [dict(a) for a in arts]
    changed[0]["body"] += "\n\nA new line."
    assert loader.sync(lead_api, changed) == {"added": 0, "updated": 1, "unchanged": len(arts) - 1}
    after = {r["title"]: r["id"] for r in db.query("SELECT id, title FROM documents WHERE title LIKE 'Lumo Help:%'")}
    assert _help_count() == len(arts) and [t for t in before if before[t] != after[t]] == [PREFIX + changed[0]["title"]]
    assert "A new line." in db.query("SELECT content FROM documents WHERE title=?", (PREFIX + changed[0]["title"],))[0]["content"]


def test_a_dry_run_changes_nothing(lead_api):
    """--dry-run reports what would be added without writing."""
    assert loader.sync(lead_api, loader.load_articles(), dry_run=True)["added"] == len(loader.load_articles())
    assert _help_count() == 0


def test_the_loader_uses_the_audited_lead_only_route(lead_api, api):
    """Each added article leaves a document_created audit row; a specialist cannot load (403)."""
    loader.sync(lead_api, loader.load_articles()[:2])
    assert db.query("SELECT COUNT(*) AS n FROM audit_log WHERE action='document_created' AND actor='zz_test_lead'")[0]["n"] == 2
    with pytest.raises(Exception, match="403"):
        loader.sync(api, loader.load_articles()[2:3])


def test_the_loader_stops_politely_without_a_password(monkeypatch, capsys):
    """No OPSPILOT_LEAD_PASSWORD means a clear message and exit code 2, before any network call."""
    monkeypatch.delenv("OPSPILOT_LEAD_PASSWORD", raising=False)
    monkeypatch.setattr("sys.argv", ["load_help_articles.py"])
    assert loader.main() == 2
    assert "OPSPILOT_LEAD_PASSWORD" in capsys.readouterr().err


# ------------------------------------------------------------------ the demo questions end to end (scripted AI)
@pytest.mark.parametrize("subject,question,answer_slug,reply", [
    ("Languages", "Which languages does live translation support?", "supported-languages",
     "Live translation supports English, Spanish, Japanese, French and Hindi [{n}]."),
    ("Delivery", "How long does delivery take?", "delivery-times-and-tracking",
     "Most orders arrive within 3-5 working days. Your order confirmation email has a tracking link [{n}]."),
])
def test_the_demo_questions_find_their_article_and_become_eligible(subject, question, answer_slug, reply, lead_api, make_ticket, monkeypatch):
    """With the articles loaded, the question finds its guide first; a reply quoting it (including the delivery time frame) passes every check."""
    loader.sync(lead_api, loader.load_articles())
    want = next(a for a in loader.load_articles() if a["slug"] == answer_slug)
    found = search.search(f"{subject}\n{question}")
    assert found and found[0]["title"] == PREFIX + want["title"], [d["title"] for d in found]
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    tid = make_ticket(subject, question, EMAIL)
    db.execute("UPDATE tickets SET created_via='portal', status='triaged', category='technical', priority='low', sentiment='neutral', intent='informational', "
               "intent_confidence=0.95, is_english=1, injection_suspected=0 WHERE id=?", (tid,))
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text(reply.format(n=1)), stop_reason="end_turn")))
    auto_reply.consider(tid)
    row = db.query("SELECT auto_reply_state, auto_reply_reason, auto_reply_text, auto_reply_sources FROM tickets WHERE id=?", (tid,))[0]
    assert row["auto_reply_state"] == "eligible", row["auto_reply_reason"]
    assert config.AUTO_REPLY_FOOTER in row["auto_reply_text"] and "[" not in row["auto_reply_text"]
    assert json.loads(row["auto_reply_sources"])[0]["id"] == found[0]["id"]


def test_a_reply_that_leaves_a_gap_in_is_blocked_not_sent(lead_api, make_ticket, monkeypatch):
    """If the AI copies a [PRICE]-style gap from an article, the ticket is blocked in words and no reply is stored for sending."""
    loader.sync(lead_api, loader.load_articles())
    db.execute("UPDATE app_settings SET setting_value='1' WHERE setting_key='auto_reply_enabled'")
    tid = make_ticket("Languages", "Which languages does live translation support?", EMAIL)
    db.execute("UPDATE tickets SET created_via='portal', status='triaged', category='technical', priority='low', sentiment='neutral', intent='informational', "
               "intent_confidence=0.95, is_english=1, injection_suspected=0 WHERE id=?", (tid,))
    monkeypatch.setattr(llm_client, "client", FakeClient(message(text("It supports [LANGUAGES LIST] [1]."), stop_reason="end_turn")))
    auto_reply.consider(tid)
    row = db.query("SELECT auto_reply_state, auto_reply_reason FROM tickets WHERE id=?", (tid,))[0]
    assert row["auto_reply_state"] == "blocked" and "placeholder" in row["auto_reply_reason"]
    assert db.query("SELECT COUNT(*) AS n FROM replies WHERE ticket_id=?", (tid,))[0]["n"] == 0
