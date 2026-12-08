"""
Local-directory donor provider.

Handles three file kinds, so an existing blob bank imports directly:

  * whole photos          (.jpg/.jpeg/.jpe/.png/.tif/.tiff)
  * raw APP1 segments     (.exif, optionally with sibling .xmp/.icc)
  * bare TIFF/EXIF        (any other file whose first bytes are II/MM)
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Iterable, Optional

from ..ingest import from_any, from_segments
from ..pool import Pool

try:
    from ..identifiers import validate_segments
except Exception:  # pragma: no cover
    validate_segments = None

PHOTO_EXT = {".jpg", ".jpeg", ".jpe", ".png", ".tif", ".tiff"}


def iter_candidate_files(root: Path, recursive: bool = True) -> Iterable[Path]:
    walker = root.rglob("*") if recursive else root.glob("*")
    for p in sorted(walker):
        if not p.is_file():
            continue
        suffix = p.suffix.lower()
        # `.xmp` is a sidecar for a sibling `.exif`, not a donor on its own
        if suffix in PHOTO_EXT or suffix == ".exif":
            yield p


def harvest_dir(root: str | Path, pool: Pool, allow_edited: bool = False,
                allow_contaminated: bool = False, strict_validate: bool = False,
                dedup: str = "struct", keep_per_template: int = 3,
                recursive: bool = True, on_file=None) -> Counter:
    root = Path(root)
    stats: Counter = Counter()
    for path in iter_candidate_files(root, recursive):
        try:
            data = path.read_bytes()
        except OSError:
            stats["unreadable"] += 1
            continue
        if path.suffix.lower() == ".exif":
            xmp = path.with_suffix(".xmp")
            icc = path.with_suffix(".icc")
            donor = from_segments(
                data,
                xmp.read_bytes() if xmp.exists() else None,
                icc.read_bytes() if icc.exists() else None,
                source=str(path), allow_edited=allow_edited,
            )
        else:
            donor = from_any(data, source=str(path), allow_edited=allow_edited)
        if donor is not None and not allow_contaminated:
            issues = list(donor.quality)
            # Real camera files routinely fail `exiftool -validate`: Samsung writes
            # ExifIFD out of order, Pixel stores an invalid GPSProcessingMethod.
            # Treating that as contamination would keep only synthetic files, so
            # validator findings are opt-in via --strict-validate.
            if strict_validate and validate_segments is not None:
                issues += validate_segments(donor.exif_seg, donor.xmp_seg, donor.icc_seg)
            if issues:
                stats["contaminated"] += 1
                if on_file:
                    on_file("contaminated", "; ".join(issues), path)
                continue
        status, did = (pool.add(donor, dedup=dedup, keep_per_template=keep_per_template)
                       if donor else ("invalid", None))
        stats[status] += 1
        if on_file:
            on_file(status, did, path)
    return stats
