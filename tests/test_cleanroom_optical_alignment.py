from __future__ import annotations

import copy
import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "cleanroom code" / "python_env"
TOOLS = ROOT / "cleanroom code" / "tools"
WORKFLOW = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402
import cleanroom_optical_strategies as strategies  # noqa: E402


def machine_positions(**overrides: float) -> dict[str, object]:
    flat = {
        "camera_machine_x_um": 1.0,
        "camera_machine_y_um": 2.0,
        "camera_machine_z_um": 3.0,
        "tower_1_machine_x_um": 100.0,
        "tower_1_machine_y_um": 20.0,
        "tower_1_machine_z_um": 10.0,
        "tower_2_machine_x_um": 200.0,
        "tower_2_machine_y_um": 40.0,
        "tower_2_machine_z_um": 30.0,
        "zoom_um": 5.0,
    }
    flat.update(overrides)
    return optical.machine_positions_from_params(flat)


def base_state(tmp_path: Path, algorithm: str = "pattern_eager") -> dict[str, object]:
    positions = machine_positions()
    pose = optical.stage_pose(positions)
    evidence = tmp_path / "evidence"
    (evidence / "frames").mkdir(parents=True)
    return {
        "schema_version": optical.SCHEMA_VERSION,
        "record_type": "cleanroom_optical_optimization_session",
        "session_id": "test-session",
        "started_at_utc": "2026-08-30T00:00:00Z",
        "status": "running",
        "phase": "optimizer",
        "selection": {
            "algorithm_id": algorithm,
            "algorithm_implementation_version": strategies.IMPLEMENTATION_VERSION,
        },
        "configuration": {
            "axis_order": list(optical.OPTIMIZER_AXIS_ORDER),
            "step_schedule_um": list(strategies.STEP_SCHEDULE_UM),
            "frames_per_sample": 2,
            "maximum_samples": 1600,
            "score_definition_version": optical.SCORE_DEFINITION_VERSION,
            "primary_score_id": optical.PRIMARY_SCORE_ID,
            "brightness_excess_score_id": optical.BRIGHTNESS_EXCESS_SCORE_ID,
        },
        "image_width": 64,
        "image_height": 64,
        "rois": {"grating_spot_roi": {"x1": 1.0, "y1": 1.0, "x2": 30.0, "y2": 30.0}},
        "original_machine_positions_um": positions,
        "last_machine_positions_um": positions,
        "optimizer_origin_pose": pose,
        "accepted_center_pose": pose,
        "accepted_center_score": 0.5,
        "best_observed_pose": pose,
        "best_observed_score": 0.9,
        "best_observed_image_path": None,
        "best_confirmed_pose": pose,
        "best_confirmed_score": 0.5,
        "strategy_state": strategies.new_strategy_state(algorithm, "test-seed"),
        "active_block": None,
        "pending_recommendation": None,
        "queue": [],
        "pending_operation": None,
        "samples": [],
        "decision_history": [],
        "review_history": [],
        "machine_readbacks": [
            {"record_type": "initial_machine_readback", "machine_positions_um": positions}
        ],
        "frame_counter": 0,
        "evidence_dir": str(evidence),
        "final_history_reviewed": False,
        "final_pose_verification": None,
    }


def active_decision(
    state: dict[str, object], action: str, *, candidate_offset: list[float] | None = None
) -> None:
    strategy_state = state["strategy_state"]
    assert isinstance(strategy_state, dict)
    if action == "escalate":
        strategy_state["algorithm_id"] = "hybrid_pattern_quadratic"
        state["selection"] = {
            "algorithm_id": "hybrid_pattern_quadratic",
            "algorithm_implementation_version": strategies.IMPLEMENTATION_VERSION,
        }
    block = strategies.new_block(strategy_state)
    block["center_pose"] = dict(state["accepted_center_pose"])
    recommendation = {
        "action": action,
        "reason": f"test {action}",
        "step_um": strategies.current_step_um(strategy_state),
        "gain": 0.1,
        "threshold": 0.01,
        "candidate_offset": candidate_offset,
        "candidate_score": 0.75,
        "next_minimum_failures": 1,
    }
    if action == "escalate":
        recommendation["carry_observations"] = []
    if action == "move":
        assert candidate_offset is not None
        measured_pose = {
            stage: float(state["accepted_center_pose"][stage])
            + strategies.current_step_um(strategy_state) * candidate_offset[index]
            for index, stage in enumerate(optical.OPTIMIZER_AXIS_ORDER)
        }
        block["observations"] = [
            {
                "requested_offset": list(candidate_offset),
                "actual_offset": list(candidate_offset),
                "pose": measured_pose,
                "score": 0.75,
                "mad": 0.0,
            }
        ]
    state["active_block"] = block
    state["pending_recommendation"] = recommendation
    state["phase"] = "block_review"


def test_step_schedule_stops_at_exact_halving_point_25() -> None:
    assert strategies.STEP_SCHEDULE_UM == (1.0, 0.5, 0.25)
    assert optical.OPTIMIZER_MIN_STEP_UM == 0.25


def test_bright_blob_score_is_local_lighting_normalized() -> None:
    image = np.full((80, 100), 15, dtype=np.uint8)
    cv2.circle(image, (50, 40), 8, 220, -1)
    result = optical.analyze_optical_frame(
        image,
        {"grating_spot_roi": {"x1": 20, "y1": 10, "x2": 80, "y2": 70}},
    )
    assert result["grating_detection"]["presence"] == "present"
    assert result["grating_score"] > 0.0
    assert result["brightness_excess_score"] > 0.0
    assert result["score_definition_version"] == optical.SCORE_DEFINITION_VERSION
    assert result["primary_score_id"] == optical.PRIMARY_SCORE_ID
    assert result["grating_detection"]["center_x"] == pytest.approx(50, abs=1)


@pytest.mark.parametrize("legacy_schema", [4, 5, 6])
def test_legacy_schema_returns_error_without_motion(legacy_schema: int) -> None:
    result = optical.CleanroomOpticalAlignmentStep().run(
        {"schema_version": legacy_schema, "command": "next_operation"}
    )
    assert result["ok"] is False
    assert result["action"] == "error"
    assert result["move_count"] == 0
    assert f"schema_version must be {optical.SCHEMA_VERSION}" in result["status"]


def test_start_session_requires_known_algorithm_and_records_fixed_contract(tmp_path: Path) -> None:
    image_path = tmp_path / "frame.bmp"
    cv2.imwrite(str(image_path), np.full((64, 64), 20, dtype=np.uint8))
    state_path = tmp_path / "state.json"
    result = optical.dispatch(
        {
            "schema_version": optical.SCHEMA_VERSION,
            "command": "start_session",
            "state_path": str(state_path),
            "output_path": str(tmp_path / "result.json"),
            "evidence_root_dir": str(tmp_path / "runs"),
            "image_path": str(image_path),
            "setup_result": {
                "algorithm_id": "hybrid_pattern_quadratic",
                "rois": {"grating_spot_roi": {"x1": 8, "y1": 8, "x2": 40, "y2": 40}},
            },
            **{
                key: value
                for key, value in {
                    "camera_machine_x_um": 1.0,
                    "camera_machine_y_um": 2.0,
                    "camera_machine_z_um": 3.0,
                    "tower_1_machine_x_um": 100.0,
                    "tower_1_machine_y_um": 20.0,
                    "tower_1_machine_z_um": 10.0,
                    "tower_2_machine_x_um": 200.0,
                    "tower_2_machine_y_um": 40.0,
                    "tower_2_machine_z_um": 30.0,
                    "zoom_um": 5.0,
                }.items()
            },
        }
    )
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert result["action"] == "loop"
    assert result["move_count"] == 0
    assert state["selection"]["algorithm_id"] == "hybrid_pattern_quadratic"
    assert state["configuration"]["step_schedule_um"] == [1.0, 0.5, 0.25]
    assert state["configuration"]["axis_order"] == list(optical.OPTIMIZER_AXIS_ORDER)
    optical.validate_session_state(state)


def test_unknown_algorithm_fails_before_motion(tmp_path: Path) -> None:
    image_path = tmp_path / "frame.bmp"
    cv2.imwrite(str(image_path), np.full((64, 64), 20, dtype=np.uint8))
    params = {
        "schema_version": optical.SCHEMA_VERSION,
        "command": "start_session",
        "state_path": str(tmp_path / "state.json"),
        "image_path": str(image_path),
        "setup_result": {
            "algorithm_id": "not-real",
            "rois": {"grating_spot_roi": {"x1": 8, "y1": 8, "x2": 40, "y2": 40}},
        },
        "machine_positions_um": machine_positions(),
    }
    result = optical.CleanroomOpticalAlignmentStep().run(params)
    assert result["action"] == "error"
    assert result["move_count"] == 0


def test_multi_coordinate_probe_is_four_sequential_allowlisted_moves_then_one_sample(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    block = strategies.new_block(state["strategy_state"])
    block["center_pose"] = dict(state["accepted_center_pose"])
    target = optical.target_pose_for_request(block, {"offset": [1.0, -1.0, 0.5, -0.5]})
    optical.schedule_pose_moves(
        state,
        target,
        purpose="test_probe",
        sample_after=True,
        sample_purpose="optimizer_measurement",
    )
    queue = state["queue"]
    assert [item["stage"] for item in queue] == list(optical.OPTIMIZER_AXIS_ORDER)
    assert all(item["kind"] == "move" for item in queue)
    assert all(item["stage"] in optical.ALLOWED_ALIGNMENT_STAGES for item in queue)
    assert [bool(item.get("sample_after")) for item in queue] == [False, False, False, True]


@pytest.mark.parametrize("action", ["move", "refine", "repeat", "escalate", "stop"])
def test_approve_commits_each_strategy_recommendation(tmp_path: Path, action: str) -> None:
    algorithm = "hybrid_pattern_quadratic" if action == "escalate" else "pattern_eager"
    state = base_state(tmp_path, algorithm)
    offset = [1.0, -1.0, 1.0, -1.0] if action == "move" else None
    active_decision(state, action, candidate_offset=offset)
    optical.apply_recommendation(state)
    assert state["pending_recommendation"] is None
    assert state["active_block"] is None
    assert len(state["decision_history"]) == 1
    if action == "move":
        assert state["best_confirmed_score"] == pytest.approx(0.75)
        assert state["accepted_center_pose"] != state["optimizer_origin_pose"]
    elif action == "refine":
        assert state["strategy_state"]["step_index"] == 1
    elif action == "escalate":
        assert state["strategy_state"]["hybrid_stage"] == "quadratic"
    elif action == "stop":
        assert state["phase"] == "final_pose_review"
        assert state["final_pose_verification"]["intended_outcome"] == "complete"


def test_approved_move_uses_measured_candidate_pose_not_assumed_target(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    offset = [1.0, -1.0, 1.0, -1.0]
    active_decision(state, "move", candidate_offset=offset)
    measured = dict(state["active_block"]["observations"][-1]["pose"])
    measured["Align_Z1"] += 0.137
    state["active_block"]["observations"][-1]["pose"] = measured

    optical.apply_recommendation(state)

    assert state["accepted_center_pose"] == measured
    assert state["best_confirmed_pose"] == measured


def test_record_move_keeps_target_error_diagnostic_without_fake_tolerance(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    state_path = tmp_path / "state.json"
    state["pending_operation"] = optical.move_operation("Align_Z1", 11.0, "test")
    optical.write_json_atomic(state, state_path)

    result = optical.record_move(
        {
            "state_path": str(state_path),
            **{
                "camera_machine_x_um": 1.0,
                "camera_machine_y_um": 2.0,
                "camera_machine_z_um": 3.0,
                "tower_1_machine_x_um": 100.0,
                "tower_1_machine_y_um": 20.0,
                "tower_1_machine_z_um": 10.4,
                "tower_2_machine_x_um": 200.0,
                "tower_2_machine_y_um": 40.0,
                "tower_2_machine_z_um": 30.0,
                "zoom_um": 5.0,
            },
        }
    )

    persisted = json.loads(state_path.read_text(encoding="utf-8"))
    event = persisted["machine_readbacks"][-1]
    assert result["action"] == "move_recorded"
    assert event["target_error_um"] == pytest.approx(-0.6)
    assert event["observed_displacement_um"] == pytest.approx(0.4)
    assert event["target_match_enforced"] is False


def test_finish_uses_confirmed_not_unconfirmed_observed_pose(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    state["best_observed_pose"] = {
        "Align_Z1": 999.0,
        "Align_Y1": 998.0,
        "Align_Z2": 997.0,
        "Align_Y2": 996.0,
    }
    active_decision(state, "refine")
    optical.handle_review(
        state,
        {"review_result": {"action": "finish"}},
        {"kind": "block"},
    )
    targets = {item["stage"]: item["target_um"] for item in state["queue"]}
    assert 999.0 not in targets.values()
    assert state["best_confirmed_score"] == pytest.approx(0.5)


def test_cancel_restores_original_post_placement_pose(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    moved = machine_positions(
        tower_1_machine_z_um=13.0,
        tower_1_machine_y_um=23.0,
        tower_2_machine_z_um=33.0,
        tower_2_machine_y_um=43.0,
    )
    state["last_machine_positions_um"] = moved
    active_decision(state, "refine")
    optical.handle_review(
        state,
        {"review_result": {"action": "cancel"}},
        {"kind": "block"},
    )
    assert [item["stage"] for item in state["queue"]] == list(optical.OPTIMIZER_AXIS_ORDER)
    expected = optical.stage_pose(state["original_machine_positions_um"])
    assert {item["stage"]: item["target_um"] for item in state["queue"]} == expected
    assert state["queue"][-1]["phase_after"] == "final_pose_review"
    assert state["final_pose_verification"]["intended_outcome"] == "cancelled"


@pytest.mark.parametrize(
    ("action", "expected_phase", "expected_status"),
    (("confirm", "cancelled", "running"), ("reject", "final_pose_failed", "error")),
)
def test_final_pose_readback_review_is_a_real_completion_gate(
    tmp_path: Path, action: str, expected_phase: str, expected_status: str
) -> None:
    state = base_state(tmp_path)
    state["phase"] = "final_pose_review"
    state["final_pose_verification"] = {
        "requested_at_utc": "2026-08-30T00:00:00Z",
        "purpose": "test_restore",
        "requested_pose": dict(state["best_confirmed_pose"]),
        "intended_outcome": "cancelled",
        "operator_confirmed": None,
    }
    optical.handle_final_pose_review(
        state, {"review_result": {"action": action}}
    )
    assert state["phase"] == expected_phase
    assert state["status"] == expected_status
    assert state["queue"] == []
    assert state["final_pose_verification"]["operator_confirmed"] is (
        action == "confirm"
    )


def test_state_rejects_incompatible_strategy_version_and_nonfinite_target(tmp_path: Path) -> None:
    state = base_state(tmp_path)
    bad_version = copy.deepcopy(state)
    bad_version["strategy_state"]["implementation_version"] = 999
    with pytest.raises(ValueError, match="incompatible implementation version"):
        optical.validate_session_state(bad_version)
    with pytest.raises(ValueError, match="finite"):
        optical.move_operation("Align_Z1", math.inf, "bad")


def test_budget_guard_does_not_start_or_increment_an_incomplete_block(tmp_path: Path) -> None:
    state = base_state(tmp_path, "full_grid_81")
    state["samples"] = [{}] * (strategies.MAX_SAMPLES - strategies.max_block_samples(state["strategy_state"]) + 1)
    optical.drive_optimizer(state)
    assert state["strategy_state"]["block_serial"] == 0
    assert state["active_block"]["kind"] == "budget_guard"
    assert state["pending_recommendation"]["action"] == "stop"
    assert state["pending_recommendation"]["budget_exhausted"] is True


def test_generated_xseq_is_exact_schema_7_four_axis_canonical_artifact() -> None:
    spec = importlib.util.spec_from_file_location("generate_cleanroom_yase_optical_test", TOOLS / "generate_cleanroom_yase.py")
    assert spec and spec.loader
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    generated = generator.optical_alignment_sequence()
    checked_in = (WORKFLOW / "SUB_CleanroomOpticalAlignment_Guarded.xseq").read_text(encoding="utf-8")
    assert generated == checked_in
    assert 'StringValue="cleanroom_optical_alignment"' in generated
    assert 'StringValue="CleanroomOpticalAlignmentStep"' in generated
    assert "Python_310_PYTHON_AUTOMATION_INTERPRETER" in generated
    assert "ParamIn" in generated and "ParamOut" in generated
    assert f"&quot;schema_version&quot;:{optical.SCHEMA_VERSION}" in generated
    assert "FirstImprovement" not in generated
    assert "validate_stage_readback" not in generated
    xml_root = ET.fromstring(generated)
    moved_stages = []
    for statement in xml_root.iter("Statement"):
        if statement.attrib.get("Name") != "MoveStage":
            continue
        stage_parameter = next(
            value for value in statement.findall("Parameter") if value.attrib.get("Name") == "Stage"
        )
        moved_stages.append(stage_parameter.attrib["StringValue"])
    assert set(moved_stages) == set(optical.OPTIMIZER_AXIS_ORDER)
    assert "Align_X1" not in moved_stages and "Align_X2" not in moved_stages


def test_optical_preflight_accepts_only_current_schema_record_move_readback_handoff(
    tmp_path: Path,
) -> None:
    spec = importlib.util.spec_from_file_location(
        "cleanroom_preflight_optical_test", PYTHON_ENV / "cleanroom_preflight_check.py"
    )
    assert spec and spec.loader
    preflight = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = preflight
    spec.loader.exec_module(preflight)
    canonical = (WORKFLOW / "SUB_CleanroomOpticalAlignment_Guarded.xseq").read_text(
        encoding="utf-8"
    )
    canonical_path = WORKFLOW / "SUB_CleanroomOpticalAlignment_Guarded.xseq"
    assert [
        result
        for result in preflight.check_one_xseq(canonical_path)
        if result.status == "fail"
    ] == []

    bad_path = tmp_path / "SUB_CleanroomOpticalAlignment_Guarded.xseq"
    bad_path.write_text(
        canonical.replace(
            "&quot;command&quot;:&quot;record_move&quot;",
            "&quot;command&quot;:&quot;not_record_move&quot;",
            1,
        ),
        encoding="utf-8",
    )
    failures = [
        result for result in preflight.check_one_xseq(bad_path) if result.status == "fail"
    ]
    assert any(result.name.endswith(":direct_move_readback") for result in failures)


def test_retired_first_improvement_artifacts_are_absent() -> None:
    assert not (PYTHON_ENV / "cleanroom_optical_first_improvement.py").exists()
    assert not (WORKFLOW / "SUB_CleanroomOpticalAlignment_FirstImprovement_Guarded.xseq").exists()
