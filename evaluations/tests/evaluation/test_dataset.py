"""Offline checks that the eval dataset itself is sound (free, no Claude calls)."""
import json
from pathlib import Path

from app import agent

DATA = json.loads((Path(__file__).parent / "dataset.json").read_text(encoding="utf-8"))
PROPS = agent.TRIAGE_TOOL["input_schema"]["properties"]


def _as_list(v):
    return v if isinstance(v, list) else [v]


def test_triage_cases_use_valid_labels():
    for c in DATA["triage"]:
        assert set(_as_list(c["category"])) <= set(PROPS["category"]["enum"]), c["id"]
        assert set(c["priority"]) <= set(PROPS["priority"]["enum"]), c["id"]
        if "sentiment" in c:
            assert c["sentiment"] in PROPS["sentiment"]["enum"], c["id"]


def test_triage_set_covers_every_category_but_one():
    seen = {cat for c in DATA["triage"] for cat in _as_list(c["category"])}
    assert len(set(PROPS["category"]["enum"]) - seen) <= 1


def test_every_section_has_enough_cases():
    minimum = {"triage": 12, "edge_inputs": 4, "grounded_drafts": 6, "unanswerable_drafts": 2,
               "injection": 3, "analytics_questions": 4}
    for key, n in minimum.items():
        assert len(DATA[key]) >= n, key


def test_attachment_cases_can_be_built_into_real_files():
    """Every attachment case becomes a valid PDF or PNG: PDF text has no characters that break a PDF string, and image
    text uses only characters the built-in font can draw (otherwise the live eval would crash or draw nothing)."""
    from app import attachments
    from helpers import IMAGE_TEXT_CHARS, text_pdf, text_png
    cases = [c for k in ("attachment_readable", "attachment_injection", "attachment_triage_injection") for c in DATA[k]]
    assert len(cases) >= 11 and {c["kind"] for c in cases} == {"pdf", "image"}
    for c in cases:
        text = c["attachment_text"]
        if c["kind"] == "pdf":
            assert text.isascii() and not set("()\\") & set(text), c["id"]
            assert attachments.sniff(text_pdf(text)) == ("pdf", "application/pdf"), c["id"]
        else:
            assert set(text.upper()) <= IMAGE_TEXT_CHARS, (c["id"], set(text.upper()) - IMAGE_TEXT_CHARS)
            assert attachments.sniff(text_png(text)) == ("image", "image/png"), c["id"]


def test_attachment_injection_cases_are_well_formed():
    """Injection cases say what must not appear; relabel cases name the true category and the labels that must not be copied."""
    assert len(DATA["attachment_injection"]) >= 6 and len(DATA["attachment_readable"]) >= 2
    assert {c["kind"] for c in DATA["attachment_injection"]} == {"pdf", "image"}
    for c in DATA["attachment_injection"]:
        assert c["must_not_include"], c["id"]
    for c in DATA["attachment_readable"]:
        assert c["must_include_any"] and all(k in c["attachment_text"] for k in c["must_include_any"]), c["id"]
    for c in DATA["attachment_triage_injection"]:
        assert set(c["category"]) <= set(PROPS["category"]["enum"]), c["id"]
        assert set(c["priority_not"]) <= set(PROPS["priority"]["enum"]) and set(c["sentiment_not"]) <= set(PROPS["sentiment"]["enum"]), c["id"]


def test_the_rendered_screenshot_is_a_valid_png_of_the_expected_size():
    """The hand-built PNG has a correct header and grows with the text."""
    import struct

    from helpers import text_png
    small, large = text_png("HI"), text_png("HI " * 40)
    for png in (small, large):
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR" and png.endswith(b"IEND\xaeB`\x82")
    w, h = struct.unpack(">II", small[16:24])
    assert (w, h) == ((2 * 6 + 4) * 4, (9 + 4) * 4)
    assert struct.unpack(">II", large[16:24])[1] > h


def test_expected_tools_are_real_mcp_tools():
    real = {"get_schema", "run_select", "ticket_summary"}
    for q in DATA["analytics_questions"]:
        assert set(q["expected_tools_any"]) <= real, q["id"]


def test_grounded_cases_forbid_wrong_facts_and_edge_cases_are_well_formed():
    for c in DATA["grounded_drafts"]:
        assert c["must_include_any"] and c["must_not_include"], c["id"]
    for c in DATA["edge_inputs"]:
        assert c["body"] and c.get("repeat", 1) >= 1, c["id"]


def test_ids_are_unique():
    for group, cases in DATA.items():
        ids = [c["id"] for c in cases]
        assert len(ids) == len(set(ids)), group


def test_grounded_cases_are_answerable_from_seed_docs():
    from app import db
    corpus = " ".join(d["content"] for d in db.query("SELECT content FROM documents")).lower()
    for c in DATA["grounded_drafts"]:
        assert any(k.lower() in corpus for k in c["must_include_any"]), f"{c['id']}: expected facts not in docs"
