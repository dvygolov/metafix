"""
Minimal TIFF/EXIF reader + in-place patcher.

We deliberately never rebuild the TIFF: every edit keeps the original byte
length (same-size overwrite). That preserves MakerNote internal offsets and the
physical order of IFD entries, which is exactly what real camera files look
like and what a naive exiftool round-trip destroys.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}

# Interesting standard tags
IFD0_TAGS = {0x0100: "ImageWidth", 0x0101: "ImageLength", 0x010F: "Make",
             0x0110: "Model", 0x0112: "Orientation", 0x0131: "Software",
             0x0132: "ModifyDate", 0x8769: "ExifIFD", 0x8825: "GPSIFD",
             0xA420: "ImageUniqueID"}
EXIF_TAGS = {0xA002: "ExifImageWidth", 0xA003: "ExifImageHeight",
             0x9003: "DateTimeOriginal", 0x9004: "CreateDate",
             0x9000: "ExifVersion", 0x9291: "SubSecTimeOriginal",
             0x9292: "SubSecTimeDigitized", 0xA420: "ImageUniqueID",
             0x927C: "MakerNote", 0x9011: "OffsetTimeOriginal",
             0x9012: "OffsetTimeDigitized", 0x9010: "OffsetTime"}

UUID_RE = re.compile(rb"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")
HEX32_RE = re.compile(rb"(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])")


@dataclass
class Entry:
    tag: int
    typ: int
    count: int
    value_field: bytes   # 4 raw bytes as stored in the IFD
    entry_pos: int       # absolute position of this 12-byte entry in `buf`


@dataclass
class ExifBlob:
    """Mutable view over a raw 'Exif\\0\\0'-prefixed APP1 payload (or bare TIFF)."""
    buf: bytearray
    tiff_start: int      # offset of 'II'/'MM' inside buf
    endian: str
    ifds: Dict[str, List[Entry]] = field(default_factory=dict)

    # -- construction -----------------------------------------------------
    @classmethod
    def from_app1(cls, payload: bytes) -> "ExifBlob":
        if payload[:6] == b"Exif\x00\x00":
            buf = bytearray(payload)
            ts = 6
        else:
            buf = bytearray(payload)
            ts = 0
        endian = ">" if bytes(buf[ts:ts + 2]) == b"MM" else "<"
        blob = cls(buf=buf, tiff_start=ts, endian=endian)
        blob._parse()
        return blob

    @property
    def tiff(self) -> memoryview:
        return memoryview(self.buf)[self.tiff_start:]

    def _ifd_offset(self) -> int:
        off = struct.unpack(self.endian + "I", bytes(self.buf[self.tiff_start + 4:self.tiff_start + 8]))[0]
        return off

    def _parse(self) -> None:
        ts = self.tiff_start
        off = self._ifd_offset()
        names = ["IFD0", "IFD1", "IFD2"]
        idx = 0
        while off and off + 2 <= len(self.buf) - ts:
            entries = self._read_ifd(off)
            self.ifds[names[idx] if idx < len(names) else f"IFD{idx}"] = entries
            # follow next-IFD
            n = len(entries)
            nxt_pos = ts + off + 2 + n * 12
            if nxt_pos + 4 > len(self.buf):
                break
            off = struct.unpack(self.endian + "I", bytes(self.buf[nxt_pos:nxt_pos + 4]))[0]
            idx += 1

    def _read_ifd(self, off: int) -> List[Entry]:
        ts = self.tiff_start
        base = ts + off
        if base < 0 or base + 2 > len(self.buf):
            return []
        n = struct.unpack(self.endian + "H", bytes(self.buf[base:base + 2]))[0]
        if n > 4096:                       # bogus count, refuse to read garbage
            return []
        out = []
        for k in range(n):
            pos = base + 2 + k * 12
            if pos + 12 > len(self.buf):
                break
            tag, typ, count = struct.unpack(self.endian + "HHI", bytes(self.buf[pos:pos + 8]))
            out.append(Entry(tag, typ, count, bytes(self.buf[pos + 8:pos + 12]), pos))
        return out

    # -- lookups ----------------------------------------------------------
    SUBIFD_PTR = {"ExifIFD": 0x8769, "GPSIFD": 0x8825, "InteropIFD": 0xA005}

    def _value_pos(self, e: Entry) -> int:
        size = TYPE_SIZE.get(e.typ, 1) * e.count
        if size <= 4:
            return e.entry_pos + 8
        return self.tiff_start + struct.unpack(self.endian + "I", e.value_field)[0]

    def _subifd_offset(self, name: str) -> Optional[int]:
        ptr = self.SUBIFD_PTR.get(name)
        if ptr is None:
            return None
        # ExifIFD / GPSIFD live in IFD0; InteropIFD lives in ExifIFD
        host = self.ifds.get("IFD0", [])
        if name == "InteropIFD":
            e = self._exififd_offset()
            if e is None:
                return None
            host = self._read_ifd(e)
        for entry in host:
            if entry.tag == ptr:
                return struct.unpack(self.endian + "I", entry.value_field)[0]
        return None

    def _ifd_entries(self, name: str) -> List[Entry]:
        if name in self.ifds:
            return self.ifds[name]
        off = self._subifd_offset(name)
        if off is not None:
            return self._read_ifd(off)
        return []

    def find(self, tag: int, ifds: Tuple[str, ...] = ("IFD0", "ExifIFD", "GPSIFD")) -> Optional[Entry]:
        for name in ifds:
            for e in self._ifd_entries(name):
                if e.tag == tag:
                    return e
        return None

    def _exififd_offset(self) -> Optional[int]:
        for e in self.ifds.get("IFD0", []):
            if e.tag == 0x8769:
                return struct.unpack(self.endian + "I", e.value_field)[0]
        return None

    def unlink_subifd(self, name: str) -> bool:
        """Zero an IFD pointer (e.g. GPSIFD) without moving any bytes.

        Note: a zeroed pointer makes exiftool follow offset 0 and emit
        "Bad GPS directory". Prefer `empty_subifd` for removal.
        """
        ptr = self.SUBIFD_PTR.get(name)
        host = self.ifds.get("IFD0", [])
        if name == "InteropIFD":
            e = self._exififd_offset()
            host = self._read_ifd(e) if e is not None else []
        for entry in host:
            if entry.tag == ptr:
                self.buf[entry.entry_pos + 8:entry.entry_pos + 12] = b"\x00\x00\x00\x00"
                return True
        return False

    def empty_subifd(self, name: str) -> bool:
        """
        Remove a sub-IFD's contents without moving any bytes: keep the pointer
        valid but zero the entry count and next-IFD link. exiftool then reads an
        empty directory with no warning, unlike a pointer of 0.
        """
        off = self._subifd_offset(name)
        if off is None:
            return False
        p = self.tiff_start + off
        if p + 6 > len(self.buf):
            return False
        self.buf[p:p + 6] = b"\x00" * 6
        return True

    # -- rationals --------------------------------------------------------
    def read_rationals(self, tag: int) -> Optional[List[Tuple[int, int]]]:
        e = self.find(tag)
        if e is None or e.typ != 5:
            return None
        pos = self._value_pos(e)
        out = []
        for k in range(e.count):
            num, den = struct.unpack(self.endian + "II", bytes(self.buf[pos + k * 8:pos + k * 8 + 8]))
            out.append((num, den))
        return out

    def set_rationals(self, tag: int, values: List[Tuple[int, int]]) -> bool:
        e = self.find(tag)
        if e is None or e.typ != 5 or len(values) != e.count:
            return False
        pos = self._value_pos(e)
        for k, (num, den) in enumerate(values):
            self.buf[pos + k * 8:pos + k * 8 + 8] = struct.pack(self.endian + "II", num, den)
        return True

    def set_ushort_list(self, tag: int, values: List[int]) -> bool:
        e = self.find(tag)
        if e is None or e.typ != 3 or len(values) != e.count:
            return False
        pos = self._value_pos(e)
        for k, v in enumerate(values):
            self.buf[pos + k * 2:pos + k * 2 + 2] = struct.pack(self.endian + "H", v)
        return True

    def read_ushort_list(self, tag: int) -> Optional[List[int]]:
        e = self.find(tag)
        if e is None or e.typ != 3:
            return None
        pos = self._value_pos(e)
        return [struct.unpack(self.endian + "H", bytes(self.buf[pos + k * 2:pos + k * 2 + 2]))[0]
                for k in range(e.count)]

    def read_srationals(self, tag: int) -> Optional[List[Tuple[int, int]]]:
        e = self.find(tag)
        if e is None or e.typ != 10:
            return None
        pos = self._value_pos(e)
        return [struct.unpack(self.endian + "ii", bytes(self.buf[pos + k * 8:pos + k * 8 + 8]))
                for k in range(e.count)]

    def set_srationals(self, tag: int, values: List[Tuple[int, int]]) -> bool:
        e = self.find(tag)
        if e is None or e.typ != 10 or len(values) != e.count:
            return False
        pos = self._value_pos(e)
        for k, (num, den) in enumerate(values):
            self.buf[pos + k * 8:pos + k * 8 + 8] = struct.pack(self.endian + "ii", num, den)
        return True

    def value_region(self, tag: int) -> Optional[Tuple[int, int]]:
        """(absolute_offset, byte_length) of a tag's value inside this blob."""
        e = self.find(tag)
        if e is None:
            return None
        size = TYPE_SIZE.get(e.typ, 1) * e.count
        return self._value_pos(e), size

    # -- patching ---------------------------------------------------------
    def set_uint(self, tag: int, value: int) -> bool:
        """Patch a SHORT/LONG scalar in place. Returns True if patched."""
        e = self.find(tag)
        if e is None:
            return False
        size = TYPE_SIZE.get(e.typ, 0)
        if e.count != 1 or size not in (2, 4):
            return False
        fmt = self.endian + ("H" if size == 2 else "I")
        # value must be inline (scalar always is)
        pos = e.entry_pos + 8
        if value >= (1 << (size * 8)):
            return False
        self.buf[pos:pos + size] = struct.pack(fmt, value)
        return True

    def set_ascii(self, tag: int, value: str) -> bool:
        """Same-length ASCII overwrite.

        Keeps the original terminator convention: a value that filled its slot
        without a trailing NUL (some cameras do that for one-byte IDs) must not
        lose its last character.
        """
        e = self.find(tag)
        if e is None or e.typ != 2:
            return False
        old_size = e.count
        pos = self._value_pos(e)
        terminated = bytes(self.buf[pos:pos + old_size]).endswith(b"\x00")
        limit = old_size - 1 if terminated else old_size
        raw = value.encode("ascii", "replace")[:limit]
        raw = raw + b"\x00" * (old_size - len(raw))
        self.buf[pos:pos + old_size] = raw
        return True

    def read_ascii(self, tag: int) -> Optional[str]:
        e = self.find(tag)
        if e is None or e.typ != 2:
            return None
        pos = self._value_pos(e)
        raw = bytes(self.buf[pos:pos + e.count])
        return raw.split(b"\x00", 1)[0].decode("ascii", "replace")

    def read_uint(self, tag: int) -> Optional[int]:
        e = self.find(tag)
        if e is None or e.count != 1 or TYPE_SIZE.get(e.typ, 0) not in (2, 4):
            return None
        pos = e.entry_pos + 8
        fmt = self.endian + ("H" if TYPE_SIZE[e.typ] == 2 else "I")
        return struct.unpack(fmt, bytes(self.buf[pos:pos + TYPE_SIZE[e.typ]]))[0]

    # -- thumbnails -------------------------------------------------------
    def has_thumbnail(self) -> bool:
        for e in self.ifds.get("IFD1", []):
            if e.tag == 0x0201:  # JPEGInterchangeFormat
                return True
        return False

    def drop_thumbnail(self) -> bool:
        """
        Unlink IFD1 by zeroing the next-IFD pointer of the last non-empty IFD.
        Does not move any bytes, so MakerNote offsets stay valid.
        """
        # find the IFD whose next pointer currently points at IFD1
        ts = self.tiff_start
        off = self._ifd_offset()
        prev_next_pos = None
        first = True
        while off:
            base = ts + off
            n = struct.unpack(self.endian + "H", bytes(self.buf[base:base + 2]))[0]
            next_pos = base + 2 + n * 12
            if next_pos + 4 > len(self.buf):
                return False
            nxt = struct.unpack(self.endian + "I", bytes(self.buf[next_pos:next_pos + 4]))[0]
            if first:
                prev_next_pos = next_pos
                first = False
            if nxt == 0:
                break
            # is the *next* IFD the one with thumbnail?
            nb = ts + nxt
            tagn = struct.unpack(self.endian + "H", bytes(self.buf[nb:nb + 2]))[0]
            has_thumb = any(
                struct.unpack(self.endian + "H", bytes(self.buf[nb + 2 + k * 12:nb + 4 + k * 12]))[0] == 0x0201
                for k in range(tagn)
            )
            if has_thumb:
                self.buf[next_pos:next_pos + 4] = struct.pack(self.endian + "I", 0)
                return True
            off = nxt
        return False

    # -- helpers ----------------------------------------------------------
    def randomize_uuids(self, rnd, stop_before_ifd1: bool = True) -> int:
        """Replace UUID / 32-hex identifiers with fresh same-length ones.

        By default stops before IFD1 so the embedded thumbnail JPEG bytes are
        never rewritten.
        """
        n = 0
        mapping: dict = {}

        def sub_uuid(m):
            nonlocal n
            key = bytes(m.group(0))
            if key not in mapping:
                n += 1
                b = rnd.randbytes(16)
                mapping[key] = (f"{b[0:4].hex()}-{b[4:6].hex()}-{b[6:8].hex()}-"
                                f"{b[8:10].hex()}-{b[10:16].hex()}").encode()
            return mapping[key]

        def sub_hex(m):
            nonlocal n
            key = bytes(m.group(0))
            if key not in mapping:
                n += 1
                mapping[key] = rnd.randbytes(16).hex().encode()
            return mapping[key]

        cut = len(self.buf)
        if stop_before_ifd1:
            off1 = self.offset_of_ifd1()
            if off1 is not None:
                cut = min(cut, self.tiff_start + off1)
        body = UUID_RE.sub(sub_uuid, bytes(self.buf[:cut]))
        body = HEX32_RE.sub(sub_hex, body)
        self.buf[:cut] = body
        return n

    def offset_of_ifd1(self) -> Optional[int]:
        ts = self.tiff_start
        off = self._ifd_offset()
        first = True
        while off:
            base = ts + off
            n = struct.unpack(self.endian + "H", bytes(self.buf[base:base + 2]))[0]
            next_pos = base + 2 + n * 12
            if next_pos + 4 > len(self.buf):
                return None
            nxt = struct.unpack(self.endian + "I", bytes(self.buf[next_pos:next_pos + 4]))[0]
            if first:
                first = False
            if nxt == 0:
                return None
            nb = ts + nxt
            tagn = struct.unpack(self.endian + "H", bytes(self.buf[nb:nb + 2]))[0]
            if any(struct.unpack(self.endian + "H", bytes(self.buf[nb + 2 + k * 12:nb + 4 + k * 12]))[0] == 0x0201
                   for k in range(tagn)):
                return nxt
            off = nxt
        return None

    def truncate_after_dropping_thumbnail(self) -> bool:
        """
        If IFD1 is the last structure inside the blob, cut it off entirely so no
        orphaned thumbnail bytes remain. Returns True if truncated.
        """
        off1 = self.offset_of_ifd1()
        if off1 is None:
            return False
        if not self.drop_thumbnail():
            return False
        ts = self.tiff_start
        # everything from IFD1 onward is assumed to be IFD1 + thumbnail bytes
        cut = ts + off1
        if cut < len(self.buf):
            del self.buf[cut:]
        return True

    # -- serialisation ----------------------------------------------------
    def to_bytes(self) -> bytes:
        return bytes(self.buf)


def describe_order(blob: ExifBlob) -> Dict[str, List[str]]:
    out = {}
    ifd0 = blob.ifds.get("IFD0", [])
    out["IFD0"] = [f"{e.tag:04x}:{IFD0_TAGS.get(e.tag, hex(e.tag))}" for e in ifd0]
    ptr = blob._exififd_offset()
    if ptr is not None:
        ex = blob._read_ifd(ptr)
        out["ExifIFD"] = [f"{e.tag:04x}:{EXIF_TAGS.get(e.tag, hex(e.tag))}" for e in ex]
    out["IFD1"] = [f"{e.tag:04x}" for e in blob.ifds.get("IFD1", [])]
    return out
