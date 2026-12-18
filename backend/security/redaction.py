"""Remove secrets and payment card numbers from text that leaves the app or is written to the audit log.

What it covers, on purpose a short list:
- card numbers: 13 to 19 digits (spaces or dashes between them allowed) that pass the Luhn check. The check keeps
  order numbers, phone numbers and dates mostly safe, but a long tracking number can occasionally pass it and be
  masked: a missing number in a draft is a smaller problem than a card number sent to a third party;
- Anthropic-style API keys (`sk-...`).

What it does not do: find names, addresses, emails or other personal data. Over-redacting makes replies worse, and
this module is not a privacy filter. It is applied where it matters:
- ticket text sent to Claude (agent.triage / agent.draft), so a card number a customer pastes is never sent to the API;
- db.audit, so tool inputs and error text cannot put one in audit_log;
- usage error messages.
The stored ticket itself is left unchanged; only the copy sent to Claude is redacted.
"""
import re

CARD_PLACEHOLDER = "[card number removed]"
SECRET_PLACEHOLDER = "[secret removed]"

_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_SECRET = re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")


def luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _mask_run(run: str) -> str:
    """Mask the card number inside a run of digits and separators.

    The run may be a card plus other digits ("4111 1111 1111 1111 12 25": number, then expiry), so groups of
    digits are tried as contiguous ranges, longest first, and the first range of 13 to 19 digits that passes the
    Luhn check is replaced. Splitting only at the existing separators keeps unrelated digit strings from being cut up.
    """
    groups = [(m.start(), m.end()) for m in re.finditer(r"\d+", run)]
    out, pos, i = [], 0, 0
    while i < len(groups):
        hit = None
        for j in range(len(groups) - 1, i - 1, -1):
            digits = "".join(run[a:b] for a, b in groups[i:j + 1])
            if 13 <= len(digits) <= 19 and luhn_ok(digits):
                hit = j
                break
        if hit is None:
            i += 1
            continue
        out += [run[pos:groups[i][0]], CARD_PLACEHOLDER]
        pos, i = groups[hit][1], hit + 1
    return "".join(out) + run[pos:]


def redact(text) -> str:
    """`text` with card numbers and API-key-like strings replaced by placeholders. Safe to apply twice."""
    out = _CARD.sub(lambda m: _mask_run(m.group(0)), str(text or ""))
    return _SECRET.sub(SECRET_PLACEHOLDER, out)


EMAIL_PLACEHOLDER = "[email removed]"
PHONE_PLACEHOLDER = "[phone removed]"
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# Phone numbers need visible structure so order numbers, dates and IPs are left alone:
#   "+" followed by 8-15 digits (spaces, dots, dashes or brackets allowed), or
#   groups of digits joined by a separator: 555-123-4567, (555) 123-4567, 020 7946 0958, +1 555 123 4567.
_PHONE = re.compile(
    r"(?<![\w.+])(?:"
    r"\+\d{1,3}[ .-]?(?:\(\d{1,4}\)[ .-]?)?\d{1,4}(?:[ .-]?\d{2,4}){1,4}"
    r"|(?:\(\d{2,4}\)[ .-]?|\d{2,4}[ .-])\d{3,4}[ .-]\d{3,4}"
    r")(?![\w.]*\w)")


def redact_pii(text) -> str:
    """redact() plus email addresses and structured phone numbers: for ticket text that leaves for Claude.

    Kept separate from redact() because the audit log must keep emails (they say who a reply went to).
    Names and street addresses are not detected, and a bare run of digits with no separators is left alone.
    """
    out = _EMAIL.sub(EMAIL_PLACEHOLDER, redact(text))
    return _PHONE.sub(PHONE_PLACEHOLDER, out)


def scrub(text, limit: int | None = None) -> str:
    """redact, then cut to `limit` characters (for log and audit fields)."""
    out = redact(text)
    return out[:limit] if limit else out
