"""
Verification: is the file free of generator/editor provenance, and does it
actually look like the donor it claims to be?

Nine checks, non-zero exit on failure. Works with the exiftool binary when
present and falls back to the pure-Python engine otherwise.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
from pathlib import Path
from typing import Optional

from . import exif_tiff as E
from . import jpeg_segments as J
from . import png_chunks as P

BAD_SOFTWARE = re.compile(
    r"exiftool|photoshop|lightroom|gimp|pillow|imagemagick|magick|ffmpeg|"
    r"midjourney|dall|stable\s*diffusion|firefly|nano\s*banana|gemini|openai|"
    r"generat|screenshot|paint\.net|canva|snapseed|pixlr|photoscape",
    re.I,
)
AI_SOURCE = "trainedAlgorithmicMedia"


def _exiftool_json(path: Path) -> Optional[dict]:
    try:
        out = subprocess.run(
            ["exiftool", "-a", "-G1", "-s", "-j", "-struct", str(path)],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        data = json.loads(out)
        return data[0] if data else None
    except Exception:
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


def check(path: Path, donor: Optional[dict] = None,
          require_exif: bool = False) -> dict:
    res = {"ok": True, "errors": [], "warnings": [], "info": {}}
    raw = path.read_bytes()
    is_png, is_jpeg = raw[:8] == P.SIG, raw[:2] == b"\xff\xd8"

    if is_jpeg:
        segs = J.parse(raw)
        if any(s.marker == J.APP11 and J.is_c2pa(s.payload) for s in segs):
            res["errors"].append("C2PA/JUMBF manifest present")
        res["info"]["segments"] = [f"APP{s.marker - 0xE0}:{J.classify(s.payload)}"
                                   for s in segs if s.is_app and s.marker != J.SOS]
        exif_seg = J.find_exif_segment(raw)
    elif is_png:
        chunks = P.parse(raw)
        if any(c.ctype == b"caBX" for c in chunks):
            res["errors"].append("C2PA 'caBX' chunk present")
        res["info"]["chunks"] = [c.ctype.decode() for c in chunks if c.ctype != b"IDAT"]
        exif_chunk = next((c for c in chunks if c.ctype == b"eXIf"), None)
        exif_seg = None
        if exif_chunk:
            class _S:
                payload = b"Exif\x00\x00" + exif_chunk.data
            exif_seg = _S()
    else:
        res["errors"].append("unsupported file type")
        return res

    tags = _exiftool_json(path) or {}
    ai_flagged = False
    if AI_SOURCE in " ".join(str(v) for v in tags.values()):
        res["errors"].append("XMP DigitalSourceType marks the file as AI-generated")
        ai_flagged = True
    for k, v in tags.items():
        if isinstance(v, str) and BAD_SOFTWARE.search(v) and k.split(":")[-1] in (
                "Software", "CreatorTool", "UserComment", "Comment",
                "ImageDescription", "History"):
            res["errors"].append(f"editor/generator signature in {k}: {v!r}")
    if is_png:
        for k, v in P.text_values(raw).items():
            if BAD_SOFTWARE.search(str(v)) or BAD_SOFTWARE.search(str(k)):
                res["errors"].append(f"PNG text chunk signature {k!r}: {v!r}")

    # AI provenance and edit history inside XMP: Meta reads DigitalSourceType,
    # and a history block contradicts a camera original.
    xmp_alignment = []
    if is_jpeg:
        xmp_alignment = [s.payload for s in J.parse(raw) if s.marker == J.APP1 and J.is_xmp(s.payload)]
    elif is_png:
        xmp_alignment = [c.data for c in P.parse(raw)
                         if c.ctype == b"iTXt" and c.data.startswith(b"XML:com.adobe.xmp")]
    for payload in xmp_alignment:
        if AI_SOURCE.encode() in payload and not ai_flagged:
            res["errors"].append("XMP DigitalSourceType marks the file as AI-generated")
        if b"xmpMM:History" in payload or b"stEvt:softwareAgent" in payload:
            res["errors"].append("XMP contains an edit history (editor trace)")

    # Facebook stamps "FBMD..." into IPTC SpecialInstructions of downloaded files,
    # which links the image back to a Meta upload.
    if re.search(rb"FBMD[0-9a-fA-F]{8,}", raw):
        res["errors"].append("Facebook download marker present (FBMD)")

    if exif_seg is None:
        res["warnings"].append("no EXIF block found (fine for clean mode)")
        res["ok"] = not res["errors"] and not require_exif
        return res

    blob = E.ExifBlob.from_app1(exif_seg.payload)
    order = E.describe_order(blob)
    res["info"].update(make=blob.read_ascii(0x010F), model=blob.read_ascii(0x0110),
                       software=blob.read_ascii(0x0131), order=order)

    if donor:
        for fld, tag in (("make", 0x010F), ("model", 0x0110)):
            want, got = donor.get(fld), blob.read_ascii(tag)
            if want and got != want:
                res["errors"].append(f"{fld} mismatch: {got!r} != donor {want!r}")
        d_order = _donor_order(donor)
        if d_order:
            if d_order.get("IFD0") != order.get("IFD0"):
                res["errors"].append("IFD0 tag order differs from donor")
            if d_order.get("ExifIFD") != order.get("ExifIFD"):
                res["errors"].append("ExifIFD tag order differs from donor")
        has_mn = bool(donor.get("has_makernote"))
        got_mn = any(e.tag == 0x927C for e in blob._read_ifd(blob._exififd_offset())
                     ) if blob._exififd_offset() is not None else False
        if has_mn and not got_mn:
            res["errors"].append("donor has MakerNote but output does not")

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

    for tag, label in ((0x9003, "DateTimeOriginal"), (0x0132, "ModifyDate")):
        v = blob.read_ascii(tag)
        if v:
            try:
                if dt.datetime.strptime(v, "%Y:%m:%d %H:%M:%S") > dt.datetime.now() + dt.timedelta(days=1):
                    res["warnings"].append(f"{label} is in the future: {v}")
            except ValueError:
                res["warnings"].append(f"{label} unparseable: {v!r}")

    def _norm(v):
        if not v:
            return None
        try:
            return dt.datetime.fromisoformat(str(v).strip().replace(" ", "T")).replace(tzinfo=None)
        except ValueError:
            try:
                return dt.datetime.strptime(str(v), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                return None

    exif_dt = _norm(tags.get("EXIF:DateTimeOriginal"))
    xmp_dt = _norm(tags.get("XMP-photoshop:DateCreated")) or _norm(tags.get("XMP-xmp:CreateDate"))
    if exif_dt and xmp_dt and exif_dt != xmp_dt:
        res["errors"].append(f"EXIF DateTimeOriginal {exif_dt} != XMP date {xmp_dt}")

    rw, rh = (tags.get("XMP-mwg-rs:RegionAppliedToDimensionsW"),
              tags.get("XMP-mwg-rs:RegionAppliedToDimensionsH"))
    if rw and rh and res["info"].get("real_size"):
        try:
            if [int(rw), int(rh)] != res["info"]["real_size"]:
                res["errors"].append(
                    f"XMP RegionAppliedToDimensions {rw}x{rh} != real {res['info']['real_size']}")
        except (TypeError, ValueError):
            pass

    if blob.has_thumbnail():
        thumb = None
        try:
            from . import thumbnail as TH
            thumb = TH.extract(blob)
        except Exception:
            thumb = None
        if not thumb:
            res["warnings"].append("IFD1 present but thumbnail could not be read")
        else:
            try:
                import io
                from PIL import Image

                def _grid(im, n=6):
                    gm = im.convert("RGB").resize((n, n))
                    return [gm.getpixel((x, y)) for y in range(n) for x in range(n)]

                with Image.open(io.BytesIO(thumb)) as tim:
                    tsize = tim.size
                    tgrid = _grid(tim)
                with Image.open(path) as mim:
                    msize = mim.size
                    mgrid = _grid(mim)
                res["info"]["thumbnail_size"] = list(tsize)
                if tsize[1] and msize[1] and abs((tsize[0] / tsize[1]) - (msize[0] / msize[1])) > 0.06:
                    res["errors"].append(
                        f"thumbnail aspect {tsize} does not match main image {msize}")
                dist = sum(sum(abs(a - b) for a, b in zip(tc, mc)) / 3
                           for tc, mc in zip(tgrid, mgrid)) / len(tgrid)
                if dist > 45:
                    res["errors"].append(
                        f"thumbnail scene does not match main image "
                        f"(grid RGB distance {dist:.0f})")
            except Exception as exc:
                res["warnings"].append(f"thumbnail present but undecodable: {exc}")

    res["ok"] = not res["errors"] and (not require_exif or res["info"].get("make") is not None)
    return res
