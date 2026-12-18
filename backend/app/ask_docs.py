"""Ask Docs: answers a question from the uploaded documents only, streamed, with numbered citations.

Retrieval comes first (search.py). With no matching document the answer is the fixed not-found sentence and Claude is
never called. Otherwise the best passages go to Claude as numbered data, and the answer is checked afterwards:
citations that point at no document are removed, and an answer that cites nothing is flagged."""
import json
import re
import time
from collections.abc import Iterator

from llm import client as claude
from llm.errors import check_response, translate
from security import redaction, untrusted

from . import db, search
from .config import MODEL
from .prompts import render

NOT_FOUND = "I couldn't find this in the documents."  # must match the sentence in prompts/ask_docs_system
MAX_DOCS = 5
MAX_DOC_CHARS = 12_000  # per document, so a huge upload cannot make one question cost a fortune
CHUNK_CHARS = 1_500
UNCITED_WARNING = "This answer cites no source. Check it against the documents before using it."
_CITATION = re.compile(r"\[(\d+)\]")


def excerpt(content: str, query: str, cap: int = MAX_DOC_CHARS) -> str:
    """Returns the document text, or when it is longer than `cap` the passages that best match the question.
    Passages stay in their original order and gaps are marked with an ellipsis."""
    if len(content) <= cap:
        return content
    chunks = [content[i:i + CHUNK_CHARS] for i in range(0, len(content), CHUNK_CHARS)]
    terms = search.terms(query)
    ranked = sorted(range(len(chunks)), key=lambda i: -sum(chunks[i].lower().count(t) for t in terms))
    keep, used = set(), 0
    for i in ranked:
        if used + len(chunks[i]) > cap:
            break
        keep.add(i)
        used += len(chunks[i])
    parts, last = [], -1
    for i in sorted(keep):
        parts.append(("\n…\n" if i != last + 1 and parts else "") + chunks[i])
        last = i
    return "".join(parts)


def check_answer(text: str, n_docs: int) -> tuple[str, list[int], bool]:
    """Returns (final answer, cited document numbers in order, found) for Claude's raw answer.
    A not-found reply is cut down to the fixed sentence so nothing guessed rides along with it; citations that
    name a document that was not provided are removed."""
    if text.strip().replace("\u2019", "'").startswith(NOT_FOUND):
        return NOT_FOUND, [], False
    cited: list[int] = []

    def keep(m: re.Match) -> str:
        """Keeps a citation that names a provided document and records it; drops any other."""
        n = int(m.group(1))
        if not 1 <= n <= n_docs:
            return ""
        if n not in cited:
            cited.append(n)
        return m.group(0)

    return _CITATION.sub(keep, text).strip(), sorted(cited), True


def _event(**fields) -> dict:
    """Builds one stream event; the web layer sends it as a server-sent event."""
    return fields


def ask(question: str) -> Iterator[dict]:
    """Yields the events of one answer: documents, text deltas, then done (or error); never raises.
    Failures from Claude or the database become an error event because the HTTP response has already started."""
    started = time.perf_counter()
    try:
        docs = search.search(question, limit=MAX_DOCS)
        listing = [{"n": i, "id": d["id"], "title": d["title"]} for i, d in enumerate(docs, 1)]
        yield _event(type="documents", documents=listing)
        if not docs:
            yield from _finish(NOT_FOUND, listing, started, found=False, uncited=False, cited=[], pv="")
            return
        shown = [{"title": d["title"], "content": excerpt(d["content"], question)} for d in docs]
        system, sv = render("ask_docs_system")
        user, uv = render("ask_docs_user", question=untrusted.wrap("question", redaction.redact_pii(question)),
                          documents=untrusted.wrap_sources(shown))
        raw = ""
        with claude.stream("ask_docs", system=system, messages=[{"role": "user", "content": user}]) as s:
            for delta in s.text_stream:
                raw += delta
                yield _event(type="text", text=delta)
            final = s.get_final_message()
        check_response(final)
        answer, cited, found = check_answer(raw, len(docs))
        sources = [d for d in listing if d["n"] in cited]
        yield from _finish(answer, sources, started, found=found, uncited=found and not cited, cited=cited, pv=f"ask_docs_system:{sv},ask_docs_user:{uv}",
                           n_docs=len(docs))
    except Exception as e:  # noqa: BLE001
        err = translate(e)
        yield _event(type="error", detail=err.detail, status=err.status_code)


def _finish(answer: str, sources: list[dict], started: float, found: bool, uncited: bool, cited: list[int], pv: str,
            n_docs: int = 0) -> Iterator[dict]:
    """Audits the question and yields the closing event with the checked answer and its sources."""
    seconds = round(time.perf_counter() - started, 1)
    outcome = ("No matching documents." if not n_docs and not found else
               "The documents did not hold the answer." if not found else
               f"{len(cited)} of {n_docs} documents cited." if cited else f"Answered with no citation ({n_docs} documents searched).")
    try:
        db.audit("api", "ask_docs", f"docs={n_docs} cited={len(cited)} found={found} prompts={pv}", outcome=outcome)
    except Exception:  # noqa: BLE001  (a logging failure must not lose the answer)
        pass
    yield _event(type="done", answer=answer, found=found, sources=sources if found else [],
                 warning=UNCITED_WARNING if uncited else None, seconds=seconds, model=MODEL)


def sse(event: dict) -> str:
    """Formats one event as a server-sent-events message."""
    return f"data: {json.dumps(event)}\n\n"
