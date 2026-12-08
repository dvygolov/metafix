"""
Clean and dress: the deterministic core.

Clean re-encodes from pixels only. Dress transplants the donor's raw APP1/APP2
segments (EXIF/XMP/ICC) and then patches, in place, everything that would betray
a reused template: dimensions, orientation, dates, sub-seconds, unique IDs, GPS,
XMP region size, and per-shot MakerNote/exposure fields.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import random
import re
from pathlib import Path
from typing import Optional

from . import exif_tiff as E
from . import exposure as X
from . import jpeg_segments as J
from . import identifiers as ID
from . import makernote as MN
from . import png_chunks as P
from . import sanitize as SAN
from . import thumbnail as TH
from .pool import Pool

try:
    from PIL import Image, ImageOps
except ImportError as exc:  # pragma: no cover
    raise SystemExit("Pillow is required: pip install pillow") from exc

IMAGE_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".webp", ".tif", ".tiff", ".bmp"}

XMP_NS = b"http://ns.adobe.com/xap/1.0/\x00"
XMP_EXT_NS = b"http://ns.adobe.com/xmp/extension/\x00"
_DT_RE = re.compile(rb"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_UUID_B = re.compile(rb"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                     rb"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")

CITY_COORDS = [
    (55.7558, 37.6173), (59.9343, 30.3351), (43.5855, 39.7231), (55.0302, 82.9204),
    (56.8389, 60.6057), (54.9893, 73.3682), (48.7194, 44.5018), (53.9006, 27.5590),
    (50.4501, 30.5234), (43.2380, 76.8829), (41.2995, 69.2401), (52.2297, 21.0122),
    (48.8566, 2.3522), (52.5200, 13.4050), (41.9028, 12.4964), (40.4168, -3.7038),
    (51.5074, -0.1278), (40.7128, -74.0060), (34.0522, -118.2437), (35.6762, 139.6503),
    (37.5665, 126.9780), (25.2048, 55.2708), (1.3521, 103.8198), (13.7563, 100.5018),
]


# --------------------------------------------------------------------------- #
# image helpers
# --------------------------------------------------------------------------- #
PNG_NATIVE_MODES = {"RGB", "RGBA", "L", "LA", "I", "I;16", "I;16B", "P"}


def _open_image(path: Path, keep_mode: bool = False):
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)          # bake orientation, then forget it
    if keep_mode and img.mode in PNG_NATIVE_MODES:
        return img
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")
    return img


def clean_bytes(img, fmt: str = "JPEG", quality: int = 95,
                subsampling: int = 2) -> bytes:
    """Re-encode from pixels and strip whatever the encoder inherited.

    Pillow copies `icc_profile` and `comment` from `im.info` unless told
    otherwise, so a straight re-save can carry the source ICC/COM through.
    We clear those keys and then strip the resulting container byte-level.
    """
    for key in ("icc_profile", "comment", "exif", "xmp", "photoshop"):
        img.info.pop(key, None)

    buf = io.BytesIO()
    fmt = fmt.upper()
    if fmt == "PNG":
        mode = img.mode if img.mode in PNG_NATIVE_MODES else "RGB"
        img.save(buf, format="PNG", optimize=True)
        data = P.strip(buf.getvalue(), keep_icc=False)
    elif fmt == "WEBP":
        img.save(buf, format="WEBP", quality=quality, method=6)
        data = buf.getvalue()
    else:
        img.save(buf, format="JPEG", quality=quality, subsampling=subsampling,
                 optimize=True, progressive=False)
        # keep only JFIF; drop COM and every other APPn
        data = _strip_jpeg_keep_jfif(buf.getvalue())
    return data


def _strip_jpeg_keep_jfif(data: bytes) -> bytes:
    parts = [data[:2]]
    for seg in J.parse(data):
        if seg.marker == 0xDA:
            parts.append(data[seg.start:])
        elif seg.marker == J.APP0:
            parts.append(data[seg.start:seg.start + seg.total_len])
        elif seg.marker in J.STRUCTURAL:
            parts.append(data[seg.start:seg.start + seg.total_len])
    return b"".join(parts)


def _png_passthrough(src: Path) -> Optional[tuple[bytes, int, int]]:
    """Strip PNG metadata without touching pixels.

    Pillow decodes 16-bit RGB PNG to 8 bits per channel, so re-encoding
    silently throws away half the colour depth. PNG needs no pixel work to
    lose its metadata, so keep IDAT byte-for-byte.
    """
    if src.suffix.lower() != ".png":
        return None
    raw = src.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    try:
        ihdr = next(c for c in P.parse(raw) if c.ctype == b"IHDR")
        width = int.from_bytes(ihdr.data[0:4], "big")
        height = int.from_bytes(ihdr.data[4:8], "big")
        with Image.open(src) as im:
            if (im.getexif().get(274) or 1) != 1:   # orientation must be baked
                return None
    except Exception:
        return None
    return P.strip(raw), width, height


def clean_file(src: Path, dst: Path, fmt: Optional[str] = None,
               quality: int = 95) -> dict:
    out_fmt = (fmt or src.suffix.lstrip(".") or "jpeg").upper()
    if out_fmt == "JPG":
        out_fmt = "JPEG"
    if out_fmt == "PNG":
        passthrough = _png_passthrough(src)
        if passthrough is not None:
            data, width, height = passthrough
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            return {"output": str(dst), "mode": "clean", "format": "PNG",
                    "size": [width, height], "bytes": len(data),
                    "pixels": "unchanged"}
    img = _open_image(src, keep_mode=(out_fmt == "PNG"))
    data = clean_bytes(img, out_fmt, quality)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return {"output": str(dst), "mode": "clean", "format": out_fmt,
            "size": [img.width, img.height], "bytes": len(data)}


def _jpeg_size(jpeg: bytes) -> tuple[int, int]:
    for seg in J.parse(jpeg):
        if seg.marker in (0xC0, 0xC1, 0xC2, 0xC3):
            return (int.from_bytes(seg.payload[3:5], "big"),
                    int.from_bytes(seg.payload[1:3], "big"))
    return 0, 0


def _replace_app1(jpeg: bytes, new_app1: bytes) -> bytes:
    parts = [jpeg[:2]]
    inserted = False
    for seg in J.parse(jpeg):
        if seg.marker == J.APP1 and J.is_exif(seg.payload) and not inserted:
            parts.append(new_app1)
            inserted = True
            continue
        parts.append(jpeg[seg.start:] if seg.tail else jpeg[seg.start:seg.start + seg.total_len])
    if not inserted:
        parts.insert(1, new_app1)
    return b"".join(parts)


# --------------------------------------------------------------------------- #
# XMP
# --------------------------------------------------------------------------- #
XMP_ID_TAGS = ("SerialNumber", "LensSerialNumber", "OwnerName",
               "CameraOwnerName", "Artist", "Copyright")


def _scrub_xmp_ids(body: bytes, rnd: random.Random,
                   serial: Optional[str]) -> bytes:
    """Neutralise serial / owner fields inside XMP (element and attribute form)."""
    for tag in XMP_ID_TAGS:
        tb = tag.encode()

        def _sub(m, tag=tag):
            val = m.group(2)
            if not val:
                return m.group(0)
            if tag in ("SerialNumber", "LensSerialNumber"):
                new = serial.encode() if (serial and len(serial) == len(val)) \
                    else SAN.make_serial_like(val.decode("ascii", "ignore"), rnd).encode()
            else:
                new = b" " * len(val)
            return m.group(1) + new + m.group(3)

        body = re.sub(rb'(<[A-Za-z0-9_-]*:?' + tb + rb'>)([^<]*)(</[A-Za-z0-9_-]*:?' + tb + rb'>)',
                      _sub, body)
        body = re.sub(rb'([A-Za-z0-9_-]*:?' + tb + rb'=")([^"]*)(")', _sub, body)
    return body


def _strip_ai_and_history(body: bytes) -> bytes:
    """Remove provenance/edit traces a donor XMP may carry.

    Meta reads `Iptc4xmpExt:DigitalSourceType`, so a donor with a generative
    edit history would hand that marker straight to our output. Camera XMP also
    sometimes carries `xmpMM:History` describing Photoshop/Lightroom sessions,
    which no camera writes and which contradicts the camera identity we dress.
    """
    # IPTC digital source type: element or attribute form
    body = re.sub(rb'<Iptc4xmpExt:DigitalSourceType[^>]*>.*?</Iptc4xmpExt:DigitalSourceType>',
                  b"", body, flags=re.S)
    body = re.sub(rb'<Iptc4xmpExt:DigitalSourceType[^/>]*/>', b"", body, flags=re.S)
    body = re.sub(rb'\s*[A-Za-z0-9]*:?DigitalSourceType="[^"]*"', b"", body)

    # edit history (sequence or attribute form)
    body = re.sub(rb'<xmpMM:History[^>]*>.*?</xmpMM:History>', b"", body, flags=re.S)
    body = re.sub(rb'<xmpMM:History[^/>]*/>', b"", body)
    body = re.sub(rb'\s*xmpMM:History="[^"]*"', b"", body)
    body = re.sub(rb'<stEvt:softwareAgent[^>]*>.*?</stEvt:softwareAgent>', b"", body, flags=re.S)

    # a derived-history pointer means the file was re-saved by software
    body = re.sub(rb'\s*xmpMM:DerivedFrom="[^"]*"', b"", body)
    body = re.sub(rb'<xmpMM:DerivedFrom[^>]*>.*?</xmpMM:DerivedFrom>', b"", body, flags=re.S)
    return body


def _patch_xmp(seg: bytes, stamp: Optional[dt.datetime], w: int, h: int,
               rnd: random.Random, serial: Optional[str] = None,
               scrub: bool = True, gps: str = "keep") -> bytes:
    marker, payload = seg[1], seg[4:]
    if payload[:len(XMP_EXT_NS)] == XMP_EXT_NS:
        return b""                                  # drop stale extended packet
    if payload[:len(XMP_NS)] != XMP_NS:
        return seg
    body = payload[len(XMP_NS):]
    if stamp is not None:
        body = _DT_RE.sub(stamp.strftime("%Y-%m-%dT%H:%M:%S").encode(), body)
    body = re.sub(rb'(RegionAppliedToDimensionsW=")\d+(")',
                  rb'\g<1>' + str(w).encode() + rb'\g<2>', body)
    body = re.sub(rb'(RegionAppliedToDimensionsH=")\d+(")',
                  rb'\g<1>' + str(h).encode() + rb'\g<2>', body)

    def _fix_dims(m):
        blk = m.group(0)
        blk = re.sub(rb'(<stDim:w>)\d+(</stDim:w>)', rb'\g<1>' + str(w).encode() + rb'\g<2>', blk)
        blk = re.sub(rb'(<stDim:h>)\d+(</stDim:h>)', rb'\g<1>' + str(h).encode() + rb'\g<2>', blk)
        blk = re.sub(rb'(stDim:w=")\d+(")', rb'\g<1>' + str(w).encode() + rb'\g<2>', blk)
        blk = re.sub(rb'(stDim:h=")\d+(")', rb'\g<1>' + str(h).encode() + rb'\g<2>', blk)
        return blk

    body = re.sub(rb'<mwg-rs:AppliedToDimensions.*?</mwg-rs:AppliedToDimensions>',
                  _fix_dims, body, flags=re.S)

    # pixel dimensions duplicated in XMP namespaces
    for attr, value in ((b'tiff:ImageWidth', w), (b'tiff:ImageLength', h),
                        (b'exif:PixelXDimension', w), (b'exif:PixelYDimension', h)):
        body = re.sub(rb'(' + attr + rb'=")\d+(")', rb'\g<1>' + str(value).encode() + rb'\g<2>', body)
        body = re.sub(rb'(<' + attr + rb'>)\d+(</' + attr + rb'>)',
                      rb'\g<1>' + str(value).encode() + rb'\g<2>', body)

    if gps == "drop":
        body = re.sub(rb'\s*exif:GPS[A-Za-z]+="[^"]*"', b"", body)
        body = re.sub(rb'<exif:GPS[A-Za-z]+>[^<]*</exif:GPS[A-Za-z]+>', b"", body)
    elif gps == "random":
        body = _randomize_xmp_gps(body, rnd)

    body = re.sub(rb'\s*xmpNote:HasExtendedXMP="[^"]*"', b"", body)
    # the packet itself carries the writer's name, ExifTool leaves its own
    body = re.sub(rb'x:xmptk=(["\'])[^"\']*\1', b'x:xmptk="XMP Core 6.0.0"', body)
    body = _strip_ai_and_history(body)
    if scrub:
        body = _scrub_xmp_ids(body, rnd, serial)

    mapping: dict = {}

    def _uuid(m):
        key = bytes(m.group(0))
        if key not in mapping:
            b = rnd.randbytes(16)
            mapping[key] = (f"{b[0:4].hex()}-{b[4:6].hex()}-{b[6:8].hex()}-"
                            f"{b[8:10].hex()}-{b[10:16].hex()}").encode()
        return mapping[key]

    body = _UUID_B.sub(_uuid, body)
    body = re.sub(rb'(?<![0-9A-Fa-f])[0-9A-Fa-f]{32}(?![0-9A-Fa-f])',
                  lambda _m: rnd.randbytes(16).hex().upper().encode(), body)
    # a valid XMP packet needs the xpacket processing instruction wrapper
    if not body.lstrip().startswith(b"<?xpacket"):
        body = (b'<?xpacket begin="\xef\xbb\xbf" '
                b'id="W5M0MpCehiHzreSzNTczkc9d"?>\n' + body +
                b'\n<?xpacket end="w"?>')
    new_payload = XMP_NS + body
    return bytes([0xFF, marker]) + (len(new_payload) + 2).to_bytes(2, "big") + new_payload


# --------------------------------------------------------------------------- #
# GPS / SubjectArea
# --------------------------------------------------------------------------- #
def _deg_to_dms(value: float) -> list[tuple[int, int]]:
    d = int(value)
    m_f = (abs(value) - abs(d)) * 60
    m = int(m_f)
    s = (m_f - m) * 60
    return [(abs(d), 1), (m, 1), (int(round(s * 10000)), 10000)]


def _randomize_gps(blob, rnd: random.Random, capture: Optional[dt.datetime]) -> None:
    lat, lon = rnd.choice(CITY_COORDS)
    lat += rnd.uniform(-0.25, 0.25)
    lon += rnd.uniform(-0.35, 0.35)
    if blob.find(0x0002) is not None:
        blob.set_rationals(0x0002, _deg_to_dms(abs(lat)))
        blob.set_ascii(0x0001, "N" if lat >= 0 else "S")
    if blob.find(0x0004) is not None:
        blob.set_rationals(0x0004, _deg_to_dms(abs(lon)))
        blob.set_ascii(0x0003, "E" if lon >= 0 else "W")
    if blob.find(0x0006) is not None:
        blob.set_rationals(0x0006, [(rnd.randint(5, 400), 1)])
    if blob.find(0x0007) is not None:
        base = capture or dt.datetime.now()
        blob.set_rationals(0x0007, [(base.hour, 1), (base.minute, 1),
                                    (base.second * 100 + rnd.randint(0, 99), 100)])
    # 0x0010 / 0x0017 are ASCII refs (T/M); 0x0011 / 0x0018 are rational bearings
    for ref, val in ((0x0010, 0x0011), (0x0017, 0x0018)):
        if blob.find(ref) is not None:
            blob.set_ascii(ref, "T")
        if blob.find(val) is not None:
            blob.set_rationals(val, [(rnd.randint(0, 35999), 100)])


def _xmp_coord(rnd: random.Random, positive: str, negative: str) -> str:
    """Real XMP writers store coordinates as `deg,minutes.decimal` + hemisphere."""
    kind = rnd.choice(positive + negative)
    deg = rnd.randint(0, 89 if kind in positive else 179)
    minutes = rnd.uniform(0, 59.9999)
    return f"{deg},{minutes:.4f}{kind}"


def _randomize_xmp_gps(body: bytes, rnd: random.Random) -> bytes:
    """Randomise GPS the same way `_randomize_gps` does for EXIF.

    Without this the XMP copy keeps the donor's coordinates while EXIF shows
    different ones, and `verify` rightly calls that a contradiction.
    """
    for tag, pos, neg in ((b"GPSLatitude", "N", "S"), (b"GPSLongitude", "E", "W")):
        value = _xmp_coord(rnd, pos, neg).encode()
        body = re.sub(rb"(" + tag + rb'=")[^"]*(")',
                      rb"\g<1>" + value + rb"\g<2>", body)
        body = re.sub(rb"(<exif:" + tag + rb">)[^<]*(</exif:" + tag + rb">)",
                      rb"\g<1>" + value + rb"\g<2>", body)
    return body


def _scale_subject_area(blob, native_w: Optional[int], native_h: Optional[int],
                        w: int, h: int) -> None:
    sa = blob.read_ushort_list(0x9214)
    dw = native_w or blob.read_uint(0xA002)
    dh = native_h or blob.read_uint(0xA003)
    if not sa or len(sa) != 4 or not dw or not dh:
        return
    sx, sy = w / dw, h / dh
    blob.set_ushort_list(0x9214, [
        max(0, min(w, round(sa[0] * sx))), max(0, min(h, round(sa[1] * sy))),
        max(1, round(sa[2] * sx)), max(1, round(sa[3] * sy)),
    ])


# --------------------------------------------------------------------------- #
# dress
# --------------------------------------------------------------------------- #
def _rand_dt(rnd: random.Random, days_back: int = 900) -> dt.datetime:
    return dt.datetime.now() - dt.timedelta(seconds=rnd.randint(0, days_back * 86400))


def dress_jpeg(jpeg: bytes, row: dict, pool: Pool, rnd: random.Random, *,
               thumb: str = "regen", thumb_source=None, shift_dates: bool = True,
               gps: str = "drop", perturb_makernote: bool = True,
               perturb_exposure: bool = True, scrub_ids: bool = True,
               ) -> tuple[bytes, dict]:
    exif_seg = pool.load_blob(row, "exif_path")
    if not exif_seg:
        raise LookupError(f"donor {row.get('id')!r} has no EXIF blob")
    w, h = _jpeg_size(jpeg)
    stamp = _rand_dt(rnd) if shift_dates else None
    xmp = pool.load_blob(row, "xmp_path")
    icc = pool.load_blob(row, "icc_path")

    shared_serial = None
    ids: dict = {}
    if scrub_ids:
        try:
            old = SAN.primary_serial(E.ExifBlob.from_app1(exif_seg[4:]))
            if old:
                shared_serial = SAN.make_serial_like(old, rnd)
        except Exception:
            shared_serial = None
        ids = ID.discover(exif_seg, xmp, icc)

    segments = [exif_seg]
    if xmp:
        patched = _patch_xmp(xmp, stamp, w, h, rnd, serial=shared_serial, scrub=scrub_ids, gps=gps)
        if patched:
            segments.append(patched)
    if icc:
        segments.append(icc)

    out = J.build(jpeg, segments, keep_icc=True, drop_c2pa=True)

    seg = J.find_exif_segment(out)
    blob = E.ExifBlob.from_app1(seg.payload)
    changes = _patch_blob(blob, row, rnd, w, h, stamp, gps, thumb, thumb_source,
                          perturb_makernote, perturb_exposure, scrub_ids,
                          ids, shared_serial)

    new_exif = b"\xff\xe1" + (len(blob.buf) + 2).to_bytes(2, "big") + blob.to_bytes()
    return _replace_app1(out, new_exif), {"changes": changes, "donor": row.get("id")}


def _patch_blob(blob, row, rnd, w, h, stamp, gps, thumb, thumb_source,
                perturb_makernote, perturb_exposure, scrub_ids,
                ids, shared_serial) -> list[str]:
    """Apply every per-image correction to an EXIF blob, in place."""
    changes: list[str] = []

    blob.set_uint(0xA002, w)
    blob.set_uint(0xA003, h)
    blob.set_uint(0x0100, w)
    blob.set_uint(0x0101, h)
    blob.set_uint(0x0112, 1)
    _scale_subject_area(blob, row.get("native_w"), row.get("native_h"), w, h)
    changes.append(f"size={w}x{h}")

    if stamp is not None:
        s = stamp.strftime("%Y:%m:%d %H:%M:%S")
        for tag in (0x0132, 0x9003, 0x9004):
            blob.set_ascii(tag, s)
        sub = f"{rnd.randint(0, 999):03d}"
        for tag in (0x9290, 0x9291, 0x9292):
            blob.set_ascii(tag, sub)
        changes.append(f"dates={s}.{sub}")

    if gps == "drop":
        if blob.empty_subifd("GPSIFD"):
            changes.append("gps=emptied")
    else:
        if gps == "random":
            _randomize_gps(blob, rnd, stamp)
            changes.append("gps=random")
        if stamp is not None and blob.find(0x001D) is not None:
            blob.set_ascii(0x001D, stamp.strftime("%Y:%m:%d"))

    if perturb_exposure:
        changes += X.perturb_exposure(blob, rnd)
    if perturb_makernote:
        changes += MN.perturb(blob, rnd)

    if scrub_ids:
        changes += SAN.apply(blob, rnd, ids, shared_serial)

    # ImageUniqueID is ASCII of any length; randomize digits/letters in place
    uid = blob.read_ascii(0xA420)
    if uid:
        repl = SAN.make_serial_like(uid, rnd)
        if not repl or len(repl) != len(uid):
            repl = "".join(rnd.choice("0123456789ABCDEF") for _ in uid)
        if blob.set_ascii(0xA420, repl):
            changes.append("ImageUniqueID")

    blob.randomize_uuids(rnd)

    if thumb == "keep":
        changes.append("thumb=donor")
    elif thumb == "regen" and thumb_source is not None and blob.has_thumbnail():
        if TH.regenerate(blob, thumb_source, rnd):
            changes.append("thumb=regenerated")
        else:
            blob.truncate_after_dropping_thumbnail()
            changes.append("thumb=dropped(fallback)")
    else:
        if blob.truncate_after_dropping_thumbnail():
            changes.append("thumb=dropped")
    return changes


def run_file(src: Path, dst: Path, pool: Pool, *, device: Optional[str] = None,
             donor_id: Optional[str] = None, fmt: Optional[str] = None,
             quality: int = 95, thumb: str = "regen", seed: Optional[int] = None,
             shift_dates: bool = True, gps: str = "drop",
             perturb_makernote: bool = True, perturb_exposure: bool = True,
             scrub_ids: bool = True, mark_used: bool = True) -> dict:
    rnd = random.Random(seed)
    row = pool.pick(device=device, donor_id=donor_id, rnd=rnd)
    out_fmt = (fmt or "JPEG").upper()

    if out_fmt == "PNG":
        passthrough = _png_passthrough(src)
        if passthrough is not None:
            data, width, height = passthrough
            img = None
        else:
            img = _open_image(src)
            data = clean_bytes(img, "PNG")
            width, height = img.width, img.height
        exif_seg = pool.load_blob(row, "exif_path") or b""
        payload = exif_seg[4:] if exif_seg[:2] == b"\xff\xe1" else b""
        tiff = payload[6:] if payload[:6] == b"Exif\x00\x00" else payload
        stamp = _rand_dt(rnd) if shift_dates else None
        shared_serial = None
        ids: dict = {}
        if scrub_ids:
            try:
                old = SAN.primary_serial(E.ExifBlob.from_app1(exif_seg[4:]))
                if old:
                    shared_serial = SAN.make_serial_like(old, rnd)
            except Exception:
                shared_serial = None
            ids = ID.discover(exif_seg, pool.load_blob(row, "xmp_path"),
                              pool.load_blob(row, "icc_path"))
        blob = E.ExifBlob.from_app1(tiff)
        changes = _patch_blob(blob, row, rnd, width, height, stamp, gps,
                              "drop", None, perturb_makernote, perturb_exposure,
                              scrub_ids, ids, shared_serial)
        data = P.inject(data, exif_block=blob.to_bytes())
        meta = {"changes": ["png:eXIf injected"] + changes}
    else:
        img = _open_image(src)
        width, height = img.width, img.height
        data = clean_bytes(img, "JPEG", quality, subsampling=2)
        data, meta = dress_jpeg(data, row, pool, rnd, thumb=thumb, thumb_source=img,
                                shift_dates=shift_dates, gps=gps,
                                perturb_makernote=perturb_makernote,
                                perturb_exposure=perturb_exposure,
                                scrub_ids=scrub_ids)

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    _touch_from_exif(dst)
    if mark_used:
        pool.mark_used(row["id"])

    return {"output": str(dst), "mode": "run", "format": out_fmt,
            "size": [width, height], "bytes": len(data),
            "donor": row["id"], "donor_make": row.get("make"),
            "donor_model": row.get("model"), "donor_software": row.get("software"),
            "changes": meta.get("changes", [])}


def batch(src_dir: Path, dst_dir: Path, pool: Pool, **kw) -> dict:
    results = []
    base_seed = kw.pop("seed", None)
    for index, p in enumerate(sorted(Path(src_dir).iterdir())):
        if p.suffix.lower() not in IMAGE_EXT:
            continue
        fmt = kw.get("fmt")
        ext = ".png" if (fmt or "").upper() == "PNG" else ".jpg"
        target = Path(dst_dir) / (p.stem + ext)
        # a shared seed must not produce identical dates/IDs across files
        per_file = None if base_seed is None else base_seed + index
        r = run_file(p, target, pool, seed=per_file, **kw)
        results.append(r)
    return {"processed": len(results), "results": results}


def _touch_from_exif(path: Path) -> None:
    try:
        with Image.open(path) as im:
            exif = im.getexif()
        raw = exif.get(36867) or exif.get(306)
        if raw:
            ts = dt.datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S").timestamp()
            os.utime(path, (ts, ts))
    except Exception:
        pass
