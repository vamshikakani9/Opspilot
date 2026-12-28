"""Photo cleaning (no database): file type from content, size limit, resize to 1568 px, EXIF and other metadata stripped."""
import io

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from app import config, photo_store


def _jpeg(size=(400, 300), exif=False) -> bytes:
    """Builds a JPEG, optionally carrying EXIF with a camera name, an orientation and a GPS block."""
    im, out = Image.new("RGB", size, (190, 60, 60)), io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SecretCam"
        ex[0x0112] = 6
        gps = ex.get_ifd(0x8825)
        gps[1], gps[2] = "N", (12.0, 0.0, 0.0)
        im.save(out, "JPEG", exif=ex)
    else:
        im.save(out, "JPEG")
    return out.getvalue()


def test_exif_including_gps_is_removed_and_the_picture_is_turned_upright():
    """The saved copy has no EXIF block at all; the camera's rotation was applied first (3000x2000 turned 90 degrees becomes taller than wide)."""
    raw = _jpeg((3000, 2000), exif=True)
    assert b"SecretCam" in raw and b"Exif" in raw
    out, media = photo_store.clean(raw)
    shown = Image.open(io.BytesIO(out))
    assert media == "image/jpeg" and dict(shown.getexif()) == {} and b"Exif" not in out and b"SecretCam" not in out
    assert shown.size[1] > shown.size[0]


def test_the_long_edge_is_at_most_1568_pixels_and_a_small_photo_is_left_alone():
    """A big photo shrinks to the limit keeping its proportions; one under the limit keeps its size."""
    big = Image.open(io.BytesIO(photo_store.clean(_jpeg((4000, 1000)))[0]))
    assert max(big.size) == config.PHOTO_LONG_EDGE == 1568 and big.size == (1568, 392)
    small = Image.open(io.BytesIO(photo_store.clean(_jpeg((400, 300)))[0]))
    assert small.size == (400, 300)


def test_png_text_chunks_are_dropped_and_webp_is_accepted():
    """A PNG's text metadata does not survive the re-encode; a WebP photo is accepted and stays WebP."""
    info, out = PngInfo(), io.BytesIO()
    info.add_text("note", "secret location 51.5,-0.1")
    Image.new("RGBA", (50, 50), (1, 2, 3, 128)).save(out, "PNG", pnginfo=info)
    cleaned, media = photo_store.clean(out.getvalue())
    assert media == "image/png" and b"secret location" not in cleaned
    web = io.BytesIO()
    Image.new("RGB", (40, 40)).save(web, "WEBP")
    assert photo_store.clean(web.getvalue())[1] == "image/webp"


@pytest.mark.parametrize("name, data, status", [
    ("gif", lambda: _as("GIF"), 415),
    ("pdf", lambda: b"%PDF-1.4 not a photo", 415),
    ("html named jpg", lambda: b"<html><script>alert(1)</script></html>", 415),
    ("svg", lambda: b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>", 415),
    ("too large", lambda: b"\xff\xd8\xff" + b"0" * (config.PHOTO_MAX_BYTES + 1), 413),
    ("broken jpeg", lambda: b"\xff\xd8\xff\xe0garbage", 422),
])
def test_anything_that_is_not_a_real_small_jpeg_png_or_webp_is_refused(name, data, status):
    """The type comes from the file's own bytes, so a renamed file, a GIF, a PDF or an SVG is refused with a plain message and the right status."""
    with pytest.raises(photo_store.PhotoError) as e:
        photo_store.clean(data())
    assert e.value.status == status and "Traceback" not in str(e.value)


def _as(fmt: str) -> bytes:
    """Encodes a tiny picture in another format (used to prove it is refused)."""
    out = io.BytesIO()
    Image.new("RGB", (8, 8)).save(out, fmt)
    return out.getvalue()
