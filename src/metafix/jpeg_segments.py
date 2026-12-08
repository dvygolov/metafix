"""
JPEG segment model: parse, classify, strip and splice marker segments.

The point of this module is byte-level work on the APPn/COM segments that sit
in front of the entropy-coded scan. Metadata (EXIF, XMP, ICC, C2PA/JUMBF) lives
exactly there, so we can transplant a donor's metadata block without touching a
single pixel and without re-serialising the EXIF structure (which is what makes
exiftool output detectable).

Segment layout: SOI (FFD8) [segment]* SOS(FFDA) <scan data> EOI(FFD9)
Segment:        FF <marker> <len:2> <payload: len-2>
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import List, Optional

SOI = 0xD8
EOI = 0xD9
SOS = 0xDA
COM = 0xFE
APP0 = 0xE0
APP1 = 0xE1
APP2 = 0xE2
APP11 = 0xEB
APP13 = 0xED
APP14 = 0xEE

# Markers that carry image data / coding tables and must be kept from the target.
STRUCTURAL = {0xDB, 0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
              0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF, 0xC4, 0xCC, 0xDD}


@dataclass
class Segment:
    marker: int
    start: int
    total_len: int          # bytes, including FF + marker + length field
    payload: bytes          # payload only (without length field)
    tail: bool = False      # True for SOS (payload contains the whole scan)

    @property
    def is_app(self) -> bool:
        return APP0 <= self.marker <= APP14 or self.marker == COM


def is_c2pa(payload: bytes) -> bool:
    """JUMBF/C2PA manifest: a JUMBF superbox carrying the 'c2pa' label.

    The label is not always near the start of the segment, so scan the payload.
    """
    return b"c2pa" in payload and b"jumd" in payload


def is_exif(payload: bytes) -> bool:
    return payload[:6] == b"Exif\x00\x00"


def is_xmp(payload: bytes) -> bool:
    return (payload[:29] == b"http://ns.adobe.com/xap/1.0/\x00"
            or payload[:35] == b"http://ns.adobe.com/xmp/extension/\x00")


def is_extended_xmp(payload: bytes) -> bool:
    return payload[:35] == b"http://ns.adobe.com/xmp/extension/\x00"


def is_icc(payload: bytes) -> bool:
    return payload[:12] == b"ICC_PROFILE\x00" or payload[:12] == b"ICC_PROFILE"


def is_photoshop(payload: bytes) -> bool:
    return payload[:13] == b"Photoshop 3.0"


def classify(payload: bytes) -> str:
    if is_c2pa(payload):
        return "c2pa"
    if is_exif(payload):
        return "exif"
    if is_xmp(payload):
        return "xmp"
    if is_icc(payload):
        return "icc"
    if is_photoshop(payload):
        return "photoshop"
    return "other"


def parse(data: bytes) -> List[Segment]:
    """Return segments up to and including SOS (whose payload = rest of file)."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG (missing SOI)")
    out: List[Segment] = []
    i = 2
    n = len(data)
    while i < n - 1:
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == SOS:
            out.append(Segment(marker, i, n - i, data[i + 4:], tail=True))
            break
        if marker in (SOI, EOI) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            i += 2
            continue
        if i + 4 > n:
            break
        seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
        if seg_len < 2 or i + 2 + seg_len > n:
            # truncated or bogus length: keep what we have instead of crashing
            break
        payload = data[i + 4:i + 2 + seg_len]
        out.append(Segment(marker, i, 2 + seg_len, payload))
        i += 2 + seg_len
    return out


def segments_after_soi(data: bytes) -> bytes:
    return data[2:]


def strip(data: bytes, keep_icc: bool = False, keep_com: bool = False) -> bytes:
    """Remove every APPn / COM segment, keep coding tables and the scan."""
    keep = set(STRUCTURAL) | {SOS}
    if keep_icc:
        keep.add(APP2)
    parts = [data[:2]]
    for seg in parse(data):
        if seg.marker in keep:
            parts.append(data[seg.start:seg.start + (len(data) - seg.start if seg.tail else seg.total_len)])
        elif seg.marker == COM and keep_com:
            parts.append(data[seg.start:seg.start + seg.total_len])
    return b"".join(parts)


def metadata_segments(data: bytes) -> List[Segment]:
    return [s for s in parse(data) if s.is_app and s.marker != SOS]


def build(target: bytes, donor_segments: List[bytes], keep_icc: bool = True,
          drop_c2pa: bool = True) -> bytes:
    """
    Splice donor APP segments in front of the target's structural segments.
    `donor_segments` are raw segment byte strings (FF..len..payload).
    """
    keep = set(STRUCTURAL) | {SOS}
    parts = [target[:2]]
    for seg_bytes in donor_segments:
        marker = seg_bytes[1]
        payload = seg_bytes[4:]
        if drop_c2pa and marker == APP11 and is_c2pa(payload):
            continue
        if marker == APP2 and not keep_icc:
            continue
        parts.append(seg_bytes)
    for seg in parse(target):
        if seg.marker in keep:
            if seg.tail:
                parts.append(target[seg.start:])
            else:
                parts.append(target[seg.start:seg.start + seg.total_len])
    return b"".join(parts)


def extract_donor_segments(data: bytes, keep_icc: bool = True,
                           drop_c2pa: bool = True) -> List[bytes]:
    """Return the raw metadata segments of a donor we may want to transplant."""
    out = []
    for seg in parse(data):
        if seg.marker == SOS:
            break
        if not seg.is_app:
            continue
        payload = seg.payload
        if drop_c2pa and seg.marker == APP11 and is_c2pa(payload):
            continue
        if seg.marker == APP2 and not keep_icc:
            continue
        out.append(data[seg.start:seg.start + seg.total_len])
    return out


def replace_metadata(target: bytes, new_segments: List[bytes]) -> bytes:
    """Drop target metadata, keep structural segments, prepend new_segments."""
    return build(target, new_segments)


def find_exif_segment(data: bytes) -> Optional[Segment]:
    for seg in parse(data):
        if seg.marker == APP1 and is_exif(seg.payload):
            return seg
    return None
