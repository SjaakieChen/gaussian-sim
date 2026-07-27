"""Tests for the migration_v9 vision-computed transition math (TRANSITION_LOGIC.md).

Covers the new placement math that replaces the old fixed-rebase transition
targets: the chip-edge X move, the mirror-corrected trench-drop/rise Y moves,
the laser-clearing Z move, and the tracked final Y descent. Also covers the
"no YASE popups" requirement for the regenerated workflow.
"""

import copy
import math
from pathlib import Path

import pytest

from migrations.migration_v9.python_vision_geometry.v9_offset_workflow import (
    CAPTURE_SPECS,
    OFFSET_SPECS,
    SCHEMA_VERSION,
    TRANSITION_SPECS,
    PlannedMove,
    chip_edge_x_move,
    chip_reference_line_for_session,
    clear_laser_z_move,
    collision_ordered_offset_moves,
    common_frame_reference_position,
    final_descent_y_move,
    initialize_v9_memory,
    invalidate_dependent_plans,
    next_arm_calibration_correction,
    record_arm_calibration,
    record_y_tracking,
    require_fresh_arm_calibration,
    right_short_edge_feature,
    top_ball_measurement,
    tracked_current_y_um,
    trench_drop_y_move,
    trench_rise_y_move,
    utc_now_text,
    validate_side_insertion_clearance,
    validate_transition_source_prerequisite,
    vision_placement_target_positions,
)

WORKFLOW_DIR = Path(__file__).resolve().parents[1] / "migrations" / "migration_v9" / "SUB_v9_vision_workflow"
STANDARD_POSITIONS_DIR = Path(__file__).resolve().parents[1] / "migrations" / "migration_v9" / "SUB_v9_standard_positions"
DAILY_CALIBRATION_PATH = WORKFLOW_DIR / "SUB_V9EntryDailyCalibration_Guarded.xseq"
FINAL_PLACEMENT_PATH = WORKFLOW_DIR / "SUB_V9EntryFinalPlacement_Guarded.xseq"
BALL_WORKFLOW_PATHS = {
    "ball_1": WORKFLOW_DIR / "SUB_V9EntryBall1Workflow_Guarded.xseq",
    "ball_2": WORKFLOW_DIR / "SUB_V9EntryBall2Workflow_Guarded.xseq",
}
CALIBRATION_CORRECTION_PATHS = {
    "tower_1": WORKFLOW_DIR / "SUB_V9ArmCalibrationCorrection_tower_1_Guarded.xseq",
    "tower_2": WORKFLOW_DIR / "SUB_V9ArmCalibrationCorrection_tower_2_Guarded.xseq",
}


def _pose():
    return {
        "camera": {"machine_x_um": -38000.0, "machine_y_um": -45000.0, "machine_z_um": -93000.0},
        "tower_1": {"machine_x_um": 1000.0, "machine_y_um": 17000.0, "machine_z_um": 2000.0},
        "tower_2": {"machine_x_um": 3000.0, "machine_y_um": 13000.0, "machine_z_um": 5000.0},
        "zoom": {"zoom_um": 4500.0},
    }


def _record(capture_id, session, *, pose=None, revision=1):
    spec = copy.deepcopy(CAPTURE_SPECS[capture_id])
    return {
        **spec,
        "capture_id": capture_id,
        "revision": revision,
        "session": copy.deepcopy(session),
        "machine_positions_um": copy.deepcopy(pose or _pose()),
        "image_dimensions_px": {"image_width_px": 2592, "image_height_px": 1944},
    }


def _memory_with_records(records):
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["capture_records"] = copy.deepcopy(records)
    return memory


def _wide_rectangle_session(*, x1=0.0, x2=300.0, y1=400.0, y2=450.0, role="laser_reference"):
    """A wide rectangle: short edges are the two vertical (left/right) sides."""

    return {
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "rectangle",
                    "feature_role": role,
                    "selection_index": 1,
                    "shape": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
                }
            ]
        }
    }


def _top_view_session(*, ball_x, ball_y, chip_edge_x, target="ball_1", rect_x1=0.0, rect_x2=300.0, rect_y1=400.0, rect_y2=450.0):
    session = _wide_rectangle_session(x1=rect_x1, x2=rect_x2, y1=rect_y1, y2=rect_y2)
    session["selected_recognition"]["roi_1"].extend(
        [
            {
                "shape_kind": "circle",
                "feature_role": f"{target}_gross_ball",
                "selection_index": 2,
                "shape": {"x": ball_x, "y": ball_y, "radius": 25.0},
            },
            {
                "shape_kind": "line",
                "feature_role": "chip_reference",
                "selection_index": 3,
                "shape": {"x1": chip_edge_x - 10.0, "y1": ball_y, "x2": chip_edge_x + 10.0, "y2": ball_y},
            },
        ]
    )
    return session


def _rotated_rectangle_session(*, center, long_axis, long_px=300.0, short_px=50.0):
    cx, cy = center
    ux, uy = long_axis
    length = math.hypot(ux, uy)
    ux, uy = ux / length, uy / length
    # Positive machine Z is image-up relative to the rectangle's long axis.
    zx, zy = uy, -ux
    hx = 0.5 * long_px
    hz = 0.5 * short_px
    corners = [
        {"x": cx - hx * ux - hz * zx, "y": cy - hx * uy - hz * zy},
        {"x": cx + hx * ux - hz * zx, "y": cy + hx * uy - hz * zy},
        {"x": cx + hx * ux + hz * zx, "y": cy + hx * uy + hz * zy},
        {"x": cx - hx * ux + hz * zx, "y": cy - hx * uy + hz * zy},
    ]
    return {
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "rectangle",
                    "feature_role": "laser_reference",
                    "selection_index": 1,
                    "shape": {"corners": corners},
                }
            ]
        }
    }


def _side_view_session(*, ball_y_raw, top_y_raw=500.0, floor_y_raw=200.0, target="ball_1", roi=(0.0, 100.0, 1000.0, 600.0)):
    x1, y1, x2, y2 = roi
    return {
        "mirror_roi": {"x1": x1, "y1": y1, "x2": x2, "y2": y2},
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "circle",
                    "feature_role": f"{target}_side_ball",
                    "selection_index": 1,
                    "shape": {"x": 500.0, "y": ball_y_raw, "radius": 25.0},
                },
                {
                    "shape_kind": "line",
                    "feature_role": "trench_top_surface",
                    "selection_index": 2,
                    "shape": {"x1": 100.0, "y1": top_y_raw, "x2": 900.0, "y2": top_y_raw},
                },
                {
                    "shape_kind": "line",
                    "feature_role": "trench_bottom_floor",
                    "selection_index": 3,
                    "shape": {"x1": 100.0, "y1": floor_y_raw, "x2": 900.0, "y2": floor_y_raw},
                },
            ]
        },
    }


def test_right_short_edge_feature_picks_the_rightmost_short_edge_not_the_centroid():
    session = _wide_rectangle_session(x1=0.0, x2=300.0, y1=400.0, y2=450.0)
    feature = right_short_edge_feature(session, 500.0)
    assert feature.center_px["x"] == pytest.approx(300.0)
    assert feature.center_px["y"] == pytest.approx(425.0)
    assert feature.short_edge_length_px == pytest.approx(50.0)
    assert feature.um_per_pixel == pytest.approx(500.0 / 50.0)


def test_chip_reference_line_for_session_finds_the_selected_line():
    session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0)
    line = chip_reference_line_for_session(session)
    assert 0.5 * (line.image_x1_px + line.image_x2_px) == pytest.approx(300.0)


def test_chip_edge_x_move_moves_ball_center_to_the_chip_edge():
    # Rectangle right edge at x=300 (um_per_pixel = 500/50 = 10), ball 50px left of the chip edge.
    session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0)
    memory = _memory_with_records({"2.1.1": _record("2.1.1", session)})
    result = chip_edge_x_move(memory, "2.1.1", "ball_1", {})
    assert result["image_delta_px"] == pytest.approx(50.0)
    assert result["delta_machine_x_um"] == pytest.approx(500.0)


def test_trench_drop_y_move_signs_match_move_ordering_direction():
    # top_flipped = 600-500=100, floor_flipped = 600-200=400, um_per_pixel = 300/300 = 1.0.
    # ball_flipped = 600-590=10 -> gap_center_to_floor = 400-10 = 390 -> surface_to_floor = 140.
    # required_additional_drop = 140-100 = 40 -> delta_machine_y_um = -40 (move down further).
    session = _side_view_session(ball_y_raw=590.0)
    memory = _memory_with_records({"2.1.1": _record("2.1.1", session)})
    result = trench_drop_y_move(memory, "2.1.1", "ball_1", {})
    assert result["um_per_pixel"] == pytest.approx(1.0)
    assert result["current_gap_surface_to_floor_um"] == pytest.approx(140.0)
    assert result["required_additional_drop_um"] == pytest.approx(40.0)
    assert result["delta_machine_y_um"] == pytest.approx(-40.0)


def test_trench_drop_y_move_rises_back_up_when_already_past_the_target():
    # ball_flipped = 600-100=500 -> gap_center_to_floor=400-500=-100 -> surface_to_floor=-350
    # required_additional_drop = -350-100=-450 -> delta_machine_y_um=+450 (come back up).
    session = _side_view_session(ball_y_raw=100.0)
    memory = _memory_with_records({"2.1.1": _record("2.1.1", session)})
    result = trench_drop_y_move(memory, "2.1.1", "ball_1", {})
    assert result["delta_machine_y_um"] > 0.0


def test_trench_rise_y_move_computes_rise_and_measured_y_below_top():
    # ball_flipped = 600-590=10 -> gap_center_to_top = 10-100=-90 -> surface_to_top=-340
    # required_additional_rise = 100-(-340)=440 -> delta_machine_y_um=+440 (rise).
    # measured_machine_y_um = -gap_center_to_top = 90 (ball is actually above top here; contrived fixture).
    session = _side_view_session(ball_y_raw=590.0)
    memory = _memory_with_records({"2.2.2": _record("2.2.2", session)})
    result = trench_rise_y_move(memory, "2.2.2", "ball_1", {})
    assert result["delta_machine_y_um"] == pytest.approx(440.0)
    assert result["measured_machine_y_um"] == pytest.approx(90.0)


def test_clear_laser_z_move_ball_1_targets_above_the_rectangle_ball_2_below():
    # Rectangle right edge at (300, 425), um_per_pixel = 10. Clearance 100um = 10px.
    session_1 = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    memory_1 = _memory_with_records({"2.1.1": _record("2.1.1", session_1)})
    result_1 = clear_laser_z_move(memory_1, "2.1.1", "ball_1", {})
    assert result_1["target_ball_y_px"] == pytest.approx(425.0 - 10.0)

    session_2 = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_2")
    memory_2 = _memory_with_records({"4.1.1": _record("4.1.1", session_2)})
    result_2 = clear_laser_z_move(memory_2, "4.1.1", "ball_2", {})
    assert result_2["target_ball_y_px"] == pytest.approx(425.0 + 10.0)


def test_top_ball_measurement_matches_image_axes_for_axis_aligned_rectangle():
    reference_session = _wide_rectangle_session(x1=0.0, x2=300.0, y1=400.0, y2=450.0)
    ball_session = {
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "circle",
                    "feature_role": "ball_1_top_ball",
                    "selection_index": 1,
                    "shape": {"x": 170.0, "y": 418.0, "radius": 25.0},
                }
            ]
        }
    }
    memory = _memory_with_records(
        {
            "2.4.1": _record("2.4.1", reference_session),
            "2.5.1": _record("2.5.1", ball_session),
        }
    )
    measurement = top_ball_measurement(
        memory,
        reference_capture_id="2.4.1",
        ball_capture_id="2.5.1",
        target="ball_1",
    )
    # Rectangle center is (150, 425), scale is 500/50 = 10 um/px.
    assert measurement["measured_machine_x_um"] == pytest.approx(200.0)
    assert measurement["measured_machine_z_um"] == pytest.approx(70.0)


def test_top_ball_measurement_uses_laser_rectangle_local_axes_when_slanted():
    center = (400.0, 300.0)
    x_axis = (0.8, 0.6)
    z_axis = (0.6, -0.8)
    scale_um_per_px = 10.0
    desired_x_um = 200.0
    desired_z_um = 100.0
    local_x_px = desired_x_um / scale_um_per_px
    local_z_px = desired_z_um / scale_um_per_px
    ball_x = center[0] + local_x_px * x_axis[0] + local_z_px * z_axis[0]
    ball_y = center[1] + local_x_px * x_axis[1] + local_z_px * z_axis[1]
    reference_session = _rotated_rectangle_session(center=center, long_axis=x_axis)
    ball_session = {
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "circle",
                    "feature_role": "ball_1_top_ball",
                    "selection_index": 1,
                    "shape": {"x": ball_x, "y": ball_y, "radius": 25.0},
                }
            ]
        }
    }
    memory = _memory_with_records(
        {
            "2.4.1": _record("2.4.1", reference_session),
            "2.5.1": _record("2.5.1", ball_session),
        }
    )
    measurement = top_ball_measurement(
        memory,
        reference_capture_id="2.4.1",
        ball_capture_id="2.5.1",
        target="ball_1",
    )
    assert measurement["scale_context"]["measurement_frame"] == "laser_rectangle_local_axes"
    assert measurement["rectangle_local_delta_px"]["machine_x_axis_px"] == pytest.approx(local_x_px)
    assert measurement["rectangle_local_delta_px"]["machine_z_axis_px"] == pytest.approx(local_z_px)
    assert measurement["measured_machine_x_um"] == pytest.approx(desired_x_um)
    assert measurement["measured_machine_z_um"] == pytest.approx(desired_z_um)
    # Old raster-axis math would have reported x=220um and z=-40um here.
    assert measurement["image_delta_ball_minus_reference_px"]["image_x_px"] * scale_um_per_px == pytest.approx(220.0)
    assert -measurement["image_delta_ball_minus_reference_px"]["image_y_px"] * scale_um_per_px == pytest.approx(-40.0)


def test_y_tracking_and_final_descent_settle_to_zero():
    memory = _memory_with_records({})
    record_y_tracking(memory, "ball_1", base_capture_id="2.2.2", base_measured_y_um=-350.0, applied_delta_um=440.0)
    assert tracked_current_y_um(memory, "ball_1") == pytest.approx(90.0)
    descent = final_descent_y_move(memory, "ball_1", {})
    assert descent["delta_machine_y_um"] == pytest.approx(-90.0)
    assert tracked_current_y_um(memory, "ball_1") == pytest.approx(0.0)


def test_final_descent_requires_prior_tracking():
    memory = _memory_with_records({})
    with pytest.raises(ValueError):
        final_descent_y_move(memory, "ball_1", {})


def test_vision_placement_target_positions_dispatches_chip_edge_and_trench_drop():
    # 2.1.1 is a dual top+side view capture: both feature sets live in one session.
    session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0)
    side_session = _side_view_session(ball_y_raw=590.0)
    session["mirror_roi"] = side_session["mirror_roi"]
    session["selected_recognition"]["roi_1"].extend(side_session["selected_recognition"]["roi_1"])
    memory = _memory_with_records({"2.1.1": _record("2.1.1", session)})
    current_positions = _pose()
    targets = vision_placement_target_positions(
        TRANSITION_SPECS["2.1_to_2.2"], memory, current_positions, {}
    )
    assert "tower_1" in targets
    assert targets["tower_1"]["machine_x_um"] == pytest.approx(current_positions["tower_1"]["machine_x_um"] + 500.0)
    assert targets["tower_1"]["machine_y_um"] == pytest.approx(current_positions["tower_1"]["machine_y_um"] - 40.0)


def test_vision_placement_target_positions_rejects_unsupported_kind():
    with pytest.raises(ValueError):
        vision_placement_target_positions({"kind": "not_a_real_kind", "target": "ball_1"}, {}, _pose(), {})


def test_record_arm_calibration_computes_offset_against_the_stored_default():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    result = record_arm_calibration(
        {
            "schema_version": SCHEMA_VERSION,
            "tower": "tower_1",
            "memory": memory,
            "machine_x_um": -26200.0,
            "machine_z_um": 50010.0,
            "standard_positions_path": "migrations/migration_v9/standard_positions.json",
        }
    )
    assert result["ok"] is True
    assert result["move_count"] == 0
    assert result["offset"]["offset_machine_x_um"] == pytest.approx(23.0)
    assert result["offset"]["offset_machine_z_um"] == pytest.approx(12.0)


def test_record_arm_calibration_rejects_unknown_tower():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    with pytest.raises(ValueError):
        record_arm_calibration(
            {
                "schema_version": SCHEMA_VERSION,
                "tower": "tower_3",
                "memory": memory,
                "machine_x_um": 0.0,
                "machine_z_um": 0.0,
                "standard_positions_path": "migrations/migration_v9/standard_positions.json",
            }
        )


def test_require_fresh_arm_calibration_ok_when_recorded_today():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["arm_calibration_offset"] = {
        "tower_1": {
            "recorded_at_utc": utc_now_text(),
            "offset_machine_x_um": 23.0,
            "offset_machine_z_um": 12.0,
        }
    }
    result = require_fresh_arm_calibration(
        {"schema_version": SCHEMA_VERSION, "tower": "tower_1", "memory": memory}
    )
    assert result["ok"] is True
    assert result["action"] == "daily_calibration_fresh"


def test_require_fresh_arm_calibration_fails_closed_when_offset_is_stale():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["arm_calibration_offset"] = {
        "tower_1": {
            "recorded_at_utc": "2000-01-01T00:00:00Z",
            "offset_machine_x_um": 23.0,
            "offset_machine_z_um": 12.0,
        }
    }
    result = require_fresh_arm_calibration(
        {"schema_version": SCHEMA_VERSION, "tower": "tower_1", "memory": memory}
    )
    assert result["ok"] is False
    assert result["action"] == "daily_calibration_required"


def test_require_fresh_arm_calibration_fails_closed_when_never_recorded():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    result = require_fresh_arm_calibration(
        {"schema_version": SCHEMA_VERSION, "tower": "tower_2", "memory": memory}
    )
    assert result["ok"] is False
    assert result["action"] == "daily_calibration_required"


def test_require_fresh_arm_calibration_fails_closed_when_memory_file_is_missing(tmp_path):
    missing_path = tmp_path / "does_not_exist.json"
    result = require_fresh_arm_calibration(
        {"schema_version": SCHEMA_VERSION, "tower": "tower_1", "memory_path": str(missing_path)}
    )
    assert result["ok"] is False
    assert result["action"] == "daily_calibration_required"


def test_require_fresh_arm_calibration_rejects_unknown_tower():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    with pytest.raises(ValueError):
        require_fresh_arm_calibration(
            {"schema_version": SCHEMA_VERSION, "tower": "tower_3", "memory": memory}
        )


def test_next_arm_calibration_correction_returns_bounded_moves_for_both_axes():
    # Standard 2.1 default for tower_1 is x=5331, z=12998 um.
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["arm_calibration_offset"] = {
        "tower_1": {
            "recorded_at_utc": utc_now_text(),
            "offset_machine_x_um": 23.0,
            "offset_machine_z_um": 12.0,
        }
    }
    result = next_arm_calibration_correction(
        {
            "schema_version": SCHEMA_VERSION,
            "tower": "tower_1",
            "memory": memory,
            "standard_positions_path": "migrations/migration_v9/standard_positions.json",
        }
    )
    assert result["ok"] is True
    assert result["position_id"] == "2.1"
    assert result["move_count"] == 2
    assert result["stage1"] == "Align_X1"
    assert result["target1_um"] == pytest.approx(5331.0 + 23.0)
    assert result["stage2"] == "Align_Z1"
    assert result["target2_um"] == pytest.approx(12998.0 + 12.0)


def test_next_arm_calibration_correction_skips_moves_within_tolerance():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["arm_calibration_offset"] = {
        "tower_2": {
            "recorded_at_utc": utc_now_text(),
            "offset_machine_x_um": 0.2,
            "offset_machine_z_um": -0.3,
        }
    }
    result = next_arm_calibration_correction(
        {
            "schema_version": SCHEMA_VERSION,
            "tower": "tower_2",
            "memory": memory,
            "standard_positions_path": "migrations/migration_v9/standard_positions.json",
        }
    )
    assert result["ok"] is True
    assert result["move_count"] == 0
    assert result["action"] == "arm_calibration_correction_not_required"


def test_next_arm_calibration_correction_requires_a_recorded_offset():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    with pytest.raises(ValueError):
        next_arm_calibration_correction(
            {"schema_version": SCHEMA_VERSION, "tower": "tower_1", "memory": memory}
        )


def test_next_arm_calibration_correction_rejects_unknown_tower():
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    with pytest.raises(ValueError):
        next_arm_calibration_correction(
            {"schema_version": SCHEMA_VERSION, "tower": "tower_3", "memory": memory}
        )


def test_arm_calibration_sequences_take_the_picture_before_python_call():
    for tower in ("tower_1", "tower_2"):
        path = WORKFLOW_DIR / f"SUB_V9ArmCalibration_{tower}_ReadOnly.xseq"
        text = path.read_text(encoding="ISO-8859-1")
        assert "DisplayExtdSelectionDialog" not in text
        grab_index = text.index('Name="Grab"')
        call_index = text.index('Name="TMPython_ExecuteScript"')
        assert grab_index < call_index


def test_capture_offset_and_transition_specs_are_internally_consistent():
    for transition_id, spec in TRANSITION_SPECS.items():
        assert spec["target"] in ("ball_1", "ball_2")
        assert spec.get("kind") in {
            "camera_only",
            "vision_chip_edge_and_trench_drop",
            "vision_rise_and_clear_laser",
            "vision_final_descent",
        }
    # Ball 1 chain ends at 2.5.1/2.5_to_final; there is no longer a 2.6.1 capture or
    # transition, matching TRANSITION_LOGIC.md's "no separate final 2.6 revisit needed".
    assert "2.6.1" not in CAPTURE_SPECS
    assert "4.6.2" not in CAPTURE_SPECS
    assert not any("2.6" in transition_id for transition_id in TRANSITION_SPECS)
    assert not any("4.6" in transition_id for transition_id in TRANSITION_SPECS)
    for capture_id in OFFSET_SPECS:
        assert capture_id in CAPTURE_SPECS


@pytest.mark.parametrize(
    "directory", [WORKFLOW_DIR, STANDARD_POSITIONS_DIR]
)
def test_no_yase_popups_anywhere_in_the_generated_workflow(directory):
    xseq_files = sorted(directory.glob("*.xseq"))
    assert xseq_files, f"expected generated .xseq files in {directory}"
    for path in xseq_files:
        text = path.read_text(encoding="ISO-8859-1")
        assert "DisplayExtdSelectionDialog" not in text, f"{path} still shows a YASE popup"


def test_capture_sequences_take_the_picture_immediately_after_setup():
    for path in sorted(WORKFLOW_DIR.glob("SUB_V9CaptureReviewRecord_*.xseq")):
        text = path.read_text(encoding="ISO-8859-1")
        grab_index = text.index('Name="Grab"')
        # Only fiducial check, exposure/illumination settings, and a status
        # line may precede the grab - no popups, no arbitrary extra motion.
        preamble = text[:grab_index]
        assert "MoveStage" not in preamble
        assert "DisplayExtdSelectionDialog" not in preamble


def test_main_workflow_xseq_was_removed_in_favor_of_the_split_workflows():
    assert not (WORKFLOW_DIR / "SUB_V9MainWorkflow_Guarded.xseq").exists()


def test_daily_calibration_workflow_inits_memory_and_calibrates_both_towers_exactly_once():
    text = DAILY_CALIBRATION_PATH.read_text(encoding="ISO-8859-1")
    assert text.count('Name="SEQ::SUB_V9ArmCalibration_tower_1_ReadOnly"') == 1
    assert text.count('Name="SEQ::SUB_V9ArmCalibration_tower_2_ReadOnly"') == 1
    assert 'Name="SEQ::SUB_V9SequenceMemoryInit_ReadOnly"' in text
    # Per-ball placement chains do not belong in the once-per-day subprocess.
    assert "SUB_V9Converge_2.1.1_Guarded" not in text
    assert "SUB_V9Converge_4.1.1_Guarded" not in text


def test_daily_calibration_workflow_never_auto_positions_either_tower():
    # Regression: this sequence used to call SUB_V9MoveToPosition_1.0/1.1/3.0/3.1
    # before each tower's calibration read, which drove the tower to the exact
    # stored default it was supposed to be measuring drift *against* - making
    # the recorded offset ~0 every time and defeating calibration entirely.
    # The operator must manually position and engage each tower's vacuum
    # before running this sequence; it must never move a stage itself.
    text = DAILY_CALIBRATION_PATH.read_text(encoding="ISO-8859-1")
    assert "SUB_V9MoveToPosition" not in text
    assert 'Name="MoveStage"' not in text


@pytest.mark.parametrize("ball,tower,prefix", [("ball_1", "tower_1", "2"), ("ball_2", "tower_2", "4")])
def test_ball_workflow_call_order_is_gate_then_move_then_correction_then_convergence(ball, tower, prefix):
    assert CALIBRATION_CORRECTION_PATHS[tower].is_file()
    text = BALL_WORKFLOW_PATHS[ball].read_text(encoding="ISO-8859-1")
    assert f"&quot;tower&quot;:&quot;{tower}&quot;" in text
    gate_index = text.index("require_fresh_arm_calibration")
    move_index = text.index(f'Name="SEQ::SUB_V9MoveToPosition_{prefix}.1_')
    correction_index = text.index(f'Name="SEQ::SUB_V9ArmCalibrationCorrection_{tower}_Guarded"')
    convergence_index = text.index(f'Name="SEQ::SUB_V9Converge_{prefix}.1.1_Guarded"')
    assert gate_index < move_index < correction_index < convergence_index
    # Calibration and memory init are the once-per-day subprocess's job, not
    # repeated inside every ball run.
    assert "SUB_V9ArmCalibration_tower_1_ReadOnly" not in text
    assert "SUB_V9ArmCalibration_tower_2_ReadOnly" not in text
    assert "SUB_V9SequenceMemoryInit_ReadOnly" not in text


def test_ball_workflows_do_not_call_each_others_chain_or_final_steps():
    ball_1_text = BALL_WORKFLOW_PATHS["ball_1"].read_text(encoding="ISO-8859-1")
    ball_2_text = BALL_WORKFLOW_PATHS["ball_2"].read_text(encoding="ISO-8859-1")
    assert "4.1_to_4.2" not in ball_1_text
    assert "2.1_to_2.2" not in ball_2_text
    for text in (ball_1_text, ball_2_text):
        assert 'Name="SEQ::SUB_V9EntryFinalVerification_ReadOnly"' not in text
        # The final Y descent (X.5_to_final) is deliberately not called from
        # either ball workflow - it moves via SUB_V9EntryFinalPlacement_Guarded.xseq
        # once both balls have reached their X.5.1 holding height, so neither
        # ball is ever seated at its exact final height while the other
        # ball's workflow might still be doing gross motion nearby.
        assert "5_to_final" not in text


def test_arm_calibration_correction_applies_moves_through_the_slow_offset_guard():
    for path in CALIBRATION_CORRECTION_PATHS.values():
        text = path.read_text(encoding="ISO-8859-1")
        assert "SUB_V9ApplyOffsetCorrectionMove_Guarded" in text
        assert "SUB_V9ApplyApproachMove_Guarded" not in text


def test_final_placement_workflow_settles_both_balls_and_only_that():
    text = FINAL_PLACEMENT_PATH.read_text(encoding="ISO-8859-1")
    two_five_index = text.index('Name="SEQ::SUB_V9TransitionMove_2.5_to_final_Guarded"')
    four_five_index = text.index('Name="SEQ::SUB_V9TransitionMove_4.5_to_final_Guarded"')
    assert two_five_index >= 0 and four_five_index >= 0
    # Nothing else - verification stays a separate, manually-run step.
    assert 'Name="SEQ::SUB_V9EntryFinalVerification_ReadOnly"' not in text
    assert "SUB_V9MoveToPosition" not in text


def test_final_descent_transition_requires_both_fine_holds_before_any_descent():
    ball_1_hold = _pose()
    ball_1_session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    memory = _memory_with_records({
        "2.5.1": _record("2.5.1", ball_1_session, pose=ball_1_hold),
    })
    memory["convergence"] = {
        "2.5.1": {"status": "converged", "capture_revision": 1},
    }
    memory["y_position_tracking"] = {
        "ball_1": {"current_estimated_y_um": 90.0},
    }
    with pytest.raises(ValueError, match="4\\.5\\.1"):
        validate_transition_source_prerequisite(
            memory,
            transition_id="2.5_to_final",
            spec=TRANSITION_SPECS["2.5_to_final"],
            current_positions=ball_1_hold,
            params_in={},
            tolerance_um=5.0,
        )


def test_final_descent_transition_accepts_last_finished_ball_camera_pose():
    ball_1_hold = _pose()
    ball_1_hold["camera"] = {"machine_x_um": -38997.0, "machine_y_um": -44996.0, "machine_z_um": -93995.0}
    ball_1_hold["tower_1"] = {"machine_x_um": 120.0, "machine_y_um": 12291.0, "machine_z_um": 15198.0}
    ball_2_hold = copy.deepcopy(ball_1_hold)
    ball_2_hold["camera"] = {"machine_x_um": -38997.0, "machine_y_um": -44843.0, "machine_z_um": -94696.0}
    ball_2_hold["tower_2"] = {"machine_x_um": 989.0, "machine_y_um": 11900.0, "machine_z_um": -12000.0}
    current_positions = copy.deepcopy(ball_2_hold)
    current_positions["tower_1"] = copy.deepcopy(ball_1_hold["tower_1"])
    ball_1_session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    ball_2_session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_2")
    memory = _memory_with_records({
        "2.5.1": _record("2.5.1", ball_1_session, pose=ball_1_hold),
        "4.5.1": _record("4.5.1", ball_2_session, pose=ball_2_hold),
    })
    memory["convergence"] = {
        "2.5.1": {"status": "converged", "capture_revision": 1},
        "4.5.1": {"status": "converged", "capture_revision": 1},
    }
    memory["y_position_tracking"] = {
        "ball_1": {"current_estimated_y_um": 90.0},
        "ball_2": {"current_estimated_y_um": 85.0},
    }
    result = validate_transition_source_prerequisite(
        memory,
        transition_id="2.5_to_final",
        spec=TRANSITION_SPECS["2.5_to_final"],
        current_positions=current_positions,
        params_in={},
        tolerance_um=5.0,
    )
    assert result["status"] == "both_final_holding_points_valid"
    checks = result["final_descent_ready"]["checks"]
    assert checks["ball_1"]["pose_check"]["status"] == "current_stage_matches_recorded_hold_pose"
    assert checks["ball_2"]["pose_check"]["status"] == "current_stage_matches_recorded_hold_pose"


def test_second_final_descent_allows_first_ball_already_settled():
    ball_1_hold = _pose()
    ball_1_hold["tower_1"] = {"machine_x_um": 120.0, "machine_y_um": 12291.0, "machine_z_um": 15198.0}
    ball_2_hold = copy.deepcopy(ball_1_hold)
    ball_2_hold["tower_2"] = {"machine_x_um": 989.0, "machine_y_um": 11900.0, "machine_z_um": -12000.0}
    current_positions = copy.deepcopy(ball_2_hold)
    current_positions["tower_1"] = copy.deepcopy(ball_1_hold["tower_1"])
    current_positions["tower_1"]["machine_y_um"] -= 90.0
    ball_1_session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    ball_2_session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_2")
    memory = _memory_with_records({
        "2.5.1": _record("2.5.1", ball_1_session, pose=ball_1_hold),
        "4.5.1": _record("4.5.1", ball_2_session, pose=ball_2_hold),
    })
    memory["convergence"] = {
        "2.5.1": {"status": "converged", "capture_revision": 1},
        "4.5.1": {"status": "converged", "capture_revision": 1},
    }
    memory["transition_records"] = {
        "2.5_to_final": {"status": "complete"},
    }
    memory["y_position_tracking"] = {
        "ball_1": {"current_estimated_y_um": 0.0},
        "ball_2": {"current_estimated_y_um": 85.0},
    }
    result = validate_transition_source_prerequisite(
        memory,
        transition_id="4.5_to_final",
        spec=TRANSITION_SPECS["4.5_to_final"],
        current_positions=current_positions,
        params_in={},
        tolerance_um=5.0,
    )
    checks = result["final_descent_ready"]["checks"]
    assert checks["ball_1"]["pose_check"]["status"] == "already_final_descent_complete"
    assert checks["ball_2"]["pose_check"]["status"] == "current_stage_matches_recorded_hold_pose"


def test_ball_1_transitions_are_not_blocked_by_pre_existing_ball_2_records():
    # Regression test: v9 used to carry migration_v6's
    # validate_no_ball_1_reentry_after_ball_2 guard, which blocked any ball_1
    # transition once memory contained any ball_2 capture record at all. That
    # was correct only under the old single-MainWorkflow design (ball_1
    # always fully finished before ball_2 started); it incorrectly blocked
    # the "ball_2 first, then ball_1" order the split workflows now support,
    # so it was removed from v9 (v6 keeps its own copy - v6 still runs
    # strictly in order). This confirms ball_2 records alone no longer raise.
    session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    memory = _memory_with_records(
        {
            "2.1.1": _record("2.1.1", session),
            "4.1.1": _record("4.1.1", _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_2")),
        }
    )
    memory["convergence"] = {"2.1.1": {"status": "converged", "capture_revision": 1}}
    result = validate_transition_source_prerequisite(
        memory,
        transition_id="2.1_to_2.2",
        spec=TRANSITION_SPECS["2.1_to_2.2"],
        current_positions=_pose(),
        params_in={},
        tolerance_um=5.0,
    )
    assert result["memory_checked"] is True


def test_common_frame_reference_position_falls_back_to_current_pose_when_fine_capture_missing():
    memory = _memory_with_records({})
    current_positions = _pose()
    current_positions["tower_1"] = {"machine_x_um": 289.0, "machine_y_um": 17000.0, "machine_z_um": 5.0}
    position = common_frame_reference_position(
        memory, target="ball_1", current_positions=current_positions, params_in={}
    )
    assert position["source"] == "current_tower_pose"
    assert position["machine_x_um"] == pytest.approx(289.0)
    assert position["machine_z_um"] == pytest.approx(5.0)


def test_common_frame_reference_position_prefers_fine_measurement_when_available():
    session = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    memory = _memory_with_records({"2.4.1": _record("2.4.1", session), "2.5.1": _record("2.5.1", session)})
    position = common_frame_reference_position(
        memory, target="ball_1", current_positions=_pose(), params_in={}
    )
    assert position["source"] == "fine_top_measurement"


def test_validate_side_insertion_clearance_does_not_require_ball_1_fine_capture():
    # Regression: ball_2's side-insertion clearance check used to require
    # ball_1's 2.4.1/2.5.1 fine captures unconditionally, and ball_2's own
    # 4.4.1/4.5.1 unconditionally too - both impossible this early in either
    # ball's chain if it runs before the other, or before its own fine
    # convergence. With no captures recorded at all, both should now fall
    # back to current_positions.
    memory = _memory_with_records({})
    current_positions = _pose()
    current_positions["tower_1"] = {"machine_x_um": 289.0, "machine_y_um": 17000.0, "machine_z_um": 0.0}
    current_positions["tower_2"] = {"machine_x_um": 989.0, "machine_y_um": 13000.0, "machine_z_um": 0.0}
    result = validate_side_insertion_clearance(
        memory, target="ball_2", params_in={}, current_positions=current_positions
    )
    assert result["status"] == "two_ball_axial_insertion_clearance_valid"
    assert result["ball_1_common_xz_um"]["machine_x_um"] == pytest.approx(289.0)


def test_collision_ordered_offset_moves_does_not_require_ball_1_fine_capture():
    # Regression: this is ball_2's very first correction (4.1.1) - the
    # earliest point ball_2's chain could fail if it runs before ball_1.
    memory = _memory_with_records({})
    current_positions = _pose()
    current_positions["tower_1"] = {"machine_x_um": 289.0, "machine_y_um": 17000.0, "machine_z_um": 0.0}
    planned_moves = [
        PlannedMove(stage="Align_X2", target_um=1000.0, delta_um=10.0, phase="test"),
        PlannedMove(stage="Align_Z2", target_um=2000.0, delta_um=10.0, phase="test"),
    ]
    correction = {"estimated_current_common_xz_um": {"machine_x_um": 989.0, "machine_z_um": 0.0}}
    ordered, collision_path = collision_ordered_offset_moves(
        memory,
        capture_id="4.1.1",
        spec=OFFSET_SPECS["4.1.1"],
        correction=correction,
        planned_moves=planned_moves,
        params_in={},
        current_positions=current_positions,
    )
    assert collision_path["required"] is True
    assert collision_path["status"] == "strict_projected_ball_clearance_valid"
    assert len(ordered) == 2


def test_invalidate_dependent_plans_does_not_touch_the_other_balls_state():
    # Regression: WORKFLOW_CAPTURE_IDS is one flat tuple with every ball_1 id
    # before every ball_2 id, so an unscoped invalidation used to treat all
    # of ball_2 as "downstream" of any re-recorded ball_1 capture. Confirm
    # re-recording an early ball_1 capture leaves ball_2's independently
    # recorded convergence/transition state untouched.
    memory = initialize_v9_memory({"schema_version": SCHEMA_VERSION})
    memory["convergence"] = {
        "2.1.1": {"status": "converged", "capture_revision": 1},
        "4.1.1": {"status": "converged", "capture_revision": 1},
    }
    memory["transition_records"] = {
        "4.1_to_4.2": {"status": "complete", "from_position_id": "4.1", "to_position_id": "4.2"},
    }
    invalidated = invalidate_dependent_plans(memory, "2.1.1", revision=2)
    assert "convergence:4.1.1" not in invalidated
    assert memory["convergence"]["4.1.1"]["status"] == "converged"
    assert "transition:4.1_to_4.2" not in invalidated
    assert memory["transition_records"]["4.1_to_4.2"]["status"] == "complete"
