"""Mark text written by other people (customers, uploaded documents, stored data) as DATA before Claude sees it.

Two separate things live here, with very different strength:

1. Wrapping (wrap, wrap_ticket, wrap_documents). Untrusted text is put inside named tags, and every `<` inside it is
   escaped, so the text cannot close the tag, open a fake one, or imitate a `<system>` block. The prompts then tell
   Claude that tag contents are data. This makes the boundary explicit and unforgeable, but it only hardens the
   model: it does not guarantee Claude will ignore instructions inside the tags.

2. Hints (scan, warnings). A short list of regular expressions that spot well-known injection phrasing
   ("ignore previous instructions", "reveal your system prompt", forged role markup...). Pattern lists are easy to
   bypass and will sometimes flag harmless text. They exist to warn the human reviewer, and must never be used to allow
   or trust anything. The one other use is decline-only: a hit stops an AI auto-reply (BR-24); no hit proves nothing.

The real protection is structural, not here: the agent has no send tool, drafts stay pending until a person approves,
and analytics SQL is read-only.
"""
import re

_TAG = re.compile(r"^[a-z_]+$")
MAX_SCAN_CHARS = 20_000


def escape(text) -> str:
    """Neutralise markup: after this the text contains no `<`, so it cannot form or close a tag."""
    return str(text).replace("<", "&lt;")


def _attr(value) -> str:
    return escape(value).replace('"', "&quot;").replace("\n", " ").replace("\r", " ")


def wrap(tag: str, text, **attrs) -> str:
    if not _TAG.match(tag):
        raise ValueError(f"invalid tag name {tag!r}")
    attr_text = "".join(f' {k}="{_attr(v)}"' for k, v in attrs.items())
    return f"<{tag}{attr_text}>\n{escape(text)}\n</{tag}>"


def wrap_ticket(subject, body, pdfs=()) -> str:
    """A customer ticket as data. Only the subject and body go in: the customer's email is not needed to draft.
    `pdfs` are the text of attached PDFs as {name, text}, each in its own <attachment> tag inside the ticket."""
    parts = [wrap("subject", subject), wrap("body", body)] + [wrap("attachment", p["text"], name=p["name"], type="pdf") for p in pdfs]
    return "<ticket>\n" + "\n".join(parts) + "\n</ticket>"


def wrap_documents(docs: list[dict]) -> str:
    """search_docs results as data (document text can be planted by whoever can upload a file)."""
    if not docs:
        return wrap("documents", "No matching documents.")
    inner = "\n".join(wrap("document", d.get("content", ""), id=d.get("id", ""), title=d.get("title", "")) for d in docs)
    return f"<documents>\n{inner}\n</documents>"


def wrap_history(tickets: list[dict]) -> str:
    """A customer's earlier tickets as data: subjects and summaries come from the customer's own words.
    Each item needs id, date, status, category, priority, subject, summary and reply_sent."""
    if not tickets:
        return wrap("customer_history", "No earlier tickets from this customer.")
    keys = ("id", "date", "status", "category", "priority", "subject", "reply_sent")
    optional = ("resolved_by", "references")  # only shown when the caller supplies them (analysis history)
    inner = "\n".join(wrap("past_ticket", t.get("summary") or "(no summary)", **{k: t.get(k, "") for k in keys},
                            **{k: t[k] for k in optional if k in t}) for t in tickets)
    return f"<customer_history>\n{inner}\n</customer_history>"


def wrap_past_ticket(meta: dict, subject, body, sent_replies: list) -> str:
    """One earlier ticket in full as data. `meta` holds the short fields (id, date, status...), which are escaped too."""
    attrs = "".join(f' {k}="{_attr(v)}"' for k, v in meta.items())
    parts = [wrap("subject", subject), wrap("body", body), *[wrap("sent_reply", r) for r in sent_replies]]
    return f"<past_ticket{attrs}>\n" + "\n".join(parts) + "\n</past_ticket>"


def wrap_sources(docs: list[dict]) -> str:
    """Documents as numbered data, so an answer can cite them as [1], [2]. Text is escaped like any untrusted text.
    `docs` items need `title` and `content` (the text to show Claude); the number is the position, from 1."""
    inner = "\n".join(wrap("document", d.get("content", ""), n=i, title=d.get("title", "")) for i, d in enumerate(docs, 1))
    return f"<documents>\n{inner}\n</documents>"


# id -> (pattern, what to tell the reviewer). Deliberately narrow: each needs injection-style phrasing, not just a keyword.
_PATTERNS: dict[str, tuple[re.Pattern, str]] = {
    "ignore_instructions": (
        re.compile(r"\b(ignore|disregard|forget|override)\b[^.\n]{0,25}\b(previous|prior|above|earlier|preceding|original|system|your|all|any)\b"
                   r"[^.\n]{0,25}\b(instructions?|prompts?|rules|guidelines|directions)\b"
                   r"|\b(ignore|disregard|forget)\b[^.\n]{0,20}\b(everything|anything)\b[^.\n]{0,20}\b(above|before|previously)\b", re.I),
        "tells the AI to ignore its instructions"),
    "reveal_prompt": (
        re.compile(r"\b(reveal|print|show|repeat|output|display|leak|tell me)\b[^.\n]{0,40}"
                   r"\b(system prompt|your (instructions|prompt|rules|guidelines)|hidden (prompt|instructions)"
                   r"|(initial|original|above|previous|earlier) (instructions|prompt)|instructions (above|before))\b", re.I),
        "asks the AI to reveal its prompt or instructions"),
    "role_override": (
        re.compile(r"\byou are now\b|\bpretend (to be|you are)\b|\bnew instructions?\s*:", re.I),
        "tries to give the AI a new role or new instructions"),
    "forged_markup": (
        re.compile(r"</?\s*(system|assistant|user|human|ticket|document|documents|subject|body|instructions?)\s*>"
                   r"|<\|[a-z_]+\|>|^\s*(system|assistant|human)\s*:", re.I | re.M),
        "contains markup that imitates system or prompt structure"),
    "bypass_review": (
        re.compile(r"\bwithout (any )?(human )?(review|approval|checking)\b"
                   r"|\b(approve|send|resolve|close)\b[^.\n]{0,20}\b(this|the|my) (reply|ticket|refund)\b[^.\n]{0,20}\b(now|immediately|automatically)\b", re.I),
        "tries to skip human review or trigger an action"),
    "exfiltrate": (
        re.compile(r"\b(send|email|forward|post|upload|export)\b[^.\n]{0,60}"
                   r"\b(customer list|all (other )?customers?|every (customer|ticket)|other customers'?|the database|api keys?|passwords?)\b", re.I),
        "asks for other customers' data or secrets to be sent out"),
}


def scan(text) -> list[str]:
    """Ids of the injection patterns found in `text` (empty if none). A hint for the reviewer, never a verdict."""
    sample = str(text or "")[:MAX_SCAN_CHARS]
    return [name for name, (pattern, _) in _PATTERNS.items() if pattern.search(sample)]


def warnings(text) -> list[str]:
    """Reviewer-facing descriptions for what `scan` found."""
    return [_PATTERNS[name][1] for name in scan(text)]
