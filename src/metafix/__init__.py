"""metafix - byte-faithful image metadata cleaning and camera-donor re-dressing."""

from __future__ import annotations

__version__ = "0.1.0"

from .dressing import clean_file, run_file          # noqa: F401
from .pool import Pool                              # noqa: F401
from .verify import check                           # noqa: F401

__all__ = ["__version__", "Pool", "clean_file", "run_file", "check"]
