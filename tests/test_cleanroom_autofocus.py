"""Tests for cleanroom code/python_env/cleanroom_autofocus.py -- the 5-step
batch-scan autofocus TMPython entry point, plus its supporting module
(``cleanroom_focus_metrics.py``) and algorithm module (``peak_scan.py``) as
deployed inside ``python_env``.

``cleanroom_focus_metrics.py`` is exhaustively tested already at its
original location (``tests/test_autofocus_lab.py``); here it only gets a
light smoke test to confirm the copied-into-python_env version still
behaves, plus full coverage of ``peak_scan.py``'s batch-analysis logic and
``cleanroom_autofocus.py``'s orchestration: state persistence, all four
command handlers, and the fail-closed ``run()`` wrapper. The Tk dialog
subprocess is monkeypatched out everywhere (no display needed, no hardware
needed).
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
    """A dark disk on a light background, optionally blurred -- a cheap stand-in
    focus target so tests can drive the real scoring/orchestration code without
    needing a real camera BMP.

    Sized so the ROI radius (0.33 * size) is comfortably larger than
    ANNULUS_HALF_WIDTH_PX (45px default) -- with a too-small ROI the ring
    ends up spanning most of the disk's interior and background rather than
    just the edge, which (combined with 8-bit quantization at high blur)
    makes the score non-monotonic vs. blur. This mirrors the real captures'
    proportions (radius ~200px against the same 45px half-width) that were
    already validated against real camera images elsewhere.
    """

    yy, xx = np.mgrid[0:size, 0:size]
    dist = np.hypot(xx - size / 2, yy - size / 2)
    image = np.where(dist <= size * 0.33, 30.0, 220.0)
    if blur_sigma > 0:
        image = cv2.GaussianBlur(image, (0, 0), sigmaX=blur_sigma)
    cv2.imwrite(str(path), np.clip(image, 0, 255).astype(np.uint8))


def _default_roi(size: int = 600) -> dict:
    return {"center_x": size / 2, "center_y": size / 2, "radius": size * 0.33}


# ---------------------------------------------------------------------------
# Light smoke tests of the copied-in modules
# ---------------------------------------------------------------------------


def test_focus_metrics_module_present_and_behaves(tmp_path):
    path = tmp_path / "sharp.png"
    _write_disk_image(path, blur_sigma=0.0)
    gray = fm.read_grayscale_image(path)
    shape = fm.CircleShape(**{k: v for k, v in _default_roi().items()})
    score = fm.score_image_circle(gray, shape)
    assert score.laplacian_variance > 0.0
    assert score.tenengrad > 0.0


def test_focus_score_uses_tenengrad_not_laplacian_variance(monkeypatch):
    """The peak test compares scores across a batch, so every reading in a
    session must come from the same metric -- and that metric is Tenengrad."""

    assert af.FOCUS_METRIC_NAME == "tenengrad"
    captured = {}

    def fake_score(_gray, _shape, half_width):
        captured["half_width"] = half_width
        return fm.FocusScore(
            label="", roi=(0, 0, 1, 1), laplacian_variance=1.0, tenengrad=99.0
        )

    monkeypatch.setattr(
        af,
        "score_image_circle",
        fake_score,
    )
    shape = fm.CircleShape(**_default_roi())
    assert af.focus_score(np.zeros((4, 4)), shape, 23.0) == pytest.approx(99.0)
    assert captured["half_width"] == pytest.approx(23.0)


@pytest.mark.parametrize("half_width", [0.0, -1.0, float("nan"), 198.0, 1001.0])
def test_annulus_half_width_rejects_invalid_values(half_width):
    shape = fm.CircleShape(**_default_roi())
    with pytest.raises(ValueError):
        af.validated_annulus_half_width(half_width, shape)


def test_recorded_batch_scores_are_tenengrad(tmp_path, monkeypatch):
    """The same lock, but through the real command path -- proving the baseline
    and the batch points both go through focus_score()."""

    roi = _default_roi()
    monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": False, "roi": roi})
    monkeypatch.setattr(
        af,
        "score_image_circle",
        lambda *a, **k: fm.FocusScore(
            label="", roi=(0, 0, 1, 1), laplacian_variance=1.0, tenengrad=99.0
        ),
    )
    image_path = tmp_path / "frame.png"
    _write_disk_image(image_path)
    state_path = tmp_path / "state.json"
    params = {
        "schema_version": 2,
        "state_path": str(state_path),
        "image_path": str(image_path),
        "current_camera_y_um": -1000.0,
    }

    af.autofocus_start({**params, "command": "autofocus_start"})
    result = af.autofocus_record_step({**params, "command": "autofocus_record_step"})

    assert result["focus_score"] == pytest.approx(99.0)
    controller = af.deserialize_controller(
        json.loads(state_path.read_text(encoding="utf-8"))["controller"]
    )
    assert controller.origin.score == pytest.approx(99.0)
    assert controller.batch[0].score == pytest.approx(99.0)


# ---------------------------------------------------------------------------
# peak_scan.analyze_batch / PeakScanController -- pure logic
# ---------------------------------------------------------------------------


def _score(y: float, *, true_focus_y: float = -700.0) -> float:
    return 1000.0 - (y - true_focus_y) ** 2 * 0.0005


class TestPeakScanController:
    def test_next_target_um_before_any_step_uses_origin(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=10.0)
        assert controller.next_target_um() == pytest.approx(-500.0)

    def test_record_step_reports_batch_completion(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=10.0)
        results = []
        for _ in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            results.append(controller.record_step(z_um=target, score=1.0))
        assert results == [False, False, False, False, True]

    def test_finish_batch_before_full_raises(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=0.0, score=0.0)
        controller.record_step(z_um=500.0, score=1.0)
        with pytest.raises(RuntimeError):
            controller.finish_batch()

    def test_still_climbing_continues_same_direction_same_step(self):
        # Every point in the batch keeps improving on the last -- the peak
        # is further out in the same direction.
        controller = ps.PeakScanController(initial_step_um=100.0, initial_direction=1)
        controller.start(z_um=0.0, score=0.0)
        for i in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            controller.record_step(z_um=target, score=float(i + 1))
        analysis = controller.finish_batch()
        assert analysis.peak_found is False
        assert analysis.direction_hint == 1
        assert controller.direction == 1
        assert controller.step_um == pytest.approx(100.0)
        assert controller.origin.z_um == pytest.approx(500.0)  # last point

    def test_falling_from_origin_reverses_without_halving_step(self):
        # Every point is worse than the one before it, and worse than the
        # origin -- the peak is behind the batch's starting position.
        controller = ps.PeakScanController(initial_step_um=100.0, initial_direction=1)
        controller.start(z_um=0.0, score=1000.0)
        for i in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            controller.record_step(z_um=target, score=100.0 - i)
        analysis = controller.finish_batch()
        assert analysis.peak_found is False
        assert analysis.direction_hint == -1
        assert controller.direction == -1
        assert controller.step_um == pytest.approx(100.0)  # unchanged
        assert controller.origin.z_um == pytest.approx(0.0)  # back to origin

    def test_bracketed_peak_halves_step_and_restarts_before_peak(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-2000.0, score=_score(-2000.0))
        for _ in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            controller.record_step(z_um=target, score=_score(target))
        analysis = controller.finish_batch()
        assert analysis.peak_found is True
        assert analysis.peak_z_um == pytest.approx(-500.0)
        assert controller.step_um == pytest.approx(250.0)
        assert controller.direction == 1
        assert controller.origin.z_um == pytest.approx(-1000.0)  # point before the peak

    def test_overshoot_on_first_step_is_bracketed_against_origin_not_reversed(self):
        # Regression test: step size bigger than the distance from the
        # origin to the true peak means every batch point can be worse than
        # the last (monotonically decreasing) even though the origin itself
        # was NOT past the peak. Using the origin's own score as a 6th
        # reference point must catch this and treat it as a bracketed peak
        # between the origin and point 0, not a "reverse direction" case.
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=_score(-1000.0))
        for _ in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            controller.record_step(z_um=target, score=_score(target))
        analysis = controller.finish_batch()
        assert analysis.peak_found is True
        assert controller.direction == 1  # NOT reversed
        assert controller.step_um == pytest.approx(250.0)
        assert controller.origin.z_um == pytest.approx(-1000.0)  # stayed at the origin

    def test_repeated_batches_converge_close_to_true_peak(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=_score(-1000.0))
        for _ in range(8):
            if controller.step_um < 5.0:
                break
            for _ in range(ps.BATCH_SIZE):
                target = controller.next_target_um()
                controller.record_step(z_um=target, score=_score(target))
            controller.finish_batch()
        best = controller.best_point
        assert best is not None
        assert abs(best.z_um - (-700.0)) < 10.0

    def test_wrong_initial_direction_reverses_and_converges(self):
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=_score(-1000.0, true_focus_y=-2000.0))
        for _ in range(10):
            if controller.step_um < 5.0:
                break
            for _ in range(ps.BATCH_SIZE):
                target = controller.next_target_um()
                controller.record_step(z_um=target, score=_score(target, true_focus_y=-2000.0))
            controller.finish_batch()
        best = controller.best_point
        assert best is not None
        assert abs(best.z_um - (-2000.0)) < 20.0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def test_finite_float_rejects_non_finite():
    with pytest.raises(ValueError):
        af.finite_float(float("nan"), "x")
    with pytest.raises(ValueError):
        af.finite_float("not-a-number", "x")
    assert af.finite_float("3.5", "x") == pytest.approx(3.5)


def test_require_schema_rejects_mismatch():
    with pytest.raises(ValueError):
        af.require_schema({"schema_version": 1})
    af.require_schema({"schema_version": 2})  # no raise


def test_required_text_rejects_blank():
    with pytest.raises(ValueError):
        af.required_text({"image_path": "  "}, "image_path")
    assert af.required_text({"image_path": "x.bmp"}, "image_path") == "x.bmp"


# ---------------------------------------------------------------------------
# State persistence round-trip
# ---------------------------------------------------------------------------


def test_persist_and_load_autofocus_state_round_trips(tmp_path):
    state_path = tmp_path / "state.json"
    controller = ps.PeakScanController(initial_step_um=500.0)
    controller.start(z_um=-500.0, score=42.0)
    state = {
        "schema_version": af.SCHEMA_VERSION,
        "roi": {"kind": "circle", "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 10.0},
        "controller": af.serialize_controller(controller),
    }
    af.persist_autofocus_state(state, {"state_path": str(state_path)})

    assert state_path.is_file()
    loaded = af.load_autofocus_state({"state_path": str(state_path)})
    restored = af.deserialize_controller(loaded["controller"])
    assert restored.origin.z_um == pytest.approx(-500.0)
    assert restored.origin.score == pytest.approx(42.0)
    assert restored.started is True


def test_load_autofocus_state_raises_when_missing(tmp_path):
    with pytest.raises(RuntimeError):
        af.load_autofocus_state({"state_path": str(tmp_path / "does_not_exist.json")})


def test_load_autofocus_state_rejects_schema_mismatch(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"schema_version": 999, "roi": {}, "controller": {}}), encoding="utf-8")
    with pytest.raises(ValueError):
        af.load_autofocus_state({"state_path": str(path)})


def test_deserialize_controller_requires_origin():
    with pytest.raises(ValueError):
        af.deserialize_controller({"step_um": 100.0, "direction": 1, "origin": None})


def test_serialize_deserialize_controller_preserves_direction_and_step():
    controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
    controller.start(z_um=-1000.0, score=_score(-1000.0))
    for _ in range(ps.BATCH_SIZE):
        target = controller.next_target_um()
        controller.record_step(z_um=target, score=_score(target))
    controller.finish_batch()
    data = af.serialize_controller(controller)
    restored = af.deserialize_controller(data)
    assert restored.direction == controller.direction
    assert restored.step_um == pytest.approx(controller.step_um)
    assert restored.origin.z_um == pytest.approx(controller.origin.z_um)


# ---------------------------------------------------------------------------
# autofocus_start
# ---------------------------------------------------------------------------


class TestAutofocusStart:
    def test_cancelled_dialog_returns_cancelled_action_and_writes_no_state(self, tmp_path, monkeypatch):
        monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": True})
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path)
        state_path = tmp_path / "state.json"

        result = af.autofocus_start({
            "schema_version": 2,
            "command": "autofocus_start",
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": -1000.0,
        })

        assert result["ok"] is True
        assert result["action"] == "cancelled"
        assert not state_path.exists()

    def test_drawn_roi_starts_session_and_persists_state(self, tmp_path, monkeypatch):
        roi = _default_roi()
        monkeypatch.setattr(
            af,
            "open_autofocus_dialog",
            lambda *a, **k: {
                "cancelled": False,
                "roi": roi,
                "annulus_half_width_px": 23.0,
            },
        )
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path)
        state_path = tmp_path / "state.json"

        result = af.autofocus_start({
            "schema_version": 2,
            "command": "autofocus_start",
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": -1000.0,
        })

        assert result["ok"] is True
        assert result["action"] == "loop"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        assert state["roi"]["kind"] == "circle"
        assert state["annulus_half_width_px"] == pytest.approx(23.0)
        controller = af.deserialize_controller(state["controller"])
        assert controller.origin.z_um == pytest.approx(-1000.0)
        assert controller.origin.score > 0.0
        assert controller.step_um == pytest.approx(af.INITIAL_STEP_UM)


# ---------------------------------------------------------------------------
# autofocus_next_target
# ---------------------------------------------------------------------------


class TestAutofocusNextTarget:
    def _seed_state(self, tmp_path, *, step_um: float = 500.0, direction: int = 1) -> Path:
        state_path = tmp_path / "state.json"
        controller = ps.PeakScanController(initial_step_um=step_um, initial_direction=direction)
        controller.start(z_um=-1000.0, score=10.0)
        state = {
            "schema_version": af.SCHEMA_VERSION,
            "roi": {"kind": "circle", "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 10.0},
            "controller": af.serialize_controller(controller),
        }
        af.persist_autofocus_state(state, {"state_path": str(state_path)})
        return state_path

    def test_returns_move_with_correct_absolute_target(self, tmp_path):
        state_path = self._seed_state(tmp_path)
        result = af.autofocus_next_target({"schema_version": 2, "state_path": str(state_path)})
        assert result["action"] == "move"
        assert result["target_camera_y_um"] == pytest.approx(-500.0)  # -1000 + (+1 * 500)

    def test_never_returns_session_complete_no_cap(self, tmp_path):
        # There is deliberately no travel/step-count cap any more.
        state_path = self._seed_state(tmp_path)
        for _ in range(50):
            result = af.autofocus_next_target({"schema_version": 2, "state_path": str(state_path)})
            assert result["action"] == "move"


# ---------------------------------------------------------------------------
# autofocus_record_step
# ---------------------------------------------------------------------------


class TestAutofocusRecordStep:
    def _seed_state(self, tmp_path, roi: dict, *, batch_points: int = 0) -> Path:
        state_path = tmp_path / "state.json"
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-1000.0, score=0.0)
        for i in range(batch_points):
            controller.record_step(z_um=-1000.0 + 500.0 * (i + 1), score=float(i))
        state = {
            "schema_version": af.SCHEMA_VERSION,
            "roi": fm.circle_shape_to_dict(fm.CircleShape(**roi)),
            "controller": af.serialize_controller(controller),
        }
        af.persist_autofocus_state(state, {"state_path": str(state_path)})
        return state_path

    def test_partial_batch_returns_continue_batch(self, tmp_path):
        roi = _default_roi()
        state_path = self._seed_state(tmp_path, roi, batch_points=0)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        result = af.autofocus_record_step({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": -500.0,
        })
        assert result["action"] == "continue_batch"
        assert result["focus_score"] > 0.0
        state = json.loads(state_path.read_text(encoding="utf-8"))
        controller = af.deserialize_controller(state["controller"])
        assert len(controller.batch) == 1

    def test_final_batch_point_returns_batch_ready(self, tmp_path):
        roi = _default_roi()
        state_path = self._seed_state(tmp_path, roi, batch_points=ps.BATCH_SIZE - 1)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        result = af.autofocus_record_step({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
            "current_camera_y_um": 1000.0,
        })
        assert result["action"] == "batch_ready"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        controller = af.deserialize_controller(state["controller"])
        assert len(controller.batch) == ps.BATCH_SIZE


# ---------------------------------------------------------------------------
# autofocus_batch_review
# ---------------------------------------------------------------------------


class TestAutofocusBatchReview:
    def _seed_full_batch_state(self, tmp_path, roi: dict, *, true_focus_y: float = -700.0) -> Path:
        state_path = tmp_path / "state.json"
        controller = ps.PeakScanController(initial_step_um=500.0, initial_direction=1)
        controller.start(z_um=-2000.0, score=_score(-2000.0, true_focus_y=true_focus_y))
        for _ in range(ps.BATCH_SIZE):
            target = controller.next_target_um()
            controller.record_step(z_um=target, score=_score(target, true_focus_y=true_focus_y))
        state = {
            "schema_version": af.SCHEMA_VERSION,
            "roi": fm.circle_shape_to_dict(fm.CircleShape(**roi)),
            "controller": af.serialize_controller(controller),
        }
        af.persist_autofocus_state(state, {"state_path": str(state_path)})
        return state_path

    def test_continue_decision_returns_continue_and_updates_state(self, tmp_path, monkeypatch):
        roi = _default_roi()
        state_path = self._seed_full_batch_state(tmp_path, roi)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        captured = {}

        def fake_dialog(*a, **k):
            captured.update(k)
            return {"cancelled": False, "decision": "step"}

        monkeypatch.setattr(af, "open_autofocus_dialog", fake_dialog)

        result = af.autofocus_batch_review({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
        })

        assert result["action"] == "continue"
        assert captured["peak_found"] is True  # this batch does bracket the peak
        assert captured["annulus_half_width_px"] == pytest.approx(af.ANNULUS_HALF_WIDTH_PX)
        state = json.loads(state_path.read_text(encoding="utf-8"))
        controller = af.deserialize_controller(state["controller"])
        assert controller.step_um == pytest.approx(250.0)  # halved
        assert len(controller.batch) == 0  # cleared for the next batch

    def test_focused_decision_returns_session_complete(self, tmp_path, monkeypatch):
        roi = _default_roi()
        state_path = self._seed_full_batch_state(tmp_path, roi)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": False, "decision": "focused"})

        result = af.autofocus_batch_review({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
        })
        assert result["action"] == "session_complete"

    def test_cancelled_dialog_is_treated_like_focused(self, tmp_path, monkeypatch):
        roi = _default_roi()
        state_path = self._seed_full_batch_state(tmp_path, roi)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        monkeypatch.setattr(af, "open_autofocus_dialog", lambda *a, **k: {"cancelled": True})

        result = af.autofocus_batch_review({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
        })
        assert result["action"] == "session_complete"

    def test_searching_batch_reports_peak_found_false_to_dialog(self, tmp_path, monkeypatch):
        # True focus far outside this batch's reach -- still climbing, no bracket yet.
        roi = _default_roi()
        state_path = self._seed_full_batch_state(tmp_path, roi, true_focus_y=-1_000_000.0)
        image_path = tmp_path / "frame.png"
        _write_disk_image(image_path, blur_sigma=0.0)

        captured = {}

        def fake_dialog(*a, **k):
            captured.update(k)
            return {"cancelled": False, "decision": "step"}

        monkeypatch.setattr(af, "open_autofocus_dialog", fake_dialog)

        result = af.autofocus_batch_review({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(image_path),
        })
        assert result["action"] == "continue"
        assert captured["peak_found"] is False


# ---------------------------------------------------------------------------
# CleanroomAutofocusStep.run() dispatch + fail-closed wrapper
# ---------------------------------------------------------------------------


class TestRunDispatch:
    def test_unsupported_command_is_fail_closed_not_raised(self):
        step = af.CleanroomAutofocusStep()
        result = step.run({"schema_version": 2, "command": "not_a_real_command"})
        assert result["ok"] is False
        assert "unsupported command" in result["status"]

    def test_wrong_schema_version_is_fail_closed(self):
        step = af.CleanroomAutofocusStep()
        result = step.run({"schema_version": 1, "command": "autofocus_start"})
        assert result["ok"] is False

    def test_missing_state_for_next_target_is_fail_closed(self, tmp_path):
        step = af.CleanroomAutofocusStep()
        result = step.run({
            "schema_version": 2,
            "command": "autofocus_next_target",
            "state_path": str(tmp_path / "missing.json"),
        })
        assert result["ok"] is False
        assert result["action"] == "autofocus_failed"

    def test_run_dispatches_successfully_to_next_target(self, tmp_path):
        state_path = tmp_path / "state.json"
        controller = ps.PeakScanController(initial_step_um=500.0)
        controller.start(z_um=-500.0, score=1.0)
        state = {
            "schema_version": af.SCHEMA_VERSION,
            "roi": {"kind": "circle", "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 10.0},
            "controller": af.serialize_controller(controller),
        }
        af.persist_autofocus_state(state, {"state_path": str(state_path)})

        step = af.CleanroomAutofocusStep()
        result = step.run({"schema_version": 2, "command": "autofocus_next_target", "state_path": str(state_path)})
        assert result["ok"] is True
        assert result["action"] == "move"


# ---------------------------------------------------------------------------
# End-to-end: start -> several (next_target, record_step x5, batch_review) rounds
# ---------------------------------------------------------------------------


def test_end_to_end_session_converges_and_can_be_stopped(tmp_path, monkeypatch):
    """Drives the real command handlers through several batches against a
    synthetic focus target, exactly like the guarded xseq's loop would,
    with the dialog subprocess replaced by a scripted operator."""

    roi = _default_roi()
    state_path = tmp_path / "state.json"

    true_focus_y = -700.0
    frame_path = tmp_path / "frame.png"

    def grab_at(y_um: float) -> None:
        sigma = min(4.0, abs(y_um - true_focus_y) * 0.004)
        _write_disk_image(frame_path, blur_sigma=sigma)

    decisions = iter(["step"] * 5 + ["focused"])
    monkeypatch.setattr(
        af, "open_autofocus_dialog",
        lambda image_path, *, roi, score, verdict, peak_found, annulus_half_width_px: (
            {
                "cancelled": False,
                "roi": _default_roi(),
                "annulus_half_width_px": annulus_half_width_px,
            } if roi is None
            else {"cancelled": False, "decision": next(decisions)}
        ),
    )

    grab_at(-1000.0)
    start_result = af.autofocus_start({
        "schema_version": 2,
        "state_path": str(state_path),
        "image_path": str(frame_path),
        "current_camera_y_um": -1000.0,
    })
    assert start_result["action"] == "loop"

    action = "loop"
    batches = 0
    while action != "session_complete" and batches < 10:
        for _ in range(ps.BATCH_SIZE):
            next_result = af.autofocus_next_target({"schema_version": 2, "state_path": str(state_path)})
            assert next_result["action"] == "move"
            target_y = next_result["target_camera_y_um"]
            grab_at(target_y)
            record_result = af.autofocus_record_step({
                "schema_version": 2,
                "state_path": str(state_path),
                "image_path": str(frame_path),
                "current_camera_y_um": target_y,
            })
            assert record_result["action"] in ("continue_batch", "batch_ready")
        review_result = af.autofocus_batch_review({
            "schema_version": 2,
            "state_path": str(state_path),
            "image_path": str(frame_path),
        })
        action = review_result["action"]
        batches += 1

    assert action == "session_complete"
    assert batches > 0
    final_state = json.loads(state_path.read_text(encoding="utf-8"))
    controller = af.deserialize_controller(final_state["controller"])
    best = controller.best_point
    assert best is not None
    # The search should have moved the position meaningfully closer to focus.
    assert abs(best.z_um - true_focus_y) < abs(-1000.0 - true_focus_y)
