"""
Verification: is the file free of generator/editor provenance, and does it
actually look like the donor it claims to be?

Checks are grouped so that a failure names the thing that is wrong:
metadata markers, identity, structure, dimensions, dates, thumbnail.
Works with the exiftool binary when present and degrades to the pure-Python
engine otherwise (and says so).
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from . import exif_tiff as E
from . import jpeg_segments as J
from . import png_chunks as P
from . import thumbnail as TH

BAD_SOFTWARE = re.compile(
    r"\bexiftool\b|\bphotoshop\b|\blightroom\b|\bgimp\b|\bpillow\b|imagemagick|"
    r"\bmagick\b|\bffmpeg\b|midjourney|dall[\s-]?e|stable\s*diffusion|firefly|"
    r"nano\s*banana|gemini|openai|generat(e|ed|ing|or)|screenshot|paint\.net|"
    r"canva|snapseed|pixlr|photoscape|affinity|capture\s*one|darktable|"
    r"rawtherapee|topaz|upscayl|remini",
    re.I,
)
AI_SOURCE = "trainedAlgorithmicMedia"
THUMB_GRID_LIMIT = 25.0


def _exiftool_json(path: Path) -> Optional[dict]:
    if not shutil.which("exiftool"):
        return None
    try:
        out = subprocess.run(
            ["exiftool", "-a", "-G1", "-s", "-j", "-struct", str(path)],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        data = json.loads(out)
        return data[0] if data else None
    except Exception:
        return None


def _first(tags: dict, *names: str) -> Optional[str]:
    """exiftool groups vary (`EXIF:` vs `ExifIFD:`), so match by tag name."""
    for name in names:
        for key, value in tags.items():
            if key.split(":")[-1] == name and value not in (None, ""):
                return str(value)
    return None


def _xmp_first(tags: dict, *names: str) -> Optional[str]:
    """Read a tag from the XMP namespace only.

    `_first` matches by bare tag name, so an EXIF `CreateDate` shadows the XMP
    one and XMP dates never get checked.
    """
    for name in names:
        for key, value in tags.items():
            if not key.startswith("XMP-") or value in (None, ""):
                continue
            if key.split(":")[-1] != name:
                continue
            if isinstance(value, list):
                value = next((v for v in value if v not in (None, "")), None)
            return None if value is None else str(value)
    return None


def _parse_dt(value: Optional[str]) -> Optional[dt.datetime]:
    if not value:
        return None
    s = str(value).strip()
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y:%m:%d %H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    iso = s[:-1] if s.endswith("Z") else s
    try:
        return dt.datetime.fromisoformat(iso).replace(tzinfo=None)
    except ValueError:
        return None


def _donor_order(donor: Optional[dict]) -> Optional[dict]:
    if not donor:
        return None
    if donor.get("order"):
        return donor["order"]
    if donor.get("order_json"):
        try:
            return json.loads(donor["order_json"])
        except (TypeError, ValueError):
            return None
    return None


def _thumb_grid(im, n: int = 6):
    gm = im.convert("RGB").resize((n, n))
    return [gm.getpixel((x, y)) for y in range(n) for x in range(n)]


def check(path: Path, donor: Optional[dict] = None,
          require_exif: bool = False) -> dict:
    res = {"ok": True, "errors": [], "warnings": [], "info": {}}

    try:
        raw = path.read_bytes()
    except OSError as exc:
        res["errors"].append(f"cannot read file: {exc}")
        res["ok"] = False
        return res

    is_png, is_jpeg = raw[:8] == P.SIG, raw[:2] == b"\xff\xd8"
    if not (is_png or is_jpeg):
        res["errors"].append(f"unsupported file type ({len(raw)} bytes)")
        res["ok"] = False
        return res

    # ---- container level ------------------------------------------------
    exif_seg = None
    xmp_payloads: list[bytes] = []
    try:
        if is_jpeg:
            segs = J.parse(raw)
            if not any(s.marker == J.SOS for s in segs):
                res["errors"].append("malformed JPEG: no scan data (truncated or bogus segment length)")
            if any(s.marker == J.APP11 and J.is_c2pa(s.payload) for s in segs):
                res["errors"].append("C2PA/JUMBF manifest present")
            if raw.rstrip(b"\x00")[-2:] != b"\xff\xd9":
                res["errors"].append("JPEG truncated: missing EOI marker")
            xmp_payloads = [s.payload for s in segs if s.marker == J.APP1 and J.is_xmp(s.payload)]
            res["info"]["segments"] = [f"APP{s.marker - 0xE0}:{J.classify(s.payload)}"
                                       for s in segs if s.is_app and s.marker != J.SOS]
            exif_seg = J.find_exif_segment(raw)
        else:
            chunks = P.parse(raw)
            types = {c.ctype for c in chunks}
            if b"IHDR" not in types or b"IEND" not in types:
                res["errors"].append("malformed PNG: missing IHDR or IEND chunk")
            if any(c.ctype == b"caBX" for c in chunks):
                res["errors"].append("C2PA 'caBX' chunk present")
            if any(c.ctype == b"iCCP" for c in chunks):
                res["errors"].append("PNG still carries an ICC profile (iCCP)")
            xmp_payloads = [c.data for c in chunks
                            if c.ctype == b"iTXt" and c.data.startswith(b"XML:com.adobe.xmp")]
            res["info"]["chunks"] = [c.ctype.decode() for c in chunks if c.ctype != b"IDAT"]
            chunk = next((c for c in chunks if c.ctype == b"eXIf"), None)
            if chunk:
                class _S:
                    payload = b"Exif\x00\x00" + chunk.data
                exif_seg = _S()
    except Exception as exc:
        res["errors"].append(f"broken container: {exc}")
        res["ok"] = False
        return res

    # ---- textual provenance --------------------------------------------
    tags = _exiftool_json(path)
    if tags is None:
        res["warnings"].append("exiftool not available: structural checks are reduced")

    t = tags or {}
    source_type = _first(t, "DigitalSourceType")
    if source_type and AI_SOURCE in source_type:
        res["errors"].append("DigitalSourceType marks the file as AI-generated")
    elif any(AI_SOURCE in v for k, v in t.items()
             if k.split(":")[-1] == "DigitalSourceType"):
        res["errors"].append("DigitalSourceType marks the file as AI-generated")

    for key, value in t.items():
        name = key.split(":")[-1]
        if name not in ("Software", "CreatorTool", "UserComment", "Comment",
                        "ImageDescription", "Creator", "History"):
            continue
        for item in (value if isinstance(value, list) else [value]):
            if not isinstance(item, str):
                continue
            if BAD_SOFTWARE.search(item):
                res["errors"].append(f"editor/generator signature in {key}: {item!r}")

    if is_png:
        for k, v in P.text_values(raw).items():
            if BAD_SOFTWARE.search(str(v)) or BAD_SOFTWARE.search(str(k)):
                res["errors"].append(f"PNG text chunk signature {k!r}: {v!r}")

    for payload in xmp_payloads:
        if b"xmpMM:History" in payload or b"stEvt:softwareAgent" in payload:
            res["errors"].append("XMP contains an edit history (editor trace)")

    if re.search(rb"FBMD[0-9a-fA-F]{8,}", raw):
        res["errors"].append("Facebook download marker present (FBMD)")

    # ---- EXIF ------------------------------------------------------------
    if exif_seg is None:
        if require_exif:
            res["errors"].append("no EXIF block found")
        else:
            res["warnings"].append("no EXIF block found (fine for clean mode)")
        res["ok"] = not res["errors"]
        return res

    try:
        blob = E.ExifBlob.from_app1(exif_seg.payload)
        if not blob.ifds.get("IFD0"):
            raise ValueError("Bad IFD0 directory (entry count unreadable)")
        order = E.describe_order(blob)
    except Exception as exc:
        res["errors"].append(f"EXIF is unreadable: {exc}")
        res["ok"] = False
        return res

    res["info"].update(make=blob.read_ascii(0x010F), model=blob.read_ascii(0x0110),
                       software=blob.read_ascii(0x0131), order=order)

    if donor:
        for fld, tag in (("make", 0x010F), ("model", 0x0110), ("software", 0x0131)):
            want = donor.get(fld)
            got = blob.read_ascii(tag)
            if want in (None, ""):
                continue
            if got in (None, "") and want in ("Unknown",):
                continue
            if got != want:
                res["errors"].append(f"{fld} mismatch: {got!r} != donor {want!r}")
        d_order = _donor_order(donor)
        if d_order:
            if d_order.get("IFD0") != order.get("IFD0"):
                res["errors"].append("IFD0 tag order differs from donor")
            if d_order.get("ExifIFD") != order.get("ExifIFD"):
                res["errors"].append("ExifIFD tag order differs from donor")

        ptr = blob._exififd_offset()
        got_mn = bool(ptr is not None and any(e.tag == 0x927C for e in blob._read_ifd(ptr)))
        if bool(donor.get("has_makernote")) != got_mn:
            res["errors"].append(
                "MakerNote presence differs from donor "
                f"(donor={'yes' if donor.get('has_makernote') else 'no'}, "
                f"file={'yes' if got_mn else 'no'})")

    # ---- dimensions -------------------------------------------------------
    try:
        from PIL import Image
        with Image.open(path) as im:
            real = (im.width, im.height)
    except Exception:
        real = None
    if real:
        ew = blob.read_uint(0xA002) or blob.read_uint(0x0100)
        eh = blob.read_uint(0xA003) or blob.read_uint(0x0101)
        res["info"]["real_size"] = list(real)
        res["info"]["exif_size"] = [ew, eh]
        if ew and eh and (ew, eh) != real:
            res["errors"].append(f"EXIF dimensions {ew}x{eh} != actual {real[0]}x{real[1]}")

    # ---- dates ------------------------------------------------------------
    exif_capture = _parse_dt(_first(t, "DateTimeOriginal")) or \
        _parse_dt(blob.read_ascii(0x9003))
    exif_modify = _parse_dt(_first(t, "ModifyDate")) or _parse_dt(blob.read_ascii(0x0132))
    exif_create = _parse_dt(_first(t, "CreateDate")) or _parse_dt(blob.read_ascii(0x9004))
    xmp_capture = _parse_dt(_xmp_first(t, "CreateDate", "DateCreated"))
    xmp_modify = _parse_dt(_xmp_first(t, "ModifyDate"))

    now = dt.datetime.now()
    for label, value in (("DateTimeOriginal", exif_capture), ("CreateDate", exif_create),
                         ("ModifyDate", exif_modify), ("XMP DateCreated", xmp_capture),
                         ("XMP ModifyDate", xmp_modify)):
        if value and value > now + dt.timedelta(days=1):
            res["errors"].append(f"{label} is in the future: {value}")

    if exif_capture and xmp_capture and exif_capture != xmp_capture:
        res["errors"].append(f"EXIF date {exif_capture} != XMP date {xmp_capture}")

    # ---- XMP region / pixel dimensions ------------------------------------
    for payload in xmp_payloads:
        if real:
            for tag, value in ((b"stDim:w", real[0]), (b"stDim:h", real[1]),
                               (b"tiff:ImageWidth", real[0]), (b"tiff:ImageLength", real[1])):
                m = re.search(rb"<" + tag + rb">(\d+)</" + tag + rb">", payload)
                if not m:
                    m = re.search(tag + rb'="(\d+)"', payload)
                if m and int(m.group(1)) != value:
                    res["errors"].append(
                        f"XMP {tag.decode()} {int(m.group(1))} != actual {value}")
        if b"xmpMM:History" in payload or b"stEvt:softwareAgent" in payload:
            pass  # already reported above

    # ---- thumbnail ---------------------------------------------------------
    if blob.has_thumbnail():
        thumb = None
        try:
            thumb = TH.extract(blob)
        except Exception:
            thumb = None
        if not thumb:
            res["warnings"].append("IFD1 present but thumbnail could not be read")
        elif real:
            try:
                from PIL import Image
                with Image.open(io.BytesIO(thumb)) as tim:
                    tsize = tim.size
                    tgrid = _thumb_grid(tim)
                with Image.open(path) as mim:
                    mgrid = _thumb_grid(mim)
                res["info"]["thumbnail_size"] = list(tsize)
                if tsize[1] and abs((tsize[0] / tsize[1]) - (real[0] / real[1])) > 0.06:
                    res["errors"].append(
                        f"thumbnail aspect {tsize} does not match main image {real}")
                dist = sum(sum(abs(a - b) for a, b in zip(tc, mc)) / 3
                           for tc, mc in zip(tgrid, mgrid)) / len(tgrid)
                if dist > THUMB_GRID_LIMIT:
                    res["errors"].append(
                        f"thumbnail scene does not match main image "
                        f"(grid RGB distance {dist:.0f})")
            except Exception as exc:
                res["warnings"].append(f"thumbnail present but undecodable: {exc}")

    res["ok"] = not res["errors"]
    return res
