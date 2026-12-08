"""End-to-end tests. Standard-library unittest, no extra dependencies.

Donor fixtures are built at test time with exiftool, so the repository never
ships a real person's metadata. Tests that need exiftool skip when it is absent.
"""

from __future__ import annotations

import io
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PIL import Image  # noqa: E402

from metafix import exif_tiff as E  # noqa: E402
from metafix import jpeg_segments as J  # noqa: E402
from metafix import png_chunks as P  # noqa: E402
from metafix.dressing import clean_file, run_file  # noqa: E402
from metafix.pool import Pool  # noqa: E402
from metafix.verify import check  # noqa: E402

HAS_EXIFTOOL = shutil.which("exiftool") is not None
needs_exiftool = unittest.skipUnless(HAS_EXIFTOOL, "exiftool not installed")


def make_target(path: Path, size=(1280, 960)) -> Path:
    Image.new("RGB", size, (20, 80, 140)).save(path, quality=92)
    return path


def make_donor_jpeg(path: Path, make="Apple", model="iPhone 15 Pro",
                    software="17.5.1", iso=64, shutter="1/120") -> Path:
    Image.new("RGB", (4032, 3024), (120, 140, 160)).save(path, quality=90)
    subprocess.run(
        ["exiftool", "-overwrite_original",
         f"-Make={make}", f"-Model={model}", f"-Software={software}",
         "-ExposureTime=" + shutter, "-FNumber=1.78", f"-ISO={iso}",
         "-ShutterSpeedValue=6.906891",
         "-FocalLength=6.765", "-ExifImageWidth=4032", "-ExifImageHeight=3024",
         "-DateTimeOriginal=2024:06:12 14:33:21", str(path)],
        check=True, capture_output=True,
    )
    return path


def make_donor_with_thumb(path: Path, thumb_color=(10, 220, 10)) -> Path:
    Image.new("RGB", (4032, 3024), (120, 140, 160)).save(path, quality=90)
    thumb = path.with_suffix(".thumb.jpg")
    Image.new("RGB", (160, 120), thumb_color).save(thumb, quality=80)
    subprocess.run(
        ["exiftool", "-overwrite_original",
         "-Make=Apple", "-Model=iPhone 15 Pro", "-Software=17.5.1",
         "-ExposureTime=1/120", "-FNumber=1.78", "-ISO=64",
         "-ShutterSpeedValue=6.906891",
         "-ExifImageWidth=4032", "-ExifImageHeight=3024",
         "-DateTimeOriginal=2024:06:12 14:33:21",
         "-ThumbnailImage<=" + str(thumb), str(path)],
        check=True, capture_output=True,
    )
    return path


def make_donor_with_ids(path: Path) -> Path:
    Image.new("RGB", (4032, 3024), (120, 140, 160)).save(path, quality=90)
    subprocess.run(
        ["exiftool", "-overwrite_original",
         "-Make=Canon", "-Model=Canon EOS R5", "-Software=1.0.0",
         "-SerialNumber=0560018150", "-LensSerialNumber=0000123456",
         "-Artist=John Doe", "-Copyright=ACME Studio", "-OwnerName=Jane Roe",
         "-ExposureTime=1/200", "-FNumber=4.0", "-ISO=100",
         "-ShutterSpeedValue=7.643856",
         "-ExifImageWidth=4032", "-ExifImageHeight=3024",
         "-DateTimeOriginal=2024:06:12 14:33:21", str(path)],
        check=True, capture_output=True,
    )
    return path


def exif_value(path: Path, tag: str) -> str:
    return subprocess.run(["exiftool", "-s3", f"-{tag}", str(path)],
                          capture_output=True, text=True).stdout.strip()


def make_donor_with_history(path: Path) -> tuple:
    """Donor whose XMP carries an editor history block, like a re-saved camera file."""
    Image.new("RGB", (4032, 3024), (120, 140, 160)).save(path, quality=90)
    envelope = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" '
        'xmlns:xmpMM="http://ns.adobe.com/xap/1.0/mm/" '
        'xmlns:stEvt="http://ns.adobe.com/xap/1.0/sType/ResourceEvent#" '
        'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">'
        '<xmpMM:History><rdf:Seq>'
        '<rdf:li stEvt:action="saved" stEvt:when="2024-01-01T00:00:00Z" '
        'stEvt:softwareAgent="Adobe Photoshop Camera Raw 8.6"/>'
        '</rdf:Seq></xmpMM:History>'
        '<Iptc4xmpExt:DigitalSourceType>'
        'http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia'
        '</Iptc4xmpExt:DigitalSourceType>'
        '</rdf:Description></rdf:RDF></x:xmpmeta>'
    ).encode("utf-8")
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + envelope
    seg = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
    subprocess.run(
        ["exiftool", "-overwrite_original",
         "-Make=Apple", "-Model=iPhone 6 Plus", "-Software=8.1",
         "-ExposureTime=1/120", "-FNumber=2.2", "-ISO=32",
         "-ShutterSpeedValue=6.906891",
         "-ExifImageWidth=4032", "-ExifImageHeight=3024",
         "-DateTimeOriginal=2024:06:12 14:33:21", str(path)],
        check=True, capture_output=True,
    )
    return path, seg


def fake_fbmd_iptc_segment() -> bytes:
    """IPTC/Photoshop APP13 carrying Facebook's FBMD download marker."""
    iptc = (b"\x1c\x02\x28" + (0x0028).to_bytes(2, "big") +
            b"FBMD0a000aba030000287f000002e10000d1f00000")
    payload = b"Photoshop 3.0\x00" + b"8BIM\x04\x04\x00\x00" + len(iptc).to_bytes(4, "big") + iptc
    return b"\xff\xed" + (len(payload) + 2).to_bytes(2, "big") + payload


def fake_c2pa_segment() -> bytes:
    payload = b"\x00\x00\x00\x18jumd" + b"c2pa" + b"\x00" * 32
    return b"\xff\xeb" + (len(payload) + 2).to_bytes(2, "big") + payload


class TestJpegSegments(unittest.TestCase):
    def test_classify_and_strip(self):
        with tempfile.TemporaryDirectory() as td:
            jpg = make_target(Path(td) / "t.jpg").read_bytes()
            with_c2pa = jpg[:2] + fake_c2pa_segment() + jpg[2:]
            self.assertTrue(any(J.is_c2pa(s.payload) for s in J.parse(with_c2pa)))
            clean = J.strip(with_c2pa)
            self.assertTrue(all(not s.is_app for s in J.parse(clean)))
            self.assertEqual(clean[-2:], b"\xff\xd9")

    def test_parse_keeps_scan(self):
        with tempfile.TemporaryDirectory() as td:
            jpg = make_target(Path(td) / "t.jpg").read_bytes()
            sos = [s for s in J.parse(jpg) if s.marker == J.SOS]
            self.assertEqual(len(sos), 1)
            self.assertTrue(sos[0].tail)


class TestPngChunks(unittest.TestCase):
    def test_strip_and_inject(self):
        with tempfile.TemporaryDirectory() as td:
            png = Path(td) / "t.png"
            Image.new("RGB", (64, 48), (10, 20, 30)).save(png)
            raw = png.read_bytes()
            self.assertIn(b"IHDR", raw)
            self.assertNotIn(b"eXIf", [c.ctype for c in P.parse(P.strip(raw))])
            injected = P.inject(raw, exif_block=b"II*\x00\x08\x00\x00\x00\x00\x00\x00\x00")
            self.assertIn(b"eXIf", [c.ctype for c in P.parse(injected)])
            self.assertNotIn(b"eXIf", [c.ctype for c in P.parse(P.strip(injected))])


@needs_exiftool
class TestPool(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.pool = Pool(str(Path(self.td.name) / "pool.sqlite"))

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def _add(self, name, model, software):
        p = make_donor_jpeg(Path(self.td.name) / f"{name}.jpg", model=model, software=software)
        status, did = self.pool.add_bytes(p.read_bytes(), source=str(p))
        self.assertEqual(status, "added")
        return did

    def test_lru_rotation(self):
        self._add("a", "iPhone 15 Pro", "17.0")
        self._add("b", "iPhone 15 Pro", "17.5.1")
        seen = []
        for _ in range(2):
            row = self.pool.pick(device="Apple/iPhone 15 Pro")
            seen.append(row["id"])
            self.pool.mark_used(row["id"])
        self.assertEqual(len(set(seen)), 2, "pool should rotate through unused donors")
        row = self.pool.pick(device="Apple/iPhone 15 Pro")
        self.assertGreaterEqual(row["uses"], 1)

    def test_exact_dedup(self):
        p = make_donor_jpeg(Path(self.td.name) / "d.jpg")
        data = p.read_bytes()
        self.assertEqual(self.pool.add_bytes(data)[0], "added")
        self.assertEqual(self.pool.add_bytes(data)[0], "dup")


@needs_exiftool
class TestDressing(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        donor = make_donor_jpeg(self.tmp / "donor.jpg")
        from metafix.ingest import from_any
        self.donor = from_any(donor.read_bytes(), source=str(donor))
        self.pool.add(self.donor)
        self.target = make_target(self.tmp / "target.jpg")

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def test_dims_and_order_patched(self):
        out = self.tmp / "out.jpg"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro", seed=1)
        seg = J.find_exif_segment(out.read_bytes())
        blob = E.ExifBlob.from_app1(seg.payload)
        self.assertEqual(blob.read_uint(0xA002), 1280)
        self.assertEqual(blob.read_uint(0xA003), 960)
        self.assertEqual(E.describe_order(blob)["IFD0"],
                         E.describe_order(E.ExifBlob.from_app1(self.donor.exif_seg[4:]))["IFD0"])

    def test_exposure_bundle_is_consistent(self):
        out = self.tmp / "out2.jpg"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro", seed=3,
                 perturb_exposure=True)
        seg = J.find_exif_segment(out.read_bytes())
        blob = E.ExifBlob.from_app1(seg.payload)
        et = blob.read_rationals(0x829A)[0]
        t = et[0] / et[1]
        apex = -math.log2(t)
        ssv = blob.read_srationals(0x9201)[0]
        got = ssv[0] / ssv[1]
        self.assertAlmostEqual(apex, got, places=2,
                               msg="ShutterSpeedValue must match ExposureTime")

    def test_clean_has_no_metadata_segments(self):
        out = self.tmp / "clean.jpg"
        clean_file(self.target, out)
        leftovers = [J.classify(s.payload) for s in J.parse(out.read_bytes())
                     if s.is_app and J.classify(s.payload) != "other"]
        self.assertEqual(leftovers, [], "clean output must carry no EXIF/XMP/ICC/C2PA")


@needs_exiftool
class TestIdentifierScrub(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        from metafix.ingest import from_any
        donor = make_donor_with_ids(self.tmp / "donor.jpg")
        self.pool.add(from_any(donor.read_bytes()))
        self.target = make_target(self.tmp / "t.jpg", (1200, 900))

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def _run(self, name, seed):
        out = self.tmp / name
        run_file(self.target, out, self.pool, donor_id=self.pool.list()[0]["id"], seed=seed)
        return out

    def test_identifiers_are_scrubbed(self):
        out = self._run("out.jpg", 11)
        self.assertNotEqual(exif_value(out, "SerialNumber"), "0560018150")
        self.assertNotEqual(exif_value(out, "LensSerialNumber"), "0000123456")
        self.assertEqual(exif_value(out, "Artist"), "")
        self.assertEqual(exif_value(out, "Copyright"), "")
        self.assertEqual(exif_value(out, "OwnerName"), "")

    def test_serials_differ_between_outputs(self):
        a = self._run("a.jpg", 21)
        b = self._run("b.jpg", 22)
        self.assertNotEqual(exif_value(a, "SerialNumber"), exif_value(b, "SerialNumber"))

    def test_keep_serial_disables_scrub(self):
        out = self.tmp / "keep.jpg"
        run_file(self.target, out, self.pool, donor_id=self.pool.list()[0]["id"],
                 seed=31, scrub_ids=False)
        self.assertEqual(exif_value(out, "SerialNumber"), "0560018150")
        self.assertEqual(exif_value(out, "Artist"), "John Doe")


    def test_verify_flags_fbmd(self):
        jpg = make_target(self.tmp / "fb.jpg").read_bytes()
        bad = self.tmp / "fbmd.jpg"
        bad.write_bytes(jpg[:2] + fake_fbmd_iptc_segment() + jpg[2:])
        r = check(bad)
        self.assertFalse(r["ok"])
        self.assertTrue(any("FBMD" in e for e in r["errors"]), r["errors"])

    def test_clean_removes_fbmd(self):
        jpg = make_target(self.tmp / "fb2.jpg").read_bytes()
        dirty = self.tmp / "fbmd2.jpg"
        dirty.write_bytes(jpg[:2] + fake_fbmd_iptc_segment() + jpg[2:])
        out = self.tmp / "fb_clean.jpg"
        clean_file(dirty, out)
        self.assertNotIn(b"FBMD", out.read_bytes())
        self.assertTrue(check(out)["ok"])


@needs_exiftool
class TestProvenanceScrub(unittest.TestCase):
    """Donor XMP must not leak AI markers or an editor history into the output."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        _, self.xmp_seg = make_donor_with_history(self.tmp / "donor.jpg")
        from metafix.ingest import from_segments
        seg = J.find_exif_segment((self.tmp / "donor.jpg").read_bytes())
        raw_exif = b"\xff\xe1" + (len(seg.payload) + 2).to_bytes(2, "big") + seg.payload
        self.donor = from_segments(raw_exif, self.xmp_seg)

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def test_ingest_flags_contaminated_donor(self):
        joined = " | ".join(self.donor.quality)
        self.assertIn("edit history", joined)
        self.assertIn("AI digital source type", joined)

    def test_output_has_no_history_or_ai_marker(self):
        self.pool.add(self.donor)
        target = make_target(self.tmp / "t.jpg", (1200, 900))
        out = self.tmp / "out.jpg"
        run_file(target, out, self.pool, donor_id=self.pool.list()[0]["id"], seed=5)
        raw = out.read_bytes()
        self.assertNotIn(b"xmpMM:History", raw)
        self.assertNotIn(b"stEvt:softwareAgent", raw)
        self.assertNotIn(b"trainedAlgorithmicMedia", raw)

    def test_verify_rejects_leftover_markers(self):
        target = make_target(self.tmp / "v.jpg", (600, 400))
        jpg = target.read_bytes()
        bad = self.tmp / "bad.jpg"
        bad.write_bytes(jpg[:2] + self.xmp_seg + jpg[2:])
        r = check(bad)
        self.assertFalse(r["ok"])
        joined = " | ".join(r["errors"])
        self.assertIn("AI-generated", joined)
        self.assertIn("edit history", joined)


@needs_exiftool
class TestThumbnail(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        from metafix.ingest import from_any
        donor = make_donor_with_thumb(self.tmp / "donor.jpg", (10, 220, 10))
        d = from_any(donor.read_bytes())
        self.assertTrue(d.has_thumbnail, "fixture donor must carry a thumbnail")
        self.pool.add(d)
        self.target = make_target(self.tmp / "t.jpg", (1200, 900))  # main avg (20,80,140)

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def test_regenerated_matches_main(self):
        from metafix import thumbnail as TH
        out = self.tmp / "out.jpg"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro", seed=4)
        blob = E.ExifBlob.from_app1(J.find_exif_segment(out.read_bytes()).payload)
        thumb = TH.extract(blob)
        self.assertIsNotNone(thumb)
        with Image.open(io.BytesIO(thumb)) as tim:
            avg = tim.convert("RGB").resize((1, 1)).getpixel((0, 0))
        for got, want in zip(avg, (20, 80, 140)):
            self.assertLess(abs(got - want), 40, f"thumbnail color {avg} vs main (20,80,140)")
        self.assertGreater(sum(abs(a - b) for a, b in zip(avg, (10, 220, 10))), 60,
                           "thumbnail must not still be the donor's")

    def test_drop_removes_thumbnail(self):
        out = self.tmp / "drop.jpg"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro",
                 thumb="drop", seed=4)
        blob = E.ExifBlob.from_app1(J.find_exif_segment(out.read_bytes()).payload)
        self.assertFalse(blob.has_thumbnail())

    def test_keep_donor_thumb_fails_verify(self):
        out = self.tmp / "keep.jpg"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro",
                 thumb="keep", seed=4)
        row = self.pool.pick(device="Apple/iPhone 15 Pro")
        r = check(out, row, require_exif=True)
        self.assertFalse(r["ok"])
        self.assertTrue(any("thumbnail" in e for e in r["errors"]), r["errors"])


@needs_exiftool
class TestVerify(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        donor = make_donor_jpeg(self.tmp / "donor.jpg")
        from metafix.ingest import from_any
        d = from_any(donor.read_bytes())
        self.pool.add(d)
        self.donor_row = self.pool.pick(device="Apple/iPhone 15 Pro")

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def test_verify_flags_c2pa(self):
        jpg = make_target(self.tmp / "x.jpg").read_bytes()
        bad = self.tmp / "bad.jpg"
        bad.write_bytes(jpg[:2] + fake_c2pa_segment() + jpg[2:])
        r = check(bad)
        self.assertFalse(r["ok"])
        self.assertTrue(any("C2PA" in e for e in r["errors"]))

    def test_verify_dressed_ok(self):
        out = self.tmp / "out.jpg"
        run_file(make_target(self.tmp / "t.jpg"), out, self.pool,
                 device="Apple/iPhone 15 Pro", seed=2)
        r = check(out, self.donor_row, require_exif=True)
        self.assertTrue(r["ok"], r["errors"])


@needs_exiftool
class TestCleanStripsContainers(unittest.TestCase):
    """Regression: re-encoding must not inherit ICC/COM from the source."""

    def test_png_icc_removed(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            icc = b"\x00" * 128
            src = td / "in.png"
            Image.new("RGB", (64, 64), (120, 90, 60)).save(src, icc_profile=icc)
            out = td / "out.png"
            clean_file(src, out)
            chunks = [c.ctype for c in P.parse(out.read_bytes())]
            self.assertNotIn(b"iCCP", chunks)

    def test_jpeg_comment_removed(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "in.jpg"
            Image.new("RGB", (64, 64), (10, 20, 30)).save(src, quality=90)
            subprocess.run(["exiftool", "-overwrite_original",
                            "-Comment=ExifTool 12.76 Photoshop 3.0 FBMD01000a", str(src)],
                           check=True, capture_output=True)
            out = td / "out.jpg"
            clean_file(src, out)
            raw = out.read_bytes()
            for needle in (b"ExifTool", b"Photoshop 3.0", b"FBMD"):
                self.assertNotIn(needle, raw)

    def test_png_alpha_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            src = td / "a.png"
            Image.new("RGBA", (32, 32), (255, 0, 0, 128)).save(src)
            out = td / "ao.png"
            clean_file(src, out)
            with Image.open(out) as im:
                self.assertIn(im.mode, ("RGBA", "LA"))


@needs_exiftool
class TestRunRegression(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        from metafix.ingest import from_any
        donor = make_donor_jpeg(self.tmp / "donor.jpg")
        self.donor = from_any(donor.read_bytes())
        self.pool.add(self.donor)
        self.target = make_target(self.tmp / "t.jpg", (800, 600))

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def test_png_output_has_patched_exif(self):
        out = self.tmp / "out.png"
        run_file(self.target, out, self.pool, device="Apple/iPhone 15 Pro",
                 fmt="PNG", gps="drop", seed=3)
        r = check(out, self.pool.pick(device="Apple/iPhone 15 Pro"), require_exif=True)
        self.assertTrue(r["ok"], r["errors"])

    def test_batch_seed_produces_unique_metadata(self):
        from metafix.dressing import batch
        src = self.tmp / "src"
        src.mkdir()
        for n in range(3):
            Image.new("RGB", (400, 300), (n * 40, 90, 160)).save(src / f"{n}.jpg", quality=90)
        out = self.tmp / "out"
        batch(src, out, self.pool, seed=42, donor_id=self.donor.id, gps="drop")
        dates, blocks = set(), set()
        for f in sorted(out.glob("*.jpg")):
            seg = J.find_exif_segment(f.read_bytes())
            blocks.add(seg.payload)
            blob = E.ExifBlob.from_app1(seg.payload)
            dates.add(blob.read_ascii(0x9003))
        self.assertEqual(len(dates), 3, dates)
        self.assertEqual(len(blocks), 3, "EXIF blocks must differ between files")


@needs_exiftool
class TestVerifyRegression(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.pool = Pool(str(self.tmp / "pool.sqlite"))
        from metafix.ingest import from_any
        donor = make_donor_with_history(self.tmp / "d.jpg")
        self.donor_id = self.pool.add(from_any(*[donor[0].read_bytes()]))[1]
        self.target = make_target(self.tmp / "t.jpg", (600, 400))
        self.good = self.tmp / "good.jpg"
        run_file(self.target, self.good, self.pool, donor_id=self.donor_id,
                 gps="random", seed=11)

    def tearDown(self):
        self.pool.close()
        self.td.cleanup()

    def _rebuild(self, mutate_blob, name):
        raw = self.good.read_bytes()
        blob = E.ExifBlob.from_app1(J.find_exif_segment(raw).payload)
        mutate_blob(blob)
        seg = b"\xff\xe1" + (len(blob.buf) + 2).to_bytes(2, "big") + blob.to_bytes()
        parts = [raw[:2]]
        for s in J.parse(raw):
            if s.marker == J.APP1 and J.is_exif(s.payload):
                parts.append(seg)
                continue
            parts.append(raw[s.start:] if s.tail else raw[s.start:s.start + s.total_len])
        out = self.tmp / name
        out.write_bytes(b"".join(parts))
        return out

    def test_detects_future_dates(self):
        def mutate(b):
            for tag in (0x9003, 0x9004, 0x0132):
                b.set_ascii(tag, "2030:01:02 03:04:05")
        r = check(self._rebuild(mutate, "f.jpg"))
        self.assertFalse(r["ok"])
        self.assertTrue(any("future" in e for e in r["errors"]), r["errors"])

    def test_detects_software_mismatch(self):
        def mutate(b):
            b.set_ascii(0x0131, "99.9.9")
        row = self.pool.pick(donor_id=self.donor_id)
        r = check(self._rebuild(mutate, "s.jpg"), row)
        self.assertFalse(r["ok"])
        self.assertTrue(any("software mismatch" in e for e in r["errors"]), r["errors"])

    def test_broken_jpeg_fails_without_crash(self):
        bad = self.tmp / "broken.jpg"
        bad.write_bytes(b"\xff\xd8\xff\xe1\x00\x20Exif\x00\x00MM\x00*")
        r = check(bad)
        self.assertFalse(r["ok"])
        self.assertTrue(r["errors"])

    def test_unsupported_type_fails(self):
        bad = self.tmp / "x.webp"
        bad.write_bytes(b"RIFF....WEBP")
        r = check(bad)
        self.assertFalse(r["ok"])


@needs_exiftool
class TestSecondAuditFixes(unittest.TestCase):
    """Regressions found by the second audit round."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _base(self, name="b.jpg"):
        p = make_target(self.tmp / name)
        subprocess.run(
            ["exiftool", "-overwrite_original", "-Make=Apple", "-Model=iPhone 15 Pro",
             "-Software=17.5.1", "-DateTimeOriginal=2024:06:12 14:33:21", str(p)],
            check=True, capture_output=True)
        return p

    def test_xmp_creator_list_is_flagged(self):
        p = self._base()
        subprocess.run(["exiftool", "-overwrite_original",
                        "-XMP-dc:Creator=Midjourney", str(p)],
                       check=True, capture_output=True)
        r = check(p)
        self.assertFalse(r["ok"], r["errors"])
        self.assertTrue(any("Midjourney" in e for e in r["errors"]), r["errors"])

    def test_xmp_create_and_modify_in_future_flagged(self):
        for index, tag in enumerate(("XMP-xmp:CreateDate", "XMP-xmp:ModifyDate")):
            p = self._base(f"d{index}.jpg")
            subprocess.run(["exiftool", "-overwrite_original",
                            f"-{tag}=2035:01:02 03:04:05", str(p)],
                           check=True, capture_output=True)
            r = check(p)
            self.assertFalse(r["ok"], (tag, r["errors"]))
            self.assertTrue(any("future" in e for e in r["errors"]), (tag, r["errors"]))

    def test_jpeg_without_eoi_is_flagged(self):
        p = self._base()
        raw = p.read_bytes()
        self.assertEqual(raw[-2:], b"\xff\xd9")
        p.write_bytes(raw[:-2])
        r = check(p)
        self.assertFalse(r["ok"], r["errors"])
        self.assertTrue(any("EOI" in e or "truncated" in e for e in r["errors"]), r["errors"])

    def test_ifd0_count_bomb_is_flagged(self):
        p = self._base()
        raw = bytearray(p.read_bytes())
        seg = J.find_exif_segment(bytes(raw))
        tiff = seg.start + 4 + 6
        endian = "<" if raw[tiff:tiff + 2] == b"II" else ">"
        off = struct.unpack(endian + "I", bytes(raw[tiff + 4:tiff + 8]))[0]
        base = tiff + off
        raw[base:base + 2] = b"\xff\xff"
        p.write_bytes(bytes(raw))
        r = check(p)
        self.assertFalse(r["ok"], r["errors"])

    def test_png_clean_keeps_pixels_byte_identical(self):
        src = self.tmp / "p.png"
        Image.new("RGB", (80, 60), (10, 20, 30)).save(src)
        out = self.tmp / "o.png"
        clean_file(src, out, "PNG")
        before = [c.data for c in P.parse(src.read_bytes()) if c.ctype == b"IDAT"]
        after = [c.data for c in P.parse(out.read_bytes()) if c.ctype == b"IDAT"]
        self.assertEqual(before, after)
        self.assertFalse([c for c in P.parse(out.read_bytes()) if c.ctype == b"eXIf"])

    def test_padded_make_is_trimmed_and_pickable(self):
        p = self.tmp / "s.jpg"
        make_donor_jpeg(p, make="SAMSUNG            ", model="GT-I9000")
        from metafix.ingest import from_any
        pool = Pool(str(self.tmp / "p.sqlite"))
        try:
            pool.add(from_any(p.read_bytes()))
            row = pool.pick(device="SAMSUNG/GT-I9000")
            self.assertEqual(row["model"], "GT-I9000")
        finally:
            pool.close()

    def test_xmp_creatortool_editor_is_rejected(self):
        p = self.tmp / "c.jpg"
        Image.new("RGB", (400, 300), (1, 2, 3)).save(p)
        subprocess.run(
            ["exiftool", "-overwrite_original",
             "-XMP-xmp:CreatorTool=Adobe Photoshop 25.0 (Windows)",
             "-Make=Apple", "-Model=iPhone 15 Pro", "-Software=17.5.1", str(p)],
            check=True, capture_output=True)
        from metafix.ingest import from_any
        self.assertIsNone(from_any(p.read_bytes()))

    # -- third batch: dress-round findings --------------------------------

    def _donor(self, extra, name="dn.jpg"):
        p = self.tmp / name
        Image.new("RGB", (800, 600), (90, 110, 130)).save(p, quality=90)
        subprocess.run(["exiftool", "-overwrite_original",
                        "-Make=Apple", "-Model=iPhone 15 Pro", "-Software=17.5.1",
                        "-DateTimeOriginal=2024:06:12 14:33:21", *extra, str(p)],
                       check=True, capture_output=True)
        return p

    def _run(self, donor, name="out.jpg", **kw):
        from metafix.ingest import from_any
        pool = Pool(str(self.tmp / f"{name}.sqlite"))
        try:
            pool.add(from_any(donor.read_bytes()))
            out = self.tmp / name
            run_file(make_target(self.tmp / f"t{name}.jpg"), out, pool, seed=3, **kw)
            return out
        finally:
            pool.close()

    def _xmp_payload(self, path: Path) -> bytes:
        return b"".join(s.payload for s in J.parse(path.read_bytes())
                        if s.marker == J.APP1 and J.is_xmp(s.payload))

    def test_one_char_image_unique_id_survives(self):
        out = self._run(self._donor(["-ImageUniqueID=h"]))
        uid = exif_value(out, "ImageUniqueID")
        self.assertEqual(len(uid), 1, uid)
        self.assertNotEqual(uid, "h")

    def test_xmp_gps_follows_random_mode(self):
        donor = self._donor(["-GPSLatitude=38.5", "-GPSLongitude=-77.0",
                             "-XMP:GPSLatitude=38,30.0N", "-XMP:GPSLongitude=77,0.0W"])
        out = self._run(donor, "gps.jpg", gps="random")
        xmp = self._xmp_payload(out)
        self.assertNotIn(b"38,30", xmp)
        self.assertNotIn(b"77,0.0", xmp)

    def test_xmptk_is_not_exiftool(self):
        out = self._run(self._donor([]))
        self.assertNotIn(b"Image::ExifTool", self._xmp_payload(out))

    def test_subsec_time_is_patched(self):
        out = self._run(self._donor(["-SubSecTime=123", "-SubSecTimeOriginal=123",
                                     "-SubSecTimeDigitized=123"]))
        self.assertNotEqual(exif_value(out, "SubSecTime"), "123")
        self.assertNotEqual(exif_value(out, "SubSecTimeOriginal"), "123")


if __name__ == "__main__":
    unittest.main(verbosity=2)
