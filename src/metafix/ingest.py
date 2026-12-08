"""
Turn raw bytes into a donor record.

Accepts three shapes so the same code ingests a photo, a bare APP1 segment, or a
bare TIFF/EXIF payload:

  * a full JPEG  -> metadata segments are extracted
  * a raw APP1 Exif segment (FF E1 ...)
  * a bare EXIF payload ("Exif\\0\\0" or a raw TIFF header)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Optional

from . import exif_tiff as E
from . import jpeg_segments as J
from . import png_chunks as P

EDITOR_RE = re.compile(
    r"photoshop|lightroom|gimp|snapseed|vsco|picsart|pixlr|canva|affinity|"
    r"capture\s*one|darktable|rawtherapee|imagemagick|exiftool|preview|paint|"
    r"photoscape|acdsee|corel|dxo|luminar|fotor|befunky|facetune|meitu|"
    r"upscayl|topaz|remini|adobe|nik\s*collection",
    re.I,
)

# Tags that no camera writes but desktop software (mostly Windows) leaves behind.
# A donor carrying them is not a clean camera original and fails exiftool -validate.
JUNK_TAGS = {0x9C9B, 0x9C9C, 0x9C9D, 0x9C9E, 0x9C9F, 0xC4A5,
             0xEA1C, 0xEA1D}

# AI provenance / edit history inside a donor's XMP packet. Meta reads
# DigitalSourceType, and a history block betrays an editor session.
XMP_AI_RE = re.compile(rb"trainedAlgorithmicMedia|compositeWithTrainedAlgorithmicMedia|"
                       rb"algorithmicMedia|DigitalSourceType", re.I)
XMP_HISTORY_RE = re.compile(rb"xmpMM:History|xmpMM:DerivedFrom|stEvt:softwareAgent", re.I)

# Facebook writes "FBMD..." into IPTC SpecialInstructions of files downloaded from
# its CDN. It links the file back to a Meta upload, so a donor carrying it is not
# a camera original.
FBMD_RE = re.compile(rb"FBMD[0-9a-fA-F]+")


@dataclass
class Donor:
    id: str
    make: str
    model: str
    software: str
    byte_order: str
    has_makernote: bool
    has_thumbnail: bool
    has_gps: bool
    has_xmp: bool
    has_icc: bool
    native_w: Optional[int]
    native_h: Optional[int]
    order: dict
    struct_fp: str
    blob_sha1: str
    exif_seg: bytes
    xmp_seg: Optional[bytes] = None
    icc_seg: Optional[bytes] = None
    source: str = ""
    changes: list = field(default_factory=list)
    quality: list = field(default_factory=list)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-") or "unknown"


def _struct_fp(blob: E.ExifBlob) -> str:
    order = E.describe_order(blob)
    brand = f"{blob.read_ascii(0x010F) or ''}|{blob.read_ascii(0x0110) or ''}"
    key = "|".join(order.get("IFD0", [])) + "#" + "|".join(order.get("ExifIFD", []))
    mn = ""
    reg = blob.value_region(0x927C)
    if reg:
        p, _ = reg
        mn = bytes(blob.buf[p:p + 10]).hex()
    return hashlib.sha1((brand + "!" + key + "!" + mn).encode()).hexdigest()[:16]


def _xmp_creator_tools(packet: bytes) -> List[str]:
    """CreatorTool appears both as an attribute and as an element."""
    out = [m.group(1).decode("utf-8", "ignore")
           for m in re.finditer(rb'CreatorTool\s*=\s*"([^"]*)"', packet, re.I)]
    out += [m.group(1).decode("utf-8", "ignore")
            for m in re.finditer(rb"<xmp:CreatorTool>([^<]*)</xmp:CreatorTool>", packet, re.I)]
    return out


def from_segments(exif_seg: bytes, xmp_seg: Optional[bytes] = None,
                  icc_seg: Optional[bytes] = None,
                  source: str = "", allow_edited: bool = False) -> Optional[Donor]:
    if not exif_seg or exif_seg[:2] != b"\xff\xe1" or exif_seg[4:10] != b"Exif\x00\x00":
        return None
    blob = E.ExifBlob.from_app1(exif_seg[4:])
    make = (blob.read_ascii(0x010F) or "Unknown").strip()
    model = (blob.read_ascii(0x0110) or "Unknown").strip()
    software = (blob.read_ascii(0x0131) or "").strip()
    if EDITOR_RE.search(software) and not allow_edited:
        return None
    if xmp_seg and not allow_edited:
        packet = xmp_seg[4:] if xmp_seg[:2] == b"\xff\xe1" else xmp_seg
        if any(EDITOR_RE.search(tool) for tool in _xmp_creator_tools(packet)):
            return None

    ptr = blob._exififd_offset()
    ex_tags = {e.tag for e in blob._read_ifd(ptr)} if ptr is not None else set()
    has_mn = 0x927C in ex_tags
    sha = hashlib.sha1(exif_seg).hexdigest()
    fp = _struct_fp(blob)
    donor_id = f"{_slug(f'{make}-{model}-{software}')}-{sha[:8]}"

    issues: list = []
    junk = sorted(({e.tag for e in blob.ifds.get("IFD0", [])} | ex_tags) & JUNK_TAGS)
    if junk:
        issues.append("non-standard tags: " + ",".join(hex(t) for t in junk))
    if xmp_seg:
        packet = xmp_seg[4:] if xmp_seg[:2] == b"\xff\xe1" else xmp_seg
        if XMP_AI_RE.search(packet):
            issues.append("XMP carries an AI digital source type")
        if XMP_HISTORY_RE.search(packet):
            issues.append("XMP carries an edit history")
    if FBMD_RE.search(exif_seg):
        issues.append("carries a Facebook download marker (FBMD)")

    return Donor(
        id=donor_id, make=make, model=model, software=software,
        byte_order="MM" if blob.endian == ">" else "II",
        has_makernote=has_mn,
        has_thumbnail=blob.has_thumbnail(),
        has_gps=any(e.tag == 0x8825 for e in blob.ifds.get("IFD0", [])),
        has_xmp=xmp_seg is not None, has_icc=icc_seg is not None,
        native_w=blob.read_uint(0xA002) or blob.read_uint(0x0100),
        native_h=blob.read_uint(0xA003) or blob.read_uint(0x0101),
        order=E.describe_order(blob), struct_fp=fp, blob_sha1=sha,
        exif_seg=exif_seg, xmp_seg=xmp_seg, icc_seg=icc_seg, source=source,
        quality=issues,
    )


def from_jpeg(data: bytes, source: str = "", allow_edited: bool = False) -> Optional[Donor]:
    try:
        segments = J.extract_donor_segments(data)
    except ValueError:
        return None
    exif = xmp = None
    icc = None
    for raw in segments:
        marker, payload = raw[1], raw[4:]
        if marker == J.APP1 and J.is_exif(payload):
            exif = raw
        elif marker == J.APP1 and J.is_xmp(payload):
            xmp = raw
        elif marker == J.APP2 and J.is_icc(payload):
            icc = icc or raw
    if exif is None:
        return None
    return from_segments(exif, xmp, icc, source, allow_edited)


def from_any(data: bytes, source: str = "", allow_edited: bool = False) -> Optional[Donor]:
    if data[:2] == b"\xff\xd8":
        return from_jpeg(data, source, allow_edited)
    if data[:8] == P.SIG:                       # PNG: eXIf chunk carries a bare TIFF
        try:
            chunk = next((c for c in P.parse(data) if c.ctype == b"eXIf"), None)
        except ValueError:
            return None
        if chunk is None:
            return None
        return from_any(chunk.data, source=source, allow_edited=allow_edited)
    if data[:2] == b"\xff\xe1":
        return from_segments(data, source=source, allow_edited=allow_edited)
    if data[:6] == b"Exif\x00\x00":
        seg = b"\xff\xe1" + (len(data) + 2).to_bytes(2, "big") + data
        return from_segments(seg, source=source, allow_edited=allow_edited)
    if data[:2] in (b"II", b"MM"):
        payload = b"Exif\x00\x00" + data
        seg = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        return from_segments(seg, source=source, allow_edited=allow_edited)
    return None
