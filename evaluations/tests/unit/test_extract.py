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


@pytest.mark.parametrize("name", ["a.exe", "a.docx", "a", "a.txt.exe", ""])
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
