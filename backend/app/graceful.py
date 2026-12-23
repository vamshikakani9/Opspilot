"""Graceful handling of tickets the help articles cannot answer: off-topic, gibberish or test messages, and rude messages.

Everything here is plain code (no AI call). Off-topic and gibberish tickets get one fixed, polite reply that goes through the same checks, hold
and sender as an AI reply (auto_send), then wait for the customer like any answered ticket. A rude message is never auto-replied: it is marked
blocked so a person takes over (the auto-draft still prepares a draft for them). Another language and "no matching article" are handled by
the existing auto-reply checks, which send the ticket to a person."""
import json
import logging
import re

from security import untrusted

from . import auto_reply, config, db
from .reply_checks import TEAM_SIGNOFF

log = logging.getLogger("opspilot")
FIXED_SENTENCE = "We can help with Lumo glasses and Lumo AI Pro. What can we help you with?"
RUDE_REASON = "Not sent automatically: the message is rude or abusive, so a person takes over"
_TEST_WORDS = {"test", "testing", "tests", "asdf", "asdfgh", "qwerty", "abc", "abcd", "xxx", "hello", "hi", "hey", "ping", "foo", "bar", "lorem", "ipsum",
               "message", "ticket", "check", "checking", "please", "ignore", "this", "is", "a", "just", "only", "my", "1", "2", "3", "123"}
_MASH = ("asdf", "qwer", "zxcv", "hjkl", "uiop", "sdfg", "dfgh", "jkl;")
# Words that make a message about Lumo. A message in English with none of them, which the AI filed under "other", is off-topic.
_ON_TOPIC = re.compile(
    r"\b(lumo|glasses?|lens(?:es)?|frames?|order|orders|shipping|ship|shipped|delivery|deliver|parcel|tracking|battery|charge|charger|charging|pair|pairing|"
    r"bluetooth|app|subscription|plan|plans|pro|translat\w*|language|languages|camera|record\w*|privacy|warranty|return|refund|invoice|billing|bill|payment|"
    r"pay|price|cost|account|password|login|sign|email|update|firmware|software|water|sweat|iphone|android|phone|wear|fit|size|sizes|product|buy|"
    r"purchase|cancel|cancell\w*|support|broken|fault|faulty|damaged|clean\w*|care|countr\w*|accessor\w*|case|box|spare)\b", re.I)
_RUDE = re.compile(r"\b(?:fuck\w*|shit\w*|bullshit|bastards?|bitch\w*|asshole\w*|arse\w*|cunt\w*|dickhead\w*|idiots?|morons?|imbeciles?|stupid|"
                   r"useless|pathetic|scammers?|crooks?|screw you|piece of (?:crap|junk|garbage)|shut up|hate you|go to hell)\b", re.I)


def is_gibberish(text: str) -> bool:
    """Tells whether a message is a test or keyboard mash: only test words, or a short message with a vowel-less or mashed-key word."""
    words = re.findall(r"[a-z0-9']+", text.lower())
    if not words or sum(c.isalpha() for c in text) < 3:
        return True
    if all(w in _TEST_WORDS for w in words):
        return True
    return len(words) <= 4 and any(len(w) >= 4 and (not re.search(r"[aeiouy]", w) or any(m in w for m in _MASH)) for w in words)


def is_rude(text: str) -> bool:
    """Tells whether a message contains abuse or a swear word."""
    return bool(_RUDE.search(text))


def is_off_topic(text: str, category: str | None) -> bool:
    """Tells whether a message is not about Lumo at all: the AI filed it under "other" and it has no Lumo word in it."""
    return category == "other" and not _ON_TOPIC.search(text)


def fixed_text() -> str:
    """Returns the fixed reply: the polite sentence, the team sign-off and the usual footer."""
    return f"{FIXED_SENTENCE}\n\n{TEAM_SIGNOFF}\n\n{config.AUTO_REPLY_FOOTER}"


def consider(tid: int) -> None:
    """Decides, in code, whether a freshly analysed portal ticket gets the fixed reply (off-topic, gibberish) or is held back for a person (rude).
    Leaves everything else to the normal auto-reply; never raises. The fixed reply needs the lead's auto-reply switch on, like any automatic reply."""
    try:
        t = db.query("SELECT * FROM tickets WHERE id=?", (tid,))[0]
        if t["created_via"] != "portal" or t["auto_reply_state"] is not None or not auto_reply.is_enabled():
            return
        text = f"{t['subject']}\n{t['body']}"
        rude, gib = is_rude(text), is_gibberish(text)
        if not (rude or gib or is_off_topic(text, t["category"])):
            return
        if not auto_reply._claim(tid):
            return
        if rude:
            auto_reply._blocked(tid, [auto_reply._check("rude", False, "", RUDE_REASON)], RUDE_REASON, True)
            return
        kind = "gibberish" if gib else "off_topic"
        problem = None
        if t["injection_suspected"] is not False or untrusted.scan(text):
            problem = "Not sent automatically: the text looks like it is trying to instruct the AI"
        elif auto_reply._customer_count_today(t) >= config.AUTO_REPLY_PER_CUSTOMER_PER_DAY:
            problem = "Not sent automatically: this customer already has the daily number of automatic replies"
        else:
            bad = auto_reply._reply_problem(fixed_text(), [], t["customer_email"])
            problem = f"Not sent automatically: {bad}" if bad else None
        checks = [auto_reply._check(kind, problem is None, f"Fixed reply ({kind.replace('_', ' ')}): written in code, no AI call", problem or "")]
        if problem:
            auto_reply._blocked(tid, checks, problem, True)
            return
        auto_reply._finish(tid, "eligible", None, checks, auto_reply_text=fixed_text(), auto_reply_sources="[]", auto_reply_confidence=1.0,
                           auto_reply_model="fixed", auto_reply_prompt=f"fixed:{kind}")
        db.audit(auto_reply.ACTOR, "auto_reply_eligible", json.dumps({"ticket_id": tid, "fixed": kind}), ticket_id=tid,
                 outcome=f"Eligible for the fixed reply ({kind.replace('_', ' ')}); written in code, no AI call")
    except Exception as e:  # noqa: BLE001
        log.warning("graceful handling of ticket %s failed: %s: %s", tid, type(e).__name__, e)
