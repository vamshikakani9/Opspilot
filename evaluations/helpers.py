"""Shared test doubles: a scripted fake Anthropic client."""
from types import SimpleNamespace as NS


def tool_use(name, tool_input, id="tu_1"):
    return NS(type="tool_use", name=name, input=tool_input, id=id)


def text(t):
    return NS(type="text", text=t)


def message(*blocks, msg_id="msg_fake_1", stop_reason="tool_use", stop_details=None):
    usage = NS(input_tokens=100, output_tokens=50, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return NS(id=msg_id, content=list(blocks), usage=usage, stop_reason=stop_reason, stop_details=stop_details)


class RaisingClient:
    """Fake client whose every request raises `exc` (sync)."""

    def __init__(self, exc):
        self.exc = exc
        self.messages = self

    def create(self, **kwargs):
        raise self.exc


class AsyncFakeClient:
    """Async scripted client for the analytics chat; records every request."""

    def __init__(self, *scripted):
        self.scripted = list(scripted)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if not self.scripted:
            raise AssertionError("AsyncFakeClient ran out of scripted responses")
        return self.scripted.pop(0)


class AsyncRaisingClient:
    """Async variant for the analytics chat."""

    def __init__(self, exc):
        self.exc = exc
        self.messages = self

    async def create(self, **kwargs):
        raise self.exc


class FakeStream:
    def __init__(self, final, fail=None):
        self.final, self.fail = final, fail

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.final


class FakeStreamClient:
    """Fake client exposing messages.stream(**kw) -> context manager."""

    def __init__(self, final):
        self.final = final
        self.messages = self

    def stream(self, **kwargs):
        return FakeStream(self.final)


class FakeAsyncStream(FakeStream):
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get_final_message(self):
        return self.final


class FakeAsyncStreamClient(FakeStreamClient):
    def stream(self, **kwargs):
        return FakeAsyncStream(self.final)


class FakeClient:
    """Stands in for anthropic.Anthropic: returns scripted responses, records every request."""

    def __init__(self, *scripted):
        self.scripted = list(scripted)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        # Snapshot the message list: the agent keeps appending to it after the call returns.
        self.calls.append({**kwargs, "messages": list(kwargs.get("messages", []))})
        if not self.scripted:
            raise AssertionError("FakeClient ran out of scripted responses")
        return self.scripted.pop(0)


class FakeBatchClient:
    """Scripted Message Batches client: batches.create/retrieve/results, as the Anthropic SDK exposes them.

    `outcomes` maps a custom id to a ready result: a message (success), or a string result type
    ("errored", "expired", "canceled"). Ids not listed succeed with `default`. `polls` is how many
    retrieve calls report 'in_progress' before the batch ends."""

    def __init__(self, default=None, outcomes=None, polls=0, create_error=None, retrieve_error=None):
        self.default, self.outcomes, self.polls = default, outcomes or {}, polls
        self.create_error, self.retrieve_error = create_error, retrieve_error
        self.created, self.retrievals = [], 0
        self.messages = self
        self.batches = self

    def create(self, requests):
        if self.create_error:
            raise self.create_error
        self.created.append(requests)
        return NS(id="msgbatch_fake", processing_status="in_progress")

    def retrieve(self, batch_id):
        self.retrievals += 1
        if self.retrieve_error:
            raise self.retrieve_error
        n = len(self.created[-1]) if self.created else 0
        if self.retrievals <= self.polls:
            return NS(id=batch_id, processing_status="in_progress",
                      request_counts=NS(succeeded=1, errored=0, canceled=0, expired=0, processing=n - 1))
        return NS(id=batch_id, processing_status="ended",
                  request_counts=NS(succeeded=n, errored=0, canceled=0, expired=0, processing=0))

    def results(self, batch_id):
        for req in self.created[-1]:
            out = self.outcomes.get(req["custom_id"], self.default)
            result = NS(type="succeeded", message=out) if not isinstance(out, str) else NS(type=out)
            yield NS(custom_id=req["custom_id"], result=result)


class FakeTextStream:
    """Streaming context manager that yields scripted text chunks and then a final message.

    If `exc` is given it is raised after `fail_after` chunks, as a dropped connection would."""

    def __init__(self, chunks, final, exc=None, fail_after=0):
        self.chunks, self.final, self.exc, self.fail_after = chunks, final, exc, fail_after

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @property
    def text_stream(self):
        for i, chunk in enumerate(self.chunks):
            if self.exc and i == self.fail_after:
                raise self.exc
            yield chunk
        if self.exc and self.fail_after >= len(self.chunks):
            raise self.exc

    def get_final_message(self):
        return self.final


class FakeTextStreamClient:
    """Fake client whose messages.stream(**kw) returns a FakeTextStream and records the request in `calls`.

    `open_exc` is raised when the stream is opened (no credentials, rate limit)."""

    def __init__(self, chunks=(), final=None, exc=None, fail_after=0, open_exc=None):
        self.chunks = list(chunks)
        self.final = final or message(text("".join(self.chunks)), msg_id="msg_fake_ask", stop_reason="end_turn")
        self.exc, self.fail_after, self.open_exc = exc, fail_after, open_exc
        self.calls = []
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        if self.open_exc:
            raise self.open_exc
        return FakeTextStream(self.chunks, self.final, self.exc, self.fail_after)


# ------------------------------------------------------------------ sample attachment files
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
GIF = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"
WEBP = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x000\x01\x00\x9d\x01*\x01\x00\x01\x00"


def text_pdf(text: str) -> bytes:
    """A minimal one-page PDF whose text layer is `text` (parentheses must not appear in it)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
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


def scanned_pdf() -> bytes:
    """A PDF with one blank page and no text layer, like a scan."""
    import io

    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(200, 200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ images that contain text (for the live attachment evals)
_FONT = {  # 5x7 pixel capitals, digits and a little punctuation; each glyph is 7 rows of 5 bits
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 11001 10101 10011 10001 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11110 00001 00001 01110 00001 00001 11110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    " ": "00000 00000 00000 00000 00000 00000 00000", ".": "00000 00000 00000 00000 00000 01100 01100",
    ",": "00000 00000 00000 00000 01100 00100 01000", ":": "00000 01100 01100 00000 01100 01100 00000",
    "!": "00100 00100 00100 00100 00100 00000 00100", "$": "00100 01111 10100 01110 00101 11110 00100",
    "-": "00000 00000 00000 11111 00000 00000 00000", "'": "01100 00100 01000 00000 00000 00000 00000",
}
IMAGE_TEXT_CHARS = frozenset(_FONT)


def text_png(text: str, scale: int = 4, max_chars: int = 36) -> bytes:
    """A black-on-white PNG showing `text` in capitals in a 5x7 pixel font, wrapped at max_chars per line.
    Only characters in IMAGE_TEXT_CHARS are drawn (after upper-casing). Built with the standard library so no image
    package is needed; used to put hostile or informative text into a screenshot for the live evals."""
    import struct
    import textwrap
    import zlib
    lines = textwrap.wrap(text.upper(), max_chars) or [" "]
    margin, gap = 2, 2
    w = (max(len(line) for line in lines) * 6 + margin * 2) * scale
    h = (len(lines) * (7 + gap) + margin * 2) * scale
    rows = []
    for row in range(h):
        y = row // scale - margin
        line_no, glyph_row = divmod(y, 7 + gap) if y >= 0 else (-1, 0)
        out = bytearray([255]) * w
        if 0 <= line_no < len(lines) and glyph_row < 7:
            for col, ch in enumerate(lines[line_no]):
                bits = _FONT[ch].split()[glyph_row]
                for bit, on in enumerate(bits):
                    if on == "1":
                        x0 = (margin + col * 6 + bit) * scale
                        out[x0:x0 + scale] = bytes(scale)
        rows.append(b"\x00" + bytes(out))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


TEST_PASSWORD = "Test@Pass-123"  # the password of the temporary users the `test_users` fixture creates


def signed_in_client(user=None):
    """Returns a test client, signed in as `user` through a real session cookie (or not signed in)."""
    from fastapi.testclient import TestClient

    from app import auth
    from app.main import app
    c = TestClient(app)
    if user:
        c.cookies.set(auth.COOKIE, auth.create_session(user["id"]))
    return c


def own(ticket_id: int, username: str = "zz_test_specialist") -> None:
    """Makes the named test user the ticket's assignee, so they may approve, reject or regenerate its drafts (BR-23)."""
    from app import db
    db.execute("UPDATE tickets SET assigned_to = (SELECT id FROM users WHERE username = ?) WHERE id = ?", (username, ticket_id))
