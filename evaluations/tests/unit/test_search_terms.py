from app.search import terms


def test_drops_stopwords_and_short_words():
    assert terms("How do I get a refund?") == ["refund"]


def test_stems_plurals_and_dedupes():
    assert terms("refunds refund REFUNDS") == ["refund"]


def test_ignores_punctuation_and_drops_two_char_tokens():
    assert terms("30-day returns!") == ["day", "return"]
    assert terms("100 days") == ["100", "day"]


def test_empty_or_all_stopwords_gives_nothing():
    assert terms("") == [] and terms("what is the") == []
