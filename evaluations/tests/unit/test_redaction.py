"""Card number and secret redaction (no database, no network)."""
import pytest

from security import redaction
from security.redaction import CARD_PLACEHOLDER as CARD
from security.redaction import SECRET_PLACEHOLDER as SECRET

VISA = "4111111111111111"
AMEX = "378282246310005"


@pytest.mark.parametrize("digits,ok", [(VISA, True), (AMEX, True), ("4111111111111112", False), ("0", True), ("1", False)])
def test_luhn_check(digits, ok):
    assert redaction.luhn_ok(digits) is ok


@pytest.mark.parametrize("text,expected", [
    (VISA, CARD),
    ("4111 1111 1111 1111", CARD),
    ("4111-1111-1111-1111", CARD),
    (AMEX, CARD),
    ("3782 822463 10005", CARD),
    (f"my card {VISA} expired", f"my card {CARD} expired"),
    (f"cards {VISA} and {AMEX}.", f"cards {CARD} and {CARD}."),
    ("card 4111 1111 1111 1111 12 25 ok", f"card {CARD} 12 25 ok"),
    (f"{VISA} 12", f"{CARD} 12"),
])
def test_valid_card_numbers_are_masked(text, expected):
    assert redaction.redact(text) == expected


@pytest.mark.parametrize("text", [
    "order 48213",
    "call +1 555 123 4567",
    "date 2026-12-18 13:47:00",
    "4111 1111 1111 1112",            # fails the checksum: not a card
    "tracking 1234567890123456789012", # 22 digits: longer than any card
    "invoice 2026-0001",
    "version 1.2.3",
    "",
])
def test_things_that_are_not_cards_are_left_alone(text):
    assert redaction.redact(text) == text


def test_api_keys_are_masked_but_ordinary_words_are_not():
    key = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123"
    assert redaction.redact(f"my key is {key}!") == f"my key is {SECRET}!"
    assert redaction.redact("sk-learn is a library, sk-short too") == "sk-learn is a library, sk-short too"


def test_redaction_is_idempotent_and_handles_non_strings():
    once = redaction.redact(f"card {VISA} key sk-ant-abcdefghijklmnopqrstuv")
    assert redaction.redact(once) == once == f"card {CARD} key {SECRET}"
    assert redaction.redact(None) == "" and redaction.redact(12345) == "12345"


def test_surrounding_text_is_preserved_exactly():
    text = f"Hi,\n\tmy card: {VISA}\r\nthanks <b>Sam</b> 100%"
    assert redaction.redact(text) == f"Hi,\n\tmy card: {CARD}\r\nthanks <b>Sam</b> 100%"


def test_scrub_redacts_before_cutting_so_a_card_cannot_straddle_the_limit():
    text = "x" * 8 + VISA
    assert redaction.scrub(text, 12) == ("x" * 8 + CARD)[:12]
    assert VISA[:6] not in redaction.scrub(text, 12) and redaction.scrub("abc", None) == "abc"


# ------------------------------------------------------------------ emails and phone numbers (text sent to Claude)
EMAIL = redaction.EMAIL_PLACEHOLDER
PHONE = redaction.PHONE_PLACEHOLDER


@pytest.mark.parametrize("text,expected", [
    ("write to maria.lopez+billing@example.co.uk please", f"write to {EMAIL} please"),
    ("a@b.io and c_d@e-f.org", f"{EMAIL} and {EMAIL}"),
    ("(jo@example.com)", f"({EMAIL})"),
])
def test_emails_are_masked(text, expected):
    assert redaction.redact_pii(text) == expected


@pytest.mark.parametrize("number", [
    "555-123-4567", "(555) 123-4567", "555 123 4567", "555.123.4567", "+1 555 123 4567", "+44 20 7946 0958",
    "+15551234567", "020 7946 0958", "+91 98765 43210",
])
def test_phone_numbers_with_visible_structure_are_masked(number):
    assert redaction.redact_pii(f"call me on {number} tomorrow") == f"call me on {PHONE} tomorrow"


@pytest.mark.parametrize("text", [
    "order 48213", "INV-20931 was charged twice", "date 2026-12-18 at 13:47:00", "version 1.2.3", "ip 192.168.1.100",
    "tracking 1234567890", "ticket #4821", "amount $1,234.50", "pages 10-20", "call 555-1234", "",
])
def test_ordinary_numbers_are_not_mistaken_for_phones(text):
    assert redaction.redact_pii(text) == text


def test_redact_pii_also_does_everything_redact_does_and_is_idempotent():
    text = f"card {VISA}, mail a@b.com, phone 555-123-4567, key sk-ant-api03-abcdefghijklmnopqrstuvwxyz"
    once = redaction.redact_pii(text)
    assert once == f"card {CARD}, mail {EMAIL}, phone {PHONE}, key {SECRET}"
    assert redaction.redact_pii(once) == once


def test_plain_redact_keeps_emails_and_phones_so_the_audit_log_can_say_who_was_written_to():
    assert redaction.redact("sent to a@b.com 555-123-4567") == "sent to a@b.com 555-123-4567"
