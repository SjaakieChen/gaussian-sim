import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python_env"))
import cleanroom_autofocus
from cleanroom_review_ui import CleanroomReviewApp


def app_stub(tmp_path):
    app = object.__new__(CleanroomReviewApp)
    app.image_size = (200, 150)
    app.image_path = tmp_path / "frame.bmp"
    app.image_path.write_bytes(b"same-frame")
    app.capture_id = "4.1.4B"
    app.confirmed = {}
    app.required_roles = []
    app.rb_detection = None
    app.clear_next_position_preview = lambda: None
    app.update_status = lambda: None
    app.redraw_overlays = lambda: None
    app.destroy = lambda: None
    return app


def test_inline_rectangle_reversed_clipped_and_independent_of_roles(tmp_path):
    app = app_stub(tmp_path)
    app.set_drawn_focus_roi((220, 130), (20, -10))
    seed, source = app.autofocus_seed()
    assert seed == {"kind": "rectangle", "x1": 20, "y1": 0, "x2": 200, "y2": 130}
    assert source == "operator_drawn_rectangle"
    app.set_drawn_focus_roi((10, 10), (11, 70))
    assert app.autofocus_seed()[0] == seed


def test_required_autofocus_submits_inline_box_without_popup(tmp_path, monkeypatch):
    app = app_stub(tmp_path)
    app.autofocus_setup_only = True
    app.set_drawn_focus_roi((20, 30), (80, 100))
    monkeypatch.setattr(cleanroom_autofocus, "run_autofocus_dialog_ui", lambda *a, **k: (_ for _ in ()).throw(AssertionError("popup")))
    app.autofocus_and_retake()
    assert app.result["action"] == "autofocus_requested"
    assert app.result["roi"] == app.drawn_focus_roi
    assert app.result["memory_updated"] is False


def test_optional_popup_cancel_preserves_review_and_accept_returns_drawn_box(tmp_path, monkeypatch):
    app = app_stub(tmp_path)
    app.result = {"pending": True}
    app.autofocus_setup_only = False
    calls = []
    def dialog(*args, **kwargs):
        calls.append(kwargs)
        return {"cancelled": True}
    monkeypatch.setattr(cleanroom_autofocus, "run_autofocus_dialog_ui", dialog)
    app.autofocus_and_retake()
    assert app.result == {"pending": True}
    assert calls[0]["parent"] is app and calls[0]["roi"] is None
    roi = {"kind": "rectangle", "x1": 20, "y1": 30, "x2": 80, "y2": 100}
    monkeypatch.setattr(cleanroom_autofocus, "run_autofocus_dialog_ui", lambda *a, **k: {"cancelled": False, "roi": roi})
    app.autofocus_and_retake()
    assert app.result["roi"] == roi
    assert app.result["roi_source"] == "operator_drawn_rectangle"


def test_inline_preview_is_closed_rectangle_even_for_line_role(tmp_path):
    app = app_stub(tmp_path)
    app.autofocus_setup_only = True
    app.preview_items = []
    app.clear_preview_items = lambda: app.preview_items.clear()
    app.canvas_to_image = lambda x, y: (x / 2, y / 2)
    app.image_to_canvas = lambda x, y: (x * 2, y * 2)
    drawn = []
    app.canvas = SimpleNamespace(canvasx=lambda x: x, canvasy=lambda y: y,
        create_rectangle=lambda *args, **kwargs: drawn.append(args) or 1,
        coords=lambda *args: drawn.append(args))
    app.on_press(SimpleNamespace(x=20, y=40))
    app.on_drag(SimpleNamespace(x=100, y=120))
    app.on_release(SimpleNamespace(x=100, y=120))
    assert drawn == [(20, 40, 20, 40), (1, 20, 40, 100, 120)]
    assert app.drawn_focus_roi == {"kind": "rectangle", "x1": 10, "y1": 20, "x2": 50, "y2": 60}
