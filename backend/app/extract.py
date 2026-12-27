"""Turn an uploaded file into plain text for the knowledge base.

Supported: .txt .md .markdown .csv .log .json (text), .pdf (text layer only; scanned PDFs have none) and .docx
(paragraphs and table cells; no images, headers, footers or comments; the old binary .doc is not supported).
Raises ExtractError with a message that is safe to show to the user.
"""
import html
import io
import re
import zipfile
from pathlib import PurePath

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 100_000  # same limit as the document content field
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".log", ".json"}
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024  # a zip can expand enormously; refuse to inflate more than this
SUPPORTED = sorted(TEXT_EXTENSIONS | {".pdf", ".docx"})


class ExtractError(ValueError):
    pass


def default_title(filename: str) -> str:
    stem = PurePath(filename or "").stem
    if stem.startswith("."):  # a bare ".txt" is a dotfile with no name
        return "Untitled"
    return stem.replace("_", " ").replace("-", " ").strip()[:300] or "Untitled"


UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")


def _decode(data: bytes) -> str:
    # UTF-16 is only trusted with a byte-order mark: without one, almost any even-length bytes "decode".
    if data.startswith(UTF16_BOMS):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError as e:
            raise ExtractError("The file is not readable text (damaged UTF-16).") from e
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError as e:
        raise ExtractError("The file is not readable text (unknown encoding).") from e


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ExtractError("The PDF is password protected.")
        return "\n\n".join((page.extract_text() or "").strip() for page in reader.pages)
    except ExtractError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError) as e:
        raise ExtractError("The PDF could not be read; it may be damaged.") from e


# A .docx is a zip whose word/document.xml holds the text. It is read with regular expressions rather than an XML
# parser, so a hostile file cannot use XML entity tricks, and nothing in it is ever executed (macros are ignored).
_PARA = re.compile(r"<w:p\b[^>]*?/>|<w:p\b[^>]*>.*?</w:p>", re.S)
_RUN_PIECE = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:tab\s*/>|<w:(?:br|cr)\b[^>]*/>", re.S)


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            try:
                info = z.getinfo("word/document.xml")
            except KeyError as e:
                raise ExtractError("This is not a Word (.docx) document. Old .doc files are not supported: "
                                   "save it as .docx first.") from e
            if info.file_size > MAX_DOCX_XML_BYTES:
                raise ExtractError("The document is too large to read.")
            with z.open(info) as f:
                xml = f.read(MAX_DOCX_XML_BYTES + 1)
            if len(xml) > MAX_DOCX_XML_BYTES:
                raise ExtractError("The document is too large to read.")
    except zipfile.BadZipFile as e:
        # Encrypted Office files are not zips at all (they are an OLE container), and neither is a renamed .doc.
        raise ExtractError("This is not a readable .docx file (it may be password protected, damaged, or an old .doc).") from e
    lines = []
    for para in _PARA.findall(xml.decode("utf-8", errors="replace")):
        parts = []
        for m in _RUN_PIECE.finditer(para):
            if m.group(1) is not None:
                parts.append(html.unescape(m.group(1)))
            else:
                parts.append("\t" if m.group(0).startswith("<w:tab") else "\n")
        lines.append("".join(parts).strip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def extract_text(filename: str, data: bytes) -> str:
    ext = PurePath(filename or "").suffix.lower()
    if ext not in TEXT_EXTENSIONS | {".pdf", ".docx"}:
        raise ExtractError(f"Unsupported file type '{ext or filename}'. Supported: {', '.join(SUPPORTED)}.")
    if len(data) > MAX_BYTES:
        raise ExtractError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    if b"\x00" in data[:4096] and ext not in (".pdf", ".docx") and not data.startswith(UTF16_BOMS):
        raise ExtractError("The file looks binary, not text.")
    reader = {".pdf": _pdf_text, ".docx": _docx_text}.get(ext, _decode)
    text = reader(data).replace("\r\n", "\n").strip()
    if not text:
        raise ExtractError("No text found in the file."
                           + (" Scanned PDFs have no text layer." if ext == ".pdf" else ""))
    if len(text) > MAX_CHARS:
        raise ExtractError(f"The file has {len(text):,} characters; the limit is {MAX_CHARS:,}. Split it into parts.")
    return text
