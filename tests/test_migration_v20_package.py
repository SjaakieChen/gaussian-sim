from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT / "migrations" / "migration_v20"


def test_migration_v20_validator_passes() -> None:
    validator = PACKAGE_ROOT / "tools" / "validate_migration_v20.py"
    result = subprocess.run(
        [sys.executable, "-B", str(validator)],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "Migration V20 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required" in result.stdout


def test_migration_v20_has_primary_combined_and_separate_optical_entries() -> None:
    workflow = PACKAGE_ROOT / "SUB_cleanroom_vision_workflow"
    assert (workflow / "SUB_CleanroomCombinedWorkflow_Guarded.xseq").is_file()
    assert (workflow / "SUB_CleanroomOpticalAlignment_Guarded.xseq").is_file()
