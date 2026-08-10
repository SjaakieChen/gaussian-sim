from __future__ import annotations

from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CLEANROOM = ROOT / "cleanroom code"
V13 = ROOT / "migrations" / "migration_v13"


def test_v13_copy_ready_sources_match_current_root_cleanroom() -> None:
    relative_files = [
        *(f"python_env/{name}" for name in (
            "_cleanroom_manual_save_subprocess_runner.py",
            "cleanroom_data.json",
            "cleanroom_detection_support.py",
            "cleanroom_manual_save.py",
            "cleanroom_preflight_check.py",
            "cleanroom_review_ui.py",
            "cleanroom_workflow.py",
            "patch_tmpython_stdout.py",
            "requirements.txt",
            "vision_recognition_lab.py",
        )),
        *(f"tools/{name}" for name in (
            "cleanroom_role_setter.py",
            "demo_cleanroom_review_ui.py",
            "generate_cleanroom_yase.py",
        )),
        "measurement_plan.json",
        "reference_data/vision_role_defaults.json",
    ]
    relative_files.extend(
        f"SUB_cleanroom_vision_workflow/{path.name}"
        for path in (CLEANROOM / "SUB_cleanroom_vision_workflow").glob("*.xseq")
    )
    relative_files.extend(
        f"SUB_cleanroom_manual/{path.name}"
        for path in (CLEANROOM / "SUB_cleanroom_manual").glob("*.xseq")
    )
    for relative in relative_files:
        assert (V13 / relative).read_bytes() == (CLEANROOM / relative).read_bytes(), relative


def test_v13_self_contained_validator_passes() -> None:
    result = subprocess.run(
        [sys.executable, "-B", str(V13 / "tools" / "validate_migration_v13.py")],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Migration V13 is self-contained for staged deployment." in result.stdout
