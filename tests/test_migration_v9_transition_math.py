"""Tests for the migration_v9 vision-computed transition math (TRANSITION_LOGIC.md).

Covers the new placement math that replaces the old fixed-rebase transition
targets: the chip-edge X move, the mirror-corrected trench-drop/rise Y moves,
the laser-clearing Z move, and the tracked final Y descent. Also covers the
"no YASE popups" requirement for the regenerated workflow.
"""

import copy
from pathlib import Path

import pytest

from migrations.migration_v9.python_vision_geometry.v9_offset_workflow import (
    CAPTURE_SPECS,
    OFFSET_SPECS,
    SCHEMA_VERSION,
    TRANSITION_SPECS,
    chip_edge_x_move,
    chip_reference_line_for_session,
    clear_laser_z_move,
    final_descent_y_move,
    initialize_v9_memory,
    record_arm_calibration,
    record_y_tracking,
    right_short_edge_feature,
    tracked_current_y_um,
    trench_drop_y_move,
    trench_rise_y_move,
    vision_placement_target_positions,
)

WORKFLOW_DIR = Path(__file__).resolve().parents[1] / "migrations" / "migration_v9" / "SUB_v9_vision_workflow"
STANDARD_POSITIONS_DIR = Path(__file__).resolve().parents[1] / "migrations" / "migration_v9" / "SUB_v9_standard_positions"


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
    # Rectangle right edge at (300, 425), um_per_pixel = 10. Clearance 150um = 15px.
    session_1 = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_1")
    memory_1 = _memory_with_records({"2.1.1": _record("2.1.1", session_1)})
    result_1 = clear_laser_z_move(memory_1, "2.1.1", "ball_1", {})
    assert result_1["target_ball_y_px"] == pytest.approx(425.0 - 15.0)

    session_2 = _top_view_session(ball_x=250.0, ball_y=425.0, chip_edge_x=300.0, target="ball_2")
    memory_2 = _memory_with_records({"4.1.1": _record("4.1.1", session_2)})
    result_2 = clear_laser_z_move(memory_2, "4.1.1", "ball_2", {})
    assert result_2["target_ball_y_px"] == pytest.approx(425.0 + 15.0)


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
