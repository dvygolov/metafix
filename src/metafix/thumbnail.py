"""
IFD1 thumbnail regeneration.

A real camera writes a small JPEG preview of the main image inside IFD1. If we
transplant a donor's EXIF block unchanged, that preview is a picture of the
donor's photo - the loudest tell in the whole file. Dropping it is safe but
slightly odd on devices that always write one (iPhones).

We do not rebuild the TIFF. In every donor we inspected the thumbnail sits at
the very end of the block, after all referenced value data, and IFD1 points to
it with two inline LONG tags. So we can truncate the old thumbnail and append a
fresh one, updating only 0x0201/0x0202 - nothing before it moves, and every
offset (including the MakerNote's internal ones) stays valid.
"""

from __future__ import annotations

import struct
from typing import Optional

VALUE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}

T_COMPRESSION = 0x0103
T_IMAGE_WIDTH = 0x0100
T_IMAGE_LENGTH = 0x0101
T_JPEG_OFFSET = 0x0201
T_JPEG_LENGTH = 0x0202


def _inline_value(blob, entry) -> Optional[int]:
    if entry.typ == 4 and entry.count == 1:
        return struct.unpack(blob.endian + "I", entry.value_field)[0]
    if entry.typ == 3 and entry.count == 1:
        return struct.unpack(blob.endian + "H", entry.value_field[:2])[0]
    return None


def _write_inline(blob, entry, value: int) -> bool:
    if entry.typ == 4 and entry.count == 1:
        blob.buf[entry.entry_pos + 8:entry.entry_pos + 12] = struct.pack(blob.endian + "I", value)
        return True
    if entry.typ == 3 and entry.count == 1:
        blob.buf[entry.entry_pos + 8:entry.entry_pos + 10] = struct.pack(blob.endian + "H", value)
        return True
    return False


def _referenced_end(blob) -> int:
    """Max TIFF-relative end of every structure/value, excluding the thumbnail."""
    ends = []

    def scan(entries):
        for e in entries:
            size = VALUE_SIZE.get(e.typ, 1) * e.count
            if size > 4:
                off = struct.unpack(blob.endian + "I", e.value_field)[0]
                ends.append(off + size)

    for name in ("IFD0", "IFD1"):
        entries = blob.ifds.get(name, [])
        scan(entries)
    ex = blob._exififd_offset()
    if ex is not None:
        scan(blob._read_ifd(ex))
    gp = blob._subifd_offset("GPSIFD")
    if gp is not None:
        scan(blob._read_ifd(gp))

    # IFD structures themselves
    for name in ("IFD0", "IFD1"):
        entries = blob.ifds.get(name, [])
        off = blob._ifd_offset() if name == "IFD0" else blob.offset_of_ifd1()
        if off is not None:
            ends.append(off + 2 + len(entries) * 12 + 4)
    if ex is not None:
        ends.append(ex + 2 + len(blob._read_ifd(ex)) * 12 + 4)
    if gp is not None:
        ends.append(gp + 2 + len(blob._read_ifd(gp)) * 12 + 4)
    return max(ends) if ends else 0


def _thumbnail_dims(old_jpeg: bytes) -> Optional[tuple[int, int]]:
    try:
        from PIL import Image
        import io
        with Image.open(io.BytesIO(old_jpeg)) as im:
            return im.size
    except Exception:
        return None


def regenerate(blob, image, rnd, quality: int = 85) -> bool:
    """Replace IFD1's thumbnail with a fresh one of `image`. Returns True on success."""
    off1 = blob.offset_of_ifd1()
    if off1 is None:
        return False
    entries = {e.tag: e for e in blob._read_ifd(off1)}
    off_e, len_e = entries.get(T_JPEG_OFFSET), entries.get(T_JPEG_LENGTH)
    if off_e is None or len_e is None:
        return False
    thumb_off = _inline_value(blob, off_e)
    thumb_len = _inline_value(blob, len_e)
    if thumb_off is None or thumb_len is None:
        return False

    ts = blob.tiff_start
    abs_off = ts + thumb_off
    if abs_off + thumb_len > len(blob.buf):
        return False
    old_jpeg = bytes(blob.buf[abs_off:abs_off + thumb_len])

    # target size: donor's long side, never upscaling the main image
    donor = _thumbnail_dims(old_jpeg)
    donor_long = max(donor) if donor else 320
    w, h = image.size
    scale = min(donor_long, max(w, h)) / max(w, h)
    nw = max(8, int(round(w * scale)) & ~1)
    nh = max(8, int(round(h * scale)) & ~1)

    import io
    from PIL import Image
    buf = io.BytesIO()
    image.convert("RGB").resize((nw, nh), Image.LANCZOS).save(
        buf, format="JPEG", quality=quality, subsampling=2, optimize=True)
    new_jpeg = buf.getvalue()

    # Safe to cut at the thumbnail only when nothing referenced lives after it.
    referenced = _referenced_end(blob)
    is_tail = thumb_off >= referenced or (thumb_off + thumb_len) >= (len(blob.buf) - ts - 2)
    if is_tail:
        del blob.buf[abs_off:]
        new_off = thumb_off
        blob.buf.extend(new_jpeg)
    else:
        new_off = len(blob.buf) - ts
        blob.buf.extend(new_jpeg)

    if not _write_inline(blob, off_e, new_off):
        return False
    _write_inline(blob, len_e, len(new_jpeg))

    # keep IFD1 dimensions consistent if the camera wrote them
    if T_IMAGE_WIDTH in entries and _inline_value(blob, entries[T_IMAGE_WIDTH]) is not None:
        _write_inline(blob, entries[T_IMAGE_WIDTH], nw)
    if T_IMAGE_LENGTH in entries and _inline_value(blob, entries[T_IMAGE_LENGTH]) is not None:
        _write_inline(blob, entries[T_IMAGE_LENGTH], nh)
    return True


def extract(blob) -> Optional[bytes]:
    """Read the embedded thumbnail JPEG, if any."""
    off1 = blob.offset_of_ifd1()
    if off1 is None:
        return None
    entries = {e.tag: e for e in blob._read_ifd(off1)}
    off_e, len_e = entries.get(T_JPEG_OFFSET), entries.get(T_JPEG_LENGTH)
    if off_e is None or len_e is None:
        return None
    off = _inline_value(blob, off_e)
    ln = _inline_value(blob, len_e)
    if off is None or ln is None:
        return None
    ts = blob.tiff_start
    return bytes(blob.buf[ts + off:ts + off + ln])
