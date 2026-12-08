"""metafix CLI."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from . import catalog as cat
from . import verify as ver
from .dressing import batch, clean_file, run_file
from .pool import Pool
from .providers import harvest_dir


def _print(obj, as_json: bool = False) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _add_common(p):
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--format", default=None, help="JPEG | PNG | WEBP")
    p.add_argument("--quality", type=int, default=95)
    p.add_argument("--pool", default=None, help="pool.sqlite path")
    p.add_argument("--json", action="store_true")


def _add_dress(p):
    p.add_argument("--device", default=None, help='e.g. "Apple/iPhone 15 Pro"')
    p.add_argument("--donor", default=None, help="exact donor id")
    p.add_argument("--gps", choices=["drop", "keep", "random"], default="drop")
    p.add_argument("--keep-thumb", action="store_true",
                   help="keep the donor's thumbnail as-is (debug only)")
    p.add_argument("--drop-thumb", action="store_true",
                   help="remove the thumbnail instead of regenerating it")
    p.add_argument("--keep-serial", action="store_true",
                   help="do not scrub the donor's serial / owner identifiers")
    p.add_argument("--no-shift-dates", action="store_true")
    p.add_argument("--no-makernote-perturb", action="store_true")
    p.add_argument("--no-exposure-perturb", action="store_true")
    p.add_argument("--seed", type=int, default=None)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="metafix",
                                 description="Byte-faithful image metadata cleaning and dressing")
    ap.add_argument("--version", action="version", version=f"metafix {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("clean", help="strip all metadata")
    c.add_argument("input")
    _add_common(c)

    r = sub.add_parser("run", aliases=["spoof"], help="clean + dress with a donor")
    r.add_argument("input")
    _add_common(r)
    _add_dress(r)

    b = sub.add_parser("batch", help="process a directory (uses pool rotation)")
    b.add_argument("input")
    _add_common(b)
    _add_dress(b)

    h = sub.add_parser("harvest", help="add donors from a local directory")
    h.add_argument("--dir", required=True, help="photos, raw .exif segments, or both")
    h.add_argument("--pool", default=None)
    h.add_argument("--allow-edited", action="store_true",
                   help="keep donors whose Software is an editor")
    h.add_argument("--allow-contaminated", action="store_true",
                   help="keep donors with non-standard tags or a broken GPS IFD")
    h.add_argument("--strict-validate", action="store_true",
                   help="also require `exiftool -validate` to pass (filters out real "
                        "camera quirks, so use only when you want validator-clean output)")
    h.add_argument("--dedup", choices=["struct", "exact", "off"], default="struct")
    h.add_argument("--keep-per-template", type=int, default=3)
    h.add_argument("--no-recursive", action="store_true")
    h.add_argument("--json", action="store_true")

    pl = sub.add_parser("pool", help="inspect or edit the donor pool")
    pl.add_argument("action", choices=["list", "stats", "remove"])
    pl.add_argument("value", nargs="?")
    pl.add_argument("--pool", default=None)
    pl.add_argument("--json", action="store_true")

    ca = sub.add_parser("catalog", help="device catalog and coverage")
    ca.add_argument("--pool", default=None)
    ca.add_argument("--missing", action="store_true")
    ca.add_argument("--json", action="store_true")

    v = sub.add_parser("verify", help="check cleaned/dressed images")
    v.add_argument("images", nargs="+")
    v.add_argument("--pool", default=None)
    v.add_argument("--donor", default=None)
    v.add_argument("--require-exif", action="store_true")
    v.add_argument("--json", action="store_true")

    doc = sub.add_parser("doctor", help="environment and pool report")
    doc.add_argument("--pool", default=None)
    return ap


def cmd_clean(a) -> int:
    r = clean_file(Path(a.input), Path(a.output), a.format, a.quality)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


def _thumb_mode(a) -> str:
    if a.keep_thumb:
        return "keep"
    if a.drop_thumb:
        return "drop"
    return "regen"


def cmd_run(a) -> int:
    pool = Pool(a.pool)
    r = run_file(Path(a.input), Path(a.output), pool, device=a.device,
                 donor_id=a.donor, fmt=a.format, quality=a.quality,
                 thumb=_thumb_mode(a), seed=a.seed,
                 shift_dates=not a.no_shift_dates, gps=a.gps,
                 perturb_makernote=not a.no_makernote_perturb,
                 perturb_exposure=not a.no_exposure_perturb,
                 scrub_ids=not a.keep_serial)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    pool.close()
    return 0


def cmd_batch(a) -> int:
    pool = Pool(a.pool)
    r = batch(Path(a.input), Path(a.output), pool, device=a.device,
              donor_id=a.donor, fmt=a.format, quality=a.quality,
              thumb=_thumb_mode(a), seed=a.seed,
              shift_dates=not a.no_shift_dates, gps=a.gps,
              perturb_makernote=not a.no_makernote_perturb,
              perturb_exposure=not a.no_exposure_perturb,
              scrub_ids=not a.keep_serial)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    pool.close()
    return 0


def cmd_harvest(a) -> int:
    pool = Pool(a.pool)
    kwargs = dict(allow_edited=a.allow_edited,
                  allow_contaminated=a.allow_contaminated,
                  strict_validate=a.strict_validate,
                  dedup="off" if a.dedup == "off" else a.dedup,
                  keep_per_template=a.keep_per_template,
                  recursive=not a.no_recursive)
    if a.dedup == "exact":
        kwargs["keep_per_template"] = 10 ** 9

    def on_file(status, did, path):
        if not a.json:
            label = did if status != "contaminated" else "-"
            note = "" if status != "contaminated" else f"  ({did})"
            print(f"  {status:12} {label or '-':46} {path.name}{note}")

    stats = harvest_dir(Path(a.dir), pool, on_file=on_file, **kwargs)
    if a.json:
        print(json.dumps(dict(stats), ensure_ascii=False, indent=2))
    else:
        s = pool.stats()
        print(f"\nharvest: {dict(stats)}")
        print(f"pool: {s['total']} donors, {s['templates']} templates, {s['path']}")
    pool.close()
    return 0


def cmd_pool(a) -> int:
    pool = Pool(a.pool)
    if a.action == "list":
        rows = pool.list(a.value)
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(f"{r['id'][:44]:44} {r['make']:9} {r['model']:26} "
                      f"uses={r['uses']:<3} mn={r['has_makernote']} xmp={r['has_xmp']}")
    elif a.action == "stats":
        print(json.dumps(pool.stats(), ensure_ascii=False, indent=2))
    elif a.action == "remove":
        if not a.value:
            print("usage: metafix pool remove <id>", file=sys.stderr)
            return 2
        ok = pool.remove(a.value)
        print("removed" if ok else "not found")
    pool.close()
    return 0


def cmd_catalog(a) -> int:
    pool = Pool(a.pool)
    rows = cat.coverage(pool)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        print(cat.render(rows, missing_only=a.missing))
    pool.close()
    return 0


def cmd_verify(a) -> int:
    pool = Pool(a.pool)
    donor = None
    if a.donor:
        hit = [d for d in pool.list() if d["id"] == a.donor]
        if not hit:
            print(f"unknown donor id: {a.donor}", file=sys.stderr)
            pool.close()
            return 2
        donor = hit[0]
    reports = []
    for img in a.images:
        r = ver.check(Path(img), donor, require_exif=a.require_exif)
        r["file"] = img
        reports.append(r)
    if a.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for r in reports:
            print(f"\n[{'OK ' if r['ok'] else 'FAIL'}] {r['file']}")
            i = r["info"]
            print(f"   make/model/soft: {i.get('make')} / {i.get('model')} / {i.get('software')}")
            if i.get("exif_size"):
                print(f"   exif vs real: {i['exif_size']} vs {i.get('real_size')}")
            if i.get("segments"):
                print(f"   segments: {', '.join(i['segments'])}")
            for e in r["errors"]:
                print(f"   ! ERROR  {e}")
            if not r["errors"] and not r["ok"]:
                print("   ! ERROR  required EXIF is missing")
            for w in r["warnings"]:
                print(f"   ~ warn   {w}")
    pool.close()
    return 0 if all(r["ok"] for r in reports) else 1


def cmd_doctor(a=None) -> int:
    from PIL import __version__ as pilver
    pool = Pool(getattr(a, "pool", None))
    s = pool.stats()
    rows = cat.coverage(pool)
    covered = sum(1 for r in rows if r["covered"])
    exiftool = shutil.which("exiftool")
    et_ver = ""
    if exiftool:
        try:
            et_ver = subprocess.run([exiftool, "-ver"], capture_output=True,
                                    text=True, timeout=10).stdout.strip()
        except Exception:
            pass
    print(f"metafix      {__version__}")
    print(f"python       {sys.version.split()[0]}")
    print(f"pillow       {pilver}")
    print(f"exiftool     {exiftool or 'MISSING (verify.py will fall back to Pillow)'}"
          + (f" ({et_ver})" if et_ver else ""))
    print(f"pool         {s['path']}")
    print(f"donors       {s['total']} ({s['templates']} structural templates)")
    print(f"catalog      {covered}/{len(rows)} devices covered")
    print("scrub        serial/owner: standard EXIF tags + Canon MakerNote always;"
          f" other brands via exiftool: {'yes' if exiftool else 'NO (install exiftool)'}")
    print()
    print("Reminder: this tool touches metadata only. SynthID and pixel forensics")
    print("are a separate, pixel-level problem and are NOT handled here.")
    pool.close()
    return 0


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    handlers = {
        "clean": cmd_clean, "run": cmd_run, "spoof": cmd_run, "batch": cmd_batch,
        "harvest": cmd_harvest, "pool": cmd_pool, "catalog": cmd_catalog,
        "verify": cmd_verify, "doctor": cmd_doctor,
    }
    try:
        return handlers[a.cmd](a)
    except LookupError as exc:          # unknown device / donor is user error
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
