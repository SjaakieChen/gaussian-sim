"""Static readiness checks for the self-contained working cleanroom kernel."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

STANDARD_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = STANDARD_ROOT.parent
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))
HISTORICAL_BASELINE_MANIFEST_SHA256 = (
    "56380d1a17731c1db0cf097c117ec58fce51f6470c93a93c1d848a6c9bb7fce2"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _measurement_plan_contract(path: Path) -> dict:
    """Compare generated plan meaning without its volatile generation time."""

    value = json.loads(path.read_text(encoding="utf-8"))
    value.pop("generated_at_utc", None)
    return value


def _load_validator():
    path = STANDARD_ROOT / "tools" / "validate_xseq_programs.py"
    spec = importlib.util.spec_from_file_location("validate_xseq_programs", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_historical_baseline_manifest_is_preserved_as_a_dated_record() -> None:
    """Do not silently rewrite the September 4 source-capture evidence."""

    path = STANDARD_ROOT / "baseline_manifest.json"
    assert _sha256(path) == HISTORICAL_BASELINE_MANIFEST_SHA256
    baseline = json.loads(path.read_text())
    assert baseline["captured_utc"].startswith("2026-09-04T")
    assert baseline["active_entry_count"] == 15
    assert len(baseline["files"]) == 62


def test_authoritative_xseq_programs_validate_without_generated_json() -> None:
    validator = _load_validator()
    assert validator.check_all() == []
    assert not list((STANDARD_ROOT / "programs").glob("*.json"))


def test_measurement_plan_and_current_schema_follow_the_working_source() -> None:
    import cleanroom_workflow as workflow
    import cleanroom_optical_alignment as optical

    expected = workflow.measurement_plan_snapshot()
    expected.pop("generated_at_utc", None)
    assert _measurement_plan_contract(STANDARD_ROOT / "measurement_plan.json") == expected
    assert _measurement_plan_contract(PYTHON_ROOT / "measurement_plan.json") == expected
    assert expected["optical_optimization_settings_policy"]["settle_delay_ms"] == 50
    for module, stem in (
        (optical, "cleanroom_optical_optimizer_contract"),
    ):
        schema = json.loads((STANDARD_ROOT / "reference_data" / f"{stem}_v{module.SCHEMA_VERSION}.schema.json").read_text())
        assert schema["$id"] == f"{stem}_v{module.SCHEMA_VERSION}.schema.json"


def test_offline_review_and_role_authoring_resources_are_self_contained() -> None:
    """Keep required tools/images available without a second deployment tree."""
    for relative in (
        "OPEN_CLEANROOM_DEMOS.cmd",
        "tools/cleanroom_demo_launcher.py",
        "tools/cleanroom_role_setter.py",
        "tools/demo_capture_placeholders.json",
        "tools/demo_cleanroom_review_ui.py",
        "docs/EMULATOR_CALIBRATION_CAPTURE_GUIDE.md",
        "python_env/log/manual_saved_position_images/layout_placeholder.json",
    ):
        assert (STANDARD_ROOT / relative).is_file(), relative
    inventory = json.loads(
        (STANDARD_ROOT / "docs/audits/MOVE_BACK_DEPLOYMENT_2026-09-07.json").read_text()
    )["deployment_inventory"]
    reference_hashes = {row["relative_path"]: row["source_sha256"] for row in inventory}
    image_paths = [
        path
        for relative_root in ("reference_data/newhead", "data/standard_images/newhead")
        for path in (STANDARD_ROOT / relative_root).rglob("*")
        if path.is_file()
    ]
    assert image_paths
    for path in image_paths:
        relative = path.relative_to(STANDARD_ROOT).as_posix()
        assert _sha256(path) == reference_hashes[relative]


def test_working_kernel_has_one_locked_start_run_scale_setup() -> None:
    required_workflow_tokens = {
        'TOP_VIEW_SCALE_REFERENCE_KEY = "top_view_laser_short_edge_um"',
        'SIDE_VIEW_SCALE_REFERENCE_KEY = "side_view_lasing_to_air_height_um"',
        '"measurement_scale": deepcopy_json(run_measurement_scale)',
        "coarse_trench_target_side_y_down_um(side_session)",
        "rise_and_clear_target_side_y_down_um(refine_session)",
    }
    required_review_tokens = {
        '"scale_source": "locked_run_setting"',
        "RUN scale: top rectangle short edge",
        "RUN scale: side lasing-to-air height",
    }
    for root in (PYTHON_ROOT,):
        workflow_source = (root / "cleanroom_workflow.py").read_text(encoding="utf-8")
        review_source = (root / "cleanroom_review_ui.py").read_text(encoding="utf-8")
        dialog_source = (root / "_cleanroom_run_name_subprocess_runner.py").read_text(
            encoding="utf-8"
        )
        assert all(token in workflow_source for token in required_workflow_tokens)
        assert (
            "physical_reference_um: Any = LASER_RECTANGLE_SHORT_EDGE_UM"
            not in workflow_source
        )
        assert all(token in review_source for token in required_review_tokens)
        assert dialog_source.count('text="Top rectangle short-edge scale (um)"') == 1
        assert dialog_source.count('text="Side lasing-to-air height (um)"') == 1


def test_schema_documents_parse_and_retired_entries_are_absent() -> None:
    schemas = list((STANDARD_ROOT / "reference_data").glob("*.schema.json"))
    assert schemas
    for path in schemas:
        value = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(value, dict)
        assert value.get("$schema")

    assert not (PYTHON_ROOT / "standard_cleanroom_optimizer.py").exists()
    assert not (PYTHON_ROOT / "standard_cleanroom_anchors.py").exists()
    for relative in (
        "python_env/cleanroom_run_replay.py",
        "python_env/_cleanroom_replay_selector_subprocess_runner.py",
        "programs/replay_saved_run.json",
        "reference_data/compiled_program_sources/SUB_cleanroom_manual/SUB_CleanroomReplaySavedRun_Guarded.xseq",
    ):
        assert not (STANDARD_ROOT / relative).exists(), relative
    assert not (
        STANDARD_ROOT
        / "reference_data"
        / "cleanroom_optical_optimizer_contract_v11.schema.json"
    ).exists()
    assert not (
        STANDARD_ROOT / "reference_data" / "cleanroom_anchor_snapshot_v1.schema.json"
    ).exists()

    generated = {
        path.name
        for directory in (
            STANDARD_ROOT / "SUB_cleanroom_manual",
            STANDARD_ROOT / "SUB_cleanroom_vision_workflow",
        )
        for path in directory.glob("*.xseq")
    }
    assert len(generated) == 14
    assert "SUB_CalibratePlate.xseq" in generated
    assert (
        not {
            "SUB_CleanroomBall1Workflow_Guarded.xseq",
            "SUB_CleanroomBall2Workflow_Guarded.xseq",
            "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
            "SUB_CleanroomStartRun_ReadOnly.xseq",
            "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
            "SUB_CleanroomReplaySavedRun_Guarded.xseq",
        }
        & generated
    )
