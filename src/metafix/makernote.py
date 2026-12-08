"""
MakerNote perturbation.

A donor MakerNote is what makes metadata look real, but its constants are also
what links two images dressed from the same donor. We keep the structure and
rewrite only the fields a camera rewrites on every shot.

Currently supported: Apple ("Apple iOS\\0" MakerNotes, iPhone 6 and newer).
Other brands are left untouched on purpose - rewriting a MakerNote we do not
fully understand is worse than leaving it alone.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Iterator, Optional

APPLE_PREFIX = b"Apple iOS\x00"

# Apple MakerNote tags
T_RUNTIME = 0x0003
T_AE_STABLE = 0x0004
T_AE_TARGET = 0x0005
T_AE_AVERAGE = 0x0006
T_AF_STABLE = 0x0007
T_ACCEL = 0x0008


@dataclass
class RawEntry:
    tag: int
    typ: int
    count: int
    entry_pos: int
    value_field: bytes


class MakerNote:
    """View over a MakerNote value region (offsets are relative to its start)."""

    def __init__(self, buf: bytearray, pos: int, length: int):
        self.buf = buf
        self.pos = pos
        self.length = length
        endian = ">" if bytes(buf[pos + 12:pos + 14]) == b"MM" else "<"
        self.endian = endian
        self.count = struct.unpack(endian + "H", bytes(buf[pos + 14:pos + 16]))[0]

    def entries(self) -> Iterator[RawEntry]:
        for k in range(self.count):
            ep = self.pos + 16 + k * 12
            tag, typ, count = struct.unpack(self.endian + "HHI", bytes(self.buf[ep:ep + 8]))
            yield RawEntry(tag, typ, count, ep, bytes(self.buf[ep + 8:ep + 12]))

    def _size(self, typ: int, count: int) -> int:
        return {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8,
                11: 4, 12: 8}.get(typ, 1) * count

    def value_region(self, tag: int) -> Optional[tuple[int, int]]:
        for e in self.entries():
            if e.tag != tag:
                continue
            size = self._size(e.typ, e.count)
            if size <= 4:
                return e.entry_pos + 8, size
            off = struct.unpack(self.endian + "I", e.value_field)[0]
            return self.pos + off, size
        return None

    def read_u32(self, tag: int) -> Optional[int]:
        reg = self.value_region(tag)
        if not reg:
            return None
        p, _ = reg
        return struct.unpack(self.endian + "I", bytes(self.buf[p:p + 4]))[0]

    def write_u32(self, tag: int, value: int) -> bool:
        reg = self.value_region(tag)
        if not reg:
            return False
        p, _ = reg
        self.buf[p:p + 4] = struct.pack(self.endian + "I", value)
        return True

    def read_srationals(self, tag: int) -> Optional[list[tuple[int, int]]]:
        reg = self.value_region(tag)
        if not reg:
            return None
        p, size = reg
        return [struct.unpack(self.endian + "ii", bytes(self.buf[p + k * 8:p + k * 8 + 8]))
                for k in range(size // 8)]

    def write_srationals(self, tag: int, values: list[tuple[int, int]]) -> bool:
        reg = self.value_region(tag)
        if not reg:
            return False
        p, size = reg
        if size != len(values) * 8:
            return False
        for k, (num, den) in enumerate(values):
            self.buf[p + k * 8:p + k * 8 + 8] = struct.pack(self.endian + "ii", num, den)
        return True


def find(blob) -> Optional[MakerNote]:
    """Locate an Apple MakerNote inside an ExifBlob, or None."""
    reg = blob.value_region(0x927C)
    if not reg:
        return None
    pos, size = reg
    if bytes(blob.buf[pos:pos + 10]) != APPLE_PREFIX:
        return None
    if size < 16:
        return None
    return MakerNote(blob.buf, pos, size)


def _patch_runtime(mn: MakerNote, rnd) -> bool:
    """RunTime is a binary plist holding nanoseconds since boot as int64."""
    reg = mn.value_region(T_RUNTIME)
    if not reg:
        return False
    p, size = reg
    block = bytes(mn.buf[p:p + size])
    # find the 0x13 int64 marker followed by a plausible nanosecond count
    for i in range(len(block) - 9):
        if block[i] != 0x13:
            continue
        val = int.from_bytes(block[i + 1:i + 9], "big")
        if 1_000_000_000 <= val <= 10 ** 17:
            new = rnd.randint(10 ** 11, 10 ** 15)
            mn.buf[p + i + 1:p + i + 9] = new.to_bytes(8, "big")
            return True
    return False


def _patch_acceleration(mn: MakerNote, rnd) -> bool:
    """A physically plausible gravity-ish unit vector, jittered per shot."""
    import math
    vals = mn.read_srationals(T_ACCEL)
    if not vals or len(vals) != 3:
        return False
    try:
        cur = [n / d for n, d in vals]
    except ZeroDivisionError:
        return False
    jitter = [c + rnd.uniform(-0.03, 0.03) for c in cur]
    norm = math.sqrt(sum(v * v for v in jitter)) or 1.0
    unit = [v / norm for v in jitter]
    den = 1_000_000
    out = [(int(round(v * den)), den) for v in unit]
    return mn.write_srationals(T_ACCEL, out)


def _jitter_ae(mn: MakerNote, rnd) -> int:
    changed = 0
    for tag in (T_AE_TARGET, T_AE_AVERAGE):
        v = mn.read_u32(tag)
        if v is None or not (0 < v < 4096):
            continue
        nv = max(0, min(4095, v + rnd.randint(-4, 4)))
        if mn.write_u32(tag, nv):
            changed += 1
    return changed


def perturb(blob, rnd) -> list[str]:
    """Rewrite per-shot MakerNote fields. Returns the list of changes made."""
    mn = find(blob)
    if mn is None:
        return []
    changes: list[str] = []
    if _patch_runtime(mn, rnd):
        changes.append("MakerNote:Apple:RunTime")
    if _patch_acceleration(mn, rnd):
        changes.append("MakerNote:Apple:AccelerationVector")
    n = _jitter_ae(mn, rnd)
    if n:
        changes.append(f"MakerNote:Apple:AETarget/AEAverage x{n}")
    return changes
