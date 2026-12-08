"""
Discover a donor's identifying values so they can be scrubbed.

We cannot parse every MakerNote, but we do not need to: exiftool can tell us the
*values* (SerialNumber, OwnerName, ...). We then replace those exact ASCII strings
inside the blob, length-for-length, which is safe for any brand.

Discovery runs once per donor (cached by blob hash), so a batch pays for exiftool
only on the first image. Without exiftool the standard tags and the per-brand
tables still apply.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from typing import Optional

from . import jpeg_segments as J

FIELDS = ("SerialNumber", "InternalSerialNumber", "LensSerialNumber",
          "CameraSerialNumber", "BodySerialNumber", "OwnerName", "Artist",
          "Copyright", "CameraOwnerName")

# Warnings that must not disqualify a donor: cosmetic [minor] notes and issues
# our own pipeline repairs (we rebuild the XMP packet with a wrapper).
IGNORED_WARNING_PARTS = ("[minor]", "XMP is missing xpacket wrapper")

_CACHE: dict[str, dict] = {}
_VCACHE: dict[str, list] = {}
_BASE_JPEG: Optional[bytes] = None


def _base_jpeg() -> bytes:
    global _BASE_JPEG
    if _BASE_JPEG is None:
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (16, 16), (1, 2, 3)).save(buf, format="JPEG", quality=50)
        _BASE_JPEG = buf.getvalue()
    return _BASE_JPEG


def discover(exif_seg: bytes, xmp_seg: Optional[bytes] = None,
             icc_seg: Optional[bytes] = None) -> dict:
    key = hashlib.sha1(exif_seg + (xmp_seg or b"") + (icc_seg or b"")).hexdigest()
    if key in _CACHE:
        return _CACHE[key]

    result: dict = {}
    if shutil.which("exiftool"):
        segs = [exif_seg] + [s for s in (xmp_seg, icc_seg) if s]
        tmp = None
        try:
            jpg = J.build(_base_jpeg(), segs)
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as fh:
                fh.write(jpg)
                tmp = fh.name
            out = subprocess.run(
                ["exiftool", "-s"] + [f"-{f}" for f in FIELDS] + [tmp],
                capture_output=True, text=True, timeout=30,
            ).stdout
            for line in out.splitlines():
                name, sep, value = line.partition(":")
                name, value = name.strip(), value.strip()
                if sep and name in FIELDS and value:
                    result[name] = value
        except Exception:
            result = {}
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    _CACHE[key] = result
    return result


def has_identifiers(exif_seg: bytes, xmp_seg: Optional[bytes] = None,
                    icc_seg: Optional[bytes] = None) -> bool:
    return bool(discover(exif_seg, xmp_seg, icc_seg))


def validate_segments(exif_seg: bytes, xmp_seg: Optional[bytes] = None,
                      icc_seg: Optional[bytes] = None) -> list:
    """Run exiftool -validate on the donor's own segments.

    Returns a list of issue strings (empty when the donor validates clean).
    Without exiftool we return nothing and let the tag heuristic decide.
    """
    key = hashlib.sha1(exif_seg + (xmp_seg or b"") + (icc_seg or b"")).hexdigest()
    if key in _VCACHE:
        return _VCACHE[key]

    issues: list = []
    if shutil.which("exiftool"):
        segs = [exif_seg] + [s for s in (xmp_seg, icc_seg) if s]
        tmp = None
        try:
            jpg = J.build(_base_jpeg(), segs)
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as fh:
                fh.write(jpg)
                tmp = fh.name
            res = subprocess.run(
                ["exiftool", "-validate", "-warning", "-error", tmp],
                capture_output=True, text=True, timeout=30,
            ).stdout
            for line in res.splitlines():
                line = line.strip()
                if line.startswith("Warning") or line.startswith("Error"):
                    text = line.split(":", 1)[-1].strip()
                    if not any(part in text for part in IGNORED_WARNING_PARTS):
                        issues.append(text)
        except Exception:
            issues = []
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    _VCACHE[key] = issues
    return issues
