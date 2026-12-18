"""Turn an uploaded file into plain text for the knowledge base.

Supported: .txt .md .markdown .csv .log .json (text) and .pdf (text layer only; scanned PDFs have none).
Raises ExtractError with a message that is safe to show to the user.
"""
import io
from pathlib import PurePath

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 100_000  # same limit as the document content field
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv", ".log", ".json"}
SUPPORTED = sorted(TEXT_EXTENSIONS | {".pdf"})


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


def extract_text(filename: str, data: bytes) -> str:
    ext = PurePath(filename or "").suffix.lower()
    if ext not in TEXT_EXTENSIONS | {".pdf"}:
        raise ExtractError(f"Unsupported file type '{ext or filename}'. Supported: {', '.join(SUPPORTED)}.")
    if len(data) > MAX_BYTES:
        raise ExtractError(f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    if b"\x00" in data[:4096] and ext != ".pdf" and not data.startswith(UTF16_BOMS):
        raise ExtractError("The file looks binary, not text.")
    text = (_pdf_text(data) if ext == ".pdf" else _decode(data)).replace("\r\n", "\n").strip()
    if not text:
        raise ExtractError("No text found in the file."
                           + (" Scanned PDFs have no text layer." if ext == ".pdf" else ""))
    if len(text) > MAX_CHARS:
        raise ExtractError(f"The file has {len(text):,} characters; the limit is {MAX_CHARS:,}. Split it into parts.")
    return text
