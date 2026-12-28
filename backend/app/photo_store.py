"""Customer damage photos: checks the file, cleans it (resize, no metadata) and keeps it on disk; the database holds only the path and facts.

A photo is accepted only if its first bytes say JPEG, PNG or WebP (the name and the type the browser claimed are ignored). It is
re-encoded with Pillow, which drops EXIF (GPS included) and every other metadata block, applies the camera's rotation first and
shrinks the long edge to config.PHOTO_LONG_EDGE. Only the cleaned copy is saved or sent to the AI."""
import hashlib
import io
import uuid
from pathlib import Path

from fastapi import Response
from PIL import Image, ImageOps, UnidentifiedImageError

from . import attachments, config, db

TYPES = {"image/jpeg": ("JPEG", "jpg"), "image/png": ("PNG", "png"), "image/webp": ("WEBP", "webp")}
MAX_PIXELS = 50_000_000   # refuses a decompression bomb: a tiny file that unpacks to a huge picture
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


class PhotoError(ValueError):
    """A refused photo. `status` is the HTTP status and the message is safe to show the customer."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def clean(data: bytes) -> tuple[bytes, str]:
    """Checks the bytes are a JPEG, PNG or WebP picture and returns (cleaned bytes, media type): rotated upright, long edge at most
    PHOTO_LONG_EDGE, all metadata dropped, first frame only. Anything else, or a file over the size limit, raises PhotoError."""
    if len(data) > config.PHOTO_MAX_BYTES:
        raise PhotoError(f"That photo is too large. Please choose one under {config.PHOTO_MAX_BYTES // (1024 * 1024)} MB.", 413)
    sniffed = attachments.sniff(data)
    if not sniffed or sniffed[1] not in TYPES:
        raise PhotoError("Please choose a JPEG, PNG or WebP photo.", 415)
    media = sniffed[1]
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
            if media == "image/jpeg" and im.mode != "RGB":
                im = im.convert("RGB")
            if max(im.size) > config.PHOTO_LONG_EDGE:
                im.thumbnail((config.PHOTO_LONG_EDGE, config.PHOTO_LONG_EDGE), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            fmt = TYPES[media][0]
            options = {"quality": 88} if fmt in ("JPEG", "WEBP") else {"optimize": True}
            im.save(out, format=fmt, **options)   # a fresh encode: no exif, icc profile or text chunks are carried over
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as e:
        raise PhotoError("We couldn't read that photo. Please try another one.") from e
    return out.getvalue(), media


def _write(data: bytes, media: str) -> str:
    """Writes the cleaned bytes under UPLOAD_DIR with a random name and returns that name (never a full path)."""
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{TYPES[media][1]}"
    (config.UPLOAD_DIR / name).write_bytes(data)
    return name


def save(customer_id: int, data: bytes, media: str, session_id: int | None = None, ticket_id: int | None = None) -> int:
    """Stores a cleaned photo on disk and its facts in the database; returns the photo id. The file is removed if the insert fails."""
    name = _write(data, media)
    try:
        return db.execute("INSERT damage_photos (customer_user_id, session_id, ticket_id, storage_path, media_type, size_bytes, sha256) VALUES (?,?,?,?,?,?,?)",
                          (customer_id, session_id, ticket_id, name, media, len(data), hashlib.sha256(data).hexdigest()))
    except Exception:
        (config.UPLOAD_DIR / name).unlink(missing_ok=True)
        raise


def row(photo_id: int) -> dict | None:
    """Returns one photo's facts (no bytes), or None."""
    rows = db.query("SELECT id, customer_user_id, session_id, ticket_id, storage_path, media_type, size_bytes, sha256, checked_at, created_at "
                    "FROM damage_photos WHERE id=?", (photo_id,))
    return rows[0] if rows else None


def read(photo: dict) -> bytes | None:
    """Reads a photo's cleaned bytes from disk, or None when the file is missing; the stored name is never allowed to leave UPLOAD_DIR."""
    path = (config.UPLOAD_DIR / Path(photo["storage_path"]).name)
    return path.read_bytes() if path.is_file() else None


def link_session_to_ticket(session_id: int, ticket_id: int) -> int:
    """Links every photo of a chat to the ticket made from it (the assessment follows its photo); returns how many were linked."""
    return len(db.query("UPDATE damage_photos SET ticket_id=? OUTPUT inserted.id AS id WHERE session_id=? AND ticket_id IS NULL", (ticket_id, session_id)))


def response(photo: dict) -> Response:
    """Serves a stored photo inline with its stored type, nosniff and a sandboxing policy; a missing file is a 404."""
    data = read(photo)
    if data is None:
        return Response(status_code=404)
    return Response(content=data, media_type=photo["media_type"], headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox", "Cache-Control": "private, no-store"})
