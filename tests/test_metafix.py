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


if __name__ == "__main__":
    unittest.main(verbosity=2)
