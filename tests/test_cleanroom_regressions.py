"""Focused regressions for active cleanroom behavior."""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
CLEANROOM_ROOT = ROOT / "cleanroom code"
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
TOOLS = CLEANROOM_ROOT / "tools"
sys.path.insert(0, str(PYTHON_ENV))
sys.path.insert(0, str(TOOLS))

import cleanroom_autofocus as autofocus  # noqa: E402
import cleanroom_manual_save as manual_save  # noqa: E402
import cleanroom_review_ui as review_ui  # noqa: E402
import cleanroom_workflow as workflow  # noqa: E402
import generate_cleanroom_yase as generator  # noqa: E402
from cleanroom_focus_metrics import BoxShape, box_shape_from_dict, box_shape_to_dict  # noqa: E402
from peak_scan import BatchPoint, PeakScanController, analyze_batch  # noqa: E402


def role_item(role: str, kind: str, shape: dict) -> dict:
    return {
        role: [
            {
                "feature_role": role,
                "shape_kind": kind,
                "shape": shape,
                "source": "cleanroom-complaint-regression",
            }
        ]
    }


def session(capture_id: str, *items: dict) -> dict:
    selected: dict = {}
    for item in items:
        selected.update(item)
    return {
        "action": "submitted",
        "capture_id": capture_id,
        "image_width_px": 2000,
        "image_height_px": 1000,
        "selected_recognition": selected,
    }


def coarse_top_session(target: str) -> dict:
    number = "1" if target == "ball_1" else "2"
    wall_role = "trench_side_left" if target == "ball_1" else "trench_side_right"
    wall_x = 500.0 if target == "ball_1" else 1500.0
    return session(
        "2.1.1B" if target == "ball_1" else "6.1.1B",
        role_item(f"ball_{number}_gross_ball", "circle", {"x": 900.0, "y": 400.0, "radius": 250.0}),
        role_item("laser_top_long_edge_topview", "line", {"x1": 500.0, "y1": 100.0, "x2": 1500.0, "y2": 100.0}),
        role_item("laser_bottom_long_edge_topview", "line", {"x1": 500.0, "y1": 600.0, "x2": 1500.0, "y2": 600.0}),
        role_item("trench_side_left", "line", {"x1": 500.0, "y1": 50.0, "x2": 500.0, "y2": 700.0}),
        *(
            [role_item(wall_role, "line", {"x1": wall_x, "y1": 50.0, "x2": wall_x, "y2": 700.0})]
            if wall_role != "trench_side_left"
            else []
        ),
    )


def coarse_side_session(target: str) -> dict:
    number = "1" if target == "ball_1" else "2"
    return session(
        "2.1.2B" if target == "ball_1" else "6.1.2B",
        role_item(f"ball_{number}_side_ball", "circle", {"x": 650.0, "y": 150.0, "radius": 250.0}),
        role_item("laser_lasing_edge_sideview", "line", {"x1": 500.0, "y1": 100.0, "x2": 100.0, "y2": 100.0}),
        role_item("laser_air_edge_sideview", "line", {"x1": 500.0, "y1": 250.0, "x2": 100.0, "y2": 250.0}),
        role_item("laser_short_edge_sideview", "line", {"x1": 500.0, "y1": 100.0, "x2": 500.0, "y2": 250.0}),
    )


def pose() -> dict:
    return {
        "camera": {"machine_x_um": -39000.0, "machine_y_um": -45000.0, "machine_z_um": -97000.0},
        "tower_1": {"machine_x_um": 1000.0, "machine_y_um": 2000.0, "machine_z_um": 3000.0},
        "tower_2": {"machine_x_um": 4000.0, "machine_y_um": 5000.0, "machine_z_um": 6000.0},
        "zoom": {"zoom_um": 0.0},
    }


def active_memory() -> dict:
    memory = workflow.empty_memory()
    memory["active_run"] = {
        "run_id": "cleanroom-complaint-regression",
        "status": "active",
        "active_run_contract_version": workflow.ACTIVE_RUN_CONTRACT_VERSION,
        "capture_contract_version": workflow.CAPTURE_CONTRACT_VERSION,
        "overlay_snapshot_schema_version": workflow.OVERLAY_SNAPSHOT_SCHEMA_VERSION,
        "side_y_convention": workflow.SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": workflow.FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": workflow.FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": workflow.TOP_X_COORDINATE_CONVENTION,
    }
    return memory


def record(capture_id: str, target: str, selected_session: dict) -> dict:
    return {
        "run_id": "cleanroom-complaint-regression",
        "capture_id": capture_id,
        "target": target,
        "revision": 1,
        "session": selected_session,
        "machine_positions_um": pose(),
    }


@pytest.mark.parametrize(
    ("position_id", "calibration_id", "tower"),
    (("1.0", "1.1", "tower_1"), ("5.0", "5.1", "tower_2")),
)
def test_manual_calibration_approaches_finish_5000_um_above_saved_y(
    position_id: str, calibration_id: str, tower: str
) -> None:
    saved_y = workflow.DEFAULT_CLEANROOM_DATA["stored_positions"][calibration_id]["machine_positions_um"][tower]["machine_y_um"]
    approach = generator.HARDCODED_MOVE_TO_POSITIONS[position_id]
    assert approach["tower_y_um"] == pytest.approx(saved_y + 5000.0)
    assert approach["clearance_y_um"] == pytest.approx(saved_y + 20000.0)


def test_active_manual_save_uses_only_current_contract_3() -> None:
    assert workflow.SCHEMA_VERSION == manual_save.SCHEMA_VERSION == 3
    assert autofocus.SCHEMA_VERSION == 4
    assert manual_save.MANUAL_SAVE_CONTRACT_VERSION == 3
    text = (
        CLEANROOM_ROOT
        / "SUB_cleanroom_manual"
        / "SUB_CleanroomManualSavePosition_ReadOnly.xseq"
    ).read_text(encoding="utf-8")
    assert "manual_save_contract_version&quot;:3" in text
    assert "manual_save_contract_version&quot;:2" not in text


def test_retake_returns_all_confirmed_roles_for_the_fresh_review() -> None:
    app = object.__new__(review_ui.CleanroomReviewApp)
    app.capture_id = "2.1.1B"
    app.confirmed = {
        "ball_1_gross_ball": {
            "shape_kind": "circle",
            "shape": {"x": 100.0, "y": 120.0, "radius": 40.0},
            "roi": {"kind": "rectangle", "x1": 50.0, "y1": 60.0, "x2": 150.0, "y2": 180.0},
        }
    }
    app.destroy = lambda: None
    review_ui.CleanroomReviewApp.retake(app)
    assert app.result["action"] == "retake_requested"
    assert app.result["retake_role_seeds"] == app.confirmed
    source = Path(review_ui.__file__).read_text(encoding="utf-8")
    assert 'self.confirmed[role] = {' in source
    assert '"source": "retake_preserved_role"' in source


def test_preview_timing_and_zoom_indication_match_the_next_operation() -> None:
    assert {"4.1.4B", "8.1.4B"} <= review_ui.TOWER_MOVEMENT_PREVIEW_IDS
    assert not ({"4.1.3R", "8.1.3R"} & review_ui.TOWER_MOVEMENT_PREVIEW_IDS)
    assert {"4.1.2B", "8.1.2B"} <= review_ui.CAMERA_MOVEMENT_PREVIEW_IDS
    assert not ({"4.1.3R", "8.1.3R"} & review_ui.CAMERA_MOVEMENT_PREVIEW_IDS)

    app = object.__new__(review_ui.CleanroomReviewApp)
    app.capture_id = "4.1.1B"
    app.data = workflow.DEFAULT_CLEANROOM_DATA
    text = review_ui.CleanroomReviewApp.next_action_text(app)
    assert "camera move" in text
    assert "zoom to 2000 um" in text


def test_scale_overlays_cover_coarse_top_and_side_measurements() -> None:
    top_indicators = review_ui.measurement_scale_indicators("2.1.1B", coarse_top_session("ball_1"))
    side_indicators = review_ui.measurement_scale_indicators("2.1.2B", coarse_side_session("ball_1"))
    assert any(item.get("physical_distance_um") == 500.0 for item in top_indicators)
    assert any(item.get("physical_distance_um") == 150.0 for item in side_indicators)
    # The side view scales on the 150 um lasing-to-air edge only. The ball
    # diameter is not a calibration object and must not appear as one.
    assert not any(item.get("physical_distance_um") == 500.0 for item in side_indicators)
    assert not any("ball" in str(item.get("label", "")).lower() for item in side_indicators)


def test_autofocus_box_and_multiple_peak_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    box = BoxShape(10.0, 20.0, 80.0, 90.0)
    assert box_shape_from_dict(box_shape_to_dict(box)) == box

    points = [
        BatchPoint(float(index) * 400.0, score)
        for index, score in enumerate((1.0, 7.0, 2.0, 10.0, 1.0))
    ]
    analysis = analyze_batch(points, step_um=400.0, center_um=800.0)
    assert analysis.peak_state == "multiple peaks"
    assert analysis.peak_z_um == 1200.0
    assert analysis.next_center_um == 1200.0
    assert analysis.next_step_um == 200.0

    controller = PeakScanController(initial_step_um=400.0)
    controller.start(z_um=800.0)
    for point in points:
        controller.record_step(z_um=point.z_um, score=point.score)
    completed = controller.finish_batch()
    state = {
        "roi": box_shape_to_dict(box),
        "controller": autofocus.serialize_controller(controller),
        "pending_analysis": dataclasses.asdict(completed),
        "windows": [
            {
                "window_index": 0,
                "samples": [
                    {
                        "step_um": 400.0,
                        "readback_camera_y_um": point.z_um,
                        "focus_score": point.score,
                        "image_path": "unused.bmp",
                    }
                    for point in points
                ],
            }
        ],
        "camera_y_moved": True,
    }
    calls: list[dict] = []
    monkeypatch.setattr(autofocus, "load_autofocus_state", lambda _params: state)
    monkeypatch.setattr(autofocus, "persist_autofocus_state", lambda *_args: None)
    monkeypatch.setattr(
        autofocus,
        "open_autofocus_dialog",
        lambda *_args, **kwargs: calls.append(kwargs) or {"decision": "continue", "cancelled": False},
    )
    result = autofocus.autofocus_window_review(
        {"current_camera_y_um": completed.peak_z_um, "image_path": "unused.bmp"}
    )
    assert result["action"] == "continue"
    assert calls == []


def test_unique_25_um_peak_completes_without_continue_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    controller = PeakScanController(initial_step_um=25.0)
    controller.start(z_um=1000.0)
    for target, score in zip(controller.targets_um(), (1.0, 3.0, 10.0, 3.0, 1.0), strict=True):
        controller.record_step(z_um=target, score=score)
    analysis = controller.finish_batch()
    state = {
        "roi": box_shape_to_dict(BoxShape(10.0, 20.0, 80.0, 90.0)),
        "controller": autofocus.serialize_controller(controller),
        "pending_analysis": dataclasses.asdict(analysis),
        "windows": [
            {
                "window_index": 0,
                "samples": [
                    {
                        "step_um": 25.0,
                        "readback_camera_y_um": point.z_um,
                        "focus_score": point.score,
                        "image_path": "unused.bmp",
                    }
                    for point in controller.history
                ],
            }
        ],
        "camera_y_moved": True,
    }
    monkeypatch.setattr(autofocus, "load_autofocus_state", lambda _params: state)
    monkeypatch.setattr(autofocus, "persist_autofocus_state", lambda *_args: None)
    monkeypatch.setattr(
        autofocus,
        "open_autofocus_dialog",
        lambda *_args, **_kwargs: pytest.fail("routine 25 um peak must not ask for Continue"),
    )
    result = autofocus.autofocus_window_review(
        {"current_camera_y_um": analysis.peak_z_um, "image_path": "unused.bmp"}
    )
    assert result["action"] == "session_complete"
    assert result["scan_step_um"] == 25.0


@pytest.mark.parametrize("target", ("ball_1", "ball_2"))
def test_coarse_machine_z_aligns_ball_center_to_laser_bottom_line(target: str) -> None:
    top_capture = "2.1.1B" if target == "ball_1" else "6.1.1B"
    side_capture = "2.1.2B" if target == "ball_1" else "6.1.2B"
    top = coarse_top_session(target)
    side = coarse_side_session(target)
    memory = active_memory()
    top_record = record(top_capture, target, top)
    side_record = record(side_capture, target, side)
    top_rectangle_capture = workflow.CAPTURE_SPECS[top_capture]["pair_capture_id"]
    side_rectangle_capture = workflow.CAPTURE_SPECS[side_capture]["pair_capture_id"]
    top_rectangle_record = record(top_rectangle_capture, target, top)
    top_rectangle_record["capture_id"] = top_rectangle_capture
    side_rectangle_record = record(side_rectangle_capture, target, side)
    side_rectangle_record["capture_id"] = side_rectangle_capture
    memory["capture_records"] = {
        top_rectangle_capture: top_rectangle_record,
        top_capture: top_record,
        side_rectangle_capture: side_rectangle_record,
        side_capture: side_record,
    }
    workflow.update_position_anchors_after_capture(memory, top_capture, top_record)
    workflow.update_position_anchors_after_capture(memory, side_capture, side_record)
    result = workflow.coarse_to_trench_deltas(
        memory,
        workflow.TRANSITION_SPECS["2.2.0" if target == "ball_1" else "6.2.0"],
        pose(),
    )
    frame = workflow.top_line_frame(top)
    assert result["measurement"]["machine_z_target_rule"] == "ball center aligned to laser rectangle bottom line"
    assert result["measurement"]["target_relative_z_um"] == pytest.approx(frame["bottom_edge_z_um"])
    assert "chip_reference" not in workflow.ROLE_SPECS[top_capture]


def test_accept_detection_advances_role_and_final_pose_is_generated() -> None:
    source = Path(review_ui.__file__).read_text(encoding="utf-8")
    assert "self.after_idle(self.open_role_dropdown)" in source
    # Taken verbatim from the operator's 2026-08-18 manual save
    # "final placement top view grating side coarse".
    assert workflow.FINAL_INSPECTION_CAMERA_POSE_UM == {
        "machine_x_um": -36967.500,
        "machine_y_um": -45371.250,
        "machine_z_um": -96066.750,
        "zoom_um": 5000.000,
    }
    assert workflow.FINAL_INSPECTION_SETTINGS == {
        "exposure": 24955.0,
        "Illu_Coax": 0.3,
        "Illu_1": 0.9,
        "Illu_2": 0.9,
    }
    assert workflow.FINAL_INSPECTION_POSE_PROVENANCE["saved_at_utc"] == "2026-08-18T10:04:55Z"
    xseq = (CLEANROOM_ROOT / "SUB_cleanroom_vision_workflow" / "SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq").read_text(
        encoding="utf-8"
    )
    for value in ("-36967.5", "-45371.25", "-96066.75", "5000", "24955"):
        assert value in xseq
    for retired in ("-37467.75", "-44196.75", "-97566.75"):
        assert retired not in xseq
    assert "review_final_inspection" in xseq


def test_manual_save_current_contract_supports_final_and_custom_names(tmp_path: Path) -> None:
    labels = {choice["save_label"] for choice in manual_save.MANUAL_SAVE_CHOICES}
    assert "9.0" in labels
    image = tmp_path / "capture.bmp"
    image.write_bytes(b"cleanroom-manual-save-image")
    result = manual_save.save_position_image_archive(
        {
            "schema_version": 3,
            "manual_save_contract_version": manual_save.MANUAL_SAVE_CONTRACT_VERSION,
            "command": manual_save.MANUAL_SAVE_COMMAND,
            "selected_save_label": "custom",
            "custom_save_name": "operator_final_check",
            "archive_root": str(tmp_path / "archive"),
            "image_path": str(image),
            "machine_positions_before_grab_um": pose(),
            "machine_positions_after_grab_um": pose(),
            "camera_settings": {"exposure": 10000.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9},
        }
    )
    metadata = json.loads(Path(result["saved_metadata_path"]).read_text(encoding="utf-8"))
    assert result["schema_version"] == metadata["schema_version"] == 3
    assert result["save_label"] == "operator_final_check"
    assert metadata["position_label"] == "operator_final_check"
    assert metadata["move_count"] == 0
    assert metadata["manual_save_contract_version"] == 3
    assert metadata["pose_evidence_kind"] == "query_stage_before_and_after_grab"

    legacy_request = {
        "schema_version": 3,
        "manual_save_contract_version": 2,
        "command": manual_save.MANUAL_SAVE_COMMAND,
        "selected_save_label": "custom",
        "custom_save_name": "legacy_rejected",
        "archive_root": str(tmp_path / "archive"),
        "image_path": str(image),
        "machine_positions_um": pose(),
    }
    with pytest.raises(ValueError, match="older manual-save contracts are retired"):
        manual_save.save_position_image_archive(legacy_request)
    legacy_request["manual_save_contract_version"] = 3
    with pytest.raises(ValueError, match="requires before-grab and after-grab"):
        manual_save.save_position_image_archive(legacy_request)
