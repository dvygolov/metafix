"""
Identifier scrubbing.

A donor's MakerNote can carry the donor's real camera serial and owner name. We
copy MakerNotes byte-for-byte (that authenticity is the whole point), so without
this step every output would claim a specific third party's camera.

Three layers, all length-preserving so no offset ever moves:

  * standard EXIF identity tags (Artist, Copyright, CameraOwnerName, *SerialNumber)
  * per-brand MakerNote tables, where the format is understood and verified
    (Canon: SerialNumber is a binary uint32, OwnerName a 32-byte ASCII field)
  * exiftool-discovered values, replaced by exact ASCII match inside the blob
    (covers brands we cannot parse, e.g. Motorola's ASCII serial)

Serial numbers are replaced with a plausible value of the same shape; owner /
artist / copyright are blanked, which real cameras also do.
"""

from __future__ import annotations

import string
import struct
from typing import Optional

ASCII_UPPER = string.ascii_uppercase
ASCII_LOWER = string.ascii_lowercase

# role -> standard tag id
SERIAL_TAGS = {
    0xA431: "BodySerialNumber",
    0xA435: "LensSerialNumber",
}
TEXT_TAGS = {
    0x013B: "Artist",
    0x8298: "Copyright",
    0xA430: "CameraOwnerName",
}

# per-brand MakerNote tables. Only add a brand once it is verified on a real file.
BRANDS = {
    "canon": {"serial": 0x000C, "owner": 0x0009},
}

SERIAL_NAMES = {"SerialNumber", "InternalSerialNumber", "LensSerialNumber",
                "BodySerialNumber", "CameraSerialNumber"}
TEXT_NAMES = {"OwnerName", "Artist", "Copyright", "CameraOwnerName"}


# --------------------------------------------------------------------------- #
# replacement values
# --------------------------------------------------------------------------- #
def make_serial(length: int, rnd) -> str:
    """Numeric serial of a given length (for binary, numeric fields)."""
    if length <= 0:
        return ""
    digits = [str(rnd.randint(0, 9)) for _ in range(length)]
    if length > 1 and digits[0] == "0":
        digits[0] = str(rnd.randint(1, 9))
    return "".join(digits)


def make_serial_like(value: str, rnd) -> str:
    """Same-length stand-in preserving the character classes of `value`."""
    out = []
    for ch in value:
        if ch.isdigit():
            out.append(str(rnd.randint(0, 9)))
        elif ch.isupper():
            out.append(rnd.choice(ASCII_UPPER))
        elif ch.islower():
            out.append(rnd.choice(ASCII_LOWER))
        else:
            out.append(ch)
    return "".join(out)


def _like(value: str, rnd, shared: Optional[str] = None) -> str:
    """Same-length stand-in for an ASCII identifier."""
    if shared and len(shared) == len(value):
        return shared
    return make_serial_like(value, rnd)


# --------------------------------------------------------------------------- #
# layers
# --------------------------------------------------------------------------- #
def standard_exif(blob, rnd, serial: Optional[str] = None) -> list[str]:
    changes = []
    for tag, name in SERIAL_TAGS.items():
        e = blob.find(tag)
        if e is None or e.typ != 2:
            continue
        old = blob.read_ascii(tag)
        if not old:
            continue
        if blob.set_ascii(tag, _like(old, rnd, serial)):
            changes.append(f"exif:{name}")
    for tag, name in TEXT_TAGS.items():
        e = blob.find(tag)
        if e is None or e.typ != 2:
            continue
        if blob.read_ascii(tag) and blob.set_ascii(tag, ""):
            changes.append(f"exif:{name}=blank")
    return changes


def brand_makernote(blob, rnd, serial: Optional[str] = None) -> list[str]:
    make = (blob.read_ascii(0x010F) or "").lower()
    table = next((v for k, v in BRANDS.items() if k in make), None)
    if table is None:
        return []
    reg = blob.value_region(0x927C)
    if not reg:
        return []
    entry = blob.find(0x927C, ("ExifIFD",))
    if entry is None:
        return []
    mn_off = struct.unpack(blob.endian + "I", entry.value_field)[0]
    try:
        entries = {e.tag: e for e in blob._read_ifd(mn_off)}
    except Exception:
        return []

    changes = []
    se = entries.get(table["serial"])
    if se is not None and se.typ == 4 and se.count == 1:
        old = struct.unpack(blob.endian + "I", se.value_field)[0]
        digits = len(str(old)) or 9
        new = rnd.randint(10 ** (digits - 1), 10 ** digits - 1)
        blob.buf[se.entry_pos + 8:se.entry_pos + 12] = struct.pack(blob.endian + "I", new)
        changes.append(f"makernote:SerialNumber -> {new:010d}")

    oe = entries.get(table["owner"])
    if oe is not None and oe.typ == 2 and oe.count > 1:
        pos = blob._value_pos(oe)
        blob.buf[pos:pos + oe.count] = b"\x00" * oe.count
        changes.append("makernote:OwnerName=blank")
    return changes


def discovered(blob, rnd, identifiers: dict, serial: Optional[str] = None) -> list[str]:
    """Replace exiftool-discovered values by exact ASCII match."""
    changes = []
    for name, value in (identifiers or {}).items():
        if not value or len(value) < 4:
            continue
        if name in SERIAL_NAMES:
            repl = _like(value, rnd, serial)
            kind = "serial"
        elif name in TEXT_NAMES:
            repl = " " * len(value)
            kind = "blank"
        else:
            continue
        raw, new = value.encode("ascii", "ignore"), repl.encode("ascii", "ignore")
        if len(raw) != len(new):
            continue
        i = bytes(blob.buf).find(raw)
        if i < 0:
            continue
        blob.buf[i:i + len(raw)] = new
        changes.append(f"ident:{name}={kind}")
    return changes


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def primary_serial(blob) -> Optional[str]:
    """Best-effort read of the donor's serial, used to keep EXIF and XMP in sync."""
    for tag in SERIAL_TAGS:
        v = blob.read_ascii(tag)
        if v:
            return v
    make = (blob.read_ascii(0x010F) or "").lower()
    table = next((v for k, v in BRANDS.items() if k in make), None)
    if table:
        entry = blob.find(0x927C, ("ExifIFD",))
        if entry is not None:
            try:
                off = struct.unpack(blob.endian + "I", entry.value_field)[0]
                entries = {e.tag: e for e in blob._read_ifd(off)}
                se = entries.get(table["serial"])
                if se is not None and se.typ == 4 and se.count == 1:
                    return f"{struct.unpack(blob.endian + 'I', se.value_field)[0]:010d}"
            except Exception:
                pass
    return None


def apply(blob, rnd, identifiers: Optional[dict] = None,
          serial: Optional[str] = None) -> list[str]:
    changes = []
    changes += standard_exif(blob, rnd, serial)
    changes += brand_makernote(blob, rnd, serial)
    if identifiers:
        changes += discovered(blob, rnd, identifiers, serial)
    return changes
