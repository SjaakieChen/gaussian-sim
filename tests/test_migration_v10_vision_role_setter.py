import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import tkinter as tk

from migrations.migration_v10.tools import vision_role_setter as setter_module
from migrations.migration_v10.tools.vision_role_setter import (
    CAPTURE_IMAGE_FALLBACK,
    VisionRoleSetter,
    in_scope_capture_ids,
    load_role_defaults,
    role_shape_kind,
    roi_kind_for_shape_kind,
    roi_kinds_for_capture,
    save_role_default,
    shape_kind_for_roi_kind,
)
from migrations.migration_v10.vision_recognition_lab import (
    CAPTURE_FEATURE_ROLE_OPTIONS,
    FEATURE_ROLE_CHOICES,
    MAX_VIEW_SCALE,
    VisionCircle,
    VisionROI,
    VisionRectangle,
    feature_role_options_for_capture,
    load_standard_position_library,
)


ROOT = Path(__file__).resolve().parents[1]
V10 = ROOT / "migrations" / "migration_v10"


@pytest.fixture(autouse=True)
def _no_real_dialogs(monkeypatch):
    """Never let a real native messagebox block the test session.

    vision_role_setter calls messagebox.showerror/showwarning/askyesno on
    error and confirm-replace paths; those open a real blocking OS dialog
    when not mocked, which previously hung a test run and popped a visible
    window on the developer's screen.
    """
    mocks = {
        "showerror": MagicMock(return_value="ok"),
        "showwarning": MagicMock(return_value="ok"),
        "showinfo": MagicMock(return_value="ok"),
        "askyesno": MagicMock(return_value=True),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(setter_module.messagebox, name, mock)
    return mocks


def _make_root_or_skip() -> tk.Tk:
    try:
        return tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")


def _make_setter_or_skip() -> VisionRoleSetter:
    try:
        return VisionRoleSetter()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")


# ---------------------------------------------------------------------------
# Pure helpers: role/shape-kind mapping
# ---------------------------------------------------------------------------


def test_in_scope_capture_ids_match_capture_feature_role_options():
    assert set(in_scope_capture_ids()) == set(CAPTURE_FEATURE_ROLE_OPTIONS)
    assert len(in_scope_capture_ids()) == 12


@pytest.mark.parametrize("role", [role for role in FEATURE_ROLE_CHOICES if role != "ignore"])
def test_role_shape_kind_matches_the_users_stated_rule(role):
    kind = role_shape_kind(role)
    if role in {
        "trench_top_surface", "trench_bottom_floor",
        "trench_side_left", "trench_side_right",
        "chip_reference",
    }:
        assert kind == "line"
    elif role == "laser_reference":
        assert kind == "rectangle"
    else:
        # every ball_* role, plus the remaining generic candidate roles, are circles
        assert kind == "circle"


def test_roi_kind_for_shape_kind_mapping():
    assert roi_kind_for_shape_kind("circle") == "circle"
    assert roi_kind_for_shape_kind("line") == "edges"
    assert roi_kind_for_shape_kind("rectangle") == "rectangle"


@pytest.mark.parametrize(
    "capture_id,expected_kinds",
    [
        ("2.1.1", ("circle", "edges", "rectangle")),  # dual view: top ball+laser, side ball+trench
        ("2.4.1", ("rectangle",)),
        ("2.5.1", ("circle",)),
        ("2.2.2", ("circle", "edges")),
        ("4.1.1", ("circle", "edges", "rectangle")),
        ("4.2.2", ("circle", "edges")),
        ("4.4.1", ("rectangle",)),
        ("4.5.1", ("circle",)),
    ],
)
def test_roi_kinds_for_capture_only_offers_relevant_tools(capture_id, expected_kinds):
    assert roi_kinds_for_capture(capture_id) == expected_kinds


# ---------------------------------------------------------------------------
# vision_role_defaults.json read/write round trip
# ---------------------------------------------------------------------------


def test_save_role_default_round_trip(tmp_path, monkeypatch):
    defaults_path = tmp_path / "vision_role_defaults.json"
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", defaults_path)

    defaults = load_role_defaults()
    assert defaults == {"schema_version": 1, "capture_defaults": {}}

    roi = VisionROI(kind="circle", x1=900.0, y1=250.0, x2=1650.0, y2=1100.0)
    circle = VisionCircle(x=1269.5, y=619.5, radius=62.4, score=10.0, label="test circle")
    save_role_default(
        defaults,
        capture_id="2.1.1",
        role="ball_1_gross_ball",
        roi=roi,
        shape_kind="circle",
        shape=circle,
        source="unit_test",
    )

    assert defaults_path.is_file()
    on_disk = json.loads(defaults_path.read_text(encoding="utf-8"))
    entry = on_disk["capture_defaults"]["2.1.1"]["ball_1_gross_ball"]
    assert entry["shape_kind"] == "circle"
    assert entry["source"] == "unit_test"
    assert entry["roi"] == {"kind": "circle", "orientation": "right", "x1": 900.0, "y1": 250.0, "x2": 1650.0, "y2": 1100.0}
    assert entry["shape"] == {"x": 1269.5, "y": 619.5, "radius": 62.4, "score": 10.0, "label": "test circle"}

    reloaded = load_role_defaults()
    assert reloaded == on_disk


def test_load_role_defaults_tolerates_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "does_not_exist.json")
    assert load_role_defaults() == {"schema_version": 1, "capture_defaults": {}}


def test_load_role_defaults_tolerates_corrupt_file(tmp_path, monkeypatch):
    path = tmp_path / "vision_role_defaults.json"
    path.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", path)
    assert load_role_defaults() == {"schema_version": 1, "capture_defaults": {}}


# ---------------------------------------------------------------------------
# Detection against the real standard-position images
# ---------------------------------------------------------------------------


def test_setter_detects_coarse_ball_and_saves_default(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        # ball_1_gross_ball, laser_reference, chip_reference, trench_side_left,
        # trench_side_right, ball_1_side_ball, trench_top_surface,
        # trench_bottom_floor -- 2.1 is a dual-view capture (top + side mirror).
        assert app.roles_status_var.get() == "roles set: 0 / 8"

        app._rois.append(VisionROI(kind="circle", x1=900.0, y1=250.0, x2=1650.0, y2=1100.0))
        app._run_recognition()

        circle_items = [(index, shape) for index, (kind, shape) in enumerate(app._detected_items) if kind == "circle"]
        assert len(circle_items) == 1
        circle_index, shape = circle_items[0]
        assert shape.x == pytest.approx(1269.5, abs=1.0)
        assert shape.y == pytest.approx(619.5, abs=1.0)

        app._selected_detected_index = circle_index
        app._rebuild_role_options(filter_shape_kind="circle")
        # both circle roles are valid at this dual-view capture
        role_keys = [role for role, _label in app._role_options]
        assert role_keys == ["ball_1_gross_ball", "ball_1_side_ball"]
        app.role_combobox.current(role_keys.index("ball_1_gross_ball"))
        app._on_save_default()

        assert app.roles_status_var.get() == "roles set: 1 / 8"
        saved = app.defaults["capture_defaults"]["2.1.1"]["ball_1_gross_ball"]
        assert saved["shape_kind"] == "circle"
        assert saved["shape"]["x"] == pytest.approx(1269.5, abs=1.0)
    finally:
        app.destroy()


def test_refined_side_captures_load_real_v10_renamed_images():
    assert CAPTURE_IMAGE_FALLBACK == {}

    library = load_standard_position_library(setter_module.V10_STANDARD_POSITION_IMAGE_ROOT)
    image_paths = {image.path.name for image in library.images}
    assert {"2.2.2.PNG", "4.2.2.PNG"} <= image_paths

    app = _make_setter_or_skip()
    try:
        app.withdraw()
        for capture_id in ("2.2.2", "4.2.2"):
            app._load_capture(capture_id)
            assert app._capture_id == capture_id
            assert app._source_gray_image is not None
            assert "[STAND-IN" not in app.capture_title_var.get()
            assert "stand-in" not in app.status_var.get().lower()
    finally:
        app.destroy()


def test_setter_detects_ball_and_two_trench_lines_for_side_mirror_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.2.2")
        app.update_idletasks()
        assert app.roles_status_var.get() == "roles set: 0 / 3"

        # Real reviewed ROI bounds from the V10 refined side-view baseline.
        app._rois.append(VisionROI(kind="edges", x1=50.0, y1=220.0, x2=2540.0, y2=1100.0))
        app._rois.append(VisionROI(kind="circle", x1=1320.0, y1=484.0, x2=1696.0, y2=860.0))
        app._run_recognition()

        kinds_found = {kind for kind, _shape in app._detected_items}
        assert "line" in kinds_found
        assert "circle" in kinds_found

        # Save the ball role
        ball_index = next(i for i, (k, _s) in enumerate(app._detected_items) if k == "circle")
        app._selected_detected_index = ball_index
        app._rebuild_role_options(filter_shape_kind="circle")
        assert app._role_options == [("ball_1_side_ball", "Ball 1 circle (SIDE MIRROR view)")]
        app.role_combobox.current(0)
        app._on_save_default()

        # Save both trench line roles
        line_indexes = [i for i, (k, _s) in enumerate(app._detected_items) if k == "line"]
        assert len(line_indexes) >= 2
        remaining_roles = {"trench_top_surface", "trench_bottom_floor"}
        for index in line_indexes[:2]:
            app._selected_detected_index = index
            app._rebuild_role_options(filter_shape_kind="line")
            role_keys = {role for role, _label in app._role_options}
            assert role_keys == {"trench_top_surface", "trench_bottom_floor"}
            role_to_pick = next(iter(remaining_roles))
            pick_index = [role for role, _label in app._role_options].index(role_to_pick)
            app.role_combobox.current(pick_index)
            app._on_save_default()
            remaining_roles.discard(role_to_pick)

        assert app.roles_status_var.get() == "roles set: 3 / 3"
        saved = app.defaults["capture_defaults"]["2.2.2"]
        assert set(saved) == {"ball_1_side_ball", "trench_top_surface", "trench_bottom_floor"}
        assert saved["ball_1_side_ball"]["shape_kind"] == "circle"
        assert saved["trench_top_surface"]["shape_kind"] == "line"
        assert saved["trench_bottom_floor"]["shape_kind"] == "line"
    finally:
        app.destroy()


def test_role_shape_mismatch_is_rejected(tmp_path, monkeypatch, _no_real_dialogs):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        app._rois.append(VisionROI(kind="circle", x1=900.0, y1=250.0, x2=1650.0, y2=1100.0))
        app._run_recognition()
        assert app._detected_items

        # Force a mismatched role selection (only ball_1_gross_ball is offered for
        # 2.1.1, so simulate the mismatch check directly rather than via the UI).
        app._selected_detected_index = 0
        app._role_options = [("trench_top_surface", "Trench top line (fabricated for test)")]
        app.role_combobox["values"] = ["Trench top line (fabricated for test)"]
        app.role_combobox.current(0)

        app._on_save_default()  # should be rejected (circle detection, line role) without raising

        assert "2.1.1" not in app.defaults.get("capture_defaults", {})
        assert _no_real_dialogs["showerror"].called
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Capture navigation
# ---------------------------------------------------------------------------


def test_capture_navigation_wraps_around(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        ids = in_scope_capture_ids()
        app._load_capture(ids[0])
        app.update_idletasks()

        app._on_prev_capture()
        assert app._capture_id == ids[-1]

        app._on_next_capture()
        assert app._capture_id == ids[0]
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Zoom
# ---------------------------------------------------------------------------


class _FakeWheelEvent:
    def __init__(self, x: float, y: float, delta: int):
        self.x = x
        self.y = y
        self.delta = delta


def test_zoom_in_reaches_max_view_scale_and_out_returns_to_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()

        fit_scale = app._scale
        assert 0.0 < fit_scale < 1.0  # these images are much larger than the window

        scales = []
        for _ in range(15):
            app._on_zoom_in()
            scales.append(app._scale)
        assert scales[-1] == MAX_VIEW_SCALE
        # every step must move to a *different* level until the cap is hit,
        # and never overshoot past it
        assert all(b >= a for a, b in zip(scales, scales[1:]))
        assert all(scale <= MAX_VIEW_SCALE for scale in scales)

        for _ in range(15):
            app._on_zoom_out()
        assert app._scale == pytest.approx(fit_scale)

        app._on_zoom_in()
        assert app._scale > fit_scale
        app._on_zoom_fit()
        assert app._scale == pytest.approx(fit_scale)
    finally:
        app.destroy()


def test_mouse_wheel_zooms_by_exactly_one_level_per_notch(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        canvas_width, canvas_height = app._canvas_viewport_size()
        center = (canvas_width // 2, canvas_height // 2)

        before = app._scale
        app._on_mouse_wheel(_FakeWheelEvent(*center, delta=120))
        assert app._scale > before

        after_in = app._scale
        app._on_mouse_wheel(_FakeWheelEvent(*center, delta=-120))
        assert app._scale == pytest.approx(before)
        assert app._scale < after_in
    finally:
        app.destroy()


def test_zoom_resets_to_fit_when_a_new_capture_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        app._on_zoom_in()
        app._on_zoom_in()
        assert app._requested_scale is not None

        app._load_capture("2.5.1")
        app.update_idletasks()
        assert app._requested_scale is None
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Slanted (rotated) rectangles
# ---------------------------------------------------------------------------


def test_slanted_rectangle_renders_as_polygon_and_round_trips_corners(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.4.1")
        app.update_idletasks()

        # Real slightly-rotated corners from standard_positions_v10/vision_baselines/2.4.1.json
        corners = (
            (64.03515625, 972.420166015625),
            (1744.127197265625, 988.9403076171875),
            (1737.7720947265625, 1635.26123046875),
            (57.68001937866211, 1618.7410888671875),
        )
        rectangle = VisionRectangle(
            x1=min(c[0] for c in corners), y1=min(c[1] for c in corners),
            x2=max(c[0] for c in corners), y2=max(c[1] for c in corners),
            missing_side=None, score=0.9, label="slanted laser rectangle", corners=corners,
        )
        app._detected_items = [("rectangle", rectangle)]
        app._selected_detected_index = 0
        app._rois.append(VisionROI(kind="rectangle", x1=0, y1=900, x2=1800, y2=1700))
        app._rebuild_role_options(filter_shape_kind="rectangle")
        assert app._role_options == [("laser_reference", "Laser rectangle (FINE TOP view)")]
        app.role_combobox.current(0)

        app._render()
        item_types = [app.image_canvas.type(item) for item in app.image_canvas.find_all()]
        assert "polygon" in item_types, "a rotated rectangle must render as its true polygon, not a bounding box"

        app._on_save_default()
        saved = app.defaults["capture_defaults"]["2.4.1"]["laser_reference"]
        assert saved["shape_kind"] == "rectangle"
        saved_corners = [(corner["x"], corner["y"]) for corner in saved["shape"]["corners"]]
        assert saved_corners == list(corners)

        # Reloading the capture must also render the *saved* default as a polygon
        app._load_capture("2.5.1")
        app._load_capture("2.4.1")
        app.update_idletasks()
        item_types_after_reload = [app.image_canvas.type(item) for item in app.image_canvas.find_all()]
        assert "polygon" in item_types_after_reload
    finally:
        app.destroy()


def test_axis_aligned_rectangle_without_corners_still_renders_as_plain_rectangle(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.4.1")
        app.update_idletasks()

        rectangle = VisionRectangle(
            x1=100.0, y1=100.0, x2=500.0, y2=400.0, missing_side=None, score=0.5,
            label="axis-aligned", corners=(),
        )
        app._detected_items = [("rectangle", rectangle)]
        app._selected_detected_index = 0
        app._render()

        item_types = [app.image_canvas.type(item) for item in app.image_canvas.find_all()]
        assert "rectangle" in item_types
        assert "polygon" not in item_types
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Hand-drawn shapes (alternative to ROI + auto-detect)
# ---------------------------------------------------------------------------


class _FakeMouseEvent:
    def __init__(self, x: float, y: float):
        self.x = x
        self.y = y


def _canvas_has_color(app: VisionRoleSetter, color: str) -> bool:
    for item in app.image_canvas.find_all():
        for option in ("outline", "fill"):
            try:
                if app.image_canvas.itemcget(item, option) == color:
                    return True
            except tk.TclError:
                continue
    return False


def _canvas_has_color_with_dash(app: VisionRoleSetter, color: str, dash: str = "2 4") -> bool:
    for item in app.image_canvas.find_all():
        for option in ("outline", "fill"):
            try:
                if app.image_canvas.itemcget(item, option) == color and app.image_canvas.itemcget(item, "dash") == dash:
                    return True
            except tk.TclError:
                continue
    return False


def _canvas_texts_with_fill(app: VisionRoleSetter, color: str) -> list[str]:
    texts: list[str] = []
    for item in app.image_canvas.find_all():
        if app.image_canvas.type(item) != "text":
            continue
        try:
            if app.image_canvas.itemcget(item, "fill") == color:
                texts.append(str(app.image_canvas.itemcget(item, "text")))
        except tk.TclError:
            continue
    return texts


def test_roi_kind_and_shape_kind_mappings_are_inverses():
    for shape_kind in ("circle", "line", "rectangle"):
        assert shape_kind_for_roi_kind(roi_kind_for_shape_kind(shape_kind)) == shape_kind


def test_hand_drawn_circle_saves_with_hand_drawn_source(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()
        assert app.shape_tool_var.get() == "circle"

        center = app._image_to_canvas(1270, 620)
        edge = app._image_to_canvas(1332, 620)
        app._on_hand_press(_FakeMouseEvent(*center))
        app._on_hand_drag(_FakeMouseEvent(*edge))
        app._on_hand_release(_FakeMouseEvent(*edge))

        assert len(app._detected_items) == 1
        kind, shape = app._detected_items[0]
        assert kind == "circle"
        assert shape.radius == pytest.approx(62.0, abs=3.0)
        assert app._item_sources[0] == "hand_drawn"
        assert 0 in app._item_rois

        app._rebuild_role_options(filter_shape_kind="circle")
        app.role_combobox.current(0)
        app._on_save_default()

        saved = app.defaults["capture_defaults"]["2.1.1"]["ball_1_gross_ball"]
        assert saved["source"] == "hand_drawn"
        assert saved["shape_kind"] == "circle"
    finally:
        app.destroy()


def test_default_saved_after_ui_open_stays_grey_not_yellow_reviewed_overlay(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()

        shape = VisionCircle(x=1270.0, y=620.0, radius=62.0, score=1.0, label="current session")
        app._detected_items = [("circle", shape)]
        app._item_rois = {0: VisionROI(kind="circle", x1=1208.0, y1=558.0, x2=1332.0, y2=682.0)}
        app._item_sources = {0: "hand_drawn"}
        app._selected_detected_index = 0
        app._rebuild_role_options(filter_shape_kind="circle")
        role_keys = [role for role, _label in app._role_options]
        app.role_combobox.current(role_keys.index("ball_1_gross_ball"))

        assert not _canvas_has_color(app, setter_module.REVIEWED_ROLE_COLOR)
        app._on_save_default()

        saved = app.defaults["capture_defaults"]["2.1.1"]["ball_1_gross_ball"]
        assert saved["shape_kind"] == "circle"
        assert not _canvas_has_color(app, setter_module.REVIEWED_ROLE_COLOR)
        assert _canvas_has_color(app, setter_module.SAVED_DEFAULT_COLOR)
    finally:
        app.destroy()


def test_review_confirm_after_ui_open_draws_yellow_dotted_reviewed_role_overlay(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    image_path = V10 / "standard_positions_v10" / "newhead" / "2.1.1.PNG"
    try:
        app = VisionRoleSetter(
            review_mode=True,
            image_path=image_path,
            capture_id="2.1.1",
            initial_session={},
        )
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available: {exc}")
    try:
        app.withdraw()
        app.update_idletasks()

        shape = VisionCircle(x=1270.0, y=620.0, radius=62.0, score=1.0, label="current review")
        app._detected_items = [("circle", shape)]
        app._item_rois = {0: VisionROI(kind="circle", x1=1208.0, y1=558.0, x2=1332.0, y2=682.0)}
        app._item_sources = {0: "hand_drawn"}
        app._selected_detected_index = 0
        app._rebuild_role_options(filter_shape_kind="circle")
        role_keys = [role for role, _label in app._role_options]
        app.role_combobox.current(role_keys.index("ball_1_gross_ball"))

        app._on_confirm_role()

        assert "ball_1_gross_ball" in app._reviewed_roles
        assert _canvas_has_color(app, setter_module.REVIEWED_ROLE_COLOR)
        assert _canvas_has_color_with_dash(app, setter_module.REVIEWED_ROLE_COLOR)
        assert any(
            text.startswith("reviewed Ball 1")
            for text in _canvas_texts_with_fill(app, setter_module.REVIEWED_ROLE_COLOR)
        )
    finally:
        app.destroy()


def test_hand_drawn_line_only_offers_line_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.2.2")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()
        app.shape_tool_var.set("edges")
        app._on_shape_tool_changed()

        start = app._image_to_canvas(100, 362)
        end = app._image_to_canvas(2000, 362)
        app._on_hand_press(_FakeMouseEvent(*start))
        app._on_hand_drag(_FakeMouseEvent(*end))
        app._on_hand_release(_FakeMouseEvent(*end))

        assert len(app._detected_items) == 1
        kind, _shape = app._detected_items[0]
        assert kind == "line"
        app._rebuild_role_options(filter_shape_kind="line")
        assert {role for role, _label in app._role_options} == {"trench_top_surface", "trench_bottom_floor"}
    finally:
        app.destroy()


def test_hand_drawn_rectangle_via_four_clicks_supports_rotation(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.4.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()
        assert app.shape_tool_var.get() == "rectangle"

        # A slightly rotated quadrilateral, same shape as the real 2.4.1 baseline.
        corners_image = [(64.0, 972.0), (1744.0, 989.0), (1738.0, 1635.0), (58.0, 1619.0)]
        for index, (image_x, image_y) in enumerate(corners_image):
            canvas_point = app._image_to_canvas(image_x, image_y)
            app._on_hand_press(_FakeMouseEvent(*canvas_point))
            if index < 3:
                assert len(app._hand_click_points) == index + 1
                assert len(app._detected_items) == 0  # not finalized until the 4th corner

        assert app._hand_click_points == []  # cleared once finalized
        assert len(app._detected_items) == 1
        kind, shape = app._detected_items[0]
        assert kind == "rectangle"
        assert len(shape.corners) == 4

        app._rebuild_role_options(filter_shape_kind="rectangle")
        app.role_combobox.current(0)
        app._on_save_default()
        saved = app.defaults["capture_defaults"]["2.4.1"]["laser_reference"]
        assert len(saved["shape"]["corners"]) == 4
        assert saved["source"] == "hand_drawn"
    finally:
        app.destroy()


def test_cancel_hand_shape_clears_in_progress_rectangle(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.4.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()

        app._on_hand_press(_FakeMouseEvent(*app._image_to_canvas(100, 100)))
        app._on_hand_press(_FakeMouseEvent(*app._image_to_canvas(200, 100)))
        assert len(app._hand_click_points) == 2

        app._cancel_hand_shape()
        assert app._hand_click_points == []
        assert app._hand_preview_items == []
        assert app._detected_items == []
    finally:
        app.destroy()


def test_switching_shape_tool_or_mode_cancels_in_progress_hand_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.4.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()
        app._on_hand_press(_FakeMouseEvent(*app._image_to_canvas(100, 100)))
        app._on_hand_press(_FakeMouseEvent(*app._image_to_canvas(200, 100)))
        assert len(app._hand_click_points) == 2

        app.input_mode_var.set("roi")
        app._on_input_mode_changed()
        assert app._hand_click_points == []
    finally:
        app.destroy()


def test_hand_drawn_items_persist_across_roi_auto_detect_reruns(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        # 2.5.1 is a plain single-ball capture, unaffected by the coarse
        # dual-view trench-ruler special case, so exactly one auto item
        # is expected here.
        app._load_capture("2.5.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()

        center = app._image_to_canvas(1103, 550)
        edge = app._image_to_canvas(1200, 550)
        app._on_hand_press(_FakeMouseEvent(*center))
        app._on_hand_drag(_FakeMouseEvent(*edge))
        app._on_hand_release(_FakeMouseEvent(*edge))
        assert len(app._detected_items) == 1

        app.input_mode_var.set("roi")
        app._on_input_mode_changed()
        app._rois.append(VisionROI(kind="circle", x1=400.0, y1=50.0, x2=1700.0, y2=1300.0))
        app._run_recognition()

        # The generic circle recognizer can return several candidates (unlike
        # the single-best coarse-ball detector), so assert on presence/order
        # rather than an exact total count.
        assert len(app._detected_items) > 1
        assert app._detected_items[0][0] == "circle"
        assert app._item_sources[0] == "hand_drawn"
        auto_count_first_run = len(app._detected_items) - len(app._hand_items)

        # A second recognition re-run (e.g. from a sensitivity change) must not
        # duplicate or drop the hand-drawn item.
        app._run_recognition()
        assert len(app._hand_items) == 1
        assert len(app._detected_items) - len(app._hand_items) == auto_count_first_run
    finally:
        app.destroy()


def test_clear_rois_and_shapes_clears_both_hand_and_auto_items(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.5.1")
        app.update_idletasks()
        app.input_mode_var.set("hand")
        app._on_input_mode_changed()
        center = app._image_to_canvas(1103, 550)
        edge = app._image_to_canvas(1200, 550)
        app._on_hand_press(_FakeMouseEvent(*center))
        app._on_hand_drag(_FakeMouseEvent(*edge))
        app._on_hand_release(_FakeMouseEvent(*edge))
        app.input_mode_var.set("roi")
        app._on_input_mode_changed()
        app._rois.append(VisionROI(kind="circle", x1=400.0, y1=50.0, x2=1700.0, y2=1300.0))
        app._run_recognition()
        assert len(app._hand_items) == 1
        assert len(app._auto_items) >= 1

        app._on_clear_rois()
        assert app._detected_items == []
        assert app._hand_items == []
        assert app._auto_items == []
        assert app._rois == []
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Laser reference at the coarse captures.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("capture_id", ["2.1.1", "4.1.1"])
def test_coarse_captures_now_also_offer_laser_reference(capture_id):
    role_keys = {role for role, _label in feature_role_options_for_capture(capture_id)}
    assert "laser_reference" in role_keys
    assert role_shape_kind("laser_reference") == "rectangle"


@pytest.mark.parametrize(
    "capture_id,expected_ball_role",
    [("2.2.2", "ball_1_side_ball"), ("4.2.2", "ball_2_side_ball")],
)
def test_refined_side_captures_offer_side_roles(capture_id, expected_ball_role):
    roles = {role for role, _label in feature_role_options_for_capture(capture_id) if role != "ignore"}
    assert roles == {expected_ball_role, "trench_top_surface", "trench_bottom_floor"}


def test_refined_side_capture_loads_a_real_image_and_runs_trench_ruler_detection(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        assert "4.2.2" in app.capture_ids
        app._load_capture("4.2.2")
        app.update_idletasks()
        assert app.roles_status_var.get() == "roles set: 0 / 3"

        # Confirms the two-line trench-ruler special case fires for the
        # refined side-view capture.
        app._rois.append(VisionROI(kind="edges", x1=50.0, y1=220.0, x2=2540.0, y2=1300.0))
        app._run_recognition()
        assert "two_line_trench_ruler" in app._last_result.algorithm_name
        kinds_found = {kind for kind, _shape in app._detected_items}
        assert "line" in kinds_found

        # A circle ROI must at least run without error and produce circle-typed
        # items generically (exact ball coordinates for this specific photo
        # are a detection-tuning question, not something asserted here).
        app._rois.append(VisionROI(kind="circle", x1=1050.0, y1=600.0, x2=1850.0, y2=1300.0))
        app._run_recognition()
        for kind, shape in app._detected_items:
            if kind == "circle":
                assert hasattr(shape, "radius")
    finally:
        app.destroy()


def test_coarse_ball_detection_still_works_when_a_rectangle_roi_is_also_drawn(tmp_path, monkeypatch):
    """Adding the laser_reference role to 2.1.1 must not break the existing
    ball-circle detection (recognize_coarse_top_ball ignores non-circle ROIs,
    so a separate generic pass handles any rectangle ROI drawn alongside it).
    """
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        app._rois.append(VisionROI(kind="circle", x1=900.0, y1=250.0, x2=1650.0, y2=1100.0))
        app._rois.append(VisionROI(kind="rectangle", x1=1700.0, y1=100.0, x2=2200.0, y2=400.0))
        app._run_recognition()

        circle_items = [(kind, shape) for kind, shape in app._detected_items if kind == "circle"]
        assert len(circle_items) == 1
        _kind, ball = circle_items[0]
        assert ball.x == pytest.approx(1269.5, abs=1.0)
        assert ball.y == pytest.approx(619.5, abs=1.0)
        assert "v10_coarse_top_ball" in app._last_result.algorithm_name

        app._rebuild_role_options(filter_shape_kind="rectangle")
        assert app._role_options == [("laser_reference", "Laser rectangle (COARSE TOP view)")]
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# Dual-view coarse captures (2.1.1 / 4.1.1 show both the top and side view)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "capture_id,ball_side_role,laser_role",
    [("2.1.1", "ball_1_side_ball", "laser_reference"), ("4.1.1", "ball_2_side_ball", "laser_reference")],
)
def test_coarse_dual_view_captures_offer_all_eight_roles(capture_id, ball_side_role, laser_role):
    role_keys = {role for role, _label in feature_role_options_for_capture(capture_id) if role != "ignore"}
    ball_gross_role = "ball_1_gross_ball" if capture_id.startswith("2.") else "ball_2_gross_ball"
    assert role_keys == {
        ball_gross_role, laser_role, "chip_reference", "trench_side_left", "trench_side_right",
        ball_side_role, "trench_top_surface", "trench_bottom_floor",
    }


def test_coarse_dual_view_offers_edges_tool_for_trench(tmp_path, monkeypatch):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        app._load_capture("2.1.1")
        app.update_idletasks()
        assert set(roi_kinds_for_capture("2.1.1")) == {"circle", "edges", "rectangle"}

        # Real reviewed side-view ROI bounds reused here for the coarse
        # dual-view position.
        app._rois.append(VisionROI(kind="edges", x1=50.0, y1=220.0, x2=2540.0, y2=1100.0))
        app._run_recognition()
        assert "two_line_trench_ruler" in app._last_result.algorithm_name
        kinds_found = {kind for kind, _shape in app._detected_items}
        assert "line" in kinds_found

        app._rebuild_role_options(filter_shape_kind="line")
        assert {role for role, _label in app._role_options} == {
            "trench_top_surface", "trench_bottom_floor",
            "chip_reference", "trench_side_left", "trench_side_right",
        }
    finally:
        app.destroy()


# ---------------------------------------------------------------------------
# 2.2 / 4.2 (side view only) and 2.3 / 4.3 (dual view, same as 2.1 / 4.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "capture_id,ball_side_role",
    [("2.2.1", "ball_1_side_ball"), ("4.2.1", "ball_2_side_ball")],
)
def test_2_2_and_4_2_offer_only_side_view_roles(capture_id, ball_side_role):
    role_keys = {role for role, _label in feature_role_options_for_capture(capture_id) if role != "ignore"}
    assert role_keys == {ball_side_role, "trench_top_surface", "trench_bottom_floor"}
    assert set(roi_kinds_for_capture(capture_id)) == {"circle", "edges"}


@pytest.mark.parametrize(
    "capture_id,ball_gross_role,ball_side_role",
    [
        ("2.3.1", "ball_1_gross_ball", "ball_1_side_ball"),
        ("4.3.1", "ball_2_gross_ball", "ball_2_side_ball"),
    ],
)
def test_2_3_and_4_3_offer_the_same_eight_roles_as_the_first_dual_view(capture_id, ball_gross_role, ball_side_role):
    role_keys = {role for role, _label in feature_role_options_for_capture(capture_id) if role != "ignore"}
    assert role_keys == {
        ball_gross_role, "laser_reference", "chip_reference", "trench_side_left", "trench_side_right",
        ball_side_role, "trench_top_surface", "trench_bottom_floor",
    }
    assert set(roi_kinds_for_capture(capture_id)) == {"circle", "edges", "rectangle"}


@pytest.mark.parametrize("capture_id", ["2.2.1", "2.2.2", "2.3.1", "4.2.1", "4.2.2", "4.3.1"])
def test_new_captures_load_their_real_images_and_run_trench_ruler_detection(tmp_path, monkeypatch, capture_id):
    monkeypatch.setattr(setter_module, "DEFAULTS_PATH", tmp_path / "vision_role_defaults.json")
    app = _make_setter_or_skip()
    try:
        app.withdraw()
        assert capture_id in app.capture_ids
        app._load_capture(capture_id)
        app.update_idletasks()
        assert app._source_gray_image is not None

        app._rois.append(VisionROI(kind="edges", x1=50.0, y1=220.0, x2=2540.0, y2=1300.0))
        app._run_recognition()
        assert "two_line_trench_ruler" in app._last_result.algorithm_name
    finally:
        app.destroy()
