"""Tests for migration_v10's review-mode UI on VisionRoleSetter.

This replaces the old 6400-line VisionRecognitionLab as the backing
implementation of open_v10_vision_review_ui() / the real operator review flow,
per the user's request to reuse the setter's zoom/hand-drawn interaction
model. Covers: showing prior session shapes unconfirmed, confirming a role, submit,
cancel, and the coarse "assume aligned" skip - driven directly through the
setter's own methods (no real mouse events), same pattern as the existing
vision_role_setter tests.
"""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
import tkinter as tk

from migrations.migration_v10.tools import vision_role_setter as setter_module
from migrations.migration_v10.tools.vision_role_setter import (
    VisionRoleSetter,
    run_v10_vision_review_session,
)

ROOT = Path(__file__).resolve().parents[1]
IMAGE_2_1_1 = ROOT / "migrations" / "migration_v10" / "standard_positions_v10" / "newhead" / "2.1.1.PNG"


@pytest.fixture(autouse=True)
def _no_real_dialogs(monkeypatch):
    mocks = {
        "showerror": MagicMock(return_value="ok"),
        "showwarning": MagicMock(return_value="ok"),
        "showinfo": MagicMock(return_value="ok"),
        "askyesno": MagicMock(return_value=True),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(setter_module.messagebox, name, mock)
    return mocks


def _make_review_setter_or_skip(**kwargs) -> VisionRoleSetter:
    if not IMAGE_2_1_1.is_file():
        pytest.skip(f"real test image not found: {IMAGE_2_1_1}")
    try:
        app = VisionRoleSetter(review_mode=True, image_path=IMAGE_2_1_1, capture_id="2.1.1", **kwargs)
        app.withdraw()
        return app
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")


def test_review_mode_loads_the_real_capture_image_directly():
    app = _make_review_setter_or_skip()
    try:
        assert app._capture_id == "2.1.1"
        assert app._source_gray_image is not None
        assert app._reviewed_roles == {}
        assert app._selected_detected_index is None
        assert app.role_combobox.current() == -1
        assert app.review_status_var.get().startswith("roles confirmed: 0 / 8")
    finally:
        app.destroy()


def test_review_mode_disables_the_capture_picker():
    app = _make_review_setter_or_skip()
    try:
        assert str(app.capture_combobox["state"]) == "disabled"
    finally:
        app.destroy()


def test_review_mode_starts_with_prior_shapes_unconfirmed():
    initial_session = {
        "selected_recognition": {
            "roi_1": [
                {
                    "shape_kind": "circle",
                    "feature_role": "ball_1_gross_ball",
                    "selection_index": 1,
                    "source": "skimage_hough_sized",
                    "roi": {"kind": "circle", "x1": 100.0, "y1": 100.0, "x2": 300.0, "y2": 300.0},
                    "shape": {"x": 200.0, "y": 200.0, "radius": 40.0, "score": 5.0, "label": "prior"},
                }
            ]
        }
    }
    app = _make_review_setter_or_skip(initial_session=initial_session)
    try:
        assert app._reviewed_roles == {}
        assert app._selected_detected_index is None
        assert app.role_combobox.current() == -1
        assert app.review_status_var.get().startswith("roles confirmed: 0 / 8")
        assert len(app._detected_items) == 1
        kind, shape = app._detected_items[0]
        assert kind == "circle"
        assert shape.x == pytest.approx(200.0)
    finally:
        app.destroy()


def test_confirm_role_records_the_selected_detection():
    app = _make_review_setter_or_skip()
    try:
        app._hand_items = [
            ("circle", setter_module.VisionCircle(x=150.0, y=160.0, radius=30.0, score=9.0, label="hand"),
             setter_module.VisionROI(kind="circle", x1=100.0, y1=100.0, x2=200.0, y2=200.0)),
        ]
        app._rebuild_detected_items()
        app._selected_detected_index = 0
        app._rebuild_role_options(filter_shape_kind="circle")
        role_index = next(
            index for index, (role, _label) in enumerate(app._role_options) if role == "ball_1_gross_ball"
        )
        app.role_combobox.current(role_index)
        app._on_confirm_role()
        assert "ball_1_gross_ball" in app._reviewed_roles
        assert app._reviewed_roles["ball_1_gross_ball"]["shape"].x == pytest.approx(150.0)
    finally:
        app.destroy()


def test_submit_review_produces_a_vision_session_payload_with_selected_recognition():
    app = _make_review_setter_or_skip()
    try:
        app._reviewed_roles = {
            "ball_1_gross_ball": {
                "shape_kind": "circle",
                "shape": setter_module.VisionCircle(x=150.0, y=160.0, radius=30.0, score=9.0, label="hand"),
                "roi": setter_module.VisionROI(kind="circle", x1=100.0, y1=100.0, x2=200.0, y2=200.0),
                "source": "hand_drawn",
            }
        }
        app._on_submit_review()
        payload = app._review_result
        assert payload["ok"] is True
        assert payload["capture_id"] == "2.1.1"
        items = payload["selected_recognition"]["roi_1"]
        assert any(item["feature_role"] == "ball_1_gross_ball" for item in items)
    finally:
        app.destroy()


def test_cancel_review_produces_a_not_ok_cancelled_payload():
    app = _make_review_setter_or_skip()
    try:
        app._on_cancel_review()
        payload = app._review_result
        assert payload["ok"] is False
        assert payload["action"] == "vision_lab_cancelled"
    finally:
        app.destroy()


def test_skip_coarse_is_only_available_for_coarse_top_captures():
    app = _make_review_setter_or_skip()
    try:
        app._on_skip_coarse()
        payload = app._review_result
        assert payload["ok"] is True
        assert payload["skip_assume_aligned"] is True
    finally:
        app.destroy()


def test_skip_coarse_button_disabled_for_non_coarse_capture(tmp_path, monkeypatch):
    image_2_4_1 = ROOT / "migrations" / "migration_v10" / "standard_positions_v10" / "newhead" / "2.4.1.PNG"
    if not image_2_4_1.is_file():
        pytest.skip(f"real test image not found: {image_2_4_1}")
    try:
        app = VisionRoleSetter(review_mode=True, image_path=image_2_4_1, capture_id="2.4.1")
        app.withdraw()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    try:
        assert "disabled" in app.skip_coarse_button.state()
    finally:
        app.destroy()


def test_run_v10_vision_review_session_matches_lab_session_contract(monkeypatch):
    """Drives the whole public entry point end-to-end without a real mainloop,
    by monkeypatching mainloop() to immediately submit a canned review."""

    if not IMAGE_2_1_1.is_file():
        pytest.skip(f"real test image not found: {IMAGE_2_1_1}")

    def fake_mainloop(self):
        self._reviewed_roles = {
            "ball_1_gross_ball": {
                "shape_kind": "circle",
                "shape": setter_module.VisionCircle(x=10.0, y=10.0, radius=5.0, score=1.0, label="x"),
                "roi": setter_module.VisionROI(kind="circle", x1=0.0, y1=0.0, x2=20.0, y2=20.0),
                "source": "test",
            }
        }
        self._on_submit_review()

    monkeypatch.setattr(setter_module.VisionRoleSetter, "mainloop", fake_mainloop)
    try:
        result = run_v10_vision_review_session(IMAGE_2_1_1, capture_id="2.1.1")
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    assert result["ok"] is True
    assert result["capture_id"] == "2.1.1"
    assert "ball_1_gross_ball" in {
        item["feature_role"] for item in result["selected_recognition"]["roi_1"]
    }
