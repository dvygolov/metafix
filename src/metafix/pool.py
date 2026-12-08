"""
Local donor pool: SQLite + filesystem blobs.

Why a pool and not a shipped list: donor metadata carries another photographer's
GPS, thumbnail and identifiers, so it must stay on the user's machine. And why
SQLite: we need usage accounting. Reusing one donor blob across a set is a
clustering fingerprint, so `pick()` always prefers the least-used donor (LRU).
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sqlite3
from pathlib import Path
from typing import Iterable, Optional

from .ingest import Donor, from_any
from .paths import ensure_layout

SCHEMA = """
CREATE TABLE IF NOT EXISTS donors (
    id            TEXT PRIMARY KEY,
    exif_path     TEXT NOT NULL,
    xmp_path      TEXT,
    icc_path      TEXT,
    make          TEXT,
    model         TEXT,
    software      TEXT,
    byte_order    TEXT,
    has_makernote INTEGER DEFAULT 0,
    has_thumbnail INTEGER DEFAULT 0,
    has_gps       INTEGER DEFAULT 0,
    has_xmp       INTEGER DEFAULT 0,
    has_icc       INTEGER DEFAULT 0,
    native_w      INTEGER,
    native_h      INTEGER,
    order_json    TEXT,
    struct_fp     TEXT,
    blob_sha1     TEXT,
    uses          INTEGER DEFAULT 0,
    last_used     TEXT,
    created       TEXT,
    source        TEXT
);
CREATE INDEX IF NOT EXISTS idx_donor_fp   ON donors(struct_fp);
CREATE INDEX IF NOT EXISTS idx_donor_sha  ON donors(blob_sha1);
CREATE INDEX IF NOT EXISTS idx_donor_use  ON donors(uses, last_used);
"""


class Pool:
    def __init__(self, path: Optional[str] = None):
        self.db_path, self.blobs = ensure_layout(path)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------------ #
    # ingest
    # ------------------------------------------------------------------ #
    def add_bytes(self, data: bytes, source: str = "", allow_edited: bool = False,
                  dedup: str = "struct", keep_per_template: int = 3) -> tuple[str, Optional[str]]:
        """Returns (status, donor_id) where status is added/dup/deduped/invalid."""
        donor = from_any(data, source=source, allow_edited=allow_edited)
        if donor is None:
            return "invalid", None
        return self.add(donor, dedup=dedup, keep_per_template=keep_per_template)

    def add(self, donor: Donor, dedup: str = "struct",
            keep_per_template: int = 3) -> tuple[str, str]:
        cur = self.conn.execute("SELECT id FROM donors WHERE blob_sha1=?", (donor.blob_sha1,))
        row = cur.fetchone()
        if row:
            return "dup", row["id"]

        if dedup == "struct":
            n = self.conn.execute(
                "SELECT COUNT(*) AS n FROM donors WHERE struct_fp=?", (donor.struct_fp,)
            ).fetchone()["n"]
            if n >= keep_per_template:
                return "deduped", None

        did = donor.id
        n = 0
        while self.conn.execute("SELECT 1 FROM donors WHERE id=?", (did,)).fetchone():
            n += 1
            did = f"{donor.id}-{n}"

        self.blobs.mkdir(parents=True, exist_ok=True)
        exif_path = (self.blobs / f"{did}.exif").resolve()
        exif_path.write_bytes(donor.exif_seg)
        xmp_path = icc_path = None
        if donor.xmp_seg:
            xmp_path = (self.blobs / f"{did}.xmp").resolve()
            xmp_path.write_bytes(donor.xmp_seg)
        if donor.icc_seg:
            icc_path = (self.blobs / f"{did}.icc").resolve()
            icc_path.write_bytes(donor.icc_seg)

        self.conn.execute(
            "INSERT INTO donors (id, exif_path, xmp_path, icc_path, make, model, software,"
            " byte_order, has_makernote, has_thumbnail, has_gps, has_xmp, has_icc,"
            " native_w, native_h, order_json, struct_fp, blob_sha1, uses, last_used,"
            " created, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,NULL,?,?)",
            (did, str(exif_path), str(xmp_path) if xmp_path else None,
             str(icc_path) if icc_path else None, donor.make, donor.model, donor.software,
             donor.byte_order, int(donor.has_makernote), int(donor.has_thumbnail),
             int(donor.has_gps), int(donor.has_xmp), int(donor.has_icc),
             donor.native_w, donor.native_h, json.dumps(donor.order),
             donor.struct_fp, donor.blob_sha1,
             dt.datetime.now().isoformat(timespec="seconds"), donor.source),
        )
        self.conn.commit()
        return "added", did

    # ------------------------------------------------------------------ #
    # selection
    # ------------------------------------------------------------------ #
    def _where(self, device: Optional[str], donor_id: Optional[str]):
        if donor_id:
            return "WHERE id = ?", [donor_id]
        if not device:
            return "", []
        if "/" in device:
            make, _, model = device.partition("/")
            return ("WHERE lower(trim(make))=lower(?) AND lower(trim(model))=lower(?)",
                    [make.strip(), model.strip()])
        like = f"%{device.lower()}%"
        return ("WHERE lower(model) LIKE ? OR lower(make) LIKE ? OR lower(id) LIKE ?",
                [like, like, like])

    def pick(self, device: Optional[str] = None, donor_id: Optional[str] = None,
             rnd: Optional[random.Random] = None) -> dict:
        where, params = self._where(device, donor_id)
        # LRU: never-used first, then least used, then oldest last_used.
        # Among equals, randomise so a set does not follow the same order.
        rows = self.conn.execute(
            f"SELECT * FROM donors {where} ORDER BY uses ASC, "
            "COALESCE(last_used,'') ASC", params,
        ).fetchall()
        if not rows:
            raise LookupError(f"no donor matches {device or donor_id!r}")
        top = rows[0]["uses"]
        top_time = rows[0]["last_used"] or ""
        candidates = [r for r in rows if r["uses"] == top and (r["last_used"] or "") == top_time]
        r = (rnd or random).choice(candidates)
        return dict(r)

    def mark_used(self, donor_id: str) -> None:
        self.conn.execute(
            "UPDATE donors SET uses = uses + 1, last_used = ? WHERE id = ?",
            (dt.datetime.now().isoformat(timespec="seconds"), donor_id),
        )
        self.conn.commit()

    def load_blob(self, row: dict, which: str = "exif_path") -> Optional[bytes]:
        p = row.get(which)
        if not p:
            return None
        return Path(p).read_bytes()

    # ------------------------------------------------------------------ #
    # admin
    # ------------------------------------------------------------------ #
    def list(self, device: Optional[str] = None) -> list[dict]:
        where, params = self._where(device, None)
        rows = self.conn.execute(
            f"SELECT * FROM donors {where} ORDER BY make, model, software", params
        ).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        total = self.conn.execute("SELECT COUNT(*) n FROM donors").fetchone()["n"]
        templates = self.conn.execute(
            "SELECT COUNT(DISTINCT struct_fp) n FROM donors").fetchone()["n"]
        used = self.conn.execute(
            "SELECT COUNT(*) n FROM donors WHERE uses > 0").fetchone()["n"]
        by_device = self.conn.execute(
            "SELECT make, model, COUNT(*) n, SUM(uses) uses FROM donors "
            "GROUP BY make, model ORDER BY n DESC").fetchall()
        return {"total": total, "templates": templates, "used": used,
                "devices": [dict(r) for r in by_device], "path": str(self.db_path)}

    def remove(self, donor_id: str) -> bool:
        row = self.conn.execute("SELECT * FROM donors WHERE id=?", (donor_id,)).fetchone()
        if not row:
            return False
        for key in ("exif_path", "xmp_path", "icc_path"):
            if row[key]:
                try:
                    Path(row[key]).unlink()
                except OSError:
                    pass
        self.conn.execute("DELETE FROM donors WHERE id=?", (donor_id,))
        self.conn.commit()
        return True

    def close(self) -> None:
        self.conn.close()
