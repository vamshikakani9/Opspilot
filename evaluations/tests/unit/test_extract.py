"""File-to-text extraction for document uploads (no database)."""
import pytest

from app import extract
from app.extract import ExtractError, default_title, extract_text


def make_pdf(text: str) -> bytes:
    """A minimal one-page PDF with a text layer, built by hand so no extra test dependency is needed."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


@pytest.mark.parametrize("name", ["a.txt", "A.MD", "notes.markdown", "d.csv", "x.log", "c.json"])
def test_text_types_are_read(name):
    assert extract_text(name, b"Refunds take 5 days.") == "Refunds take 5 days."


def test_line_endings_and_whitespace_are_normalised():
    assert extract_text("a.txt", b"\r\n  one\r\ntwo  \r\n\r\n") == "one\ntwo"


def test_utf8_bom_utf16_and_windows_encodings():
    assert extract_text("a.txt", "﻿café".encode()) == "café"
    assert extract_text("a.txt", "café".encode("utf-16")) == "café"
    assert extract_text("a.txt", "caf\xe9 “quoted”".encode("cp1252")) == "caf\xe9 “quoted”"


@pytest.mark.parametrize("name", ["a.exe", "a.doc", "a", "a.txt.exe", ""])
def test_unsupported_types_are_rejected_with_the_supported_list(name):
    with pytest.raises(ExtractError, match=r"Supported: .*\.pdf"):
        extract_text(name, b"x")


def test_empty_and_whitespace_files_are_rejected():
    for data in (b"", b"  \r\n\t "):
        with pytest.raises(ExtractError, match="No text found"):
            extract_text("a.txt", data)


def test_binary_content_posing_as_text_is_rejected():
    with pytest.raises(ExtractError, match="binary"):
        extract_text("a.txt", b"MZ\x90\x00\x03\x00\x00\x00data")


def test_size_limits():
    with pytest.raises(ExtractError, match="larger than 5 MB"):
        extract_text("a.txt", b"x" * (extract.MAX_BYTES + 1))
    with pytest.raises(ExtractError, match="limit is 100,000"):
        extract_text("a.txt", b"x" * (extract.MAX_CHARS + 1))
    assert len(extract_text("a.txt", b"x" * extract.MAX_CHARS)) == extract.MAX_CHARS


def test_pdf_text_layer_is_extracted():
    assert "Warranty lasts twelve months" in extract_text("policy.pdf", make_pdf("Warranty lasts twelve months"))


@pytest.mark.parametrize("data", [b"%PDF-1.4 not really a pdf", b"hello", make_pdf("x")[:60]])
def test_damaged_pdfs_give_a_clean_error(data):
    with pytest.raises(ExtractError):
        extract_text("bad.pdf", data)


def test_pdf_without_text_layer_explains_why():
    import io

    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    with pytest.raises(ExtractError, match="Scanned PDFs"):
        extract_text("scan.pdf", buf.getvalue())


@pytest.mark.parametrize("filename,title", [("refund_policy.txt", "refund policy"), ("Return-Rules.v2.md", "Return Rules.v2"),
                                            ("", "Untitled"), (".txt", "Untitled"), ("x" * 400 + ".txt", "x" * 300)])
def test_default_title(filename, title):
    assert default_title(filename) == title


# ------------------------------------------------------------------ .docx
import io  # noqa: E402
import zipfile  # noqa: E402


def make_docx(body_xml: str, name="word/document.xml") -> bytes:
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body_xml}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(name, xml)
    return buf.getvalue()


def para(*runs) -> str:
    return "<w:p><w:pPr><w:pStyle w:val=\"Normal\"/></w:pPr>" + "".join(f"<w:r><w:t>{r}</w:t></w:r>" for r in runs) + "</w:p>"


def test_docx_paragraphs_come_out_one_per_line_with_runs_joined():
    data = make_docx(para("Refund ", "policy") + para("Annual plans: 30 days."))
    assert extract_text("policy.docx", data) == "Refund policy\nAnnual plans: 30 days."


def test_docx_text_is_unescaped_and_keeps_spacing_attributes():
    data = make_docx('<w:p><w:r><w:t xml:space="preserve">Tom &amp; Jerry &lt;b&gt; </w:t></w:r><w:r><w:t>said &quot;hi&quot;</w:t></w:r></w:p>')
    assert extract_text("a.docx", data) == 'Tom & Jerry <b> said "hi"'


def test_docx_tabs_breaks_and_empty_paragraphs():
    data = make_docx(para("one") + '<w:p w:rsidR="00B663DC"/>' + '<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t><w:br/><w:t>c</w:t></w:r></w:p>')
    assert extract_text("a.docx", data) == "one\n\na\tb\nc"


def test_docx_table_cells_are_read_and_a_self_closing_cell_paragraph_does_not_swallow_the_next_one():
    table = ("<w:tbl><w:tr><w:tc>" + para("Item") + "</w:tc><w:tc>" + para("Detail") + "</w:tc></w:tr>"
             "<w:tr><w:tc><w:p/></w:tc><w:tc>" + para("Refunds over $500") + "</w:tc></w:tr></w:tbl>")
    text = extract_text("t.docx", make_docx(table))
    assert "Item" in text and "Detail" in text and "Refunds over $500" in text


def test_docx_markup_in_the_text_is_not_executed_or_expanded():
    data = make_docx(para("&lt;w:t&gt;fake&lt;/w:t&gt; &lt;!ENTITY x SYSTEM &quot;file:///c:/x&quot;&gt;"))
    out = extract_text("a.docx", data)
    assert "<w:t>fake</w:t>" in out and "file:///c:/x" in out   # kept as plain text, never interpreted


def test_docx_without_text_is_rejected_like_any_empty_file():
    with pytest.raises(ExtractError, match="No text found"):
        extract_text("a.docx", make_docx("<w:p/>"))


def test_docx_that_is_not_a_zip_or_not_word_gets_a_clear_message():
    with pytest.raises(ExtractError, match="not a readable .docx"):
        extract_text("a.docx", b"\xd0\xcf\x11\xe0 old binary word or encrypted office file")
    with pytest.raises(ExtractError, match="not a Word"):
        extract_text("a.docx", make_docx(para("x"), name="other.xml"))


def test_docx_that_inflates_beyond_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(extract, "MAX_DOCX_XML_BYTES", 1000)
    with pytest.raises(ExtractError, match="too large"):
        extract_text("bomb.docx", make_docx(para("A" * 5000)))


def test_docx_uses_the_same_size_and_length_limits_and_is_listed_as_supported():
    assert ".docx" in extract.SUPPORTED
    with pytest.raises(ExtractError, match="larger than 5 MB"):
        extract_text("big.docx", b"x" * (extract.MAX_BYTES + 1))
    with pytest.raises(ExtractError, match="characters; the limit"):
        extract_text("long.docx", make_docx(para("A" * (extract.MAX_CHARS + 1))))


def test_the_real_business_requirements_document_is_readable():
    from pathlib import Path
    path = next(Path(__file__).parents[3].glob("brd/*.docx"), None)
    if path is None:
        pytest.skip("brd/ not present")
    text = extract_text(path.name, path.read_bytes())
    assert "Business Requirements Document" in text and "BR-05" in text
