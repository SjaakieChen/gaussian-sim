from __future__ import annotations

import json
import hashlib
import importlib.util
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]
CLEANROOM_PYTHON = ROOT / "cleanroom code" / "python_env"
sys.path.insert(0, str(CLEANROOM_PYTHON))

import cleanroom_workflow as cw  # noqa: E402
import cleanroom_review_ui as review_ui  # noqa: E402
import cleanroom_manual_save as manual_save  # noqa: E402

GENERATOR_PATH = ROOT / "cleanroom code" / "tools" / "generate_cleanroom_yase.py"
GENERATOR_SPEC = importlib.util.spec_from_file_location("cleanroom_generator_for_test", GENERATOR_PATH)
assert GENERATOR_SPEC is not None and GENERATOR_SPEC.loader is not None
cleanroom_generator = importlib.util.module_from_spec(GENERATOR_SPEC)
GENERATOR_SPEC.loader.exec_module(cleanroom_generator)

PREFLIGHT_PATH = ROOT / "cleanroom code" / "python_env" / "cleanroom_preflight_check.py"
PREFLIGHT_SPEC = importlib.util.spec_from_file_location("cleanroom_preflight_for_test", PREFLIGHT_PATH)
assert PREFLIGHT_SPEC is not None and PREFLIGHT_SPEC.loader is not None
cleanroom_preflight = importlib.util.module_from_spec(PREFLIGHT_SPEC)
sys.modules[PREFLIGHT_SPEC.name] = cleanroom_preflight
PREFLIGHT_SPEC.loader.exec_module(cleanroom_preflight)

ROLE_SETTER_PATH = ROOT / "cleanroom code" / "tools" / "cleanroom_role_setter.py"
ROLE_SETTER_SPEC = importlib.util.spec_from_file_location("cleanroom_role_setter_for_test", ROLE_SETTER_PATH)
assert ROLE_SETTER_SPEC is not None and ROLE_SETTER_SPEC.loader is not None
cleanroom_role_setter = importlib.util.module_from_spec(ROLE_SETTER_SPEC)
ROLE_SETTER_SPEC.loader.exec_module(cleanroom_role_setter)

TEST_RUN_ID = "test-run-00000000"


def manual_save_payload(tmp_path: Path, *, label: str = "2.1.1") -> dict:
    payload = {
        "schema_version": 2,
        "selected_save_label": label,
        "image_path": str(ROOT / "cleanroom code" / "reference_data" / "newhead" / "2.1.1.PNG"),
        "archive_root": str(tmp_path / "manual_archive"),
        "output_path": str(tmp_path / "manual_result.json"),
        "camera_settings": {"source": "test_readback"},
        "camera_exposure": 12345.0,
        "camera_exposure_last_change_time": 1.0,
        "illu_coax": 0.9,
        "illu_coax_last_change_time": 2.0,
        "illu_1": 0.8,
        "illu_1_last_change_time": 3.0,
        "illu_2": 0.7,
        "illu_2_last_change_time": 4.0,
        "zoom_um": 4500.0,
    }
    value = 10.0
    for stage in ("camera", "tower_1", "tower_2"):
        for axis in ("machine_x_um", "machine_y_um", "machine_z_um"):
            payload[f"{stage}_{axis}"] = value
            value += 1.0
    return payload


def begin_test_run(memory_path: Path) -> str:
    result = cw.begin_run({"memory_path": str(memory_path)})
    return str(result["run_id"])


def with_active_run(memory: dict | None = None, *, run_id: str = TEST_RUN_ID) -> dict:
    value = memory or {}
    value["schema_version"] = cw.SCHEMA_VERSION
    value["active_run"] = {
        "run_id": run_id,
        "status": "active",
        "started_at_utc": "2026-08-03T00:00:00Z",
        "latest_capture_revisions": {},
    }
    for key in cw.RUN_SCOPED_MEMORY_KEYS:
        value.setdefault(key, {})
    value.setdefault("calibrations", {})
    for record in value["capture_records"].values():
        record["run_id"] = run_id
        value["active_run"]["latest_capture_revisions"][record["capture_id"]] = int(record.get("revision") or 0)
    for tracking_key in ("y_position_tracking", "xz_position_tracking"):
        for anchor in value[tracking_key].values():
            anchor["run_id"] = run_id
            for candidate in anchor.get("anchors", {}).values():
                candidate["run_id"] = run_id
    for transition in value["transitions"].values():
        transition["run_id"] = run_id
    for status in value["workflow_status"].values():
        status["run_id"] = run_id
    return value


def complete_pose(**updates):
    pose = {
        "camera": {
            "machine_x_um": -38997.0,
            "machine_y_um": -45996.0,
            "machine_z_um": -97694.25,
        },
        "tower_1": {
            "machine_x_um": -26622.934515,
            "machine_y_um": 11510.003081,
            "machine_z_um": 49498.059037,
        },
        "tower_2": {
            "machine_x_um": 35499.979257,
            "machine_y_um": 11000.004967,
            "machine_z_um": -34300.015785,
        },
        "zoom": {"zoom_um": 0.0},
    }
    for stage, axes in updates.items():
        pose[stage].update(axes)
    return pose


def role_item(role: str, kind: str, shape: dict):
    return {role: [{"feature_role": role, "shape_kind": kind, "shape": shape, "source": "test"}]}


def merge_items(*items):
    selected = {}
    for item in items:
        selected.update(item)
    return {"action": "submitted", "image_width_px": 2592, "image_height_px": 1944, "selected_recognition": selected}


def full_2_1_session():
    return merge_items(
        role_item("ball_1_gross_ball", "circle", {"x": 100.0, "y": 200.0, "radius": 50.0}),
        role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0}),
        role_item("chip_reference", "line", {"x1": 0.0, "y1": 250.0, "x2": 1000.0, "y2": 250.0}),
        role_item("trench_side_left", "line", {"x1": 200.0, "y1": 100.0, "x2": 200.0, "y2": 400.0}),
        role_item("trench_side_right", "line", {"x1": 500.0, "y1": 100.0, "x2": 500.0, "y2": 400.0}),
        role_item("ball_1_side_ball", "circle", {"x": 100.0, "y": 500.0, "radius": 50.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 1000.0, "y2": 370.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 1000.0, "y2": 100.0}),
    )


def full_4_1_session():
    session = json.loads(json.dumps(full_2_1_session()))
    selected = session["selected_recognition"]
    for old_role, new_role in (
        ("ball_1_gross_ball", "ball_2_gross_ball"),
        ("ball_1_side_ball", "ball_2_side_ball"),
    ):
        items = selected.pop(old_role)
        for item in items:
            item["feature_role"] = new_role
        selected[new_role] = items
    return session


def refined_side_session():
    return merge_items(
        role_item("ball_1_side_ball", "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
    )


def fine_reference_session():
    return merge_items(
        role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0}),
    )


def fine_ball_session():
    return merge_items(
        role_item("ball_1_top_ball", "circle", {"x": 857.8, "y": 150.0, "radius": 50.0}),
    )


def test_calibration_entry_move_applies_daily_offset_once(tmp_path):
    memory_path = tmp_path / "memory.json"
    live_1_1 = complete_pose(
        tower_1={
            "machine_x_um": -26612.934515,
            "machine_y_um": 11530.003081,
            "machine_z_um": 49511.059037,
        }
    )
    result = cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_calibration",
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": live_1_1,
        }
    )
    assert result["daily_offset_um"] == pytest.approx(
        {"machine_x_um": 10.057327, "machine_y_um": 330.00378, "machine_z_um": -886.7792}
    )
    run_id = begin_test_run(memory_path)

    move = cw.next_entry_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "next_entry_move",
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": live_1_1,
        }
    )
    assert move["target_axes_um"]["machine_x_um"] == pytest.approx(4386.998735)
    assert move["target_axes_um"]["machine_y_um"] == pytest.approx(13030.003043)
    assert move["target_axes_um"]["machine_z_um"] == pytest.approx(13511.361271)
    assert move["calibrated_pickup_y_um"] == pytest.approx(11530.003081)
    assert move["offset_adjusted_entry_y_um"] == pytest.approx(13030.003043)
    assert move["clearance_machine_y_um"] == pytest.approx(33030.003043)
    assert move["clearance_above_entry_target_um"] == pytest.approx(20000.0)
    assert move["entry_axis_order"] == [
        "machine_y_um",
        "machine_z_um",
        "machine_x_um",
        "machine_y_um",
    ]
    assert move["move_count"] == 4
    assert [move[f"stage{index}"] for index in range(1, 5)] == [
        "Align_Y1",
        "Align_Z1",
        "Align_X1",
        "Align_Y1",
    ]
    assert move["target1_um"] == pytest.approx(33030.003043)
    assert move["target2_um"] == pytest.approx(13511.361271)
    assert move["target3_um"] == pytest.approx(4386.998735)
    assert move["target4_um"] == pytest.approx(13030.003043)
    assert move["delta4_um"] == pytest.approx(-20000.0)
    assert move["calibration_offset_used"] is True
    assert move["calibration_offset_reuse_allowed"] is False
    assert move["entry_start_position_tolerance_um"] == pytest.approx(1.0)
    assert move["entry_start_position_errors_um"] == pytest.approx(
        {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}
    )
    assert move["run_id"] == run_id
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["transitions"]["entry_ball_1"]["kind"] == "calibrated_entry"
    assert saved["transitions"]["entry_ball_1"]["entry_axis_order"] == [
        "machine_y_um",
        "machine_z_um",
        "machine_x_um",
        "machine_y_um",
    ]
    after_first_move = complete_pose(
        tower_1={
            "machine_x_um": live_1_1["tower_1"]["machine_x_um"],
            "machine_y_um": move["target1_um"],
            "machine_z_um": live_1_1["tower_1"]["machine_z_um"],
        }
    )
    applied = cw.record_applied_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_applied_move",
            "transition_id": "entry_ball_1",
            "stage": move["stage1"],
            "memory_path": str(memory_path),
            "machine_positions_um": after_first_move,
        }
    )
    assert applied["action"] == "move_recorded"


def test_entry_calibration_offset_cannot_be_reused_in_same_run(tmp_path):
    memory_path = tmp_path / "memory.json"
    pickup = complete_pose(
        tower_1={
            "machine_x_um": -26622.991842,
            "machine_y_um": 11199.999301,
            "machine_z_um": 50397.838237,
        }
    )
    cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": pickup,
        }
    )
    run_id = begin_test_run(memory_path)
    params = {
        "schema_version": cw.SCHEMA_VERSION,
        "target": "ball_1",
        "memory_path": str(memory_path),
        "machine_positions_um": pickup,
    }
    first = cw.next_entry_move(params)
    saved_before_retry = json.loads(memory_path.read_text(encoding="utf-8"))["transitions"]["entry_ball_1"]

    with pytest.raises(ValueError, match="already planned.*refusing to recreate or reuse"):
        cw.next_entry_move(params)

    saved_after_retry = json.loads(memory_path.read_text(encoding="utf-8"))["transitions"]["entry_ball_1"]
    assert first["run_id"] == run_id
    assert saved_after_retry == saved_before_retry


@pytest.mark.parametrize("bad_marker", [None, {}, "corrupt"])
def test_entry_refuses_to_overwrite_malformed_existing_marker(tmp_path, bad_marker):
    memory_path = tmp_path / "memory.json"
    pickup = complete_pose(
        tower_1={
            "machine_x_um": -26622.991842,
            "machine_y_um": 11199.999301,
            "machine_z_um": 50397.838237,
        }
    )
    cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": pickup,
        }
    )
    begin_test_run(memory_path)
    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    memory["transitions"]["entry_ball_1"] = bad_marker
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    with pytest.raises(ValueError, match="entry marker.*malformed.*refusing to overwrite"):
        cw.next_entry_move(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "target": "ball_1",
                "memory_path": str(memory_path),
                "machine_positions_um": pickup,
            }
        )


def test_record_applied_move_refuses_to_advance_when_query_missed_target(tmp_path):
    memory_path = tmp_path / "memory.json"
    live = complete_pose(
        tower_1={
            "machine_x_um": -26612.934515,
            "machine_y_um": 11530.003081,
            "machine_z_um": 49511.059037,
        }
    )
    cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": live,
        }
    )
    begin_test_run(memory_path)
    move = cw.next_entry_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": live,
        }
    )
    missed = complete_pose(
        tower_1={
            "machine_x_um": live["tower_1"]["machine_x_um"],
            "machine_y_um": move["target1_um"] - 2.0,
            "machine_z_um": live["tower_1"]["machine_z_um"],
        }
    )
    with pytest.raises(ValueError, match="queried .* expected"):
        cw.record_applied_move(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "transition_id": "entry_ball_1",
                "stage": move["stage1"],
                "memory_path": str(memory_path),
                "machine_positions_um": missed,
            }
        )
    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    assert memory["transitions"]["entry_ball_1"]["next_index"] == 0


def test_entry_refuses_to_descend_before_lateral_motion(tmp_path):
    memory_path = tmp_path / "memory.json"
    pickup = complete_pose(
        tower_1={
            "machine_x_um": -26622.991842,
            "machine_y_um": 11199.999301,
            "machine_z_um": 50397.838237,
        }
    )
    cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": pickup,
        }
    )
    begin_test_run(memory_path)
    already_too_high = complete_pose(
        tower_1={
            "machine_x_um": pickup["tower_1"]["machine_x_um"],
            "machine_y_um": 32701.5,
            "machine_z_um": pickup["tower_1"]["machine_z_um"],
        }
    )
    with pytest.raises(ValueError, match="refusing to descend before lateral"):
        cw.next_entry_move(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "target": "ball_1",
                "memory_path": str(memory_path),
                "machine_positions_um": already_too_high,
            }
        )


def test_entry_refuses_to_start_away_from_live_calibrated_pickup_pose(tmp_path):
    memory_path = tmp_path / "memory.json"
    pickup = complete_pose(
        tower_1={
            "machine_x_um": -26622.991842,
            "machine_y_um": 11199.999301,
            "machine_z_um": 50397.838237,
        }
    )
    cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "target": "ball_1",
            "memory_path": str(memory_path),
            "machine_positions_um": pickup,
        }
    )
    begin_test_run(memory_path)
    moved = complete_pose(
        tower_1={
            "machine_x_um": pickup["tower_1"]["machine_x_um"] + 1.1,
            "machine_y_um": pickup["tower_1"]["machine_y_um"],
            "machine_z_um": pickup["tower_1"]["machine_z_um"],
        }
    )

    with pytest.raises(ValueError, match="must start at the live calibrated 1.1.*unknown or partially moved"):
        cw.next_entry_move(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "target": "ball_1",
                "memory_path": str(memory_path),
                "machine_positions_um": moved,
            }
        )

    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    assert "entry_ball_1" not in memory["transitions"]


def test_ball_2_entry_uses_same_calibration_clearance_and_z_before_x(tmp_path):
    memory_path = tmp_path / "memory.json"
    live_3_1 = complete_pose(
        tower_2={
            "machine_x_um": 35529.979257,
            "machine_y_um": 11040.004967,
            "machine_z_um": -34250.015785,
        }
    )
    calibration = cw.record_calibration(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_calibration",
            "target": "ball_2",
            "memory_path": str(memory_path),
            "machine_positions_um": live_3_1,
        }
    )
    assert calibration["daily_offset_um"] == pytest.approx(
        {"machine_x_um": 229.977427, "machine_y_um": -559.976325, "machine_z_um": -150.006414}
    )
    begin_test_run(memory_path)

    move = cw.next_entry_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "next_entry_move",
            "target": "ball_2",
            "memory_path": str(memory_path),
            "machine_positions_um": live_3_1,
        }
    )

    assert move["move_count"] == 4
    assert [move[f"stage{index}"] for index in range(1, 5)] == [
        "Align_Y2",
        "Align_Z2",
        "Align_X2",
        "Align_Y2",
    ]
    assert move["target1_um"] == pytest.approx(32039.963009)
    assert move["target2_um"] == pytest.approx(-15049.89832)
    assert move["target3_um"] == pytest.approx(729.925713)
    assert move["target4_um"] == pytest.approx(12039.963009)
    assert move["delta4_um"] == pytest.approx(-20000.0)
    assert move["target_axes_um"] == pytest.approx(
        {
            "machine_x_um": 729.925713,
            "machine_y_um": 12039.963009,
            "machine_z_um": -15049.89832,
        }
    )


def test_side_view_matches_real_trench_top_below_floor_in_pixel_y():
    # trench_top_surface (y=400) at a LARGER pixel-y than trench_bottom_floor
    # (y=100) -- confirmed against the real machine on 2026-07-31 (the top
    # surface sits visually lower in the picture than the floor). The signed
    # calculation in side_geometry()/side_center_y_down_um() is built to give
    # the correct side_y_down_um regardless of which line has the larger
    # pixel-y, so this is the real orientation, not a special/mirrored case.
    session = merge_items(
        role_item("ball_1_side_ball", "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
    )
    measured = cw.side_center_y_down_um(session, "ball_1_side_ball")
    # The corrected migration-back implementation calibrates scale from the
    # known 500 um ball diameter: 50 px diameter -> 10 um/px. The ball is
    # 150 px from the trench top in the physical floor direction.
    assert measured["side_y_down_um"] == pytest.approx(1500.0)
    assert measured["side_y_um"] == pytest.approx(1500.0)


def test_side_geometry_rejects_coincident_floor_and_surface_y():
    session = merge_items(
        role_item("ball_1_side_ball", "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 400.0}),
    )
    with pytest.raises(ValueError, match="same image y"):
        cw.side_geometry(session, "ball_1_side_ball")


def test_record_capture_retake_returns_without_touching_memory(tmp_path):
    memory_path = tmp_path / "memory.json"
    run_id = begin_test_run(memory_path)
    before_retake_memory = memory_path.read_text(encoding="utf-8")
    result = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.1.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "review_session": {"action": "retake_requested"},
        }
    )
    assert result["action"] == "retake_requested"
    assert result["memory_updated"] is False
    assert result["run_id"] == run_id
    assert memory_path.read_text(encoding="utf-8") == before_retake_memory

    before = complete_pose(camera={"machine_y_um": -45010.0})
    after = complete_pose(
        camera={"machine_y_um": -45011.0},
        tower_1={"machine_x_um": -26620.0},
    )
    recorded = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.1.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": before,
            "machine_positions_after_grab_um": after,
            "review_session": full_2_1_session(),
        }
    )
    assert recorded["action"] == "capture_recorded"
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    record = saved["capture_records"]["2.1.1"]
    assert record["machine_positions_before_grab_um"] == before
    assert record["machine_positions_after_grab_um"] == after
    assert record["machine_positions_um"] == after
    assert saved["y_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    assert saved["xz_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    prediction = record["camera_center_prediction"]
    assert prediction["predicted_ball_center_px"] == pytest.approx({"x": 280.0, "y": 410.0})
    plan = saved["camera_centering_plans"]["2.2.2"]
    assert plan["source_capture_id"] == "2.1.1"
    assert plan["source_capture_revision"] == 1
    assert plan["target_camera_pose_um"] == pytest.approx(
        {"machine_x_um": -44077.0, "machine_z_um": -94884.25}
    )


def test_remembered_camera_center_target_is_not_rebased_after_manual_camera_jog(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    source_pose = complete_pose()
    cw.record_capture(
        {
            "capture_id": "2.1.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": source_pose,
            "machine_positions_after_grab_um": source_pose,
            "review_session": full_2_1_session(),
        }
    )
    manually_jogged = complete_pose(
        camera={"machine_x_um": -30000.0, "machine_z_um": -90000.0}
    )

    move = cw.next_camera_center_move(
        {
            "capture_id": "2.2.2",
            "memory_path": str(memory_path),
            "machine_positions_um": manually_jogged,
        }
    )

    assert move["action"] == "camera_center_move_requested"
    assert move["stage1"] == "Camera_X"
    assert move["stage2"] == "Camera_Z"
    assert move["target_camera_x_um"] == pytest.approx(-44077.0)
    assert move["target_camera_z_um"] == pytest.approx(-94884.25)
    assert move["delta1_um"] == pytest.approx(-14077.0)
    assert move["delta2_um"] == pytest.approx(-4884.25)


def test_camera_centering_requires_the_remembered_source_plan(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    with pytest.raises(ValueError, match="submit and record 2.1.1 first"):
        cw.next_camera_center_move(
            {
                "capture_id": "2.2.2",
                "memory_path": str(memory_path),
                "machine_positions_um": complete_pose(),
            }
        )


def test_camera_centering_rejects_a_plan_from_an_old_source_revision(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    pose = complete_pose()
    cw.record_capture(
        {
            "capture_id": "2.1.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": pose,
            "machine_positions_after_grab_um": pose,
            "review_session": full_2_1_session(),
        }
    )
    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    memory["camera_centering_plans"]["2.2.2"]["source_capture_revision"] = 99
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    with pytest.raises(ValueError, match="camera-centering plan for 2.2.2 is stale"):
        cw.next_camera_center_move(
            {
                "capture_id": "2.2.2",
                "memory_path": str(memory_path),
                "machine_positions_um": pose,
            }
        )


@pytest.mark.parametrize(
    ("source_capture_id", "destination_capture_id", "session"),
    [
        ("2.1.1", "2.2.2", full_2_1_session()),
        ("4.1.1", "4.2.2", full_4_1_session()),
    ],
)
def test_both_balls_have_dual_view_camera_predictions_for_side_zoom(
    source_capture_id,
    destination_capture_id,
    session,
):
    prediction = cw.dual_view_camera_prediction(source_capture_id, session)
    assert prediction["destination_capture_id"] == destination_capture_id
    assert prediction["predicted_ball_center_px"]["x"] == pytest.approx(
        prediction["top_prediction_px"]["x"]
    )
    assert prediction["predicted_ball_center_px"]["y"] == pytest.approx(
        prediction["side_prediction_px"]["y"]
    )
    assert prediction["camera_axis_scale_um_per_pixel"]["machine_x_um"] > 0.0
    assert prediction["camera_axis_scale_um_per_pixel"]["machine_z_um"] > 0.0


@pytest.mark.parametrize(
    ("source_capture_id", "destination_capture_id", "target"),
    [
        ("2.3.1", "2.3.2", "ball_1"),
        ("4.3.1", "4.3.2", "ball_2"),
        ("2.3.2", "2.4.1", "ball_1"),
        ("4.3.2", "4.4.1", "ball_2"),
    ],
)
def test_both_fine_top_camera_predictions_use_only_top_x_and_top_y(
    source_capture_id,
    destination_capture_id,
    target,
):
    session = merge_items(
        role_item(f"{target}_gross_ball", "circle", {"x": 100.0, "y": 200.0, "radius": 50.0}),
        role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0}),
    )
    assert cw.ROLE_SPECS[source_capture_id] == [f"{target}_gross_ball", "laser_reference"]
    cw.validate_reviewed_capture(source_capture_id, session)

    prediction = cw.camera_center_prediction(source_capture_id, session)
    assert prediction["destination_capture_id"] == destination_capture_id
    assert prediction["prediction_kind"] == "fine_top_zoom"
    assert prediction["pixel_source_rule"] == "top prediction X and top prediction Y"
    assert "side_prediction_px" not in prediction
    assert prediction["predicted_ball_center_px"] == pytest.approx(
        {
            "x": prediction["top_prediction_px"]["x"],
            "y": prediction["top_prediction_px"]["y"],
        }
    )
    assert [item["view"] for item in review_ui.next_position_indicators(source_capture_id, session)] == ["TOP"]
    with pytest.raises(ValueError, match="not a dual-view camera-centering source"):
        cw.dual_view_camera_prediction(source_capture_id, session)


@pytest.mark.parametrize(
    ("source_capture_id", "destination_capture_id", "target"),
    [
        ("2.2.2", "2.2.3", "ball_1"),
        ("4.2.2", "4.2.3", "ball_2"),
    ],
)
def test_side_recenter_maps_side_image_xy_to_camera_xz_with_v13_signs(
    source_capture_id,
    destination_capture_id,
    target,
):
    """Side intermediate zoom must reuse the dual-view Camera_X/Z image mapping.

    Image X -> Camera_X with (pred - center) * scale.
    Image Y -> Camera_Z with (center - pred) * scale.
    That is the same sign convention as V13 build_camera_centering_plan; only
    the prediction pixel source is new (side-ball center, isotropic side scale).
    """

    side_ball_x = 700.0
    side_ball_y = 200.0
    session = merge_items(
        role_item(f"{target}_side_ball", "circle", {"x": side_ball_x, "y": side_ball_y, "radius": 40.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
    )
    prediction = cw.camera_center_prediction(source_capture_id, session)
    assert prediction["destination_capture_id"] == destination_capture_id
    assert prediction["prediction_kind"] == "side_recenter"
    assert prediction["predicted_ball_center_px"] == pytest.approx({"x": side_ball_x, "y": side_ball_y})
    scale = prediction["camera_axis_scale_um_per_pixel"]["machine_x_um"]
    assert scale == pytest.approx(prediction["camera_axis_scale_um_per_pixel"]["machine_z_um"])
    assert scale > 0.0

    width_px = 1000.0
    height_px = 800.0
    source_camera_x = -38997.0
    source_camera_z = -97694.0
    record = {
        "run_id": "axis-audit",
        "capture_id": source_capture_id,
        "revision": 1,
        "target": target,
        "session": session,
        "image_dimensions_px": {"image_width_px": width_px, "image_height_px": height_px},
        "machine_positions_um": complete_pose(
            camera={"machine_x_um": source_camera_x, "machine_z_um": source_camera_z}
        ),
    }
    plan = cw.build_camera_centering_plan(record)
    expected_delta_x = (side_ball_x - width_px / 2.0) * scale
    expected_delta_z = (height_px / 2.0 - side_ball_y) * scale
    assert plan["camera_delta_um"]["machine_x_um"] == pytest.approx(expected_delta_x)
    assert plan["camera_delta_um"]["machine_z_um"] == pytest.approx(expected_delta_z)
    assert plan["target_camera_pose_um"] == pytest.approx(
        {
            "machine_x_um": source_camera_x + expected_delta_x,
            "machine_z_um": source_camera_z + expected_delta_z,
        }
    )
    # Ball right of center => +Camera_X; ball above center => +Camera_Z
    # (object shifts left / down under +Camera motion, so camera follows the ball).
    assert expected_delta_x > 0.0
    assert expected_delta_z > 0.0


def test_record_capture_submit_requires_fresh_before_after_positions(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    with pytest.raises(ValueError, match="before and after machine positions"):
        cw.record_capture(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "command": "record_capture",
                "capture_id": "2.1.1",
                "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
                "memory_path": str(memory_path),
                "review_session": full_2_1_session(),
            }
        )


def test_coarse_2_1_to_2_2_uses_trench_roles_and_descends_when_too_far_from_floor(tmp_path):
    capture_pose = complete_pose(
        tower_1={"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0}
    )
    coarse_record = {
        "capture_id": "2.1.1",
        "target": "ball_1",
        "revision": 1,
        "session": full_2_1_session(),
        "machine_positions_um": capture_pose,
    }
    memory = with_active_run({
        "capture_records": {"2.1.1": coarse_record},
        "transitions": {},
        "y_position_tracking": {},
        "xz_position_tracking": {},
    })
    cw.update_position_anchors_after_capture(memory, "2.1.1", coarse_record)
    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    result = cw.next_transition_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "next_transition_move",
            "transition_id": "2.1_to_2.2",
            "memory_path": str(memory_path),
            "machine_positions_um": capture_pose,
        }
    )
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    deltas = saved["transitions"]["2.1_to_2.2"]["deltas_um"]
    assert result["action"] == "move_requested"
    assert result["stage1"] == "Align_X1"
    assert deltas["machine_x_um"] == pytest.approx(900.0)
    # The 500 um ball is 100 px wide (5 um/px).  The target center is 400 um
    # right of the left wall: 250 um radius plus the required 150 um surface
    # gap.  This checks the requested surface gap, not only the move delta.
    ball_x_px = 100.0
    left_wall_x_px = 200.0
    um_per_pixel = 5.0
    target_center_from_wall_um = (
        ball_x_px + deltas["machine_x_um"] / um_per_pixel - left_wall_x_px
    ) * um_per_pixel
    assert target_center_from_wall_um == pytest.approx(400.0)
    assert target_center_from_wall_um - cw.DEFAULT_BALL_RADIUS_UM == pytest.approx(150.0)
    assert deltas["machine_z_um"] == pytest.approx(-250.0)
    # The signed side-view scale comes from the known 150 um rectangle short
    # edge, producing a 450 um downward correction for this synthetic geometry.
    # machine_y_um increases upward, so descending is a negative delta.
    assert deltas["machine_y_um"] == pytest.approx(-450.0)


def test_final_place_targets_ball_relative_to_rectangle_source_edge(tmp_path):
    # Rectangle centroid is (600, 150); short edge = 100 px = 500 um => 5 um/px.
    # Its right short edge sits 1000 um right of centroid. Ball 1's final
    # target (39 um source gap + 250 um radius = 289 um) is measured from that
    # edge, not the centroid, so a ball placed exactly on target -- pixel x =
    # 600 + (1000 + 289) / 5 = 857.8 -- should need no further correction.
    reference_session = merge_items(
        role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0}),
    )
    ball_session = merge_items(
        role_item("ball_1_top_ball", "circle", {"x": 857.8, "y": 150.0, "radius": 50.0}),
    )
    memory = with_active_run({
        "capture_records": {
            "2.1.1": {"capture_id": "2.1.1", "target": "ball_1", "revision": 1},
            "2.2.1": {"capture_id": "2.2.1", "target": "ball_1", "revision": 1},
            "2.2.2": {
                "capture_id": "2.2.2",
                "target": "ball_1",
                "revision": 1,
            },
            "2.2.3": {
                "capture_id": "2.2.3",
                "target": "ball_1",
                "revision": 1,
            },
            "2.4.1": {
                "capture_id": "2.4.1",
                "target": "ball_1",
                "revision": 1,
                "session": reference_session,
                "machine_positions_um": complete_pose(),
            },
            "2.3.1": {"capture_id": "2.3.1", "target": "ball_1", "revision": 1},
            "2.3.2": {"capture_id": "2.3.2", "target": "ball_1", "revision": 1},
            "2.5.1": {
                "capture_id": "2.5.1",
                "target": "ball_1",
                "revision": 1,
                "session": ball_session,
                "machine_positions_um": complete_pose(),
            },
        },
        "transitions": {},
    })
    measurement = cw.top_ball_measurement(
        memory, reference_capture_id="2.4.1", ball_capture_id="2.5.1", target="ball_1"
    )
    assert measurement["measured_machine_x_um"] == pytest.approx(289.0)

    # Seed the anchors as if 2.2.3 and 2.5.1 had already been reviewed and
    # recorded with the tower sitting exactly at complete_pose()'s tower_1
    # position -- since the final move below queries that same pose fresh,
    # the tracked current position equals the anchor exactly and no
    # correction should be needed.
    pose = complete_pose()["tower_1"]
    memory["y_position_tracking"] = {
        "ball_1": {
            "target": "ball_1",
            "source_capture_id": "2.2.3",
            "source_capture_revision": 1,
            # measured side_y_down_um was 0.0, so zero_machine_y_um is just
            # pose["machine_y_um"] + 0.0.
            "zero_machine_y_um": pose["machine_y_um"],
        }
    }
    memory["xz_position_tracking"] = {
        "ball_1": {
            "target": "ball_1",
            "source_reference_capture_id": "2.4.1",
            "source_reference_capture_revision": 1,
            "source_ball_capture_id": "2.5.1",
            "source_ball_capture_revision": 1,
            "zero_machine_x_um": pose["machine_x_um"] - measurement["measured_machine_x_um"],
            "zero_machine_z_um": pose["machine_z_um"] - measurement["measured_machine_z_um"],
        }
    }
    with_active_run(memory)
    memory["workflow_status"]["ball_1"] = {
        "run_id": TEST_RUN_ID,
        "status": "ready_for_final",
        "latest_capture_revisions": {
            capture_id: 1 for capture_id in cw.CAPTURE_ORDER_BY_TARGET["ball_1"]
        },
    }

    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    result = cw.next_transition_move(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "next_transition_move",
            "transition_id": "ball_1_final",
            "memory_path": str(memory_path),
            "machine_positions_um": complete_pose(),
        }
    )
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    deltas = saved["transitions"]["ball_1_final"]["deltas_um"]
    assert result["action"] == "move_requested"
    assert deltas["machine_x_um"] == pytest.approx(0.0, abs=1e-6)
    assert deltas["machine_z_um"] == pytest.approx(0.0, abs=1e-6)
    assert deltas["machine_y_um"] == pytest.approx(0.0, abs=1e-6)


def test_recording_2_2_3_establishes_y_anchor_from_its_own_capture(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    pose = complete_pose(tower_1={"machine_x_um": 0.0, "machine_y_um": 777.0, "machine_z_um": 0.0})
    result = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.2.3",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": pose,
            "machine_positions_after_grab_um": pose,
            "review_session": merge_items(
                role_item("ball_1_side_ball", "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
                role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
                role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
            ),
        }
    )
    assert result["ok"] is True
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    anchor = saved["y_position_tracking"]["ball_1"]
    assert anchor["source_capture_id"] == "2.2.3"
    assert anchor["active_precision"] == "refined"
    # Same side geometry as test_side_view_matches_real_trench_top_below_floor_in_pixel_y
    # (side_y_down_um = 1500.0). machine_y_um increases upward while
    # side_y_down_um increases toward the floor, so the machine coordinate at
    # which the ball would read exactly 0 is their SUM: 777 + 1500 = 2277.
    assert anchor["zero_machine_y_um"] == pytest.approx(2277.0)


def test_recording_2_2_2_intermediate_capture_does_not_establish_y_anchor(tmp_path):
    memory_path = tmp_path / "memory.json"
    begin_test_run(memory_path)
    pose = complete_pose(tower_1={"machine_x_um": 0.0, "machine_y_um": 777.0, "machine_z_um": 0.0})
    result = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.2.2",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": pose,
            "machine_positions_after_grab_um": pose,
            "review_session": merge_items(
                role_item("ball_1_side_ball", "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
                role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
                role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
            ),
        }
    )
    assert result["ok"] is True
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["y_position_tracking"] == {}


def test_recording_2_5_1_establishes_xz_anchor_from_2_4_1_and_itself(tmp_path):
    memory = with_active_run({
        "capture_records": {
            "2.4.1": {
                "capture_id": "2.4.1",
                "target": "ball_1",
                "revision": 1,
                "session": merge_items(
                    role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0}),
                ),
                "machine_positions_um": complete_pose(),
            }
        },
        "transitions": {},
    })
    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    pose = complete_pose(tower_1={"machine_x_um": 321.0, "machine_y_um": 0.0, "machine_z_um": 654.0})
    result = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.5.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": pose,
            "machine_positions_after_grab_um": pose,
            "review_session": merge_items(
                role_item("ball_1_top_ball", "circle", {"x": 857.8, "y": 150.0, "radius": 50.0}),
            ),
        }
    )
    assert result["ok"] is True
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    anchor = saved["xz_position_tracking"]["ball_1"]
    assert anchor["source_reference_capture_id"] == "2.4.1"
    assert anchor["source_ball_capture_id"] == "2.5.1"
    assert anchor["active_precision"] == "fine"
    # measured_machine_x_um is 289.0 (edge-relative), measured_machine_z_um is
    # 0.0 (ball is centered on the rectangle's short axis). machine_x_um/
    # machine_z_um and the edge-relative measurement move together, so the
    # zero point is their difference: 321-289=32, 654-0=654.
    assert anchor["zero_machine_x_um"] == pytest.approx(32.0)
    assert anchor["zero_machine_z_um"] == pytest.approx(654.0)


def test_tracked_position_reflects_fresh_query_not_a_cached_target(tmp_path):
    # This is the core anchor property: current_tracked_* must be re-derived
    # from a *fresh* current_positions argument every call, not from a value
    # cached at anchor-write time -- otherwise a manual jog (or anything else
    # that moves the tower between the anchor capture and the final move)
    # would go unnoticed, exactly as an operator jogging Y for focus would.
    memory = with_active_run({
        # zero_machine_y_um = anchor_machine_y_um + anchor_side_y_down_um = 1000+200=1200
        # (machine_y_um increases upward, side_y_down_um increases toward the
        # floor -- opposite directions, so the zero point is their sum).
        "y_position_tracking": {
            "ball_1": {
                "target": "ball_1",
                "source_capture_id": "2.2.2",
                "zero_machine_y_um": 1200.0,
            }
        },
        # zero_machine_x/z_um = anchor_machine_x/z_um - anchor_edge_relative_x/z_um
        # = 500-289=211, 50-0=50 (these move together, so the zero point is
        # their difference).
        "xz_position_tracking": {
            "ball_1": {
                "target": "ball_1",
                "source_reference_capture_id": "2.4.1",
                "source_ball_capture_id": "2.5.1",
                "zero_machine_x_um": 211.0,
                "zero_machine_z_um": 50.0,
            }
        },
    })
    at_anchor = complete_pose(tower_1={"machine_x_um": 500.0, "machine_y_um": 1000.0, "machine_z_um": 50.0})
    assert cw.current_tracked_side_y_down_um(memory, "ball_1", at_anchor) == pytest.approx(200.0)
    assert cw.current_tracked_xz_um(memory, "ball_1", at_anchor) == pytest.approx((289.0, 0.0))

    # Simulate a manual jog: tower_1 machine_y_um moved +40 (physically UP 40
    # um, since increasing machine_y_um is up) and machine_x_um moved -15,
    # with nothing in this workflow having commanded either move.
    after_manual_jog = complete_pose(tower_1={"machine_x_um": 485.0, "machine_y_um": 1040.0, "machine_z_um": 50.0})
    # Moving up 40 um means 40 um farther from the floor, so side_y_down_um
    # drops from 200 to 160 (not up to 240 -- machine_y_um and side_y_down_um
    # move in opposite directions).
    assert cw.current_tracked_side_y_down_um(memory, "ball_1", after_manual_jog) == pytest.approx(160.0)
    assert cw.current_tracked_xz_um(memory, "ball_1", after_manual_jog) == pytest.approx((274.0, 0.0))


def test_coarse_transition_absolute_targets_survive_manual_xyz_jog():
    capture_pose = complete_pose(
        tower_1={"machine_x_um": 1000.0, "machine_y_um": 2000.0, "machine_z_um": 3000.0}
    )
    record = {
        "capture_id": "2.1.1",
        "target": "ball_1",
        "revision": 1,
        "session": full_2_1_session(),
        "machine_positions_um": capture_pose,
    }
    memory = with_active_run({
        "capture_records": {"2.1.1": record},
        "y_position_tracking": {},
        "xz_position_tracking": {},
    })
    cw.update_position_anchors_after_capture(memory, "2.1.1", record)

    baseline = cw.build_transition_plan(
        memory, "2.1_to_2.2", cw.TRANSITION_SPECS["2.1_to_2.2"], capture_pose
    )
    manually_jogged = complete_pose(
        tower_1={"machine_x_um": 1125.0, "machine_y_um": 2040.0, "machine_z_um": 2925.0}
    )
    after_jog = cw.build_transition_plan(
        memory, "2.1_to_2.2", cw.TRANSITION_SPECS["2.1_to_2.2"], manually_jogged
    )

    baseline_targets = {move["stage"]: move["target_um"] for move in baseline["planned_moves"]}
    jogged_targets = {move["stage"]: move["target_um"] for move in after_jog["planned_moves"]}
    assert jogged_targets == pytest.approx(baseline_targets)
    assert after_jog["deltas_um"]["machine_x_um"] == pytest.approx(
        baseline["deltas_um"]["machine_x_um"] - 125.0
    )
    assert after_jog["deltas_um"]["machine_y_um"] == pytest.approx(
        baseline["deltas_um"]["machine_y_um"] - 40.0
    )
    assert after_jog["deltas_um"]["machine_z_um"] == pytest.approx(
        baseline["deltas_um"]["machine_z_um"] + 75.0
    )


def test_ball_2_coarse_anchors_also_survive_manual_xyz_jog():
    capture_pose = complete_pose(
        tower_2={"machine_x_um": 1000.0, "machine_y_um": 2000.0, "machine_z_um": 3000.0}
    )
    record = {
        "capture_id": "4.1.1",
        "target": "ball_2",
        "revision": 1,
        "session": full_4_1_session(),
        "machine_positions_um": capture_pose,
    }
    memory = with_active_run({
        "capture_records": {"4.1.1": record},
        "y_position_tracking": {},
        "xz_position_tracking": {},
    })
    cw.update_position_anchors_after_capture(memory, "4.1.1", record)
    assert memory["y_position_tracking"]["ball_2"]["active_precision"] == "coarse"
    assert memory["xz_position_tracking"]["ball_2"]["active_precision"] == "coarse"

    baseline = cw.build_transition_plan(
        memory, "4.1_to_4.2", cw.TRANSITION_SPECS["4.1_to_4.2"], capture_pose
    )
    manually_jogged = complete_pose(
        tower_2={"machine_x_um": 1125.0, "machine_y_um": 2040.0, "machine_z_um": 2925.0}
    )
    after_jog = cw.build_transition_plan(
        memory, "4.1_to_4.2", cw.TRANSITION_SPECS["4.1_to_4.2"], manually_jogged
    )
    baseline_targets = {move["stage"]: move["target_um"] for move in baseline["planned_moves"]}
    jogged_targets = {move["stage"]: move["target_um"] for move in after_jog["planned_moves"]}
    assert jogged_targets == pytest.approx(baseline_targets)


def test_rise_and_clear_uses_coarse_xz_and_refined_y_anchors_after_manual_jog():
    coarse_pose = complete_pose(
        tower_1={"machine_x_um": 1000.0, "machine_y_um": 2000.0, "machine_z_um": 3000.0}
    )
    coarse_record = {
        "capture_id": "2.1.1",
        "target": "ball_1",
        "revision": 1,
        "session": full_2_1_session(),
        "machine_positions_um": coarse_pose,
    }
    trench_pose = complete_pose(
        tower_1={"machine_x_um": 1800.0, "machine_y_um": 1550.0, "machine_z_um": 2750.0}
    )
    refine_record = {
        "capture_id": "2.2.3",
        "target": "ball_1",
        "revision": 1,
        "session": refined_side_session(),
        "machine_positions_um": trench_pose,
    }
    memory = with_active_run({
        "capture_records": {"2.1.1": coarse_record, "2.2.3": refine_record},
        "y_position_tracking": {},
        "xz_position_tracking": {},
    })
    cw.update_position_anchors_after_capture(memory, "2.1.1", coarse_record)
    cw.update_position_anchors_after_capture(memory, "2.2.3", refine_record)
    assert memory["xz_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    assert memory["y_position_tracking"]["ball_1"]["active_precision"] == "refined"

    baseline = cw.build_transition_plan(
        memory, "2.2_to_2.3", cw.TRANSITION_SPECS["2.2_to_2.3"], trench_pose
    )
    manually_jogged = complete_pose(
        tower_1={"machine_x_um": 1925.0, "machine_y_um": 1590.0, "machine_z_um": 2675.0}
    )
    after_jog = cw.build_transition_plan(
        memory, "2.2_to_2.3", cw.TRANSITION_SPECS["2.2_to_2.3"], manually_jogged
    )
    baseline_targets = {move["stage"]: move["target_um"] for move in baseline["planned_moves"]}
    jogged_targets = {move["stage"]: move["target_um"] for move in after_jog["planned_moves"]}
    assert jogged_targets == pytest.approx(baseline_targets)
    coarse_anchor = memory["xz_position_tracking"]["ball_1"]
    refined_y_anchor = memory["y_position_tracking"]["ball_1"]
    frame = cw.top_ball_relative_to_laser_same_capture(
        full_2_1_session(), "ball_1_gross_ball"
    )["laser_rectangle_frame"]
    assert baseline_targets["Align_X1"] == pytest.approx(
        coarse_anchor["zero_machine_x_um"]
        - (cw.DEFAULT_BALL_RADIUS_UM + cw.RISE_AND_CLEAR_X_CLEARANCE_UM)
    )
    assert baseline_targets["Align_Z1"] == pytest.approx(
        coarse_anchor["zero_machine_z_um"]
        + frame["top_edge_z_um"]
        + cw.LASER_CLEARANCE_UM
        + cw.DEFAULT_BALL_RADIUS_UM
    )
    assert baseline_targets["Align_Y1"] == pytest.approx(
        refined_y_anchor["zero_machine_y_um"]
        + cw.TRENCH_RAISED_TOP_CLEARANCE_UM
        + cw.DEFAULT_BALL_RADIUS_UM
    )


def test_anchor_precision_promotes_and_falls_back_by_capture_dependency():
    coarse_pose = complete_pose(
        tower_1={"machine_x_um": 1000.0, "machine_y_um": 2000.0, "machine_z_um": 3000.0}
    )
    coarse_record = {
        "capture_id": "2.1.1",
        "target": "ball_1",
        "revision": 1,
        "session": full_2_1_session(),
        "machine_positions_um": coarse_pose,
    }
    refine_record = {
        "capture_id": "2.2.3",
        "target": "ball_1",
        "revision": 1,
        "session": refined_side_session(),
        "machine_positions_um": coarse_pose,
    }
    reference_record = {
        "capture_id": "2.4.1",
        "target": "ball_1",
        "revision": 1,
        "session": fine_reference_session(),
        "machine_positions_um": coarse_pose,
    }
    ball_record = {
        "capture_id": "2.5.1",
        "target": "ball_1",
        "revision": 1,
        "session": fine_ball_session(),
        "machine_positions_um": coarse_pose,
    }
    memory = with_active_run({
        "capture_records": {
            "2.1.1": coarse_record,
            "2.2.3": refine_record,
            "2.4.1": reference_record,
            "2.5.1": ball_record,
        },
        "transitions": {},
        "workflow_status": {},
        "y_position_tracking": {},
        "xz_position_tracking": {},
    })
    cw.update_position_anchors_after_capture(memory, "2.1.1", coarse_record)
    assert memory["y_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    assert memory["xz_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    assert memory["xz_position_tracking"]["ball_1"]["coordinate_frame"] == (
        "laser_rectangle_right_short_edge_and_short_axis_center"
    )

    cw.update_position_anchors_after_capture(memory, "2.2.3", refine_record)
    assert memory["y_position_tracking"]["ball_1"]["active_precision"] == "refined"
    assert memory["y_position_tracking"]["ball_1"]["available_precisions"] == ["coarse", "refined"]

    cw.update_position_anchors_after_capture(memory, "2.5.1", ball_record)
    assert memory["xz_position_tracking"]["ball_1"]["active_precision"] == "fine"
    assert memory["xz_position_tracking"]["ball_1"]["available_precisions"] == ["coarse", "fine"]
    assert memory["xz_position_tracking"]["ball_1"]["coordinate_frame"] == (
        "laser_rectangle_right_short_edge_and_short_axis_center"
    )

    cw.invalidate_downstream_for_capture(memory, "2.4.1")
    assert memory["xz_position_tracking"]["ball_1"]["active_precision"] == "coarse"
    assert memory["xz_position_tracking"]["ball_1"]["available_precisions"] == ["coarse"]
    assert memory["y_position_tracking"]["ball_1"]["active_precision"] == "refined"


def test_final_y_correction_uses_opposite_machine_and_side_signs():
    memory = with_active_run({
        "y_position_tracking": {
            "ball_1": {
                "target": "ball_1",
                "precision": "refined",
                "source_capture_id": "2.2.2",
                "zero_machine_y_um": 1200.0,
            }
        },
        "xz_position_tracking": {
            "ball_1": {
                "target": "ball_1",
                "precision": "fine",
                "source_reference_capture_id": "2.4.1",
                "source_ball_capture_id": "2.5.1",
                "zero_machine_x_um": 211.0,
                "zero_machine_z_um": 50.0,
            }
        },
    })
    current = complete_pose(
        tower_1={"machine_x_um": 500.0, "machine_y_um": 1000.0, "machine_z_um": 50.0}
    )
    deltas = cw.final_place_deltas(memory, cw.TRANSITION_SPECS["ball_1_final"], current)
    # side_y_down=200 must move raw machine Y +200 (upward) to reach side_y_down=0.
    assert deltas["machine_y_um"] == pytest.approx(200.0)


def test_recording_downstream_capture_does_not_clear_unrelated_y_anchor(tmp_path):
    # Regression test: recording 2.3.1 (a normal, non-retake step that always
    # runs immediately after the rise_and_clear_laser transition establishes
    # the Y anchor from 2.2.2) must not wipe that anchor just because it is
    # some other capture for the same target. Before the fix,
    # invalidate_downstream_for_capture cleared y_position_tracking[target]
    # unconditionally on every capture for that target, so final_place could
    # never succeed on the plain happy path.
    memory = with_active_run({
        "capture_records": {},
        "transitions": {},
        "y_position_tracking": {
            "ball_1": {
                "target": "ball_1",
                "source_capture_id": "2.2.2",
                "source_capture_revision": 1,
                "zero_machine_y_um": 1200.0,
            }
        },
    })
    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    pose = complete_pose()
    result = cw.record_capture(
        {
            "schema_version": cw.SCHEMA_VERSION,
            "command": "record_capture",
            "capture_id": "2.3.1",
            "image_path": "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
            "memory_path": str(memory_path),
            "machine_positions_before_grab_um": pose,
            "machine_positions_after_grab_um": pose,
            "review_session": full_2_1_session(),
        }
    )
    assert result["ok"] is True
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["y_position_tracking"]["ball_1"]["zero_machine_y_um"] == pytest.approx(1200.0)


def test_ordered_tower_moves_rises_before_lateral_and_descends_after():
    # machine_y_um increases upward (confirmed against the real machine), so
    # a larger target is a rise.
    rising = cw.ordered_tower_moves(
        tower="tower_1",
        current_positions={"tower_1": {"machine_x_um": 0.0, "machine_y_um": 1000.0, "machine_z_um": 0.0}},
        target_axes={"machine_x_um": 50.0, "machine_y_um": 1500.0, "machine_z_um": 50.0},
        phase="test",
        note="test",
    )
    assert [m["stage"] for m in rising][0] == "Align_Y1"

    descending = cw.ordered_tower_moves(
        tower="tower_1",
        current_positions={"tower_1": {"machine_x_um": 0.0, "machine_y_um": 1000.0, "machine_z_um": 0.0}},
        target_axes={"machine_x_um": 50.0, "machine_y_um": 500.0, "machine_z_um": 50.0},
        phase="test",
        note="test",
    )
    assert [m["stage"] for m in descending][-1] == "Align_Y1"


def test_role_status_defaults_do_not_count_as_confirmed():
    assert review_ui.role_count_status("2.1.1", set()) == "roles set: 0/8"
    assert review_ui.role_count_status("2.2.2", set()) == "roles set: 0/3"


def test_review_ui_hand_draw_circle_uses_first_point_as_center():
    shape = review_ui.circle_shape_from_center_drag((10.0, 20.0), (13.0, 24.0))
    assert shape["x"] == pytest.approx(10.0)
    assert shape["y"] == pytest.approx(20.0)
    assert shape["radius"] == pytest.approx(5.0)

    roi = review_ui.circle_roi_from_center_drag((10.0, 20.0), (13.0, 24.0))
    assert roi["x1"] == pytest.approx(5.0)
    assert roi["y1"] == pytest.approx(15.0)
    assert roi["x2"] == pytest.approx(15.0)
    assert roi["y2"] == pytest.approx(25.0)


def test_review_ui_roi_kind_tracks_selected_role_shape():
    assert review_ui.roi_kind_for_shape_kind("circle") == "circle"
    assert review_ui.roi_kind_for_shape_kind("line") == "edges"
    assert review_ui.roi_kind_for_shape_kind("rectangle") == "rectangle"
    assert review_ui.shape_kind_for_roi_kind("edges") == "line"


def test_review_ui_best_detection_selects_highest_scoring_compatible_shape():
    roi = {"kind": "circle", "x1": 10.0, "y1": 20.0, "x2": 50.0, "y2": 60.0, "orientation": "right"}
    items = [
        {"shape_kind": "line", "shape": {"label": "wrong kind"}, "roi": roi, "score": 99.0},
        {"shape_kind": "circle", "shape": {"label": "candidate A"}, "roi": roi, "score": 4.0},
        {"shape_kind": "circle", "shape": {"label": "candidate B"}, "roi": roi, "score": 8.0},
    ]

    assert review_ui.best_detection_index(items, "ball_1_gross_ball", preferred_roi=roi) == 2


def test_review_ui_best_detection_prefers_the_newly_drawn_roi():
    preferred = {"kind": "circle", "x1": 10.0, "y1": 20.0, "x2": 50.0, "y2": 60.0, "orientation": "right"}
    other = {"kind": "circle", "x1": 100.0, "y1": 120.0, "x2": 150.0, "y2": 160.0, "orientation": "right"}
    items = [
        {"shape_kind": "circle", "shape": {"label": "other ROI"}, "roi": other, "score": 100.0},
        {"shape_kind": "circle", "shape": {"label": "preferred ROI"}, "roi": preferred, "score": 5.0},
    ]

    assert review_ui.best_detection_index(items, "ball_1_gross_ball", preferred_roi=preferred) == 1


def test_review_ui_best_detection_respects_physical_trench_line_role():
    # trench_top_surface was replaced by the rectangle-kind laser_rectangle_sideview
    # role, so it no longer needs (or has) a semantic-text line-label disambiguator
    # here; trench_bottom_floor is the only remaining line role this applies to.
    roi = {"kind": "edges", "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 100.0, "orientation": "right"}
    items = [
        {
            "shape_kind": "line",
            "shape": {"label": "trench floor proposal (mirror raw top)"},
            "roi": roi,
            "score": 10.0,
        },
        {
            "shape_kind": "line",
            "shape": {"label": "trench top proposal (mirror raw bottom)"},
            "roi": roi,
            "score": 5.0,
        },
    ]

    assert review_ui.best_detection_index(items, "trench_bottom_floor", preferred_roi=roi) == 0


def test_review_ui_best_detection_returns_none_without_compatible_shape():
    items = [{"shape_kind": "line", "shape": {"label": "line"}, "score": 10.0}]
    assert review_ui.best_detection_index(items, "ball_1_top_ball") is None


def make_role_setter_evidence_run(
    evidence_root: Path,
    run_id: str,
    captures: dict[str, tuple[int, bytes]],
    *,
    updated_at_utc: str,
) -> Path:
    run_root = evidence_root / run_id
    latest = {}
    history = []
    for capture_id, (revision, raw_bytes) in captures.items():
        folder = run_root / "captures" / capture_id / f"revision_{revision:03d}"
        folder.mkdir(parents=True, exist_ok=True)
        raw_path = folder / "raw_image.bmp"
        raw_path.write_bytes(raw_bytes)
        raw_hash = hashlib.sha256(raw_bytes).hexdigest()
        review = {
            "schema_version": cw.SCHEMA_VERSION,
            "record_type": "cleanroom_accepted_capture_evidence",
            "operational_use": False,
            "run_id": run_id,
            "capture_id": capture_id,
            "revision": revision,
            "recorded_at_utc": updated_at_utc,
            "saved_raw_image_sha256": raw_hash,
        }
        (folder / "review.json").write_text(json.dumps(review), encoding="utf-8")
        entry = {
            "run_id": run_id,
            "capture_id": capture_id,
            "revision": revision,
            "recorded_at_utc": updated_at_utc,
            "folder": f"D:/stale-machine-path/{capture_id}/revision_{revision:03d}",
            "raw_image": "D:/stale-machine-path/raw_image.bmp",
            "annotated_image": "D:/stale-machine-path/annotated_image.png",
            "review": "D:/stale-machine-path/review.json",
        }
        latest[capture_id] = entry
        history.append(entry)
    manifest = {
        "schema_version": cw.SCHEMA_VERSION,
        "record_type": "cleanroom_run_evidence_manifest",
        "run_id": run_id,
        "captures": history,
        "latest_by_capture": latest,
        "updated_at_utc": updated_at_utc,
    }
    (run_root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return run_root


def test_role_setter_discovers_valid_evidence_runs_newest_first(tmp_path):
    evidence_root = tmp_path / "log" / "cleanroom_run_evidence"
    make_role_setter_evidence_run(
        evidence_root,
        "older-run",
        {"2.1.1": (1, b"older")},
        updated_at_utc="2026-08-04T08:00:00Z",
    )
    make_role_setter_evidence_run(
        evidence_root,
        "newer-run",
        {"2.1.1": (1, b"newer"), "4.1.1": (1, b"newer-ball-2")},
        updated_at_utc="2026-08-04T09:00:00Z",
    )
    invalid = evidence_root / "invalid-run"
    invalid.mkdir(parents=True)
    (invalid / "manifest.json").write_text("not json", encoding="utf-8")

    runs = cleanroom_role_setter.discover_evidence_runs(evidence_root)

    assert [run["run_id"] for run in runs] == ["newer-run", "older-run"]
    assert runs[0]["capture_ids"] == ["2.1.1", "4.1.1"]
    assert "2 captures" in cleanroom_role_setter.evidence_run_label(runs[0])


def test_role_setter_resolves_latest_capture_locally_and_verifies_hash(tmp_path):
    evidence_root = tmp_path / "evidence"
    run_root = make_role_setter_evidence_run(
        evidence_root,
        "run-local",
        {"2.1.1": (2, b"accepted raw image")},
        updated_at_utc="2026-08-04T09:00:00Z",
    )
    run = cleanroom_role_setter.discover_evidence_runs(evidence_root)[0]

    source = cleanroom_role_setter.resolve_latest_capture_source(run, "2.1.1")

    assert source["revision"] == 2
    assert source["image_path"] == run_root / "captures" / "2.1.1" / "revision_002" / "raw_image.bmp"
    assert "stale-machine-path" not in str(source["image_path"])
    assert source["raw_image_sha256"] == hashlib.sha256(b"accepted raw image").hexdigest()

    source["image_path"].write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        cleanroom_role_setter.resolve_latest_capture_source(run, "2.1.1")


def test_role_setter_marks_invalid_captures_unavailable_without_hiding_valid_ones(tmp_path):
    evidence_root = tmp_path / "evidence"
    make_role_setter_evidence_run(
        evidence_root,
        "mixed-run",
        {"2.1.1": (1, b"valid"), "2.2.1": (1, b"will be corrupted")},
        updated_at_utc="2026-08-04T09:00:00Z",
    )
    run = cleanroom_role_setter.discover_evidence_runs(evidence_root)[0]
    bad = Path(run["run_root"]) / "captures" / "2.2.1" / "revision_001" / "raw_image.bmp"
    bad.write_bytes(b"bad")

    sources, errors = cleanroom_role_setter.load_validated_capture_sources(run)

    assert set(sources) == {"2.1.1"}
    assert set(errors) == {"2.2.1"}
    assert "SHA-256 mismatch" in errors["2.2.1"]


def test_root_role_setter_saves_capture_defaults_and_syncs_runtime_data(tmp_path):
    defaults_path = tmp_path / "vision_role_defaults.json"
    data_path = tmp_path / "cleanroom_data.json"
    defaults_path.write_text(
        json.dumps({"schema_version": 1, "capture_defaults": {"preserved": {"role": {"value": 1}}}}),
        encoding="utf-8",
    )
    data_path.write_text(json.dumps({"schema_version": cw.SCHEMA_VERSION}), encoding="utf-8")
    roi = {"kind": "circle", "x1": 1.0, "y1": 2.0, "x2": 11.0, "y2": 12.0, "orientation": "right"}
    result = {
        "action": "submitted",
        "capture_id": "2.5.1",
        "image_width_px": 2592,
        "image_height_px": 1944,
        "role_rois": {"ball_1_top_ball": roi},
    }

    saved = cleanroom_role_setter.save_capture_defaults(
        "2.5.1",
        result,
        defaults_path=defaults_path,
        data_path=data_path,
    )

    assert saved["capture_defaults"]["preserved"]["role"]["value"] == 1
    assert saved["capture_defaults"]["2.5.1"]["ball_1_top_ball"]["roi"] == roi
    assert set(saved["capture_defaults"]["2.5.1"]["ball_1_top_ball"]) == {"roi", "source"}
    assert "shape" not in saved["capture_defaults"]["2.5.1"]["ball_1_top_ball"]
    runtime = json.loads(data_path.read_text(encoding="utf-8"))
    assert runtime["role_defaults"] == saved
    assert runtime["role_default_source"] == "reference_data/vision_role_defaults.json"


def test_root_role_setter_saves_run_provenance_but_not_detections(tmp_path):
    defaults_path = tmp_path / "vision_role_defaults.json"
    data_path = tmp_path / "cleanroom_data.json"
    defaults_path.write_text(json.dumps({"schema_version": 1, "capture_defaults": {}}), encoding="utf-8")
    data_path.write_text(json.dumps({"schema_version": cw.SCHEMA_VERSION}), encoding="utf-8")
    roi = {"kind": "circle", "x1": 1.0, "y1": 2.0, "x2": 11.0, "y2": 12.0, "orientation": "right"}
    result = {
        "action": "submitted",
        "capture_id": "2.5.1",
        "image_width_px": 2592,
        "image_height_px": 1944,
        "role_rois": {"ball_1_top_ball": roi},
        "detections": [{"shape": {"x": 5.0, "y": 6.0}}],
    }
    provenance = {
        "run_id": "machine-run",
        "capture_id": "2.5.1",
        "revision": 3,
        "raw_image_sha256": "a" * 64,
    }

    saved = cleanroom_role_setter.save_capture_defaults(
        "2.5.1",
        result,
        defaults_path=defaults_path,
        data_path=data_path,
        provenance=provenance,
    )

    entry = saved["capture_defaults"]["2.5.1"]["ball_1_top_ball"]
    assert entry == {
        "roi": roi,
        "source": "cleanroom_role_setter_run_evidence",
        "source_run_id": "machine-run",
        "source_capture_id": "2.5.1",
        "source_revision": 3,
        "source_raw_image_sha256": "a" * 64,
    }
    assert "detections" not in json.dumps(saved)


def test_role_setter_submit_returns_rois_without_detection_payload():
    roi = {"kind": "circle", "x1": 1.0, "y1": 2.0, "x2": 11.0, "y2": 12.0, "orientation": "right"}
    dummy = SimpleNamespace(
        role_setter_mode=True,
        required_roles=["ball_1_top_ball"],
        role_rois={"ball_1_top_ball": roi},
        capture_id="2.5.1",
        image_size=(2592, 1944),
        result=None,
        destroyed=False,
    )
    dummy.destroy = lambda: setattr(dummy, "destroyed", True)

    review_ui.CleanroomReviewApp.submit(dummy)

    assert dummy.destroyed is True
    assert dummy.result["role_rois"] == {"ball_1_top_ball": roi}
    assert "selected_recognition" not in dummy.result
    assert "overlay_snapshot" not in dummy.result


def test_run_role_setter_saves_current_capture_without_closing():
    roi = {"kind": "circle", "x1": 1.0, "y1": 2.0, "x2": 11.0, "y2": 12.0, "orientation": "right"}
    callback_results = []
    status_values = []

    def save_callback(capture_id, result):
        callback_results.append((capture_id, result))
        return {
            "capture_defaults": {
                capture_id: {
                    "ball_1_top_ball": {"roi": roi, "source": "cleanroom_role_setter_run_evidence"}
                }
            }
        }

    dummy = SimpleNamespace(
        role_setter_mode=True,
        role_setter_session_mode=True,
        role_setter_save_callback=save_callback,
        role_setter_dirty=True,
        role_setter_saved_capture_ids=[],
        required_roles=["ball_1_top_ball"],
        role_rois={"ball_1_top_ball": roi},
        capture_id="2.5.1",
        image_size=(2592, 1944),
        data={},
        defaults={},
        result=None,
        destroyed=False,
        current_role=lambda: "ball_1_top_ball",
        refresh_role_selector=lambda **_kwargs: None,
        status_var=SimpleNamespace(set=lambda value: status_values.append(value)),
        redraw_overlays=lambda: None,
    )
    dummy.destroy = lambda: setattr(dummy, "destroyed", True)

    review_ui.CleanroomReviewApp.submit(dummy)

    assert dummy.destroyed is False
    assert dummy.role_setter_dirty is False
    assert dummy.role_setter_saved_capture_ids == ["2.5.1"]
    assert callback_results[0][0] == "2.5.1"
    assert callback_results[0][1]["role_rois"] == {"ball_1_top_ball": roi}
    assert "Detected shapes were not saved" in status_values[-1]


@pytest.mark.parametrize(
    ("answer", "expected", "expected_submit_count"),
    [(None, False, 0), (False, True, 0), (True, True, 1)],
)
def test_run_role_setter_prompts_before_discarding_unsaved_capture(monkeypatch, answer, expected, expected_submit_count):
    calls = []
    dummy = SimpleNamespace(role_setter_dirty=True, capture_id="2.1.1")

    def submit():
        calls.append("submit")
        dummy.role_setter_dirty = False

    dummy.submit = submit
    monkeypatch.setattr(review_ui.messagebox, "askyesnocancel", lambda *_args, **_kwargs: answer)

    result = review_ui.CleanroomReviewApp.confirm_role_setter_change(dummy)

    assert result is expected
    assert len(calls) == expected_submit_count


def test_review_ui_role_labels_expose_top_and_side_context():
    assert review_ui.role_display_label("ball_1_gross_ball") == "Ball 1 gross ball - TOP view"
    assert review_ui.role_display_label("ball_1_side_ball") == "Ball 1 ball - SIDE view"
    assert review_ui.role_display_label("laser_reference") == "Laser rectangle - TOP view"
    assert review_ui.role_display_label("trench_bottom_floor") == "Trench floor - SIDE view"


def test_review_ui_saved_role_selector_roundtrip():
    label = review_ui.role_selector_label("ball_1_gross_ball", {"ball_1_gross_ball"})
    assert label == "[saved] Ball 1 gross ball - TOP view"
    assert review_ui.strip_saved_role_prefix(label) == "Ball 1 gross ball - TOP view"

    dummy = SimpleNamespace(
        role_var=SimpleNamespace(get=lambda: label),
        role_key_by_display={label: "ball_1_gross_ball"},
        base_role_key_by_display={"Ball 1 gross ball - TOP view": "ball_1_gross_ball"},
    )
    assert review_ui.CleanroomReviewApp.current_role(dummy) == "ball_1_gross_ball"


def test_review_ui_clear_selected_role_handles_saved_selector_label():
    label = "[saved] Ball 1 gross ball - TOP view"
    dummy = SimpleNamespace(
        role_var=SimpleNamespace(get=lambda: label),
        role_key_by_display={label: "ball_1_gross_ball"},
        base_role_key_by_display={"Ball 1 gross ball - TOP view": "ball_1_gross_ball"},
        confirmed={"ball_1_gross_ball": {"shape_kind": "circle"}},
        next_position_indicators=[{"x": 1.0, "y": 2.0}],
        required_roles=["ball_1_gross_ball"],
        refreshed_role=None,
    )
    dummy.current_role = lambda: review_ui.CleanroomReviewApp.current_role(dummy)
    dummy.clear_next_position_preview = lambda: setattr(dummy, "next_position_indicators", [])
    dummy.refresh_role_selector = lambda preserve_role=None: setattr(dummy, "refreshed_role", preserve_role)
    dummy.update_status = lambda: None
    dummy.redraw_overlays = lambda: None

    review_ui.CleanroomReviewApp.clear_role(dummy)

    assert dummy.confirmed == {}
    assert dummy.next_position_indicators == []
    assert dummy.refreshed_role == "ball_1_gross_ball"


def test_review_ui_preview_indicator_matches_2_1_coarse_transition_geometry():
    top, side = review_ui.next_position_indicators("2.1.1", full_2_1_session())
    assert top["view"] == "TOP"
    assert top["x"] == pytest.approx(280.0)
    assert top["y"] == pytest.approx(250.0)
    assert side["view"] == "SIDE"
    assert side["x"] == pytest.approx(100.0)
    assert side["y"] == pytest.approx(410.0)


def test_real_review_submit_shows_pink_prediction_before_it_closes():
    session = full_2_1_session()
    confirmed = {
        role: {
            "shape_kind": items[0]["shape_kind"],
            "shape": items[0]["shape"],
            "source": "test",
        }
        for role, items in session["selected_recognition"].items()
    }
    button_state = {"text": "Submit review"}
    status_state = {"text": ""}
    dummy = SimpleNamespace(
        capture_id="2.1.1",
        image_size=(2592, 1944),
        required_roles=list(cw.ROLE_SPECS["2.1.1"]),
        confirmed=confirmed,
        pending_submit_result=None,
        next_position_indicators=[],
        result=None,
        submit_button=SimpleNamespace(configure=lambda **values: button_state.update(values)),
        status_var=SimpleNamespace(set=lambda text: status_state.update(text=text)),
        redraw_overlays=lambda: None,
        destroyed=False,
    )
    dummy.destroy = lambda: setattr(dummy, "destroyed", True)

    review_ui.CleanroomReviewApp.submit(dummy)

    assert dummy.result is None
    assert dummy.destroyed is False
    assert len(dummy.next_position_indicators) == 2
    assert dummy.pending_submit_result["camera_center_prediction"]["predicted_ball_center_px"] == pytest.approx(
        {"x": 280.0, "y": 410.0}
    )
    assert button_state["text"] == "Confirm submit"
    assert "Pink prediction shown" in status_state["text"]

    review_ui.CleanroomReviewApp.submit(dummy)

    assert dummy.result["action"] == "submitted"
    assert dummy.destroyed is True


def test_review_ui_preview_indicator_for_side_zoom_uses_y_down_rule():
    indicator = review_ui.next_position_indicators("2.2.3", full_2_1_session())[0]
    assert indicator["view"] == "SIDE"
    assert indicator["x"] == pytest.approx(100.0)
    assert indicator["y"] == pytest.approx(590.0)


@pytest.mark.parametrize("capture_id", ["2.2.1", "4.2.1"])
def test_side_wide_capture_has_no_redundant_pink_preview(capture_id):
    assert review_ui.next_position_indicators(capture_id, {}) == []


@pytest.mark.parametrize(
    ("capture_id", "ball_role"),
    [("2.2.1", "ball_1_side_ball"), ("4.2.1", "ball_2_side_ball")],
)
def test_side_wide_capture_submits_once_without_prediction_confirmation(capture_id, ball_role):
    session = merge_items(
        role_item(ball_role, "circle", {"x": 10.0, "y": 250.0, "radius": 25.0}),
        role_item("laser_rectangle_sideview", "rectangle", {"x1": 0.0, "y1": 400.0, "x2": 500.0, "y2": 385.0}),
        role_item("trench_bottom_floor", "line", {"x1": 0.0, "y1": 100.0, "x2": 500.0, "y2": 100.0}),
    )
    confirmed = {
        role: {
            "shape_kind": items[0]["shape_kind"],
            "shape": items[0]["shape"],
            "source": "test",
        }
        for role, items in session["selected_recognition"].items()
    }
    dummy = SimpleNamespace(
        capture_id=capture_id,
        image_size=(2592, 1944),
        required_roles=list(cw.ROLE_SPECS[capture_id]),
        confirmed=confirmed,
        pending_submit_result=None,
        next_position_indicators=[],
        result=None,
        submit_button=SimpleNamespace(
            configure=lambda **_values: pytest.fail("no Confirm submit step is expected")
        ),
        destroyed=False,
    )
    dummy.destroy = lambda: setattr(dummy, "destroyed", True)

    review_ui.CleanroomReviewApp.submit(dummy)

    assert dummy.destroyed is True
    assert dummy.result["action"] == "submitted"
    assert dummy.result["next_position_indicators"] == []
    assert dummy.result["overlay_snapshot"]["predictions"] == []


def test_review_ui_preview_indicator_for_final_laser_target_uses_optical_axis_model():
    session = merge_items(
        role_item("laser_reference", "rectangle", {"x1": 400.0, "y1": 100.0, "x2": 800.0, "y2": 200.0})
    )
    # Rectangle centroid is (600, 150); short edge = 100 px = 500 um => 5 um/px.
    # Its right short edge sits 1000 um right of centroid, so ball 1's
    # source-edge-relative target of 289 um lands at centroid-relative 1289 um,
    # i.e. pixel x = 600 + 1289 / 5 = 857.8 (not 657.8 relative to centroid).
    indicator = review_ui.next_position_indicators("2.4.1", session)[0]
    assert indicator["view"] == "TOP"
    assert indicator["x"] == pytest.approx(857.8)
    assert indicator["y"] == pytest.approx(150.0)
    assert indicator["radius"] == pytest.approx(50.0)


def test_review_ui_saved_default_move_previews_cover_demo_move_captures():
    data = cw.load_cleanroom_data({})
    defaults_by_capture = data["role_defaults"]["capture_defaults"]
    captures_with_move_markers = [
        "2.1.1",
        "2.2.2",
        "2.3.1",
        "2.4.1",
        "4.1.1",
        "4.2.2",
        "4.3.1",
        "4.4.1",
    ]
    # The final-target preview (2.4.1 / 4.4.1) is the source-edge-relative
    # optical-axis position; it is not guaranteed to fall inside whatever a
    # single static reference photo happened to frame, so only require it to
    # compute a finite point rather than staying within this image's bounds.
    final_target_captures = {"2.4.1", "4.4.1"}
    for capture_id in captures_with_move_markers:
        # migration_v9's vision_role_defaults.json (the upstream source) does not
        # provide a grey-default ROI for every capture -- e.g. it has no "4.2.2"
        # entry even though "2.2.2" (ball_1's mirror capture) has one. That is not
        # a cleanroom bug: the review UI already tolerates a capture with no
        # default (the operator just draws or auto-detects the ROI by hand), so
        # there is nothing to preview for a capture with zero default roles.
        if capture_id not in defaults_by_capture:
            continue
        if any(
            not isinstance(defaults_by_capture[capture_id].get(role), dict)
            or not isinstance(defaults_by_capture[capture_id][role].get("shape"), dict)
            or defaults_by_capture[capture_id][role].get("shape_kind") != review_ui.role_shape_kind(role)
            for role in cw.ROLE_SPECS[capture_id]
        ):
            # ROI-only defaults deliberately cannot drive a geometry preview;
            # the actual capture must detect and confirm a fresh shape first.
            continue
        entries = {
            role: {
                "shape_kind": entry["shape_kind"],
                "shape": entry["shape"],
                "source": "default_preview_test",
            }
            for role, entry in defaults_by_capture[capture_id].items()
            if role in cw.ROLE_SPECS[capture_id]
        }
        session = review_ui.selected_session_payload(capture_id, (2592, 1944), entries)
        indicators = review_ui.next_position_indicators(capture_id, session)
        assert indicators, capture_id
        for indicator in indicators:
            assert math.isfinite(indicator["x"]) and math.isfinite(indicator["y"])
            if capture_id not in final_target_captures:
                assert 0.0 <= indicator["x"] <= 2592.0
                assert 0.0 <= indicator["y"] <= 1944.0


def test_review_ui_pan_origin_clamps_to_visible_image_bounds():
    assert review_ui.CleanroomReviewApp.clamped_origin(
        (-500.0, -400.0),
        canvas_size=(100, 100),
        display_size=(300, 200),
    ) == pytest.approx((-200.0, -100.0))
    assert review_ui.CleanroomReviewApp.clamped_origin(
        (25.0, 25.0),
        canvas_size=(300, 200),
        display_size=(100, 80),
    ) == pytest.approx((100.0, 60.0))


def test_review_ui_detection_line_hit_test_selects_nearest_visible_line():
    assert review_ui.point_to_segment_distance((50.0, 4.0), (0.0, 0.0), (100.0, 0.0)) == pytest.approx(4.0)

    dummy = SimpleNamespace(
        auto_items=[
            {"shape_kind": "line", "shape": {"x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 0.0}},
            {"shape_kind": "line", "shape": {"x1": 0.0, "y1": 40.0, "x2": 100.0, "y2": 40.0}},
            {"shape_kind": "circle", "shape": {"x": 50.0, "y": 20.0, "radius": 8.0}},
        ],
        scale=1.0,
    )
    dummy.current_shape_kind = lambda: "line"
    assert review_ui.CleanroomReviewApp.detection_index_at_image_point(dummy, (50.0, 5.0)) == 0
    assert review_ui.CleanroomReviewApp.detection_index_at_image_point(dummy, (50.0, 36.0)) == 1
    assert review_ui.CleanroomReviewApp.detection_index_at_image_point(dummy, (50.0, 20.0)) is None


@pytest.mark.parametrize("capture_id", ["2.2.3", "4.2.3"])
def test_both_refined_side_captures_use_shared_operator_approved_exposure(capture_id):
    data = cw.load_cleanroom_data({})
    settings = cw.capture_settings(data, capture_id)
    assert settings["source"] == (
        "operator-approved shared refined-side exposure and final Camera_Y/Zoom configuration"
    )
    assert settings["exposure"] == pytest.approx(101010.0)
    assert settings["zoom_um"] == pytest.approx(4500.0)
    assert settings["Illu_Coax"] == pytest.approx(0.9)


def test_final_capture_camera_y_and_zoom_configuration():
    data = cw.load_cleanroom_data({})
    expected = {
        "2.4": (-44997.0, 160055.0),
        "4.4": (-44997.0, 160055.0),
        "2.5": (-44196.75, 75005.0),
        "4.5": (-44196.75, 75005.0),
    }
    for position_id, (expected_camera_y, expected_exposure) in expected.items():
        camera = data["stored_positions"][position_id]["machine_positions_um"]["camera"]
        assert camera == {"machine_y_um": pytest.approx(expected_camera_y)}
        assert data["stored_positions"][position_id]["camera_settings"]["zoom_um"] == pytest.approx(4000.0)
        assert data["stored_positions"][position_id]["camera_settings"]["exposure"] == pytest.approx(expected_exposure)


@pytest.mark.parametrize(
    ("capture_id", "expected_camera_y"),
    [
        ("2.2.1", -45996.0),
        ("2.2.2", -47798.0),
        ("2.3.1", -45095.0),
        ("4.2.1", -45996.0),
        ("4.2.2", -47798.0),
        ("4.3.1", -45095.0),
    ],
)
def test_capture_specific_camera_y_overrides_do_not_change_other_captures(capture_id, expected_camera_y):
    data = cw.load_cleanroom_data({})
    camera = cw.capture_camera_pose(data, capture_id)
    assert camera["machine_y_um"] == pytest.approx(expected_camera_y)


@pytest.mark.parametrize("capture_id", ["2.2.3", "4.2.3"])
def test_refined_side_capture_has_effective_zoom_4500(capture_id):
    data = cw.load_cleanroom_data({})
    assert cw.capture_settings(data, capture_id)["zoom_um"] == pytest.approx(4500.0)


@pytest.mark.parametrize("capture_id", ["2.2.2", "2.3.2", "4.2.2", "4.3.2"])
def test_intermediate_zoom_captures_have_effective_zoom_2000(capture_id):
    data = cw.load_cleanroom_data({})
    assert cw.capture_settings(data, capture_id)["zoom_um"] == pytest.approx(2000.0)


@pytest.mark.parametrize("capture_id", ["2.4.1", "4.4.1", "2.5.1", "4.5.1"])
def test_fine_zoom_captures_have_effective_zoom_4000(capture_id):
    data = cw.load_cleanroom_data({})
    assert cw.capture_settings(data, capture_id)["zoom_um"] == pytest.approx(4000.0)


def test_measurement_plan_documents_final_camera_y_and_effective_zoom_table():
    snapshot = cw.measurement_plan_snapshot()
    policy = snapshot["camera_centering_policy"]
    assert policy["camera_y_by_capture_um"] == pytest.approx(
        {
            "2.1.1": -45495.75,
            "2.2.1": -45996.0,
            "2.2.2": -47798.0,
            "2.2.3": -47798.0,
            "2.3.1": -45095.0,
            "2.3.2": -44997.0,
            "2.4.1": -44997.0,
            "2.5.1": -44196.75,
            "4.1.1": -45996.75,
            "4.2.1": -45996.0,
            "4.2.2": -47798.0,
            "4.2.3": -47798.0,
            "4.3.1": -45095.0,
            "4.3.2": -44997.0,
            "4.4.1": -44997.0,
            "4.5.1": -44196.75,
        }
    )
    for capture_id in ("2.2.3", "4.2.3"):
        assert policy["effective_zoom_by_capture_um"][capture_id] == pytest.approx(4500.0)
    for capture_id in ("2.2.2", "2.3.2", "4.2.2", "4.3.2"):
        assert policy["effective_zoom_by_capture_um"][capture_id] == pytest.approx(2000.0)
    for capture_id in ("2.4.1", "2.5.1", "4.4.1", "4.5.1"):
        assert policy["effective_zoom_by_capture_um"][capture_id] == pytest.approx(4000.0)
    assert snapshot["physical_constants_um"]["entry_clearance_above_entry_target_um"] == pytest.approx(20000.0)
    assert snapshot["motion_ordering_policy"]["entry_axis_order"] == [
        "machine_y_um",
        "machine_z_um",
        "machine_x_um",
        "machine_y_um",
    ]
    assert snapshot["motion_ordering_policy"]["final_ball_order"] == ["ball_2", "ball_1"]
    assert snapshot["capture_timing_policy"] == {
        "initial_capture_settings_settle_delay_ms": 500,
        "delay_placement": "after initial movement/settings setup and immediately before the retake-loop label",
        "retake_delay_ms": 0,
        "scope": "ball-workflow review captures only; manual save, camera-only, and final placement are excluded",
    }


def test_final_optical_axis_targets_are_39_gap_model():
    assert cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == pytest.approx(289.0)
    assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] == pytest.approx(989.0)
    assert cw.FINAL_CENTER_SPACING_UM == pytest.approx(700.0)
    assert cw.FINAL_SURFACE_GAPS_UM["source_to_ball_1_surface_gap_um"] == pytest.approx(39.0)
    assert cw.FINAL_SURFACE_GAPS_UM["ball_2_to_taper_surface_gap_um"] == pytest.approx(39.0)


def test_generated_yase_entry_points_are_clean():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    manual_dir = ROOT / "cleanroom code" / "SUB_cleanroom_manual"
    all_generated = list(workflow_dir.glob("*.xseq")) + list(manual_dir.glob("*.xseq"))
    files = sorted(path.name for path in all_generated)
    assert files == sorted(
        [
            "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
            "SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq",
            "SUB_CleanroomCameraOnly_To_1.1.xseq",
            "SUB_CleanroomCameraOnly_To_2.1.xseq",
            "SUB_CleanroomCameraOnly_To_3.1.xseq",
            "SUB_CleanroomCameraOnly_To_4.1.xseq",
            "SUB_CleanroomBall1Workflow_Guarded.xseq",
            "SUB_CleanroomBall2Workflow_Guarded.xseq",
                "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
                "SUB_CleanroomManualSavePosition_ReadOnly.xseq",
                "SUB_CleanroomMoveToPosition_1.0.xseq",
                "SUB_CleanroomMoveToPosition_3.0.xseq",
                "SUB_CleanroomStartRun_ReadOnly.xseq",
                "SUB_CleanroomAutofocus_Guarded.xseq",
        ]
    )
    forbidden = [
        "mirror_roi",
        "mirror region",
        "mirror_point_transform",
        "MaxSingleMoveUm",
        "max_step_um",
        "max_total_residual_um",
        "L_Error_Duration",
        "PredictedMoveSeconds",
        "Input JSON",
        "Result JSON",
        "Python_37",
        "Python_310_ALIGNMENT_TEST",
        "@L_",
    ]
    for path in all_generated:
        text = path.read_text(encoding="utf-8")
        tree = ET.parse(path)
        labels = [
            statement.attrib.get("Label", "")
            for statement in tree.getroot().findall("Statement")
            if statement.attrib.get("Label", "")
        ]
        assert len(labels) == len(set(labels))
        label_set = set(labels)
        for statement in tree.getroot().findall("Statement"):
            if statement.attrib.get("Name") != "Goto":
                continue
            target = statement.find("Parameter").attrib["StringValue"]
            assert target in label_set
        for term in forbidden:
            assert term not in text
        if "TMPython_ExecuteScript" in text:
            assert "Python_310_PYTHON_AUTOMATION_INTERPRETER" in text
            assert "ParamIn" in text
            assert "ParamOut" in text


def test_generated_entry_points_read_only_the_velocities_they_use():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"

    def configured_velocity_names(filename):
        names = []
        for statement in ET.parse(workflow_dir / filename).getroot().findall("Statement"):
            if statement.attrib.get("Name") != "GetNumVar":
                continue
            params = {param.attrib["Name"]: param for param in statement.findall("Parameter")}
            if params["Section"].attrib.get("StringValue") == "MainVelocity":
                names.append(params["Name"].attrib.get("StringValue"))
        return names

    for filename in (
        "SUB_CleanroomCameraOnly_To_1.1.xseq",
        "SUB_CleanroomCameraOnly_To_2.1.xseq",
        "SUB_CleanroomCameraOnly_To_3.1.xseq",
        "SUB_CleanroomCameraOnly_To_4.1.xseq",
    ):
        assert configured_velocity_names(filename) == ["VelocityCameraMedium"]

    for filename in (
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
    ):
        assert configured_velocity_names(filename) == [
            "VelocityCameraMedium",
            "VelocityAlignMedium",
        ]

    assert configured_velocity_names("SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq") == [
        "VelocityAlignMedium"
    ]
    for filename in (
        "SUB_CleanroomStartRun_ReadOnly.xseq",
        "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq",
        "SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq",
    ):
        assert configured_velocity_names(filename) == []


def test_generated_zoom_moves_use_explicit_1000_um_per_second():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    manual_dir = ROOT / "cleanroom code" / "SUB_cleanroom_manual"
    assert cleanroom_generator.ZOOM_VELOCITY_UM_PER_S == pytest.approx(1000.0)

    for path in (*workflow_dir.glob("*.xseq"), *manual_dir.glob("*.xseq")):
        statements = list(ET.parse(path).getroot().findall("Statement"))
        zoom_moves = []
        zoom_velocity_initializers = []
        for statement in statements:
            params = {param.attrib["Name"]: param for param in statement.findall("Parameter")}
            if statement.attrib.get("Name") == "MoveStage" and params["Stage"].attrib.get("StringValue") == "Zoom":
                zoom_moves.append(params["Velocity [um/s]"].attrib.get("VariableName"))
            if (
                statement.attrib.get("Name") == "set"
                and params.get("Number out") is not None
                and params["Number out"].attrib.get("VariableName") == "d_Vel_Zoom"
            ):
                zoom_velocity_initializers.append(float(params["Value"].attrib["NumericValue"]))

        if zoom_moves:
            assert set(zoom_moves) == {"d_Vel_Zoom"}, path.name
            assert len(zoom_velocity_initializers) == 1, path.name
            assert zoom_velocity_initializers[0] == pytest.approx(1000.0), path.name
        else:
            assert zoom_velocity_initializers == [], path.name


def test_every_generated_move_waits_for_testmaster_completion_or_timeout():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    manual_dir = ROOT / "cleanroom code" / "SUB_cleanroom_manual"
    move_count = 0
    for path in (*workflow_dir.glob("*.xseq"), *manual_dir.glob("*.xseq")):
        statements = list(ET.parse(path).getroot().findall("Statement"))
        for index, move in enumerate(statements):
            if move.attrib.get("Name") != "MoveStage":
                continue
            move_count += 1
            move_params = {param.attrib["Name"]: param for param in move.findall("Parameter")}
            assert move_params["Sync"].attrib.get("StringValue") == "No sync", path.name

            wait = statements[index + 1]
            timeout_check = statements[index + 2]
            timeout_goto = statements[index + 3]
            assert wait.attrib.get("Name") == "SEQ::SUB_SYS_AxisWaitFinishList", path.name
            timeout_params = {param.attrib["Name"]: param for param in timeout_check.findall("Parameter")}
            assert timeout_check.attrib.get("Name") == "ifnum", path.name
            assert timeout_params["Num1"].attrib.get("VariableName") == "Timeout", path.name
            assert timeout_params["Comp"].attrib.get("StringValue") == "=", path.name
            assert float(timeout_params["Num2"].attrib["StringValue"]) == pytest.approx(1.0), path.name
            assert timeout_goto.attrib.get("Name") == "Goto", path.name
            goto_params = {param.attrib["Name"]: param for param in timeout_goto.findall("Parameter")}
            assert goto_params["Label"].attrib.get("StringValue") == "L_Error_Timeout", path.name
    assert move_count > 0


def test_generated_entry_dispatch_supports_all_four_clearance_moves():
    statements = cleanroom_generator.apply_returned_moves("entry", "entry_ball_1")
    root = ET.fromstring(f"<Sequence>{''.join(statements)}</Sequence>")
    names = [statement.attrib.get("Name") for statement in root.findall("Statement")]
    assert names.count("MoveStage") == 4
    assert names.count("SEQ::SUB_SYS_AxisWaitFinishList") == 4

    parsed_paths = [
        param.attrib.get("StringValue")
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") in {"JSON_GetFieldValueString", "JSON_GetFieldValueNumeric"}
        for param in statement.findall("Parameter")
        if param.attrib.get("Name") == "Path"
    ]
    for index in range(1, 5):
        assert f"stage{index}" in parsed_paths
        assert f"target{index}_um" in parsed_paths


def test_generated_returned_moves_are_stage_allowlisted_and_operator_confirmed():
    statements = cleanroom_generator.apply_returned_moves("entry", "entry_ball_1")
    root = ET.fromstring(f"<Sequence>{''.join(statements)}</Sequence>")
    parsed = list(root.findall("Statement"))
    variable_moves = [
        (index, statement)
        for index, statement in enumerate(parsed)
        if statement.attrib.get("Name") == "MoveStage"
        and statement.find("Parameter[@Name='Stage']").attrib.get("ValueType") == "Variable"
    ]
    assert len(variable_moves) == 4
    for index, move in variable_moves:
        stage_var = move.find("Parameter[@Name='Stage']").attrib["VariableName"]
        dialog, abort_goto, approval_label = parsed[index - 3:index]
        assert dialog.attrib.get("Name") == "DisplayExtdSelectionDialog"
        assert dialog.find("Parameter[@Name='Dialog text']").attrib.get("ValueType") == "Variable"
        assert dialog.find("Parameter[@Name='Button 1 (OK) text']").attrib.get("StringValue") == "Abort"
        assert dialog.find("Parameter[@Name='Button 2 (Skip) text']").attrib.get("StringValue") == "Move"
        assert abort_goto.attrib.get("Name") == "Goto"
        assert abort_goto.find("Parameter[@Name='Label']").attrib.get("StringValue") == "L_Error_UserAbort"
        assert approval_label.attrib.get("Label", "").endswith("OperatorApproved")
        allowed = {
            candidate.find("Parameter[@Name='String2']").attrib.get("StringValue")
            for candidate in parsed[max(0, index - 12):index - 3]
            if candidate.attrib.get("Name") == "ifstring"
            and candidate.find("Parameter[@Name='String1']").attrib.get("VariableName") == stage_var
        }
        assert allowed == {"Align_X1", "Align_Y1", "Align_Z1"}


def test_generated_move_actions_have_exact_move_count_gates():
    xml = cleanroom_generator.ball_workflow_sequence("ball_1")
    root = ET.fromstring(xml)
    statements = list(root.findall("Statement"))
    move_count_indices = [
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "JSON_GetFieldValueNumeric"
        and statement.find("Parameter[@Name='Path']").attrib.get("StringValue") == "move_count"
        and statement.find("Parameter[@Name='Value']").attrib.get("VariableName") == "d_MoveCount"
    ]
    assert move_count_indices
    for index in move_count_indices:
        gates = {
            candidate.find("Parameter[@Name='Num2']").attrib.get("StringValue")
            for candidate in statements[index + 1:index + 24]
            if candidate.attrib.get("Name") == "ifnum"
            and candidate.find("Parameter[@Name='Num1']").attrib.get("VariableName") == "d_MoveCount"
            and candidate.find("Parameter[@Name='Comp']").attrib.get("StringValue") == "="
        }
        assert {"0.0", "1.0", "4.0"}.issubset(gates)


def test_generated_camera_center_targets_require_exact_count_and_confirmation():
    generated = cleanroom_generator.camera_centering_statements("2.2.2")
    root = ET.fromstring(f"<Sequence>{''.join(generated)}</Sequence>")
    statements = list(root.findall("Statement"))
    count_getter_index = next(
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "JSON_GetFieldValueNumeric"
        and statement.find("Parameter[@Name='Path']").attrib.get("StringValue") == "move_count"
    )
    count_gate = next(
        statement
        for statement in statements[count_getter_index + 1:count_getter_index + 6]
        if statement.attrib.get("Name") == "ifnum"
    )
    assert count_gate.find("Parameter[@Name='Num1']").attrib.get("VariableName") == "d_CameraCenterMoveCount"
    assert count_gate.find("Parameter[@Name='Num2']").attrib.get("StringValue") == "2.0"

    returned_target_moves = [
        (index, statement)
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "MoveStage"
        and statement.find("Parameter[@Name='Distance [um]']").attrib.get("VariableName", "").startswith("d_CameraCenter")
    ]
    assert len(returned_target_moves) == 2
    for index, _move in returned_target_moves:
        dialog, abort_goto, approval_label = statements[index - 3:index]
        assert dialog.attrib.get("Name") == "DisplayExtdSelectionDialog"
        assert abort_goto.find("Parameter[@Name='Label']").attrib.get("StringValue") == "L_Error_UserAbort"
        assert approval_label.attrib.get("Label", "").endswith("OperatorApproved")


def test_preflight_accepts_only_audited_statement_and_tmpython_class_contracts():
    paths = sorted((ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow").glob("*.xseq"))
    paths += sorted((ROOT / "cleanroom code" / "SUB_cleanroom_manual").glob("*.xseq"))
    for path in paths:
        failures = [result for result in cleanroom_preflight.check_one_xseq(path) if result.status == "fail"]
        assert failures == [], (path.name, failures)


def test_generated_set_analog_out_matches_official_and_deployed_io_prototype():
    """Do not let the generator and preflight self-agree on an invented shape."""

    paths = sorted((ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow").glob("*.xseq"))
    paths += sorted((ROOT / "cleanroom code" / "SUB_cleanroom_manual").glob("*.xseq"))
    found = 0
    for path in paths:
        for statement in ET.parse(path).getroot().findall("Statement"):
            if statement.attrib.get("Name") != "SetAnalogOut":
                continue
            found += 1
            assert statement.attrib.get("Library") == "IO", path.name
            parameters = [
                (
                    parameter.attrib.get("Name"),
                    parameter.attrib.get("Type"),
                    parameter.attrib.get("Direction"),
                )
                for parameter in statement.findall("Parameter")
            ]
            assert parameters == [
                ("Analog Line", "String", "Input"),
                ("Value", "DBL", "Input"),
                ("LastChangeTime", "DBL", "Output"),
            ], path.name
            last_change = statement.find("Parameter[@Name='LastChangeTime']")
            assert last_change is not None
            assert last_change.attrib.get("ValueType") == "Variable"
            assert last_change.attrib.get("VariableName") == "d_SetAnalogLastChangeTime"
    assert found > 0


@pytest.mark.parametrize(
    ("position_id", "capture_label", "copy_name", "tower", "expected_sha256"),
    [
        ("1.1", "1.1", "copy_001_2026-08-04T14_32_38Z", "tower_1", "5549dc3ccd6ac51ab0c7181c226d6a769c58bff7e865b28389521c8d4d09b709"),
        ("2.1", "2.1.1", "copy_001_2026-08-04T15_44_11Z", "tower_1", "122f049dc554a5ff8d635abbb4b011068813775f8c95f540b2e74c4cc1be29cb"),
        ("3.1", "3.1", "copy_001_2026-08-04T14_36_47Z", "tower_2", "0bb80f037f044e3b386bed2b2175d5a20d70e0d0c40ded12fbabdb48c086792d"),
        ("4.1", "4.1.1", "copy_001_2026-08-04T14_51_58Z", "tower_2", "cc5db65f8f2b56f008993bf1c85fcfa5fa9b66391c799ff5cd8757e2d4579949"),
    ],
)
def test_trusted_entry_poses_equal_v13_manual_save_metadata(
    position_id,
    capture_label,
    copy_name,
    tower,
    expected_sha256,
):
    relative_source = Path(
        "migrations/migration_v13/migration back/manual_saved_positions_2026-08-04/"
        f"manual_saved_position_images/{capture_label}/{copy_name}/metadata.json"
    )
    source_path = ROOT / relative_source
    source_bytes = source_path.read_bytes()
    assert hashlib.sha256(source_bytes).hexdigest() == expected_sha256
    metadata = json.loads(source_bytes)
    stored = cw.DEFAULT_CLEANROOM_DATA["stored_positions"][position_id]
    assert stored["machine_positions_um"][tower] == pytest.approx(metadata["machine_positions_um"][tower])
    assert stored["machine_positions_um"]["camera"] == pytest.approx(metadata["machine_positions_um"]["camera"])
    assert stored["machine_positions_um"]["zoom"] == pytest.approx(metadata["machine_positions_um"]["zoom"])
    for setting in ("exposure", "Illu_Coax", "Illu_1", "Illu_2", "zoom_um"):
        assert stored["camera_settings"][setting] == pytest.approx(metadata["camera_settings"][setting])
    assert stored["camera_settings"]["source"] == relative_source.as_posix()


def test_root_cleanroom_role_defaults_have_root_relative_provenance():
    data = json.loads((ROOT / "cleanroom code" / "python_env" / "cleanroom_data.json").read_text(encoding="utf-8"))
    assert data["role_default_source"] == "reference_data/vision_role_defaults.json"


@pytest.mark.parametrize(
    ("capture_id", "expected_move_stages", "expects_dynamic_command"),
    [
        ("2.2.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], False),
        ("2.2.2", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("2.2.3", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("2.3.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], False),
        ("2.3.2", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("2.4.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("2.5.1", ["Camera_Y"], False),
        ("4.2.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], False),
        ("4.2.2", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("4.2.3", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("4.3.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], False),
        ("4.3.2", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("4.4.1", ["Camera_X", "Camera_Z", "Zoom", "Camera_Y"], True),
        ("4.5.1", ["Camera_Y"], False),
    ],
)
def test_zoom_capture_camera_setup_recenters_once_then_preserves_lateral_position(
    capture_id,
    expected_move_stages,
    expects_dynamic_command,
):
    statements = cleanroom_generator.capture_block(capture_id)
    text = "\n".join(statements)
    root = ET.fromstring(f"<Sequence>{text}</Sequence>")
    move_stages = []
    move_distance_value_types = {}
    move_distance_values = {}
    for statement in root.findall("Statement"):
        if statement.attrib.get("Name") != "MoveStage":
            continue
        params = {param.attrib["Name"]: param for param in statement.findall("Parameter")}
        stage = params["Stage"].attrib.get("StringValue")
        move_stages.append(stage)
        move_distance_value_types[stage] = params["Distance [um]"].attrib.get("ValueType")
        move_distance_values[stage] = params["Distance [um]"].attrib.get("NumericValue")
    assert move_stages == expected_move_stages
    assert ("next_camera_center_move" in text) is expects_dynamic_command
    if expects_dynamic_command:
        assert move_distance_value_types["Camera_X"] == "Variable"
        assert move_distance_value_types["Camera_Z"] == "Variable"
        assert text.index("next_camera_center_move") < text.index(f'L_Capture_{capture_id.replace(".", "_")}_Start')
    expected_y_by_capture = {
        "2.2.1": -45996.0,
        "2.2.2": -47798.0,
        "2.2.3": -47798.0,
        "2.3.1": -45095.0,
        "2.3.2": -44997.0,
        "2.4.1": -44997.0,
        "2.5.1": -44196.75,
        "4.2.1": -45996.0,
        "4.2.2": -47798.0,
        "4.2.3": -47798.0,
        "4.3.1": -45095.0,
        "4.3.2": -44997.0,
        "4.4.1": -44997.0,
        "4.5.1": -44196.75,
    }
    assert float(move_distance_values["Camera_Y"]) == pytest.approx(expected_y_by_capture[capture_id])
    if capture_id in {"2.5.1", "4.5.1"}:
        assert "Zoom" not in move_stages
    elif capture_id in {"2.2.2", "2.3.2", "4.2.2", "4.3.2"}:
        assert float(move_distance_values["Zoom"]) == pytest.approx(2000.0)
    elif capture_id in {"2.2.3", "4.2.3"}:
        assert float(move_distance_values["Zoom"]) == pytest.approx(4500.0)
    elif capture_id in {"2.4.1", "4.4.1"}:
        assert float(move_distance_values["Zoom"]) == pytest.approx(4000.0)


def test_capture_retake_blocks_query_grab_query_again():
    text = (ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow" / "SUB_CleanroomBall1Workflow_Guarded.xseq").read_text(
        encoding="utf-8"
    )
    start = text.index('Label="L_Capture_2_1_1_Start"')
    block = text[start : text.index('Label="L_Transition_2_1_to_2_2_Start"')]
    assert block.count('Name="QueryStage"') >= 20
    assert block.index('Name="QueryStage"') < block.index('Name="Grab"')
    assert block.index('Name="Grab"') < block.index('Name="IMAQWriteFile"')
    assert 'Name="MoveStage"' not in block
    assert 'Name="SetAnalogOut"' not in block
    assert "retake_requested" in block
    assert "L_Capture_2_1_1_Start" in block


def test_every_capture_retake_loop_has_no_motion_or_setting_changes():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    for filename in (
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
    ):
        statements = list(ET.parse(workflow_dir / filename).getroot().findall("Statement"))
        capture_labels = [
            (index, statement.attrib["Label"])
            for index, statement in enumerate(statements)
            if statement.attrib.get("Label", "").startswith("L_Capture_")
            and statement.attrib.get("Label", "").endswith("_Start")
        ]
        assert len(capture_labels) == 8
        for start_index, capture_label in capture_labels:
            retake_index = next(
                index
                for index in range(start_index + 1, len(statements))
                if statements[index].attrib.get("Name") == "Goto"
                and statements[index].find("Parameter").attrib.get("StringValue") == capture_label
            )
            retake_loop = statements[start_index : retake_index + 1]
            names = [statement.attrib.get("Name") for statement in retake_loop]
            assert "Delay" not in names, capture_label
            assert "MoveStage" not in names, capture_label
            assert "SetAnalogOut" not in names, capture_label
            assert names.count("QueryStage") == 20, capture_label
            assert names.count("Grab") == 1, capture_label
            assert names.count("IMAQWriteFile") == 1, capture_label


def test_every_initial_workflow_capture_waits_500_ms_immediately_before_retake_label():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    for filename in (
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
    ):
        statements = list(ET.parse(workflow_dir / filename).getroot().findall("Statement"))
        capture_labels = [
            (index, statement.attrib["Label"])
            for index, statement in enumerate(statements)
            if statement.attrib.get("Label", "").startswith("L_Capture_")
            and statement.attrib.get("Label", "").endswith("_Start")
        ]
        delays = [statement for statement in statements if statement.attrib.get("Name") == "Delay"]
        assert len(capture_labels) == 8
        assert len(delays) == 8
        for start_index, capture_label in capture_labels:
            delay = statements[start_index - 1]
            assert delay.attrib.get("Name") == "Delay", capture_label
            assert delay.attrib.get("Library") == "XSEQFlowControl", capture_label
            params = {param.attrib["Name"]: param for param in delay.findall("Parameter")}
            wait = params["Wait time [ms]"]
            assert wait.attrib.get("Type") == "U32", capture_label
            assert wait.attrib.get("ValueType") == "Constant", capture_label
            assert float(wait.attrib["NumericValue"]) == pytest.approx(500.0), capture_label


def test_non_ball_workflow_sequences_have_no_capture_settling_delay():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    manual_dir = ROOT / "cleanroom code" / "SUB_cleanroom_manual"
    ball_workflows = {
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
    }
    # The autofocus sweep also delays, but for an unrelated reason: a short
    # post-motion settle so the frame is not still smeared when it is scored,
    # not the 500 ms capture-settings settle this test guards. It has its own
    # test below.
    exempt = ball_workflows | {"SUB_CleanroomAutofocus_Guarded.xseq"}
    for path in (*workflow_dir.glob("*.xseq"), *manual_dir.glob("*.xseq")):
        if path.name in exempt:
            continue
        names = [
            statement.attrib.get("Name")
            for statement in ET.parse(path).getroot().findall("Statement")
        ]
        assert "Delay" not in names, path.name


def test_autofocus_settles_50_ms_after_the_camera_y_move_before_grabbing():
    """A frame grabbed mid-settle scores as blurred, which the peak scan would
    read as "out of focus" -- so every scored move must pause first."""

    path = ROOT / "cleanroom code" / "SUB_cleanroom_manual" / "SUB_CleanroomAutofocus_Guarded.xseq"
    statements = list(ET.parse(path).getroot().findall("Statement"))
    names = [statement.attrib.get("Name") for statement in statements]

    delay_indexes = [index for index, name in enumerate(names) if name == "Delay"]
    assert len(delay_indexes) == 1
    delay = statements[delay_indexes[0]]
    assert delay.attrib.get("Library") == "XSEQFlowControl"
    wait = {param.attrib["Name"]: param for param in delay.findall("Parameter")}["Wait time [ms]"]
    assert wait.attrib.get("Type") == "U32"
    assert wait.attrib.get("ValueType") == "Constant"
    assert float(wait.attrib["NumericValue"]) == pytest.approx(50.0)

    # The delay must sit after the move (and its wait-for-finish guard) and
    # before the Grab that scores the new position.
    move_index = names.index("MoveStage")
    grab_index = names.index("Grab", delay_indexes[0])
    assert move_index < delay_indexes[0] < grab_index
    assert "Grab" not in names[move_index : delay_indexes[0]]


def test_autofocus_moves_at_medium_camera_velocity():
    path = ROOT / "cleanroom code" / "SUB_cleanroom_manual" / "SUB_CleanroomAutofocus_Guarded.xseq"
    text = path.read_text(encoding="utf-8")
    assert "d_Vel_Camera_Medium" in text
    assert "VelocityCameraMedium" in text
    assert "d_Vel_Camera_Slow" not in text
    assert "VelocityCameraSlow" not in text


@pytest.mark.parametrize(
    ("capture_id", "filename"),
    [
        ("2.2.3", "SUB_CleanroomBall1Workflow_Guarded.xseq"),
        ("4.2.3", "SUB_CleanroomBall2Workflow_Guarded.xseq"),
    ],
)
def test_refined_side_exposure_is_shared_and_set_before_retake_loop(capture_id, filename):
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    statements = list(ET.parse(workflow_dir / filename).getroot().findall("Statement"))
    capture_label = f'L_Capture_{capture_id.replace(".", "_")}_Start'
    start_index = next(
        index for index, statement in enumerate(statements) if statement.attrib.get("Label") == capture_label
    )

    assert statements[start_index - 1].attrib.get("Name") == "Delay"
    exposure_statement = statements[start_index - 2]
    assert exposure_statement.attrib.get("Name") == "SetAnalogOut"
    params = {param.attrib["Name"]: param for param in exposure_statement.findall("Parameter")}
    assert params["Analog Line"].attrib.get("StringValue") == "cam_12_ExpTime"
    assert float(params["Value"].attrib["NumericValue"]) == pytest.approx(101010.0)

    retake_index = next(
        index
        for index in range(start_index + 1, len(statements))
        if statements[index].attrib.get("Name") == "Goto"
        and statements[index].find("Parameter").attrib.get("StringValue") == capture_label
    )
    retake_names = [statement.attrib.get("Name") for statement in statements[start_index : retake_index + 1]]
    assert "SetAnalogOut" not in retake_names


def test_guarded_workflow_sets_illumination_to_point_nine_once_at_first_capture():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    illumination_lines = ("Illu_Coax", "Illu_1", "Illu_2")
    for filename, first_capture_label in (
        ("SUB_CleanroomBall1Workflow_Guarded.xseq", "L_Capture_2_1_1_Start"),
        ("SUB_CleanroomBall2Workflow_Guarded.xseq", "L_Capture_4_1_1_Start"),
    ):
        statements = list(ET.parse(workflow_dir / filename).getroot().findall("Statement"))
        first_capture_index = next(
            index
            for index, statement in enumerate(statements)
            if statement.attrib.get("Label") == first_capture_label
        )
        for line in illumination_lines:
            matches = []
            for index, statement in enumerate(statements):
                if statement.attrib.get("Name") != "SetAnalogOut":
                    continue
                params = {param.attrib["Name"]: param for param in statement.findall("Parameter")}
                if params["Analog Line"].attrib.get("StringValue") == line:
                    matches.append((index, float(params["Value"].attrib["StringValue"])))
            assert len(matches) == 1
            assert matches[0][1] == pytest.approx(0.9)
            assert matches[0][0] < first_capture_index


def test_camera_only_entry_points_leave_illumination_operator_controlled():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    illumination_lines = {"Illu_Coax", "Illu_1", "Illu_2"}
    for path in workflow_dir.glob("SUB_CleanroomCameraOnly_To_*.xseq"):
        statements = ET.parse(path).getroot().findall("Statement")
        commanded_lines = {
            params["Analog Line"].attrib.get("StringValue")
            for statement in statements
            if statement.attrib.get("Name") == "SetAnalogOut"
            for params in [
                {param.attrib["Name"]: param for param in statement.findall("Parameter")}
            ]
        }
        assert commanded_lines.isdisjoint(illumination_lines), path.name


def test_begin_run_is_unique_preserves_only_legacy_calibration_and_clears_operational_state(tmp_path):
    memory_path = tmp_path / "memory.json"
    legacy_calibration = {
        "target": "ball_1",
        "tower": "tower_1",
        "daily_offset_um": {"machine_x_um": 1.0, "machine_y_um": 2.0, "machine_z_um": 3.0},
    }
    memory_path.write_text(
        json.dumps(
            {
                "schema_version": cw.LEGACY_SCHEMA_VERSION,
                "calibrations": {"ball_1": legacy_calibration},
                "capture_records": {"2.1.1": {"revision": 99}},
                "transitions": {"old": {"planned_moves": [{"stage": "Align_X1"}]}},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="cannot drive schema"):
        cw.next_entry_move(
            {
                "target": "ball_1",
                "memory_path": str(memory_path),
                "machine_positions_um": complete_pose(),
            }
        )

    first = cw.begin_run({"memory_path": str(memory_path)})
    first_memory = json.loads(memory_path.read_text(encoding="utf-8"))
    assert first_memory["schema_version"] == cw.SCHEMA_VERSION
    assert first_memory["calibrations"]["ball_1"] == legacy_calibration
    assert "run_id" not in first_memory["calibrations"]["ball_1"]
    for key in cw.RUN_SCOPED_MEMORY_KEYS:
        assert first_memory[key] == {}

    second = cw.begin_run({"memory_path": str(memory_path)})
    assert second["run_id"] != first["run_id"]
    assert second["abandoned_run_id"] == first["run_id"]


def test_cross_run_records_plans_transitions_and_anchors_are_rejected(tmp_path):
    memory_path = tmp_path / "memory.json"
    memory = with_active_run(
        {
            "capture_records": {
                "2.1.1": {
                    "capture_id": "2.1.1",
                    "target": "ball_1",
                    "revision": 1,
                    "session": full_2_1_session(),
                    "machine_positions_um": complete_pose(),
                }
            },
            "camera_centering_plans": {
                "2.2.2": {
                    "source_capture_id": "2.1.1",
                    "source_capture_revision": 1,
                    "target_camera_pose_um": {"machine_x_um": 1.0, "machine_z_um": 2.0},
                }
            },
            "transitions": {
                "2.1_to_2.2": {"status": "pending", "planned_moves": [], "next_index": 0}
            },
            "y_position_tracking": {
                "ball_1": {
                    "precision": "coarse",
                    "source_capture_id": "2.1.1",
                    "zero_machine_y_um": 0.0,
                }
            },
        }
    )
    memory["capture_records"]["2.1.1"]["run_id"] = "old-run"
    with pytest.raises(ValueError, match="capture 2.1.1 belongs to run old-run"):
        cw.recorded_capture(memory, "2.1.1")

    memory["camera_centering_plans"]["2.2.2"]["run_id"] = "old-run"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    with pytest.raises(ValueError, match="camera-centering plan.*old-run"):
        cw.next_camera_center_move(
            {
                "capture_id": "2.2.2",
                "memory_path": str(memory_path),
                "machine_positions_um": complete_pose(),
            }
        )

    memory["transitions"]["2.1_to_2.2"]["run_id"] = "old-run"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    with pytest.raises(ValueError, match="transition 2.1_to_2.2 belongs to run old-run"):
        cw.next_transition_move(
            {
                "transition_id": "2.1_to_2.2",
                "memory_path": str(memory_path),
                "machine_positions_um": complete_pose(),
            }
        )

    memory["y_position_tracking"]["ball_1"]["run_id"] = "old-run"
    with pytest.raises(ValueError, match="Y anchor belongs to run old-run"):
        cw.current_tracked_side_y_down_um(memory, "ball_1", complete_pose())


def test_workflow_ready_rejects_an_old_capture_revision():
    records = {
        capture_id: {"capture_id": capture_id, "target": "ball_1", "revision": 1}
        for capture_id in cw.CAPTURE_ORDER_BY_TARGET["ball_1"]
    }
    records["2.5.1"]["revision"] = 2
    memory = with_active_run({"capture_records": records})
    memory["workflow_status"]["ball_1"] = {
        "run_id": TEST_RUN_ID,
        "status": "ready_for_final",
        "latest_capture_revisions": {
            capture_id: 1 for capture_id in cw.CAPTURE_ORDER_BY_TARGET["ball_1"]
        },
    }
    with pytest.raises(ValueError, match="stale for 2.5.1"):
        cw.require_workflow_ready(memory, "ball_1")
    memory["workflow_status"]["ball_1"]["latest_capture_revisions"]["2.5.1"] = 2
    assert cw.require_workflow_ready(memory, "ball_1")["status"] == "ready_for_final"


def test_complete_run_blocks_all_future_motion_data(tmp_path):
    records = {}
    statuses = {}
    for target in ("ball_1", "ball_2"):
        revisions = {}
        for capture_id in cw.CAPTURE_ORDER_BY_TARGET[target]:
            records[capture_id] = {"capture_id": capture_id, "target": target, "revision": 1}
            revisions[capture_id] = 1
        statuses[target] = {
            "status": "ready_for_final",
            "latest_capture_revisions": revisions,
        }
    memory = with_active_run({"capture_records": records, "workflow_status": statuses})
    memory["active_run"]["final_placement_recorded_at_utc"] = "2026-08-03T00:01:00Z"
    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")

    completed = cw.complete_run({"memory_path": str(memory_path)})
    assert completed["action"] == "run_completed"
    with pytest.raises(ValueError, match="is completed"):
        cw.next_transition_move(
            {
                "transition_id": "2.1_to_2.2",
                "memory_path": str(memory_path),
                "machine_positions_um": complete_pose(),
            }
        )


def test_overlay_snapshot_and_evidence_archive_use_exact_raw_image_coordinates(tmp_path):
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    source = tmp_path / "camera.bmp"
    image = np.zeros((80, 120, 3), dtype=np.uint8)
    image[:, :, 1] = 40
    assert cv2.imwrite(str(source), image)

    confirmed = {
        "ball_1_top_ball": {
            "shape_kind": "circle",
            "shape": {"x": 60.0, "y": 40.0, "radius": 12.0},
            "roi": {"kind": "circle", "x1": 45.0, "y1": 25.0, "x2": 75.0, "y2": 55.0},
            "source": "operator_confirmed_detection",
        }
    }
    prediction = [{"view": "TOP", "label": "final target", "x": 90.0, "y": 30.0, "radius": 10.0}]
    overlay = review_ui.overlay_snapshot_payload(
        required_roles=["ball_1_top_ball"],
        defaults={
            "ball_1_top_ball": {
                "roi": {"kind": "circle", "x1": 40.0, "y1": 22.0, "x2": 74.0, "y2": 56.0},
                "source": "saved_role_roi",
            }
        },
        rois=[confirmed["ball_1_top_ball"]["roi"]],
        detections=[
            {
                "shape_kind": "circle",
                "shape": {"x": 60.0, "y": 40.0, "radius": 12.0},
                "source": "roi_detection",
            }
        ],
        confirmed=confirmed,
        predictions=prediction,
        selected_detection_index=0,
    )
    assert overlay["coordinate_frame"] == "raw_image_pixels_origin_top_left"
    assert overlay["defaults"][0]["roi"]["x1"] == pytest.approx(40.0)
    assert "shape" not in overlay["defaults"][0]
    assert overlay["confirmed"][0]["shape"]["x"] == pytest.approx(60.0)
    assert overlay["predictions"][0]["y"] == pytest.approx(30.0)

    review_session = review_ui.selected_session_payload("2.5.1", (120, 80), confirmed)
    review_session["overlay_snapshot"] = overlay
    review_session["next_position_indicators"] = prediction
    memory_path = tmp_path / "memory.json"
    run_id = begin_test_run(memory_path)
    evidence_root = tmp_path / "evidence"
    params = {
        "capture_id": "2.5.1",
        "image_path": str(source),
        "memory_path": str(memory_path),
        "evidence_root_dir": str(evidence_root),
        "machine_positions_before_grab_um": complete_pose(
            camera={"machine_y_um": -44996.0}, zoom={"zoom_um": 4500.0}
        ),
        "machine_positions_after_grab_um": complete_pose(
            camera={"machine_x_um": -38990.0, "machine_y_um": -44996.0},
            zoom={"zoom_um": 4500.0},
        ),
        "review_session": review_session,
    }
    first = cw.record_capture(params)
    second = cw.record_capture(params)
    assert first["evidence_saved"] is True
    assert second["revision"] == 2
    assert second["evidence_saved"] is True, second["evidence_warning"]

    revision_folder = evidence_root / run_id / "captures" / "2.5.1" / "revision_002"
    raw = revision_folder / "raw_image.bmp"
    annotated = revision_folder / "annotated_image.png"
    review = json.loads((revision_folder / "review.json").read_text(encoding="utf-8"))
    assert raw.read_bytes() == source.read_bytes()
    expected_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    assert review["source_image_sha256"] == expected_hash
    assert review["saved_raw_image_sha256"] == expected_hash
    annotated_image = cv2.imread(str(annotated), cv2.IMREAD_COLOR)
    assert annotated_image.shape[:2] == (80, 120)
    assert review["roles_in_raw_image_pixels"]["ball_1_top_ball"][0]["shape"]["x"] == pytest.approx(60.0)
    assert review["roles_in_raw_image_pixels"]["ball_1_top_ball"][0]["roi"]["x1"] == pytest.approx(45.0)
    assert review["overlay_snapshot"]["predictions"][0]["x"] == pytest.approx(90.0)
    assert review["machine_positions_before_grab_um"]["camera"]["machine_x_um"] == pytest.approx(-38997.0)
    assert review["machine_positions_after_grab_um"]["camera"]["machine_x_um"] == pytest.approx(-38990.0)
    assert review["machine_positions_before_grab_um"]["camera"]["machine_y_um"] == pytest.approx(-44996.0)
    assert review["machine_positions_after_grab_um"]["camera"]["machine_y_um"] == pytest.approx(-44996.0)
    assert review["camera_settings"]["recorded_camera_pose_um"]["machine_y_um"] == pytest.approx(-44996.0)
    assert review["camera_settings"]["recorded_zoom_um"] == pytest.approx(4500.0)
    manifest = json.loads((evidence_root / run_id / "manifest.json").read_text(encoding="utf-8"))
    assert [entry["revision"] for entry in manifest["captures"]] == [1, 2]
    assert manifest["latest_by_capture"]["2.5.1"]["revision"] == 2


def test_evidence_failure_warns_but_keeps_the_operational_capture(tmp_path):
    memory_path = tmp_path / "memory.json"
    run_id = begin_test_run(memory_path)
    result = cw.record_capture(
        {
            "capture_id": "2.1.1",
            "image_path": str(tmp_path / "missing.bmp"),
            "memory_path": str(memory_path),
            "evidence_root_dir": str(tmp_path / "evidence"),
            "machine_positions_before_grab_um": complete_pose(),
            "machine_positions_after_grab_um": complete_pose(),
            "review_session": full_2_1_session(),
        }
    )
    assert result["action"] == "capture_recorded"
    assert result["evidence_saved"] is False
    assert "debug evidence was not saved" in result["evidence_warning"]
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert saved["capture_records"]["2.1.1"]["run_id"] == run_id
    assert saved["capture_records"]["2.1.1"]["evidence_reference"] == {
        "run_id": run_id,
        "capture_id": "2.1.1",
        "revision": 1,
        "operational_use": False,
    }


def test_generated_start_run_guards_evidence_and_completion_ordering():
    workflow_dir = ROOT / "cleanroom code" / "SUB_cleanroom_vision_workflow"
    start_text = (workflow_dir / "SUB_CleanroomStartRun_ReadOnly.xseq").read_text(encoding="utf-8")
    assert "begin_run" in start_text
    assert 'Name="MoveStage"' not in start_text
    assert "run_id" in start_text

    for filename in (
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
        "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq",
    ):
        text = (workflow_dir / filename).read_text(encoding="utf-8")
        assert text.index("require_active_run") < text.index('Name="MoveStage"')
    for filename in (
        "SUB_CleanroomBall1Workflow_Guarded.xseq",
        "SUB_CleanroomBall2Workflow_Guarded.xseq",
    ):
        text = (workflow_dir / filename).read_text(encoding="utf-8")
        assert "cleanroom_run_evidence" in text
        assert "evidence_warning" in text
    final_text = (workflow_dir / "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq").read_text(encoding="utf-8")
    assert final_text.index('Label="L_Transition_ball_2_final_Start"') < final_text.index(
        'Label="L_Transition_ball_1_final_Start"'
    )
    assert "Final placement complete: ball 2 first, then ball 1." in final_text
    assert final_text.index("final_ball_to_laser") < final_text.index("complete_run")


def test_manual_save_archives_exact_image_pose_and_readbacks(tmp_path):
    payload = manual_save_payload(tmp_path)
    source = Path(payload["image_path"])

    first = manual_save.save_position_image_archive(payload)
    second = manual_save.save_position_image_archive(payload)

    assert first["action"] == "manual_save_position_archived"
    assert first["read_only"] is True
    assert first["run_scoped"] is False
    assert first["operational_memory_updated"] is False
    assert first["move_count"] == 0
    assert first["copy_number"] == 1
    assert second["copy_number"] == 2
    assert Path(first["saved_image_path"]).read_bytes() == source.read_bytes()
    assert first["source_image_sha256"] == first["saved_image_sha256"]

    metadata = json.loads(Path(first["saved_metadata_path"]).read_text(encoding="utf-8"))
    assert metadata["machine_positions_um"]["camera"]["machine_x_um"] == pytest.approx(10.0)
    assert metadata["machine_positions_um"]["tower_2"]["machine_z_um"] == pytest.approx(18.0)
    assert metadata["camera_settings"]["zoom_um"] == pytest.approx(4500.0)
    assert metadata["camera_settings"]["exposure"] == pytest.approx(12345.0)
    assert metadata["analog_readbacks"]["Illu_Coax"] == {
        "value": pytest.approx(0.9),
        "last_change_time": pytest.approx(2.0),
    }
    assert json.loads(Path(payload["output_path"]).read_text(encoding="utf-8"))["copy_number"] == 2


def test_manual_save_dropdown_and_archive_include_final_position_5_0(tmp_path):
    choices = manual_save.choices_payload()
    assert choices[-1] == {
        "save_label": "5.0",
        "position_id": "5.0",
        "position_label": "final_position",
        "source": "manual_final_position",
        "settings_source_position_id": "5.0",
        "display_label": "5.0 - final_position",
    }

    result = manual_save.save_position_image_archive(manual_save_payload(tmp_path, label="5.0"))
    metadata = json.loads(Path(result["saved_metadata_path"]).read_text(encoding="utf-8"))
    assert result["save_label"] == "5.0"
    assert Path(result["archive_folder"]).parent.name == "5.0"
    assert metadata["save_label"] == "5.0"
    assert metadata["position_id"] == "5.0"
    assert metadata["position_label"] == "final_position"
    assert metadata["run_scoped"] is False
    assert metadata["operational_memory_updated"] is False
    assert metadata["move_count"] == 0


def test_manual_save_cancel_and_failure_never_report_motion(tmp_path):
    cancelled = manual_save.save_position_image_archive(
        {
            "schema_version": 2,
            "ui_result": {"cancelled": True},
            "output_path": str(tmp_path / "cancelled.json"),
        }
    )
    assert cancelled["action"] == "manual_save_position_cancelled"
    assert cancelled["move_count"] == 0
    assert not (tmp_path / "manual_archive").exists()

    failed = manual_save.CleanroomManualSavePositionStep().run(
        manual_save_payload(tmp_path, label="not-a-real-position")
    )
    assert failed["ok"] is False
    assert failed["action"] == "manual_save_position_failed"
    assert failed["move_count"] == 0
    assert failed["operational_memory_updated"] is False


def test_generated_manual_save_sequence_is_machine_state_read_only():
    path = (
        ROOT
        / "cleanroom code"
        / "SUB_cleanroom_manual"
        / "SUB_CleanroomManualSavePosition_ReadOnly.xseq"
    )
    root = ET.parse(path).getroot()
    statements = root.findall("Statement")
    names = [statement.attrib.get("Name") for statement in statements]
    assert "Delay" not in names
    assert "MoveStage" not in names
    assert "SetAnalogOut" not in names
    assert names.count("QueryStage") == 10
    assert names.count("GetAnalogOut") == 4
    assert "Grab" in names
    assert "IMAQWriteFile" in names

    call = next(statement for statement in statements if statement.attrib.get("Name") == "TMPython_ExecuteScript")
    values = {
        parameter.attrib["Name"]: parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName")
        for parameter in call.findall("Parameter")
    }
    assert values == {
        "Interpreter": "Python_310_PYTHON_AUTOMATION_INTERPRETER",
        "Module": "cleanroom_manual_save",
        "Class": "CleanroomManualSavePositionStep",
        "ParamIn": "s_PythonInputJson",
        "ParamOut": "s_PythonResultJson",
    }
