"""Current box-ROI autofocus logic and TMPython orchestration tests.

The live path is seven measured Camera_Y positions per complete window. Python
selects/proposes targets; YASE owns movement and returns the exact readback.
Tk is replaced in tests, so no display or machine is required.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
CLEANROOM_PYTHON = ROOT / "cleanroom code" / "python_env"
sys.path.insert(0, str(CLEANROOM_PYTHON))

import cleanroom_autofocus as af  # noqa: E402
import cleanroom_focus_metrics as fm  # noqa: E402
import peak_scan as ps  # noqa: E402


def _write_disk_image(path: Path, *, blur_sigma: float = 0.0, size: int = 600) -> None:
    yy, xx = np.mgrid[0:size, 0:size]
    distance = np.hypot(xx - size / 2, yy - size / 2)
    image = np.where(distance <= size * 0.33, 30.0, 220.0)
    if blur_sigma > 0:
        image = cv2.GaussianBlur(image, (0, 0), sigmaX=blur_sigma)
    assert cv2.imwrite(str(path), np.clip(image, 0, 255).astype(np.uint8))


def _default_roi(size: int = 600) -> dict[str, float | str]:
    margin = size * 0.17
    return {
        "kind": "rectangle",
        "x1": margin,
        "y1": margin,
        "x2": size - margin,
        "y2": size - margin,
    }


def _record_window(controller: ps.PeakScanController, scores: list[float]) -> list[float]:
    assert len(scores) == ps.WINDOW_SIZE
    targets = list(controller.targets_um())
    for index, score in enumerate(scores):
        assert controller.next_target_um() == pytest.approx(targets[index])
        complete = controller.record_step(z_um=targets[index], score=score)
        assert complete is (index == ps.WINDOW_SIZE - 1)
    return targets


def _state_for_controller(
    path: Path,
    controller: ps.PeakScanController,
    *,
    image_path: Path,
    camera_y_moved: bool = True,
) -> None:
    points = list(controller.batch)
    state = {
        "schema_version": af.SCHEMA_VERSION,
        "session_id": "test-session",
        "capture_id": "8.1.4",
        "run_id": "test-run",
        "roi": fm.box_shape_to_dict(fm.BoxShape(**{k: v for k, v in _default_roi().items() if k != "kind"})),
        "controller": af.serialize_controller(controller),
        "camera_y_moved": camera_y_moved,
        "windows": [],
        "sample_evidence": [
            {
                "window_index": controller.window_index,
                "sample_index": index,
                "commanded_camera_y_um": point.z_um,
                "readback_camera_y_um": point.z_um,
                "focus_score": point.score,
                "image_path": str(image_path),
                "image_sha256": af.sha256_file(image_path),
            }
            for index, point in enumerate(points)
        ],
    }
    af.persist_autofocus_state(state, {"state_path": str(path)})


def test_focus_metrics_module_present_and_tenengrad_is_live_metric(tmp_path, monkeypatch):
    image_path = tmp_path / "sharp.png"
    _write_disk_image(image_path)
    gray = fm.read_grayscale_image(image_path)
    shape = fm.BoxShape(**{k: v for k, v in _default_roi().items() if k != "kind"})
    score = fm.score_image_box(gray, shape)
    assert score.laplacian_variance > 0.0
    assert score.tenengrad > 0.0
    assert af.FOCUS_METRIC_NAME == "tenengrad"

    def fake_score(_gray, _shape):
        return fm.FocusScore("", (0, 0, 1, 1), 1.0, 99.0)

    monkeypatch.setattr(af, "score_image_box", fake_score)
    assert af.focus_score(gray, shape) == pytest.approx(99.0)


@pytest.mark.parametrize(
    "roi",
    [
        {"kind": "circle", "x1": 0, "y1": 0, "x2": 10, "y2": 10},
        {"kind": "rectangle", "x1": 10, "y1": 0, "x2": 10, "y2": 10},
        {"kind": "rectangle", "x1": 0, "y1": 10, "x2": 10, "y2": 10},
    ],
)
def test_box_roi_rejects_invalid_values(roi):
    with pytest.raises(ValueError):
        fm.box_shape_from_dict(roi)


def test_centered_and_directional_targets_are_exactly_seven_positions():
    assert ps.WINDOW_SIZE == 7
    assert ps.centered_targets(1000.0, 100.0) == pytest.approx(
        (700.0, 800.0, 900.0, 1000.0, 1100.0, 1200.0, 1300.0)
    )
    assert ps.directional_targets(1000.0, 100.0, -1) == pytest.approx(
        (1000.0, 900.0, 800.0, 700.0, 600.0, 500.0, 400.0)
    )
    with pytest.raises(ValueError, match="must not exceed"):
        ps.centered_targets(0.0, 500.1)


def test_controller_rejects_incomplete_window_and_wrong_readback():
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=-1000.0)
    assert controller.next_target_um() == pytest.approx(-2200.0)
    with pytest.raises(ValueError, match="does not match expected target"):
        controller.record_step(z_um=-2198.0, score=1.0, position_tolerance_um=1.0)
    with pytest.raises(RuntimeError, match="not complete"):
        controller.finish_batch()


@pytest.mark.parametrize("peak_index", [1, 2, 3, 4, 5])
def test_each_interior_peak_recenters_and_halves_spacing(peak_index):
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=1000.0)
    scores = [100.0 - float((index - peak_index) ** 2) for index in range(7)]
    targets = _record_window(controller, scores)
    analysis = controller.finish_batch()
    assert analysis.peak_state == "interior"
    assert analysis.peak_found is True
    assert analysis.peak_index == peak_index
    assert analysis.peak_z_um == pytest.approx(targets[peak_index])
    assert controller.center_um == pytest.approx(targets[peak_index])
    assert controller.anchor_um == pytest.approx(targets[peak_index])
    assert controller.step_um == pytest.approx(200.0)
    assert controller.mode == "centered"
    assert controller.last_peak_um == pytest.approx(targets[peak_index])


@pytest.mark.parametrize(
    ("scores", "direction", "state", "expected_anchor"),
    [
        ([7, 6, 5, 4, 3, 2, 1], -1, "negative outside", -200.0),
        ([1, 2, 3, 4, 5, 6, 7], 1, "positive outside", 2200.0),
    ],
)
def test_centered_endpoint_expands_from_measured_outer_edge_before_any_interior_peak(
    scores, direction, state, expected_anchor
):
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=1000.0)
    _record_window(controller, scores)
    analysis = controller.finish_batch()
    assert analysis.peak_state == state
    assert analysis.direction_hint == direction
    assert analysis.next_anchor_um == pytest.approx(expected_anchor)
    assert controller.mode == "directional"
    assert controller.step_um == pytest.approx(500.0)
    assert controller.direction == direction


def test_smaller_centered_rescan_escapes_from_last_valid_peak():
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    _record_window(controller, [1, 2, 4, 9, 4, 2, 1])
    controller.finish_batch()
    assert controller.last_peak_um == pytest.approx(0.0)
    assert controller.step_um == pytest.approx(200.0)

    _record_window(controller, [1, 2, 3, 4, 5, 6, 7])
    analysis = controller.finish_batch()
    assert analysis.peak_state == "positive outside"
    assert analysis.next_anchor_um == pytest.approx(600.0)
    assert analysis.next_step_um == pytest.approx(400.0)
    assert controller.targets_um() == pytest.approx((600, 1000, 1400, 1800, 2200, 2600, 3000))


def test_directional_far_endpoint_continues_from_measured_endpoint():
    controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
    controller.start(z_um=0.0)
    controller.mode = "directional"
    controller.anchor_um = 0.0
    targets = _record_window(controller, [1, 2, 3, 4, 5, 6, 7])
    analysis = controller.finish_batch()
    assert analysis.next_anchor_um == pytest.approx(targets[-1])
    assert analysis.next_step_um == pytest.approx(500.0)
    assert controller.targets_um() == pytest.approx(tuple(targets[-1] + 500 * i for i in range(7)))


@pytest.mark.parametrize("direction", [-1, 1])
def test_directional_start_endpoint_brackets_shared_edge_in_both_directions(direction):
    controller = ps.PeakScanController(initial_step_um=200.0, initial_direction=direction)
    controller.start(z_um=100.0)
    controller.mode = "directional"
    controller.anchor_um = 100.0
    controller.last_peak_um = -50.0
    _record_window(controller, [9, 7, 6, 5, 4, 3, 2])
    analysis = controller.finish_batch()
    assert analysis.peak_state == "edge bracketed"
    assert analysis.peak_found is True
    assert analysis.direction_hint == -direction
    assert analysis.next_anchor_um == pytest.approx(100.0)
    assert analysis.next_step_um == pytest.approx(100.0)
    assert controller.targets_um() == pytest.approx((-200, -100, 0, 100, 200, 300, 400))


def test_tied_maximum_is_uncertain_and_has_no_automatic_target():
    points = [ps.BatchPoint(float(index), score) for index, score in enumerate([1, 2, 5, 4, 5, 2, 1])]
    analysis = ps.analyze_batch(points, step_um=1.0, center_um=3.0)
    assert analysis.peak_state == "uncertain"
    assert analysis.peak_z_um is None
    assert "tie" in str(analysis.uncertain_reason)


def test_unique_best_with_multiple_local_peaks_pauses_at_tallest_peak():
    points = [ps.BatchPoint(float(index), score) for index, score in enumerate([1, 5, 1, 4, 2, 8, 1])]
    analysis = ps.analyze_batch(points, step_um=1.0, center_um=3.0)
    assert analysis.peak_state == "multiple peaks"
    assert analysis.peak_found is True
    assert analysis.peak_index == 5
    assert analysis.peak_z_um == pytest.approx(5.0)
    assert analysis.diagnostic == "multiple_local_peaks"


def test_controller_serialization_round_trip_preserves_adaptive_state():
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    _record_window(controller, [1, 2, 3, 9, 3, 2, 1])
    controller.finish_batch()
    restored = af.deserialize_controller(af.serialize_controller(controller))
    assert restored.center_um == pytest.approx(controller.center_um)
    assert restored.anchor_um == pytest.approx(controller.anchor_um)
    assert restored.step_um == pytest.approx(200.0)
    assert restored.last_peak_um == pytest.approx(0.0)
    assert restored.window_index == 1


def test_autofocus_start_cancel_is_zero_motion_and_writes_no_state(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": True})
    result = af.autofocus_start(
        {
            "schema_version": 2,
            "image_path": str(image_path),
            "state_path": str(state_path),
            "current_camera_y_um": -1000.0,
        }
    )
    assert result["action"] == "cancelled"
    assert result["move_count"] == 0
    assert result["camera_y_moved"] is False
    assert not state_path.exists()


def test_autofocus_start_uses_preconfigured_box_and_first_negative_edge(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: pytest.fail("unexpected setup UI"))
    result = af.autofocus_start(
        {
            "schema_version": af.SCHEMA_VERSION,
            "image_path": str(image_path),
            "state_path": str(state_path),
            "current_camera_y_um": -1000.0,
            "capture_id": "8.1.4",
            "roi": _default_roi(),
        }
    )
    assert result["action"] == "loop"
    assert result["move_count"] == 0
    assert result["window_size"] == 7
    assert result["first_target_camera_y_um"] == pytest.approx(-2200.0)
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["capture_id"] == "8.1.4"
    assert state["roi"]["kind"] == "rectangle"
    assert state["setup_image_sha256"] == af.sha256_file(image_path)


def test_next_target_and_record_step_enforce_commanded_and_actual_readback(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=-1000.0)
    _state_for_controller(state_path, controller, image_path=image_path, camera_y_moved=False)

    target = af.autofocus_next_target({"schema_version": af.SCHEMA_VERSION, "state_path": str(state_path)})
    assert target["action"] == "move"
    assert target["move_count"] == 1
    assert target["target_camera_y_um"] == pytest.approx(-2200.0)
    monkeypatch.setattr(af, "focus_score", lambda *a, **k: 123.0)
    record = af.autofocus_record_step(
        {
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "commanded_camera_y_um": -2200.0,
            "current_camera_y_um": -2199.5,
            "evidence_root_dir": str(tmp_path / "evidence"),
        }
    )
    assert record["action"] == "continue_batch"
    assert record["move_count"] == 0
    assert record["readback_error_um"] == pytest.approx(0.5)
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["camera_y_moved"] is True
    assert saved["sample_evidence"][0]["image_sha256"] == af.sha256_file(
        Path(saved["sample_evidence"][0]["image_path"])
    )

    with pytest.raises(ValueError, match="differs from target"):
        af.autofocus_record_step(
            {
                "schema_version": af.SCHEMA_VERSION,
                "state_path": str(state_path),
                "image_path": str(image_path),
                "commanded_camera_y_um": -1800.0,
                "current_camera_y_um": -1798.0,
            }
        )


def test_batch_review_moves_to_unique_best_then_continues_without_dialog(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    targets = _record_window(controller, [1, 2, 4, 9, 4, 2, 1])
    _state_for_controller(state_path, controller, image_path=image_path)

    analysis = af.autofocus_batch_review({"schema_version": 2, "state_path": str(state_path)})
    assert analysis["action"] == "move_to_best"
    assert analysis["move_count"] == 1
    assert analysis["target_camera_y_um"] == pytest.approx(targets[3])

    captured: dict[str, object] = {}

    def unexpected_dialog(*args, **kwargs):
        captured.update(kwargs)
        pytest.fail("a routine peak above 50 um spacing must continue automatically")

    monkeypatch.setattr(af, "open_autofocus_dialog", unexpected_dialog)
    result = af.autofocus_window_review(
        {
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": targets[3],
        }
    )
    assert result["action"] == "continue"
    assert result["move_count"] == 0
    assert result["selected_best_camera_y_um"] == pytest.approx(targets[3])
    assert captured == {}


def test_tied_window_reviews_without_move_and_fails_closed(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    targets = _record_window(controller, [1, 2, 8, 4, 8, 2, 1])
    _state_for_controller(state_path, controller, image_path=image_path)
    analysis = af.autofocus_batch_review({"schema_version": af.SCHEMA_VERSION, "state_path": str(state_path)})
    assert analysis["action"] == "review_without_move"
    assert analysis["move_count"] == 0
    assert analysis["target_camera_y_um"] is None

    monkeypatch.setattr(
        af,
        "open_autofocus_dialog",
        lambda *a, **k: {"cancelled": False, "decision": "continue"},
    )
    result = af.autofocus_window_review(
        {
            "schema_version": af.SCHEMA_VERSION,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": targets[-1],
        }
    )
    assert result["action"] == "uncertain"
    assert result["ok"] is False
    assert result["move_count"] == 0


def test_window_review_rejects_wrong_best_position_readback(tmp_path):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    targets = _record_window(controller, [1, 2, 3, 9, 3, 2, 1])
    _state_for_controller(state_path, controller, image_path=image_path)
    af.autofocus_batch_review({"schema_version": af.SCHEMA_VERSION, "state_path": str(state_path)})
    with pytest.raises(ValueError, match="best-point Camera_Y readback mismatch"):
        af.autofocus_window_review(
            {
                "schema_version": af.SCHEMA_VERSION,
                "state_path": str(state_path),
                "image_path": str(image_path),
                "current_camera_y_um": targets[3] + 2.0,
            }
        )


def test_cancel_after_any_camera_y_move_requires_capture_retake(tmp_path, monkeypatch):
    image_path = tmp_path / "frame.png"
    state_path = tmp_path / "state.json"
    _write_disk_image(image_path)
    controller = ps.PeakScanController(initial_step_um=400.0)
    controller.start(z_um=0.0)
    targets = _record_window(controller, [1, 5, 1, 4, 2, 8, 1])
    _state_for_controller(state_path, controller, image_path=image_path, camera_y_moved=True)
    af.autofocus_batch_review({"schema_version": af.SCHEMA_VERSION, "state_path": str(state_path)})
    monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": True})
    result = af.autofocus_window_review(
        {
            "schema_version": af.SCHEMA_VERSION,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": targets[5],
        }
    )
    assert result["action"] == "cancelled_after_move"
    assert result["camera_y_moved"] is True


@pytest.mark.parametrize(
    "payload",
    [
        {"schema_version": af.SCHEMA_VERSION, "command": "invented"},
        {"schema_version": 99, "command": "autofocus_next_target"},
        {"schema_version": af.SCHEMA_VERSION, "command": "autofocus_next_target", "state_path": "missing.json"},
    ],
)
def test_tmpython_wrapper_fails_closed(payload):
    result = af.CleanroomAutofocusStep().run(payload)
    assert result["ok"] is False
    assert result["action"] == "autofocus_failed"
    assert result["move_count"] == 0


def test_setup_ui_source_contains_box_draw_and_review_has_seven_samples():
    source = Path(af.__file__).read_text(encoding="utf-8")
    assert "box_shape_from_dict" in source
    assert "ROI_BOX_COLOR" in source
    assert "MIN_DRAG_PX" in source
    assert "samples=samples" in source
    assert af.INITIAL_STEP_UM == 400.0
    assert af.MAX_STEP_UM == 500.0
    assert af.MIN_REFINEMENT_STEP_UM == 50.0
    assert af.BATCH_SIZE == 7
