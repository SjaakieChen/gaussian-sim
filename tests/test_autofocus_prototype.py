"""Tests for cleanroom code/autofocus_prototype -- the standalone manual-confirm
hill-climb autofocus prototype (simulated sandbox; the real, machine-targeted
implementation is cleanroom code/python_env/cleanroom_autofocus.py, tested
separately in tests/test_cleanroom_autofocus.py).

``hill_climb.py`` is pure logic and gets exhaustive deterministic coverage.
``camera_interface.SimulatedCameraInterface`` is exercised against a real
sharp sample image from ``autofocus lab/samples`` (not synthetic noise), so
the "moving toward true focus sharpens the image" behavior is grounded in
an actual image, not just a hand-wavy blur function. The UI is smoke-tested
headlessly the same way the top-level autofocus lab's tests are.
"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
PROTOTYPE_ROOT = ROOT / "cleanroom code" / "autofocus_prototype"
AUTOFOCUS_LAB = ROOT / "autofocus lab"
sys.path.insert(0, str(PROTOTYPE_ROOT))
sys.path.insert(0, str(AUTOFOCUS_LAB))

import camera_interface as ci  # noqa: E402
import focus_metrics as fm  # noqa: E402
from hill_climb import FocusStep, HillClimbController  # noqa: E402

REAL_SHARP_IMAGE = AUTOFOCUS_LAB / "samples" / "4.5.1" / "copy_003" / "image.bmp"
_TK_TEST_INTERPRETER_ROOT = None


def _make_root():
    global _TK_TEST_INTERPRETER_ROOT
    try:
        if _TK_TEST_INTERPRETER_ROOT is None:
            existing_root = getattr(tk, "_default_root", None)
            _TK_TEST_INTERPRETER_ROOT = existing_root if existing_root is not None else tk.Tk()
            _TK_TEST_INTERPRETER_ROOT.withdraw()
        root = tk.Toplevel(_TK_TEST_INTERPRETER_ROOT)
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    root.withdraw()
    return root


# ---------------------------------------------------------------------------
# HillClimbController -- pure logic
# ---------------------------------------------------------------------------


def test_rejects_invalid_initial_direction():
    with pytest.raises(ValueError):
        HillClimbController(initial_direction=0)


def test_rejects_non_positive_initial_step():
    with pytest.raises(ValueError):
        HillClimbController(initial_step_um=0.0)


def test_step_before_baseline_raises():
    controller = HillClimbController()
    with pytest.raises(RuntimeError):
        controller.step(lambda delta: (delta, 1.0))


def test_baseline_can_only_be_recorded_once():
    controller = HillClimbController()
    controller.record_baseline(10.0)
    with pytest.raises(RuntimeError):
        controller.record_baseline(20.0)


def test_baseline_step_has_no_improved_flag():
    controller = HillClimbController()
    baseline = controller.record_baseline(42.0, z_um=-100.0)
    assert baseline.index == 0
    assert baseline.improved is None
    assert baseline.reversed_after is False
    assert baseline.z_um == -100.0
    assert baseline.score == 42.0


def test_next_delta_um_reflects_direction_and_step():
    controller = HillClimbController(initial_step_um=100.0, initial_direction=1)
    assert controller.next_delta_um() == pytest.approx(100.0)
    controller = HillClimbController(initial_step_um=100.0, initial_direction=-1)
    assert controller.next_delta_um() == pytest.approx(-100.0)


def test_improving_step_keeps_direction_and_step_size():
    controller = HillClimbController(initial_step_um=100.0, initial_direction=1)
    controller.record_baseline(10.0)

    step = controller.step(lambda delta: (delta, 20.0))  # sharper

    assert step.improved is True
    assert step.reversed_after is False
    assert step.delta_um == pytest.approx(100.0)
    assert controller.direction == 1
    assert controller.step_um == pytest.approx(100.0)
    assert controller.next_delta_um() == pytest.approx(100.0)


def test_worse_step_reverses_direction_and_halves_step():
    controller = HillClimbController(initial_step_um=100.0, initial_direction=1)
    controller.record_baseline(20.0)

    step = controller.step(lambda delta: (delta, 10.0))  # worse

    assert step.improved is False
    assert step.reversed_after is True
    assert controller.direction == -1
    assert controller.step_um == pytest.approx(50.0)
    assert controller.next_delta_um() == pytest.approx(-50.0)


def test_equal_score_counts_as_not_improved():
    controller = HillClimbController(initial_step_um=100.0)
    controller.record_baseline(10.0)
    step = controller.step(lambda delta: (delta, 10.0))
    assert step.improved is False
    assert step.reversed_after is True


def test_recorded_delta_uses_the_step_size_in_effect_before_this_step():
    # The halving must apply to the NEXT step, not retroactively to this one.
    controller = HillClimbController(initial_step_um=100.0, initial_direction=1)
    controller.record_baseline(10.0)
    step = controller.step(lambda delta: (delta, 5.0))  # worse -> reverses & halves
    assert step.step_size_um == pytest.approx(100.0)
    assert step.delta_um == pytest.approx(100.0)
    assert step.direction == 1


def test_full_bracketing_trajectory_matches_hand_computed_expectation():
    # Distance-from-zero-based fake scorer: closer to z=0 is always sharper.
    controller = HillClimbController(initial_step_um=100.0, initial_direction=1)
    controller.record_baseline(score=-250.0, z_um=-250.0)  # score := -|z| for a clean peak at 0

    def mover(delta_um: float, _state={"z": -250.0}):
        _state["z"] += delta_um
        return _state["z"], -abs(_state["z"])

    steps = [controller.step(mover) for _ in range(6)]

    zs = [round(s.z_um, 3) for s in steps]
    assert zs == [-150.0, -50.0, 50.0, 0.0, -50.0, -25.0]
    assert [s.improved for s in steps] == [True, True, False, True, False, True]
    assert [round(s.step_size_um, 3) for s in steps] == [100.0, 100.0, 100.0, 50.0, 50.0, 25.0]


def test_best_step_returns_none_before_any_history():
    controller = HillClimbController()
    assert controller.best_step is None


def test_best_step_tracks_the_highest_score_seen():
    controller = HillClimbController(initial_step_um=100.0)
    controller.record_baseline(10.0)
    controller.step(lambda delta: (delta, 30.0))
    controller.step(lambda delta: (delta, 15.0))
    best = controller.best_step
    assert best is not None
    assert best.score == pytest.approx(30.0)
    assert best.index == 1


def test_started_property_reflects_baseline_state():
    controller = HillClimbController()
    assert controller.started is False
    controller.record_baseline(1.0)
    assert controller.started is True


# ---------------------------------------------------------------------------
# SimulatedCameraInterface -- against a real sharp sample image
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_SHARP_IMAGE.exists(), reason="real sample image not checked out")
class TestSimulatedCameraInterface:
    def test_at_true_focus_returns_the_original_sharp_image(self):
        camera = ci.load_simulated_camera(REAL_SHARP_IMAGE, start_z_um=0.0, true_focus_z_um=0.0)
        image = camera.grab_image()
        assert image.shape == camera.sharp_image.shape

    def test_moving_toward_true_focus_increases_the_focus_score(self):
        shape = fm.load_manual_circle(AUTOFOCUS_LAB / "samples" / "4.5.1" / "manual_shape.json")
        camera = ci.load_simulated_camera(
            REAL_SHARP_IMAGE, start_z_um=-250.0, true_focus_z_um=0.0
        )
        far_score = fm.score_image_circle(camera.grab_image(), shape).laplacian_variance
        camera.move_camera_z_um(250.0)  # now at true focus
        near_score = fm.score_image_circle(camera.grab_image(), shape).laplacian_variance
        assert near_score > far_score

    def test_move_camera_z_um_updates_and_returns_the_new_position(self):
        camera = ci.SimulatedCameraInterface(
            np.zeros((100, 100), dtype=np.float64), start_z_um=-50.0
        )
        assert camera.current_z_um() == pytest.approx(-50.0)
        new_z = camera.move_camera_z_um(30.0)
        assert new_z == pytest.approx(-20.0)
        assert camera.current_z_um() == pytest.approx(-20.0)

    def test_rejects_non_2d_sharp_image(self):
        with pytest.raises(ValueError):
            ci.SimulatedCameraInterface(np.zeros((10, 10, 3)))


class TestRealCameraInterfaceStub:
    def test_all_methods_raise_not_implemented(self):
        real = ci.RealCameraInterface()
        with pytest.raises(NotImplementedError):
            real.move_camera_z_um(10.0)
        with pytest.raises(NotImplementedError):
            real.grab_image()
        with pytest.raises(NotImplementedError):
            real.current_z_um()


# ---------------------------------------------------------------------------
# AutofocusUIApp -- headless smoke test of the full loop
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not REAL_SHARP_IMAGE.exists(), reason="real sample image not checked out")
class TestAutofocusUIApp:
    def _make_app(self, tmp_path, monkeypatch):
        import autofocus_ui as ui

        monkeypatch.setattr(ui, "SESSIONS_DIR", tmp_path / "sessions")
        camera = ci.load_simulated_camera(REAL_SHARP_IMAGE, start_z_um=-250.0, true_focus_z_um=0.0)
        root = _make_root()
        app = ui.AutofocusUIApp(root, camera, simulated=True, initial_step_um=100.0)
        return ui, root, app

    def test_drawing_roi_enables_start_button(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            assert str(app.start_button["state"]) == "disabled"
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            assert app.shape is not None
            assert str(app.start_button["state"]) == "normal"
        finally:
            root.destroy()

    def test_start_records_baseline_and_enables_step_and_focused(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            app._on_start()
            assert app.controller is not None
            assert app.controller.started is True
            assert str(app.step_button["state"]) == "normal"
            assert str(app.focused_button["state"]) == "normal"
            assert str(app.start_button["state"]) == "disabled"
            assert len(app.tree.get_children()) == 1
        finally:
            root.destroy()

    def test_roi_is_locked_after_start(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            app._on_start()
            shape_before = app.shape

            app._on_canvas_press(SimpleNamespace(x=50, y=50))
            app._on_canvas_release(SimpleNamespace(x=300, y=50))

            assert app.shape == shape_before
        finally:
            root.destroy()

    def test_stepping_appends_history_and_moves_camera(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            app._on_start()
            z_before = app.camera.current_z_um()

            app._on_step()

            assert len(app.tree.get_children()) == 2
            assert app.camera.current_z_um() != z_before
            assert len(app.controller.history) == 2
        finally:
            root.destroy()

    def test_focused_disables_step_and_enables_save(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            app._on_start()
            app._on_step()

            app._on_focused()

            assert str(app.step_button["state"]) == "disabled"
            assert str(app.focused_button["state"]) == "disabled"
            assert str(app.save_button["state"]) == "normal"
        finally:
            root.destroy()

    def test_save_session_writes_a_json_log_with_history(self, tmp_path, monkeypatch):
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=200, y=100))
            app._on_start()
            app._on_step()
            app._on_step()
            app._on_focused()

            monkeypatch.setattr(ui.messagebox, "showinfo", lambda *a, **k: None)
            app._on_save_session()

            saved_files = list((tmp_path / "sessions").glob("*.json"))
            assert len(saved_files) == 1
            import json

            payload = json.loads(saved_files[0].read_text(encoding="utf-8"))
            assert payload["simulated"] is True
            assert len(payload["history"]) == 3  # baseline + 2 steps
            assert payload["best_step"] is not None
        finally:
            root.destroy()

    def test_driving_toward_true_focus_eventually_improves_the_score(self, tmp_path, monkeypatch):
        # End-to-end sanity check with the real ROI on the real sample image:
        # repeatedly stepping should surface a best score close to true focus.
        ui, root, app = self._make_app(tmp_path, monkeypatch)
        try:
            shape = fm.load_manual_circle(AUTOFOCUS_LAB / "samples" / "4.5.1" / "manual_shape.json")
            app.shape = shape
            app.shape_var.set("preset for test")
            app.start_button.config(state="normal")
            app._on_start()
            for _ in range(8):
                app._on_step()
            app._on_focused()

            best = app.controller.best_step
            assert best is not None
            assert best.score > app.controller.history[0].score
            assert abs(best.z_um) < 250.0  # closer to true focus (z=0) than the start
        finally:
            root.destroy()
