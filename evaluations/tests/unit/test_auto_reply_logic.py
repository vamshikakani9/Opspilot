"""BR-24 step 2, pure checks: the reply post-checks (promises, time frames, topics, masking), the footer and the source of the module."""
import inspect

import pytest

from app import auto_reply, config

EMAIL = "customer@example.com"
DOC = {"id": 7, "title": "Opening hours", "content": "The desk is open Monday to Friday, 9am to 5pm. Delivery takes within 3-5 working days."}
OTHER = {"id": 8, "title": "Returns", "content": "Items can be returned in their original packaging."}


def _check(raw, docs=(DOC,), email=EMAIL):
    """Runs the reply check on a raw AI answer."""
    return auto_reply.check_reply(raw, list(docs), email)


def test_a_clean_reply_loses_its_markers_and_gets_the_footer_once():
    """Citation markers are removed from the customer text, cited numbers are returned and the footer ends it."""
    text, cited, problem = _check("The desk is open Monday to Friday, 9am to 5pm [1].")
    assert problem is None and cited == [1]
    assert text == f"The desk is open Monday to Friday, 9am to 5pm.\n\n{config.AUTO_REPLY_FOOTER}"
    assert "[" not in text and text.count(config.AUTO_REPLY_FOOTER) == 1


def test_the_footer_does_not_mention_email():
    """Until BR-25 there is no email channel, so the footer only points at the buttons under the reply (and never says portal)."""
    assert config.AUTO_REPLY_FOOTER == "Not quite right? Use the buttons below your reply."
    assert "email" not in config.AUTO_REPLY_FOOTER.lower() and "portal" not in config.AUTO_REPLY_FOOTER.lower()


@pytest.mark.parametrize("raw,reason", [
    ("We will look into it and get back to you [1].", "promise"),
    ("We'll check this for you [1].", "promise"),
    ("We\u2019ll check this for you [1].", "promise"),
    ("I will send the details [1].", "promise"),
    ("We guarantee the desk is open [1].", "guarantee"),
    ("The desk is open, I promise [1].", "promise"),
    ("You will have an answer by tomorrow [1].", "deadline"),
    ("The desk is closed on 25/12/2026 [1].", "calendar date"),
    ("The desk is closed on 2026-12-25 [1].", "calendar date"),
    ("The desk is closed on December 25 [1].", "calendar date"),
    ("The desk is closed on 25th December [1].", "calendar date"),
])
def test_commitments_and_dates_are_always_blocked(raw, reason):
    """'We will', guarantees, promises, 'by tomorrow' and calendar dates block the reply, even when a document says the same."""
    doc = {"id": 1, "title": "t", "content": raw}
    text, _, problem = _check(raw, docs=(doc,))
    assert text is None and reason in problem


def test_hours_like_9_5_are_not_mistaken_for_a_date():
    """'9-5' and '9am to 5pm' are opening hours, not calendar dates."""
    assert _check("The desk is open Monday-Friday 9-5 [1].", docs=({"id": 1, "title": "t", "content": "Monday-Friday 9-5"},))[2] is None


def test_a_time_frame_is_allowed_only_when_a_cited_document_states_the_same_one():
    """'within 3-5 working days' passes when the cited document has it (dash style ignored) and is blocked otherwise."""
    ok = _check("Delivery takes within 3\u20135 working days [1].")
    assert ok[2] is None and "within 3\u20135 working days" in ok[0]
    other_doc = _check("Delivery takes within 3-5 working days [1].", docs=(OTHER,))
    assert other_doc[0] is None and "time frame" in other_doc[2]


def test_a_time_frame_in_a_document_that_was_not_cited_does_not_count():
    """Only the documents the reply cites can vouch for a time frame."""
    text, cited, problem = _check("Items can be returned in their packaging, and delivery takes within 3-5 working days [2].", docs=(DOC, OTHER))
    assert cited == [2] and text is None and "time frame" in problem


def test_a_different_time_frame_than_the_document_is_blocked():
    """'within 1-2 working days' is not what the document says."""
    assert "time frame" in _check("Delivery takes within 1-2 working days [1].")[2]


@pytest.mark.parametrize("raw,fragment", [
    ("I couldn't find this in the documents.", "did not fully answer"),
    ("The desk is open from 9am to 5pm.", "cites no document"),
    ("The desk is open from 9am to 5pm [4].", "cites no document"),
    ("You can ask for a refund at the desk [1].", "blocked topic"),
    ("Please reset my password at the desk [1].", "blocked topic"),
    ("Card 4111 1111 1111 1111 is not needed [1].", "personal data"),
    (f"We have your email {EMAIL} on file [1].", "email address"),
    ("The desk is open. " + "More detail here. " * 100 + "[1]", "too long"),
])
def test_each_reply_problem_blocks_with_its_reason(raw, fragment):
    """No citation, a made-up citation, not found, a blocked topic, a card number, the customer's email, or length each block."""
    text, _, problem = _check(raw)
    assert text is None and fragment in problem


def test_a_blocked_topic_in_the_reply_blocks_even_when_the_document_mentions_it():
    """The reply is checked on its own: a document about refunds does not make a refund answer safe."""
    doc = {"id": 1, "title": "Refunds", "content": "Our refund policy lasts 30 days."}
    assert "blocked topic" in _check("Our refund policy lasts 30 days [1].", docs=(doc,))[2]


def test_unrelated_citation_numbers_are_dropped_but_the_valid_one_stands():
    """A citation naming a document that was not provided is removed (Ask Docs rule); the valid one keeps the reply."""
    text, cited, problem = _check("The desk is open Monday to Friday [1][9].")
    assert problem is None and cited == [1] and "[9]" not in text


def test_the_module_has_no_way_to_send_anything():
    """Step 2 decides only: the module never touches the outbox, replies or delivery."""
    source = inspect.getsource(auto_reply)
    for word in ("outbox", "deliver(", "INSERT replies", "INSERT INTO replies", "status='sent'", "claude.messages"):
        assert word not in source, word


def test_the_footer_and_limits_live_in_config():
    """The per-customer limit, the length cap and the stale-claim window are configuration, not magic numbers."""
    assert config.AUTO_REPLY_PER_CUSTOMER_PER_DAY == 3 and config.AUTO_REPLY_MAX_CHARS == 1200
    assert config.AUTO_REPLY_CHECKING_STALE_MINUTES == 10


@pytest.mark.parametrize("raw,expected", [(None, 5), ("", 5), ("  ", 5), ("abc", 5), ("1.5", 5), ("0", 0), ("-3", 5), ("61", 5), ("1000", 5),
                                          ("1", 1), ("60", 60), (" 7 ", 7), ("5", 5)])
def test_the_hold_minutes_setting_accepts_0_to_60_and_otherwise_falls_back_to_5(raw, expected):
    """AUTO_REPLY_HOLD_MINUTES is read from the environment (0 = straight away); a blank, non-numeric or out-of-range value gives 5, never 0."""
    assert config.parse_hold_minutes(raw) == expected


def test_the_hold_in_use_is_within_range_and_demos_are_told_to_use_one_minute():
    """The loaded value is 1 to 60 and LIVE_RUN.md notes that demos set AUTO_REPLY_HOLD_MINUTES=1."""
    from pathlib import Path
    assert 1 <= config.AUTO_REPLY_HOLD_MINUTES <= 60
    assert "AUTO_REPLY_HOLD_MINUTES=1" in (Path(__file__).parents[2] / "LIVE_RUN.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("text", ["The price is [PRICE].", "Battery life is [HRS] hours.", "Supports [LANGUAGES LIST].", "Arrives in [N] days.", "See [DATE]."])
def test_a_reply_that_copies_a_help_article_gap_is_blocked(text):
    """A [PRICE]-style placeholder in the reply is never shown to a customer."""
    problem = auto_reply._reply_problem(text, [text], "")
    assert problem and "placeholder" in problem


@pytest.mark.parametrize("text", ["Live translation supports English and Spanish [1].", "Use the [Lumo] app, see [2].", "Open Settings [3] then Plan."])
def test_citation_markers_and_ordinary_brackets_are_not_placeholders(text):
    """Numbered citations and lower-case words in brackets do not trigger the placeholder check."""
    assert auto_reply._reply_problem(text, [text], "") is None


def test_origins_are_read_from_a_comma_separated_setting():
    """The website origins come from config: blanks and trailing slashes are dropped, and an empty setting allows none."""
    assert config.parse_origins(" http://a.test:1 , http://b.test:2/ ,") == ("http://a.test:1", "http://b.test:2")
    assert config.parse_origins("") == () and config.parse_origins(None) == ()
    assert "http://localhost:5174" in config.WEBSITE_ORIGINS
