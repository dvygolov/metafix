"""Donor providers.

The public build ships only `localdir`: no API keys, no network, no shared
templates. Anyone can be sure their donor pool is theirs alone.
"""

from .localdir import harvest_dir  # noqa: F401

__all__ = ["harvest_dir"]
