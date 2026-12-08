"""
PNG chunk model: parse, strip metadata chunks, inject EXIF/XMP.

PNG layout: signature(8) [ chunk ]* ; chunk = length(4) type(4) data crc(4).

Metadata in PNG lives in ancillary chunks:
  eXIf   raw TIFF/EXIF block (no 'Exif\\0\\0' prefix)
  tEXt   latin-1 key=value   (Software, Comment, ...)
  zTXt   compressed key=value
  iTXt   utf-8 key=value     (XMP is stored as keyword 'XML:com.adobe.xmp')
  iCCP   ICC profile
  caBX   C2PA/JUMBF manifest
  tIME   last-modify time
  pHYs   pixel aspect (can stay, it is not forensically interesting)
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import List, Optional

SIG = b"\x89PNG\r\n\x1a\n"

METADATA_CHUNKS = {b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"iCCP", b"caBX", b"tIME", b"sPLT", b"hIST"}
COLOR_CHUNKS = {b"gAMA", b"cHRM", b"sRGB", b"iCCP"}


@dataclass
class Chunk:
    ctype: bytes
    data: bytes
    start: int = 0   # offset in file of the length field (0 for synthetic chunks)

    def render(self) -> bytes:
        crc = zlib.crc32(self.ctype + self.data) & 0xFFFFFFFF
        return struct.pack(">I", len(self.data)) + self.ctype + self.data + struct.pack(">I", crc)


def parse(data: bytes) -> List[Chunk]:
    if data[:8] != SIG:
        raise ValueError("not a PNG (bad signature)")
    out: List[Chunk] = []
    i = 8
    while i + 8 <= len(data):
        (length,) = struct.unpack(">I", data[i:i + 4])
        ctype = data[i + 4:i + 8]
        chunk_data = data[i + 8:i + 8 + length]
        out.append(Chunk(ctype, chunk_data, i))
        i += 12 + length
        if ctype == b"IEND":
            break
    return out


def strip(data: bytes, keep_icc: bool = False) -> bytes:
    """Remove all ancillary metadata chunks, keep image + colour-critical chunks."""
    out = [SIG]
    for ch in parse(data):
        if ch.ctype in METADATA_CHUNKS:
            if ch.ctype == b"iCCP" and keep_icc:
                out.append(ch.render())
            continue
        out.append(ch.render())
    return b"".join(out)


def has_xmp(data: bytes) -> bool:
    for ch in parse(data):
        if ch.ctype == b"iTXt" and ch.data.startswith(b"XML:com.adobe.xmp"):
            return True
    return False


def make_exif_chunk(tiff_block: bytes) -> Chunk:
    """tiff_block must start with II/MM (no 'Exif\\0\\0')."""
    return Chunk(b"eXIf", tiff_block)


def make_xmp_chunk(xmp_packet: bytes) -> Chunk:
    # iTXt: keyword\0 compflag compmethod langtag\0 translated\0 text
    payload = b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xmp_packet
    return Chunk(b"iTXt", payload)


def inject(data: bytes, exif_block: Optional[bytes] = None,
           xmp_packet: Optional[bytes] = None, replace: bool = True) -> bytes:
    """Strip existing metadata and insert EXIF/XMP right after IHDR."""
    parsed = parse(data)
    base: List[Chunk] = []
    for ch in parsed:
        if replace and ch.ctype in METADATA_CHUNKS:
            continue
        base.append(ch)
    injected: List[Chunk] = []
    if exif_block:
        injected.append(make_exif_chunk(exif_block))
    if xmp_packet:
        injected.append(make_xmp_chunk(xmp_packet))
    out = [SIG]
    inserted = False
    for ch in base:
        out.append(ch.render())
        if ch.ctype == b"IHDR" and not inserted:
            out.extend(c.render() for c in injected)
            inserted = True
    if not inserted:
        out.extend(c.render() for c in injected)
    return b"".join(out)


def text_values(data: bytes) -> dict:
    """Best-effort read of textual metadata keys."""
    out = {}
    for ch in parse(data):
        if ch.ctype == b"tEXt":
            k, _, v = ch.data.partition(b"\x00")
            out[k.decode("latin-1")] = v.decode("latin-1")
        elif ch.ctype == b"iTXt":
            parts = ch.data.split(b"\x00", 5)
            if len(parts) >= 6:
                out[parts[0].decode("latin-1")] = parts[5].decode("utf-8", "replace")
        elif ch.ctype == b"zTXt":
            k, _, rest = ch.data.partition(b"\x00")
            try:
                out[k.decode("latin-1")] = zlib.decompress(rest[1:]).decode("latin-1")
            except Exception:
                pass
    return out
