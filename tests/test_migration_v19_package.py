"""End-to-end checks for the frozen, self-contained Migration V19 package."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
V19 = ROOT / "migrations" / "migration_v19"
VALIDATOR = V19 / "tools" / "validate_migration_v19.py"


def test_migration_v19_self_contained_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(VALIDATOR)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=600,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert "Migration V19 is self-contained" in result.stdout
    assert "Physical machine commissioning is still required" in result.stdout


def test_migration_v19_has_no_other_migration_source_dependency() -> None:
    source_files = [*V19.joinpath("python_env").glob("*.py"), *V19.joinpath("tools").glob("*.py")]
    assert source_files
    for path in source_files:
        source = path.read_text(encoding="utf-8")
        assert "from migrations" not in source, path
        assert "import migrations" not in source, path
        assert "migration_v18" not in source, path


def test_migration_v19_retires_the_redundant_saved_run_paths() -> None:
    manual = {path.name for path in V19.joinpath("SUB_cleanroom_manual").glob("*.xseq")}
    assert len(manual) == 10
    assert "SUB_CleanroomReplaySavedRun_Guarded.xseq" in manual
    assert "SUB_CleanroomLoadRun_MoveToPosition_Guarded.xseq" not in manual
    assert "SUB_CleanroomResumeFromLoadedCheckpoint_Guarded.xseq" not in manual
    assert not V19.joinpath("python_env", "cleanroom_loaded_run_ui.py").exists()


def test_migration_v19_records_the_operator_saved_final_camera_pose() -> None:
    manifest = json.loads((V19 / "package_manifest.json").read_text(encoding="utf-8"))
    contract = manifest["v19_behavior_contract"]
    assert contract["final_inspection_camera_pose_um"] == {
        "machine_x_um": -36967.5,
        "machine_y_um": -45371.25,
        "machine_z_um": -96066.75,
        "zoom_um": 5000.0,
    }
    assert "2026-08-18T10_04_55Z" in contract["final_inspection_source"]
    # The 150 um final-Y correction must not silently move the earlier routes.
    assert contract["intermediate_targets_side_y_down_um"] == {
        "trench_top": -150.0,
        "coarse_to_trench": -200.0,
        "rise_and_clear": -1100.0,
    }
