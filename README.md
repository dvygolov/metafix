# metafix

Byte-faithful metadata cleaning and camera-donor re-dressing for JPEG and PNG.

`metafix` strips EXIF, IPTC, XMP, ICC and C2PA/Content Credentials, and — when you
ask it to — transplants the metadata of a **real photo taken by a real device** so
that the physical tag order, MakerNote, GPS sub-IFD and thumbnail structure stay
exactly as the camera wrote them. Nothing is re-serialised.

```console
$ metafix clean input.jpg -o clean.jpg
$ metafix run   input.png -o out.jpg --device "Apple/iPhone 15 Pro" --gps random
$ metafix verify out.jpg --require-exif
```

> [!IMPORTANT]
> `metafix` touches **metadata only**. The invisible SynthID pixel watermark, sensor
> noise and JPEG quantization are out of scope and are not, and cannot be, removed
> here. Do not describe an image as "clean" just because its EXIF is gone.

## Install

```bash
pipx install git+https://github.com/dvygolov/metafix.git
metafix doctor
```

From a local checkout use `pipx install .` instead.

`exiftool` is optional but recommended; `metafix verify` uses it for the full
check set and falls back to the pure-Python engine if it is missing.

```bash
sudo apt-get install -y libimage-exiftool-perl   # Debian/Ubuntu
brew install exiftool                            # macOS
```

## Why the bytes and not `exiftool -tagsFromFile`

Re-serialising EXIF loses what makes a file look like a camera original:

| | `exiftool -tagsFromFile` | `metafix` splice |
|---|---|---|
| physical IFD tag order | rewritten to ExifTool's tables | identical to the donor |
| MakerNote | re-parsed, sometimes corrupted | copied byte-for-byte |
| IFD1 thumbnail pointers | dropped (block shrinks) | preserved or cleanly unlinked |
| GPS sub-IFD | re-serialised | copied as-is |
| tool fingerprint | `XMPToolkit: Image::ExifTool` | none |

The APP1 EXIF segment is self-contained (internal offsets are relative to its own
TIFF header), so the whole block moves safely. `metafix` then patches, **in place
and at the same byte length**:

```
ExifImageWidth/Height, IFD0 ImageWidth/Length, Orientation
ModifyDate, DateTimeOriginal, CreateDate, SubSecTime*
ImageUniqueID, every UUID in EXIF and XMP
SubjectArea (rescaled from the donor's pixel space)
GPS: drop (default, by emptying the IFD) | keep | random, dates aligned
XMP: DateCreated/CreateDate/ModifyDate, RegionAppliedToDimensions, stDim:w/h
Apple MakerNote: RunTime, AccelerationVector, AETarget/AEAverage
Exposure: EV-preserving jitter of ExposureTime + ISO, ShutterSpeedValue kept in sync
Identifiers: serial / owner-name fields scrubbed (see below)
IFD1 thumbnail: regenerated from the output image (see below)
```

### Identifier scrubbing

A donor's MakerNote can carry the donor's real camera serial and owner name, and we
copy MakerNotes byte-for-byte on purpose. Left alone, every output would claim a
specific third party's camera. `metafix` neutralises identifying fields in three
length-preserving layers (no offset ever moves):

1. standard EXIF identity tags (`Artist`, `Copyright`, `CameraOwnerName`,
   `BodySerialNumber`, `LensSerialNumber`) - owner/artist/copyright are blanked;
2. per-brand MakerNote tables where the format is verified (Canon: `SerialNumber` is
   a binary uint32, `OwnerName` a 32-byte ASCII field);
3. exiftool-discovered values, replaced by exact ASCII match inside the blob, which
   covers brands we cannot parse (e.g. Motorola's ASCII serial).

Replacement serials keep the original length and character classes (`NX0A3S0075` ->
`EA2S7N1824`). XMP serial/owner fields are scrubbed too. Opt out with `--keep-serial`.

```bash
metafix doctor   # shows what scrubbing is available in this environment
```

### IFD1 thumbnail

A real camera stores a small JPEG preview of the main image inside IFD1. Transplant
it unchanged and the preview shows the *donor's* photo — the loudest tell in the
file (`exiftool -b -ThumbnailImage out.jpg > p.jpg`). `metafix` truncates the old
thumbnail and appends a freshly encoded one at the donor's thumbnail size, updating
only `0x0201`/`0x0202`. Nothing before it moves, so every offset (including the
MakerNote's internal ones) stays valid — no TIFF rebuild needed.

```bash
metafix run in.jpg -o out.jpg --device "Apple/iPhone 15 Pro"   # regenerate (default)
metafix run in.jpg -o out.jpg --device "Apple/iPhone 15 Pro" --drop-thumb
metafix run in.jpg -o out.jpg --device "Apple/iPhone 15 Pro" --keep-thumb  # debug only
```

`metafix verify` decodes the thumbnail and compares a 6×6 colour grid against the
main image, so a leftover donor preview is caught automatically.

## Donors are local, always

`metafix` ships **no donor metadata**. Donor blobs contain another photographer's
GPS, thumbnail and identifiers, so they live only on your machine, in a SQLite pool
at `~/.local/share/metafix/pool.sqlite` (override with `--pool`). A published pool
would also be a public template dictionary: every install would produce the same
MakerNote bytes. Harvest your own instead.

```bash
# your photo archive
metafix harvest --dir ~/Pictures/camera

# or an existing bank of raw APP1 segments (with sibling .xmp/.icc)
metafix harvest --dir ./donors/blobs

metafix pool stats
metafix pool list --json
```

Ingest accepts whole photos (`.jpg/.png/.tif/.tiff`), raw `.exif` APP1 segments, and
bare TIFF/EXIF payloads. Files whose `Software` names an editor (Photoshop,
Lightroom, Photoscape, Snapseed…) are skipped by default — `--allow-edited` keeps
them.

### The pool rotates

Reusing one donor across a set is a clustering fingerprint, so `pick()` always
prefers the least-used donor (LRU), and `batch` marks each use.

```bash
metafix pool stats
# { "total": 34, "templates": 32, "used": 0, ... }
```

Dedup is by **structural fingerprint** (tag order + MakerNote prefix), not file
hash, so the pool does not fill with forty near-identical copies of one phone.
`--dedup exact|struct|off` and `--keep-per-template N` control it.

## Device catalog

`src/metafix/data/catalog.json` lists the top phones of the last ~5 years with
their EXIF Make/Model/Software/Lens strings. It is a target list, not metadata —
the real fingerprint always comes from a harvested photo.

```bash
metafix catalog            # coverage against your pool
metafix catalog --missing
```

## Verify

```bash
metafix verify out.jpg --donor <id> --require-exif
```

Checks: no C2PA/JUMBF, no `DigitalSourceType=trainedAlgorithmicMedia`, no
editor/generator signatures, donor Make/Model match, EXIF size == real size,
IFD0/ExifIFD order == donor, MakerNote parity, EXIF date == XMP date,
`RegionAppliedToDimensions` == real size, dates not in the future. Non-zero exit
on failure — safe in CI.

## Commands

```
metafix clean  IN -o OUT [--format JPEG|PNG|WEBP] [--quality N]
metafix run    IN -o OUT [--device "Make/Model" | --donor ID]
                        [--gps drop|keep|random] [--keep-thumb|--drop-thumb]
                        [--keep-serial] [--no-shift-dates]
                        [--no-makernote-perturb] [--no-exposure-perturb] [--seed N]
metafix batch  INDIR -o OUTDIR ...
metafix harvest --dir DIR [--dedup struct|exact|off] [--keep-per-template N]
metafix pool   list|stats|remove [VALUE]
metafix catalog [--missing]
metafix verify IMAGES... [--donor ID] [--require-exif] [--json]
metafix doctor
```

All commands accept `--pool PATH` to point at a different pool.

## Scope and honesty

- **Metadata stripping is legitimate** (privacy, GDPR, cleanup). Stripping your own
  files is normal and expected.
- **Impersonating a device or a location is deception.** Use it only where you own
  the image and where the platform terms and the law allow it. The operator carries
  the risk.
- This project does **not** remove SynthID, does not defeat pixel forensics, and
  cannot stop a platform from re-labelling content on its side.

## Development

```bash
pip install -e '.[dev]'
python -m unittest discover -s tests -v      # tests build donor fixtures with exiftool
```

Tests build their own donor metadata with exiftool, so no third-party blobs are
committed.

## Layout

```
src/metafix/
  jpeg_segments.py   JPEG APPn/COM parse, strip, splice
  exif_tiff.py       TIFF IFD reader + in-place patcher
  makernote.py       Apple MakerNote perturbation
  exposure.py        EV-preserving exposure jitter
  png_chunks.py      PNG chunk strip / eXIf injection
  ingest.py          bytes -> donor record (jpg, .exif, bare TIFF, PNG)
  pool.py            SQLite donor pool, LRU, structural dedup
  providers/         localdir (public build ships no network provider)
  dressing.py        clean + dress core
  verify.py          nine checks
  catalog.py         device catalog coverage
  cli.py             command line
  data/catalog.json  device fingerprints (no blobs)
```

## Roadmap

- optional network providers as out-of-tree plugins (Flickr/Commons), never bundled.
- per-shot MakerNote perturbation for non-Apple brands (only where the format is understood).
- pick a license before publishing.
