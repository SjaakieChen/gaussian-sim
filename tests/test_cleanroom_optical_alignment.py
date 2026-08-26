"""Standalone post-placement optical-alignment regressions."""

from __future__ import annotations

import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "cleanroom code" / "python_env"
TOOLS = ROOT / "cleanroom code" / "tools"
sys.path.insert(0, str(PYTHON_ENV))


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


optical = load_module("test_cleanroom_optical_alignment_module", PYTHON_ENV / "cleanroom_optical_alignment.py")
generator = load_module("test_cleanroom_optical_generator", TOOLS / "generate_cleanroom_yase.py")


def machine_positions(**stage_overrides: float):
    result = {
        "camera": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "tower_1": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "tower_2": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "zoom": {"zoom_um": 5000.0},
    }
    for stage, value in stage_overrides.items():
        group, field = optical.STAGE_TO_POSITION_FIELD[stage]
        result[group][field] = float(value)
    return result


def sample(*, trench_y: float | None, grating_score: float = 0.1, **stage_overrides: float):
    return {
        "purpose": "test",
        "machine_positions_um": machine_positions(**stage_overrides),
        "trench_score": 0.2,
        "grating_score": grating_score,
        "trench_presence": "present" if trench_y is not None else "absent",
        "grating_presence": "present",
        "trench_detection": {"center_x": 50.0, "center_y": trench_y},
        "grating_detection": {"center_x": 150.0, "center_y": 100.0},
        "meta": {},
    }


def base_state():
    positions = machine_positions()
    return {
        "schema_version": optical.SCHEMA_VERSION,
        "phase": "test",
        "queue": [],
        "pending_operation": None,
        "samples": [],
        "original_machine_positions_um": positions,
        "last_machine_positions_um": positions,
        "rois": {
            "trench_target_roi": {"x1": 40.0, "y1": 90.0, "x2": 60.0, "y2": 110.0},
            "grating_spot_roi": {"x1": 140.0, "y1": 90.0, "x2": 170.0, "y2": 120.0},
        },
        "gradient_history": [],
    }


def test_bright_blob_score_is_local_lighting_normalized():
    roi = {"x1": 30.0, "y1": 30.0, "x2": 90.0, "y2": 90.0}
    scores = []
    centers = []
    for background in (20, 80, 150):
        image = np.full((120, 120), background, dtype=np.uint8)
        cv2.circle(image, (60, 55), 5, min(255, background + 90), -1)
        result = optical.detect_bright_blob(image, roi)
        assert result["presence"] == "present"
        scores.append(result["luminosity_score"])
        centers.append((result["center_x"], result["center_y"]))
    assert all(center == pytest.approx((60.0, 55.0), abs=0.6) for center in centers)
    assert max(scores) - min(scores) < 0.01


def test_y_scan_measures_ten_levels_across_a_centered_10_um_range_without_chip_bias():
    state = base_state()
    optical.schedule_y_scan(state)
    moves = [operation for operation in state["queue"] if operation["kind"] == "move"]
    offsets = [operation["target_um"] for operation in moves]
    assert offsets == pytest.approx([*range(-5, 0), *range(1, 6)])
    assert all(operation["stage"] == "Align_Y2" for operation in moves)
    assert all(operation["sample_after"] for operation in moves)
    # Offset zero is the already-recorded initial sample: ten moved levels plus
    # the current evidence frame.
    assert len(moves) == 10


def test_y_scan_selects_the_brightest_present_level_before_z_alignment():
    state = base_state()
    initial = sample(trench_y=None, Align_Y2=0.0)
    initial.update({"purpose": "initial_trench", "trench_score": 0.1})
    weak = sample(trench_y=120.0, Align_Y2=-2.0)
    weak.update({"purpose": "y_scan", "trench_score": 1.0})
    strongest = sample(trench_y=120.0, Align_Y2=3.0)
    strongest.update({"purpose": "y_scan", "trench_score": 4.0})
    state["samples"] = [initial]
    state["y_scan_samples"] = [weak, strongest]

    optical.finish_y_scan(state)

    assert state["selected_y_sample"] is strongest
    operation = state["queue"].pop(0)
    assert operation["stage"] == "Align_Y2"
    assert operation["target_um"] == pytest.approx(3.0)
    assert operation["sample_purpose"] == "z_check"


def test_manual_acceptance_of_uncertain_y_scan_returns_to_that_frames_y_before_z():
    state = base_state()
    reviewed = sample(trench_y=100.0, Align_Y2=-3.0)
    reviewed["trench_score"] = 7.0
    state["last_machine_positions_um"] = machine_positions(Align_Y2=5.0)

    optical.handle_review(
        state,
        {"review_result": {"action": "present"}},
        {"kind": "presence", "target": "y_scan_best", "sample": reviewed},
    )

    operation = state["queue"][-1]
    assert operation["stage"] == "Align_Y2"
    assert operation["target_um"] == pytest.approx(-3.0)
    assert operation["sample_after"] is True
    assert operation["sample_purpose"] == "z_check"
    assert state["phase"] == "z_align"


def test_top_view_positive_z_moves_spot_up_and_correction_uses_opposite_pixel_y_sign():
    assert optical.POSITIVE_ALIGN_X_TO_IMAGE_RIGHT is True
    assert optical.POSITIVE_ALIGN_Z_TO_IMAGE_UP is True

    state = base_state()
    # Spot is below the target box. +Z must move it upward (smaller pixel Y).
    optical.advance_z_alignment(state, sample(trench_y=140.0, Align_Z2=0.0))
    operation = state["queue"].pop(0)
    assert operation["stage"] == "Align_Z2"
    assert operation["target_um"] == pytest.approx(1.0)

    state = base_state()
    # Spot is above the target box. -Z must move it downward (larger pixel Y).
    optical.advance_z_alignment(state, sample(trench_y=60.0, Align_Z2=0.0))
    operation = state["queue"].pop(0)
    assert operation["target_um"] == pytest.approx(-1.0)


def test_lost_trench_spot_restarts_cycle_instead_of_blind_z_search():
    state = base_state()
    optical.advance_z_alignment(state, sample(trench_y=None, Align_Z2=0.0))
    assert state["queue"] == []
    assert state["phase"] == "retry_setup"
    assert "lost during Z alignment" in state["retry_reason"]


def test_ambiguous_grating_present_override_preserves_explicit_confirmation_review():
    state = base_state()
    grating_sample = sample(trench_y=100.0, grating_score=2.0)
    optical.handle_review(
        state,
        {"review_result": {"action": "present"}},
        {"kind": "presence", "target": "grating", "sample": grating_sample},
    )
    assert state["review"] == {"kind": "first_grating", "sample": grating_sample}


def test_full_gradient_uses_all_six_axes_without_an_invented_position_box():
    state = base_state()
    base_pose = {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER}
    base_pose["Align_X2"] = 4.8
    state.update(
        {
            "optimizer_origin_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "gradient_base_pose": base_pose,
            "gradient_base_score": 1.0,
            "current_step_um": 1.0,
            "gradient_probe_samples": [],
        }
    )
    for axis in optical.OPTIMIZER_AXIS_ORDER:
        for sign in (-1, 1):
            pose = dict(base_pose)
            pose[axis] += sign
            state["gradient_probe_samples"].append(
                {
                    "meta": {"axis": axis, "sign": sign},
                    "machine_positions_um": machine_positions(**pose),
                    "grating_score": 1.0 + sign * (2.0 if axis == "Align_X2" else 0.1),
                }
            )
    optical.compute_gradient_proposal(state)
    targets = {operation["stage"]: operation["target_um"] for operation in state["queue"]}
    assert set(state["last_gradient"]) == set(optical.OPTIMIZER_AXIS_ORDER)
    assert targets["Align_X2"] == pytest.approx(5.8)
    assert targets["Align_X2"] > 5.0


def test_each_gradient_iteration_freshly_samples_the_best_pose_before_probing():
    state = base_state()
    best_pose = {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER}
    best_pose["Align_X2"] = 2.0
    state.update(
        {
            "phase": "gradient_prepare",
            "optimizer_origin_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_pose": best_pose,
            "best_score": 99.0,
        }
    )
    optical.prepare_gradient_iteration(state)
    assert state["phase"] == "gradient_base"
    assert all(operation.get("purpose") != "gradient_probe" for operation in state["queue"])
    final_operation = state["queue"][-1]
    assert final_operation["kind"] == "move"
    assert final_operation["stage"] == "Align_X2"
    assert final_operation["target_um"] == pytest.approx(2.0)
    assert final_operation["sample_after"] is True
    assert final_operation["sample_purpose"] == "gradient_base"


def test_fresh_gradient_base_replaces_stale_score_and_queues_six_axis_probes():
    state = base_state()
    state.update(
        {
            "optimizer_origin_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_score": 99.0,
            "current_step_um": 1.0,
        }
    )
    centre = sample(trench_y=100.0, grating_score=1.5)
    centre["purpose"] = "gradient_base"
    optical.handle_completed_sample(state, centre)
    assert state["gradient_base_score"] == pytest.approx(1.5)
    assert state["best_score"] == pytest.approx(1.5)
    probes = [
        operation
        for operation in state["queue"]
        if operation.get("sample_purpose") == "gradient_probe"
    ]
    assert {
        operation["sample_meta"]["axis"]
        for operation in probes
    } == set(optical.OPTIMIZER_AXIS_ORDER)


def test_combined_proposal_must_beat_best_probe_not_only_the_old_base():
    state = base_state()
    best_pose = {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER}
    best_pose["Align_X2"] = 1.0
    proposal_pose = {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER}
    proposal_pose["Align_X2"] = 0.5
    state.update(
        {
            "optimizer_origin_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_pose": best_pose,
            "best_score": 3.0,
            "gradient_base_score": 2.0,
            "current_step_um": 1.0,
            "last_machine_positions_um": machine_positions(**proposal_pose),
        }
    )
    proposal = sample(trench_y=100.0, grating_score=2.5, **proposal_pose)
    proposal["purpose"] = "gradient_proposal"
    optical.handle_completed_sample(state, proposal)
    history = state["gradient_history"][-1]
    assert history["best_probe_or_base_score"] == pytest.approx(3.0)
    assert history["improved"] is False
    assert state["current_step_um"] == pytest.approx(0.5)
    restore = state["queue"][-1]
    assert restore["stage"] == "Align_X2"
    assert restore["target_um"] == pytest.approx(1.0)


def test_nonimproving_gradient_halves_step_but_never_below_point_1():
    state = base_state()
    state.update(
        {
            "optimizer_origin_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_pose": {stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER},
            "best_score": 2.0,
            "gradient_base_score": 2.0,
            "current_step_um": 0.125,
        }
    )
    proposal = sample(trench_y=100.0, grating_score=1.5)
    proposal["purpose"] = "gradient_proposal"
    optical.handle_completed_sample(state, proposal)
    assert state["current_step_um"] == pytest.approx(0.1)


def test_generated_optical_xseq_is_standalone_and_moves_only_six_alignment_axes():
    xml_text = generator.optical_alignment_sequence()
    root = ET.fromstring(xml_text)
    moves = [statement for statement in root.findall("Statement") if statement.attrib.get("Name") == "MoveStage"]
    stages = {
        statement.find("Parameter[@Name='Stage']").attrib.get("StringValue")
        for statement in moves
    }
    assert stages == set(optical.ALLOWED_ALIGNMENT_STAGES)
    assert "Camera_X" not in stages and "Camera_Y" not in stages and "Camera_Z" not in stages
    assert 'StringValue="cleanroom_optical_alignment"' in xml_text
    assert 'StringValue="CleanroomOpticalAlignmentStep"' in xml_text
    assert '"command":"require_active_run"' not in xml_text
    assert 'StringValue="ParamIn"' not in xml_text  # parameter name, not a legacy payload label
    assert generator.optical_alignment_sequence() == (
        generator.WORKFLOW_DIR / "SUB_CleanroomOpticalAlignment_Guarded.xseq"
    ).read_text(encoding="utf-8")
