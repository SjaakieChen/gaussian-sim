from pathlib import Path

from migrations.migration_v9.python_vision_geometry.cleanroom_runtime_check import (
    EXPECTED_YASE_WORKFLOW_FILES,
    REMOVED_YASE_WORKFLOW_FILES,
    run_checks,
)


ROOT = Path(__file__).resolve().parents[1]
V9 = ROOT / "migrations" / "migration_v9"
GENERATED_WORKFLOW_DIR = V9 / "SUB_v9_vision_workflow"


def _check_by_name(payload):
    return {check["name"]: check for check in payload["checks"]}


def test_v9_cleanroom_runtime_check_dispatches_late_added_commands():
    # Confirms the post-split calibration commands and the one-pass offset
    # acceptance command are wired into run_v9_vision_workflow, not the
    # "command must be ..." fallback.
    payload = run_checks(V9, require_tmpython=False, check_tk=False)
    checks = _check_by_name(payload)
    assert checks["v9_command_dispatch:require_fresh_arm_calibration"]["status"] == "ok"
    assert checks["v9_command_dispatch:next_arm_calibration_correction"]["status"] == "ok"
    assert checks["v9_command_dispatch:accept_offset_correction"]["status"] == "ok"
    assert checks["v9_command_dispatch:save_position_image_archive"]["status"] == "ok"


def test_v9_cleanroom_runtime_check_skips_yase_workflow_check_without_a_dir():
    payload = run_checks(V9, require_tmpython=False, check_tk=False)
    checks = _check_by_name(payload)
    assert checks["yase_workflow_sequences"]["status"] == "warning"


def test_v9_cleanroom_runtime_check_passes_yase_workflow_check_against_the_repo_copy():
    payload = run_checks(
        V9,
        require_tmpython=False,
        check_tk=False,
        yase_workflow_dir=GENERATED_WORKFLOW_DIR,
    )
    checks = _check_by_name(payload)
    for filename in EXPECTED_YASE_WORKFLOW_FILES:
        assert checks[f"yase_file:{filename}"]["status"] == "ok"
    for filename in REMOVED_YASE_WORKFLOW_FILES:
        assert checks[f"yase_file_removed:{filename}"]["status"] == "ok"


def test_v9_cleanroom_runtime_check_fails_on_a_missing_workflow_file(tmp_path):
    stale_dir = tmp_path / "SUB_v9_vision_workflow"
    stale_dir.mkdir()
    # Only copy some of the expected files, and leave the stale MainWorkflow
    # file in place - simulates a machine that was never re-deployed.
    for filename in list(EXPECTED_YASE_WORKFLOW_FILES)[:3]:
        (stale_dir / filename).write_text("<Sequence></Sequence>", encoding="utf-8")
    for filename in REMOVED_YASE_WORKFLOW_FILES:
        (stale_dir / filename).write_text("<Sequence></Sequence>", encoding="utf-8")

    payload = run_checks(
        V9,
        require_tmpython=False,
        check_tk=False,
        yase_workflow_dir=stale_dir,
    )
    checks = _check_by_name(payload)
    assert payload["ok"] is False
    missing_filename = list(EXPECTED_YASE_WORKFLOW_FILES)[-1]
    assert checks[f"yase_file:{missing_filename}"]["status"] == "fail"
    for filename in REMOVED_YASE_WORKFLOW_FILES:
        assert checks[f"yase_file_removed:{filename}"]["status"] == "fail"
