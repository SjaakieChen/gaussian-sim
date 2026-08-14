"""End-to-end validation for the self-contained Migration V16 package."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
V16_ROOT = ROOT / "migrations" / "migration_v16"
ACTIVE_ROOT = ROOT / "cleanroom code"
VALIDATOR = V16_ROOT / "tools" / "validate_migration_v16.py"


def test_migration_v16_is_a_frozen_independent_package():
    """V16 is historical and must no longer be forced to follow active V17 work."""

    manifest = json.loads((V16_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    assert manifest["migration"] == "v16"
    assert V16_ROOT != ACTIVE_ROOT


def test_migration_v16_self_contained_validator_passes():
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=180,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "Migration V16 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required." in result.stdout
