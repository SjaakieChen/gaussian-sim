"""End-to-end checks for the frozen, self-contained Migration V17 package."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
V17 = ROOT / "migrations" / "migration_v17"
VALIDATOR = V17 / "tools" / "validate_migration_v17.py"


def test_migration_v17_self_contained_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=240,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "Migration V17 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required." in result.stdout


def test_migration_v17_has_no_other_migration_source_dependency() -> None:
    forbidden = ("from migrations", "import migrations", "migration_v16/")
    offenders: list[str] = []
    for folder in (V17 / "python_env", V17 / "tools"):
        for path in folder.glob("*.py"):
            if path.resolve() == VALIDATOR.resolve():
                continue
            text = path.read_text(encoding="utf-8")
            if any(marker in text for marker in forbidden):
                offenders.append(path.relative_to(V17).as_posix())
    assert offenders == []
