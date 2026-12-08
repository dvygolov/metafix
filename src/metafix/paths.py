"""Platform paths for the local donor pool and blobs.

Nothing shared, nothing synced: the pool lives entirely on the user's machine.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "metafix"


def data_dir() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base) / APP


def pool_path(override: str | os.PathLike | None = None) -> Path:
    return Path(override) if override else data_dir() / "pool.sqlite"


def blobs_dir(override: str | os.PathLike | None = None) -> Path:
    if override:
        return Path(override)
    return data_dir() / "blobs"


def ensure_layout(pool: str | os.PathLike | None = None) -> tuple[Path, Path]:
    """Return (pool.sqlite, blobs_dir), creating directories as needed."""
    db = pool_path(pool)
    blobs = blobs_dir(db.parent / "blobs")
    db.parent.mkdir(parents=True, exist_ok=True)
    blobs.mkdir(parents=True, exist_ok=True)
    return db, blobs
