"""Locate the copied python_env without machine drive letters or repo imports."""
from __future__ import annotations

from pathlib import Path

def python_root() -> Path:
    """Root containing the stable TMPython entry files and existing log/data."""
    return Path(__file__).resolve().parents[2]
