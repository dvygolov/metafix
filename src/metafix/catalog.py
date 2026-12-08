"""Device catalog: a target list and sanity reference (no blobs, no metadata)."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Optional

from .pool import Pool


def load_catalog(path: Optional[str] = None) -> list[dict]:
    if path:
        return json.loads(open(path, encoding="utf-8").read())["devices"]
    with files("metafix.data").joinpath("catalog.json").open("r", encoding="utf-8") as fh:
        return json.load(fh)["devices"]


def coverage(pool: Optional[Pool] = None, path: Optional[str] = None) -> list[dict]:
    catalog = load_catalog(path)
    donors = pool.list() if pool else []
    rows = []
    for dev in catalog:
        make = (dev.get("make") or "").strip().lower()
        model = (dev.get("model") or "").strip().lower()
        hit = [d for d in donors
               if (d.get("make") or "").strip().lower() == make
               and (d.get("model") or "").strip().lower() == model]
        rows.append({
            "make": dev.get("make"), "model": dev.get("model"),
            "release": dev.get("release"), "platform": dev.get("platform"),
            "notes": dev.get("notes", ""),
            "donors": [d["id"] for d in hit],
            "covered": bool(hit),
        })
    return rows


def render(rows: list[dict], missing_only: bool = False) -> str:
    shown = [r for r in rows if not missing_only or not r["covered"]]
    covered = sum(1 for r in rows if r["covered"])
    out = [f"{covered}/{len(rows)} catalog devices have at least one donor", "",
           f"{'MAKE':10} {'MODEL':34} {'REL':8} OK  DONORS"]
    for r in shown:
        flag = "yes" if r["covered"] else " - "
        out.append(f"{str(r['make'])[:10]:10} {str(r['model'])[:34]:34} "
                   f"{str(r['release'])[:7]:8} {flag:3} {', '.join(r['donors'][:3])}")
    if missing_only:
        out.append("")
        out.append(f"total missing: {sum(1 for r in rows if not r['covered'])}")
        out.append("add donors with: metafix harvest --dir <your-photos>")
    return "\n".join(out)
