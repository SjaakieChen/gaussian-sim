"""End-to-end validation for the retained Migration V15 package."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
V15_ROOT = ROOT / "migrations" / "migration_v15"
VALIDATOR = V15_ROOT / "tools" / "validate_migration_v15.py"


def test_migration_v15_is_a_frozen_independent_package() -> None:
    manifest = json.loads((V15_ROOT / "package_manifest.json").read_text(encoding="utf-8"))
    assert manifest["migration"] == "v15"


def test_migration_v15_self_contained_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=180,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "Migration V15 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required." in result.stdout
