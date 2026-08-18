"""Tests for the autofocus lab's focus-metric scoring and sample discovery.

Uses the real capture series checked in under ``autofocus lab/samples``,
each with a hand-fit ``manual_shape.json`` circle:

* ``4.5.1`` -- three manual-save copies at the same "fine zoom ball"
  position, with genuinely different focus quality (same exposure/circle,
  so directly comparable).
* ``4.4.1`` -- a single capture at a different position/exposure where the
  ball is visibly even softer, kept as its own group with its own circle
  because it is not numerically comparable to the 4.5.1 group.

So the metric assertions are grounded in real camera data, not synthetic
blur.
"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
LAB_ROOT = ROOT / "autofocus lab"
sys.path.insert(0, str(LAB_ROOT))

import autofocus_lab as af  # noqa: E402
import focus_metrics as fm  # noqa: E402

SAMPLES_PARENT = LAB_ROOT / "samples"
SAMPLES_451 = SAMPLES_PARENT / "4.5.1"
SAMPLES_441 = SAMPLES_PARENT / "4.4.1"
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
# Plain rectangular ROI (legacy code path, still available in focus_metrics)
# ---------------------------------------------------------------------------


def test_ball_edge_roi_is_within_full_resolution_frame():
    x1, y1, x2, y2 = fm.BALL_EDGE_ROI
    assert 0 <= x1 < x2 <= 2592
    assert 0 <= y1 < y2 <= 1944


def test_variance_of_laplacian_rejects_non_2d_input():
    with pytest.raises(ValueError):
        fm.variance_of_laplacian(np.zeros((4, 4, 3)))


def test_tenengrad_rejects_non_2d_input():
    with pytest.raises(ValueError):
        fm.tenengrad(np.zeros((4, 4, 3)))


def test_crop_roi_clamps_out_of_bounds_coordinates():
    image = np.zeros((100, 200), dtype=np.float64)
    crop = fm.crop_roi(image, (-50, -50, 250, 250))
    assert crop.shape == (100, 200)


def test_crop_roi_raises_when_roi_does_not_overlap_image():
    image = np.zeros((100, 200), dtype=np.float64)
    with pytest.raises(ValueError):
        fm.crop_roi(image, (300, 300, 400, 400))


def test_flat_roi_has_zero_sharpness_by_both_metrics():
    flat = np.full((60, 60), 128.0)
    assert fm.variance_of_laplacian(flat) == pytest.approx(0.0)
    assert fm.tenengrad(flat) == pytest.approx(0.0)


def test_sharper_synthetic_edge_scores_higher_than_blurred_copy():
    sharp = np.zeros((80, 80), dtype=np.float64)
    sharp[:, 40:] = 255.0

    import cv2

    blurred = cv2.GaussianBlur(sharp, (0, 0), sigmaX=6.0)

    sharp_score = fm.score_image(sharp, (0, 0, 80, 80), label="sharp")
    blurred_score = fm.score_image(blurred, (0, 0, 80, 80), label="blurred")

    assert sharp_score.laplacian_variance > blurred_score.laplacian_variance
    assert sharp_score.tenengrad > blurred_score.tenengrad


def test_rank_scores_orders_best_focus_first():
    scores = [
        fm.FocusScore(label="soft", roi=(0, 0, 1, 1), laplacian_variance=10.0, tenengrad=20.0),
        fm.FocusScore(label="sharp", roi=(0, 0, 1, 1), laplacian_variance=90.0, tenengrad=200.0),
        fm.FocusScore(label="mid", roi=(0, 0, 1, 1), laplacian_variance=50.0, tenengrad=100.0),
    ]
    ranked = fm.rank_scores(scores)
    assert [s.label for s in ranked] == ["sharp", "mid", "soft"]


def test_position_notes_exist_for_every_legacy_roi_group():
    assert set(fm.POSITION_NOTES) == set(fm.ROI_BY_POSITION)


# ---------------------------------------------------------------------------
# Hand-fit circle + annulus mask
# ---------------------------------------------------------------------------


def test_circle_shape_bbox_is_centered_square():
    shape = fm.CircleShape(center_x=100.0, center_y=200.0, radius=50.0)
    assert shape.bbox == (50.0, 150.0, 150.0, 250.0)


def test_circle_bounding_box_adds_margin_and_rounds_to_int():
    shape = fm.CircleShape(center_x=100.0, center_y=200.0, radius=50.0)
    box = fm.circle_bounding_box(shape, margin=10.0)
    assert box == (40, 140, 160, 260)


def test_annulus_mask_is_true_only_near_the_radius():
    shape = fm.CircleShape(center_x=50.0, center_y=50.0, radius=30.0)
    box = (0, 0, 100, 100)
    mask = fm.annulus_mask(shape, half_width=5.0, box=box)
    assert mask.shape == (100, 100)
    assert mask.any()
    assert not mask[50, 50]  # dead center: well inside the ring
    assert not mask[0, 0]  # far corner: well outside the ring
    assert mask[50, 50 + 30]  # exactly on the radius, to the right of center


def test_crop_and_mask_annulus_clamps_to_image_bounds():
    image = np.zeros((100, 100), dtype=np.float64)
    shape = fm.CircleShape(center_x=95.0, center_y=95.0, radius=30.0)
    crop, mask = fm.crop_and_mask_annulus(image, shape, half_width=5.0)
    assert crop.shape == mask.shape
    assert crop.shape[0] <= 100 and crop.shape[1] <= 100


def test_score_image_circle_raises_when_ring_is_entirely_off_image():
    image = np.zeros((50, 50), dtype=np.float64)
    shape = fm.CircleShape(center_x=1000.0, center_y=1000.0, radius=30.0)
    with pytest.raises(ValueError):
        fm.score_image_circle(image, shape, half_width=5.0)


def test_sharp_synthetic_disk_edge_scores_higher_than_blurred_via_annulus():
    size = 200
    yy, xx = np.mgrid[0:size, 0:size]
    dist = np.hypot(xx - 100, yy - 100)
    sharp = np.where(dist <= 60, 30.0, 220.0)

    import cv2

    blurred = cv2.GaussianBlur(sharp, (0, 0), sigmaX=8.0)

    shape = fm.CircleShape(center_x=100.0, center_y=100.0, radius=60.0)
    sharp_score = fm.score_image_circle(sharp, shape, half_width=15.0, label="sharp")
    blurred_score = fm.score_image_circle(blurred, shape, half_width=15.0, label="blurred")

    assert sharp_score.laplacian_variance > blurred_score.laplacian_variance
    assert sharp_score.tenengrad > blurred_score.tenengrad


def test_annulus_ignores_content_outside_the_ring():
    # A noisy/textured background far from the ring must not move the score.
    size = 200
    yy, xx = np.mgrid[0:size, 0:size]
    dist = np.hypot(xx - 100, yy - 100)
    base = np.where(dist <= 60, 30.0, 220.0)

    rng = np.random.default_rng(0)
    textured = base.copy()
    corner = textured[:40, :40]
    textured[:40, :40] = corner + rng.uniform(-80, 80, size=corner.shape)
    textured = np.clip(textured, 0.0, 255.0)

    shape = fm.CircleShape(center_x=100.0, center_y=100.0, radius=60.0)
    base_score = fm.score_image_circle(base, shape, half_width=15.0, label="base")
    textured_score = fm.score_image_circle(textured, shape, half_width=15.0, label="textured")

    assert base_score.laplacian_variance == pytest.approx(textured_score.laplacian_variance)
    assert base_score.tenengrad == pytest.approx(textured_score.tenengrad)


def test_load_manual_circle_reads_the_roi_wrapper_schema(tmp_path):
    shape_path = tmp_path / "manual_shape.json"
    shape_path.write_text(
        '{"roi": {"kind": "circle", "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 100.0}}',
        encoding="utf-8",
    )
    shape = fm.load_manual_circle(shape_path)
    assert shape == fm.CircleShape(center_x=50.0, center_y=50.0, radius=50.0)


def test_load_manual_circle_reads_the_bare_schema(tmp_path):
    shape_path = tmp_path / "manual_shape.json"
    shape_path.write_text(
        '{"kind": "circle", "x1": 10.0, "y1": 10.0, "x2": 30.0, "y2": 30.0}',
        encoding="utf-8",
    )
    shape = fm.load_manual_circle(shape_path)
    assert shape == fm.CircleShape(center_x=20.0, center_y=20.0, radius=10.0)


def test_load_manual_circle_rejects_non_circle_shapes(tmp_path):
    shape_path = tmp_path / "manual_shape.json"
    shape_path.write_text(
        '{"roi": {"kind": "rectangle", "x1": 0.0, "y1": 0.0, "x2": 100.0, "y2": 50.0}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        fm.load_manual_circle(shape_path)


@pytest.mark.skipif(not SAMPLES_451.exists(), reason="real sample images not checked out")
class TestRealBallFocusSeries:
    def test_manual_shape_loads_and_is_plausible(self):
        shape = fm.load_manual_circle(SAMPLES_451 / "manual_shape.json")
        assert 100.0 < shape.radius < 300.0
        assert 0.0 < shape.center_x < 2592.0
        assert 0.0 < shape.center_y < 1944.0

    def test_discovers_all_three_copies(self):
        samples = af.discover_samples(SAMPLES_451)
        assert [s.label for s in samples] == ["copy_001", "copy_002", "copy_003"]

    def test_metadata_is_loaded_for_each_copy(self):
        samples = af.discover_samples(SAMPLES_451)
        for sample in samples:
            assert sample.metadata.get("position_id") == "4.5"
            assert sample.metadata.get("target") == "ball_2"

    def test_copy_003_is_the_sharpest_real_capture_via_annulus_scoring(self):
        # copy_003 was saved after a real refocus (different camera Z in its
        # metadata) and is visibly sharper by eye; the metric must agree.
        shape = fm.load_manual_circle(SAMPLES_451 / "manual_shape.json")
        samples = {s.label: s for s in af.discover_samples(SAMPLES_451)}
        scores = {
            label: fm.score_image_circle(
                fm.read_grayscale_image(sample.image_path), shape, label=label
            )
            for label, sample in samples.items()
        }
        ranked = fm.rank_scores(list(scores.values()))
        assert ranked[0].label == "copy_003"
        assert scores["copy_003"].laplacian_variance > scores["copy_001"].laplacian_variance
        assert scores["copy_003"].laplacian_variance > scores["copy_002"].laplacian_variance
        assert scores["copy_003"].tenengrad > scores["copy_001"].tenengrad
        assert scores["copy_003"].tenengrad > scores["copy_002"].tenengrad

    def test_camera_z_um_reads_the_recorded_focus_axis_position(self):
        samples = {s.label: s for s in af.discover_samples(SAMPLES_451)}
        z_copy1 = af.camera_z_um(samples["copy_001"].metadata)
        z_copy3 = af.camera_z_um(samples["copy_003"].metadata)
        assert z_copy1 is not None and z_copy3 is not None
        assert z_copy1 != z_copy3


@pytest.mark.skipif(not SAMPLES_441.exists(), reason="real sample images not checked out")
class TestRealPlankViewBallCapture:
    def test_manual_shape_loads_and_is_plausible(self):
        shape = fm.load_manual_circle(SAMPLES_441 / "manual_shape.json")
        assert 100.0 < shape.radius < 300.0

    def test_discovers_the_single_copy(self):
        samples = af.discover_samples(SAMPLES_441)
        assert [s.label for s in samples] == ["copy_001"]

    def test_metadata_matches_the_different_position_and_exposure(self):
        samples = af.discover_samples(SAMPLES_441)
        metadata = samples[0].metadata
        assert metadata.get("position_id") == "4.4"
        assert metadata.get("target") == "ball_2"
        assert metadata["camera_settings"]["exposure"] == pytest.approx(160055.0)

    def test_4_4_1_exposure_differs_a_lot_from_4_5_1(self):
        if not SAMPLES_451.exists():
            pytest.skip("4.5.1 samples not checked out")
        exposure_441 = af.discover_samples(SAMPLES_441)[0].metadata["camera_settings"]["exposure"]
        exposure_451 = af.discover_samples(SAMPLES_451)[0].metadata["camera_settings"]["exposure"]
        # Not an exact-value test -- just documents that these two groups use
        # very different exposures, which is why their raw scores must not
        # be compared against each other even with matched circle shapes.
        assert exposure_441 > 10 * exposure_451


@pytest.mark.skipif(not SAMPLES_PARENT.exists(), reason="real sample images not checked out")
class TestPositionGroupDiscoveryAndApp:
    def test_discover_position_groups_finds_both_known_groups(self):
        groups = af.discover_position_groups(SAMPLES_PARENT)
        assert set(groups) == {"4.5.1", "4.4.1"}
        assert len(groups["4.5.1"].samples) == 3
        assert len(groups["4.4.1"].samples) == 1
        assert isinstance(groups["4.5.1"].shape, fm.CircleShape)

    def test_app_defaults_to_the_first_group_alphabetically_and_ranks_it(self):
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, SAMPLES_PARENT)
            assert app.group_var.get() == "4.4.1"  # sorts before "4.5.1"
            assert app._ranked_labels() == ["copy_001"]
        finally:
            root.destroy()

    def test_switching_group_reranks_against_the_new_shape(self):
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, SAMPLES_PARENT)
            app.group_var.set("4.5.1")
            app._on_group_change()
            assert app.group.shape == fm.load_manual_circle(SAMPLES_451 / "manual_shape.json")
            ranked_labels = app._ranked_labels()
            assert ranked_labels[0] == "copy_003"
            assert set(ranked_labels) == {"copy_001", "copy_002", "copy_003"}
            assert len(app.tree.get_children()) == 3
        finally:
            root.destroy()

    def test_groups_with_different_shapes_are_not_merged_into_one_ranking(self):
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, SAMPLES_PARENT)
            app.group_var.set("4.4.1")
            app._on_group_change()
            assert len(app.tree.get_children()) == 1
            app.group_var.set("4.5.1")
            app._on_group_change()
            assert len(app.tree.get_children()) == 3
        finally:
            root.destroy()


def test_camera_z_um_returns_none_for_missing_metadata():
    assert af.camera_z_um({}) is None
    assert af.camera_z_um({"machine_positions_um": {}}) is None


def test_discover_samples_returns_empty_list_for_missing_root(tmp_path):
    assert af.discover_samples(tmp_path / "does_not_exist") == []


def test_discover_samples_skips_copy_folders_without_an_image(tmp_path):
    (tmp_path / "copy_001").mkdir()
    (tmp_path / "copy_002").mkdir()
    (tmp_path / "copy_002" / "image.bmp").write_bytes(b"not a real bmp but presence is enough")
    samples = af.discover_samples(tmp_path)
    assert [s.label for s in samples] == ["copy_002"]


def test_discover_position_groups_skips_positions_without_a_manual_shape(tmp_path):
    has_shape = tmp_path / "4.5.1"
    (has_shape / "copy_001").mkdir(parents=True)
    (has_shape / "copy_001" / "image.bmp").write_bytes(b"fake")
    (has_shape / "manual_shape.json").write_text(
        '{"roi": {"kind": "circle", "x1": 0.0, "y1": 0.0, "x2": 10.0, "y2": 10.0}}',
        encoding="utf-8",
    )

    no_shape = tmp_path / "9.9.9"
    (no_shape / "copy_001").mkdir(parents=True)
    (no_shape / "copy_001" / "image.bmp").write_bytes(b"fake")

    groups = af.discover_position_groups(tmp_path)
    assert set(groups) == {"4.5.1"}


def test_discover_position_groups_skips_unreadable_manual_shape(tmp_path):
    position_dir = tmp_path / "4.5.1"
    (position_dir / "copy_001").mkdir(parents=True)
    (position_dir / "copy_001" / "image.bmp").write_bytes(b"fake")
    (position_dir / "manual_shape.json").write_text("not json", encoding="utf-8")

    groups = af.discover_position_groups(tmp_path)
    assert groups == {}


def test_discover_position_groups_returns_empty_dict_for_missing_parent(tmp_path):
    assert af.discover_position_groups(tmp_path / "missing") == {}


# ---------------------------------------------------------------------------
# Interactive circle drawing (drag-to-redraw + save/reset)
# ---------------------------------------------------------------------------


def _write_bmp(path: Path, size: tuple[int, int] = (400, 400), value: int = 128) -> None:
    import cv2

    cv2.imwrite(str(path), np.full(size, value, dtype=np.uint8))


def _make_synthetic_group(tmp_path: Path, position_id: str = "9.9.9") -> tuple[Path, str]:
    position_dir = tmp_path / position_id
    copy_dir = position_dir / "copy_001"
    copy_dir.mkdir(parents=True)
    _write_bmp(copy_dir / "image.bmp")
    (position_dir / "manual_shape.json").write_text(
        '{"roi": {"kind": "circle", "x1": 90.0, "y1": 90.0, "x2": 210.0, "y2": 210.0}}',
        encoding="utf-8",
    )
    return tmp_path, position_id


class TestInteractiveCircleDrawing:
    def test_dragging_on_canvas_updates_current_shape_and_scores(self, tmp_path):
        samples_parent, position_id = _make_synthetic_group(tmp_path)
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            original_shape = app.current_shape

            # Click marks the CENTER; dragging out sets the radius.
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=300, y=100))

            assert app.current_shape != original_shape
            assert app.current_shape.center_x == pytest.approx(100.0)
            assert app.current_shape.center_y == pytest.approx(100.0)
            assert app.current_shape.radius == pytest.approx(200.0)
            assert app._dirty is True
            assert "Unsaved" in app.dirty_var.get()
            # Scores must have been recomputed against the new shape.
            assert all(s.roi is not None for s in app.scores.values())
        finally:
            root.destroy()

    def test_tiny_drag_is_ignored_as_an_accidental_click(self, tmp_path):
        samples_parent, position_id = _make_synthetic_group(tmp_path)
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            original_shape = app.current_shape

            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_release(SimpleNamespace(x=102, y=102))

            assert app.current_shape == original_shape
            assert app._dirty is False
        finally:
            root.destroy()

    def test_drag_preview_oval_is_drawn_while_dragging_and_removed_on_release(self, tmp_path):
        samples_parent, position_id = _make_synthetic_group(tmp_path)
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            app._on_canvas_press(SimpleNamespace(x=100, y=100))
            app._on_canvas_drag(SimpleNamespace(x=200, y=200))
            assert app._drag_preview_ids

            app._on_canvas_release(SimpleNamespace(x=300, y=300))
            assert app._drag_preview_ids == []
        finally:
            root.destroy()

    def test_save_circle_writes_manual_shape_json_matching_the_drawn_circle(self, tmp_path):
        samples_parent, position_id = _make_synthetic_group(tmp_path)
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            app._on_canvas_press(SimpleNamespace(x=50, y=50))
            app._on_canvas_release(SimpleNamespace(x=350, y=350))
            drawn_shape = app.current_shape
            assert app._dirty is True

            app._on_save_shape()

            assert app._dirty is False
            assert "Saved" in app.dirty_var.get()
            saved_shape = fm.load_manual_circle(samples_parent / position_id / "manual_shape.json")
            assert saved_shape.center_x == pytest.approx(drawn_shape.center_x)
            assert saved_shape.center_y == pytest.approx(drawn_shape.center_y)
            assert saved_shape.radius == pytest.approx(drawn_shape.radius)
            assert app.groups[position_id].shape == drawn_shape
        finally:
            root.destroy()

    def test_reset_reloads_the_shape_from_disk_and_discards_the_drawn_one(self, tmp_path):
        samples_parent, position_id = _make_synthetic_group(tmp_path)
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            original_shape = app.current_shape

            app._on_canvas_press(SimpleNamespace(x=50, y=50))
            app._on_canvas_release(SimpleNamespace(x=350, y=350))
            assert app.current_shape != original_shape

            app._on_reset_shape()

            assert app.current_shape == original_shape
            assert app._dirty is False
            assert "Reset" in app.dirty_var.get()
        finally:
            root.destroy()

    def test_switching_group_after_an_unsaved_drag_reloads_the_saved_shape(self, tmp_path):
        samples_parent, position_a = _make_synthetic_group(tmp_path, "1.1.1")
        _, position_b = _make_synthetic_group(tmp_path, "2.2.2")
        root = _make_root()
        try:
            app = af.AutofocusLabApp(root, samples_parent)
            app.group_var.set(position_a)
            app._on_group_change()
            app._on_canvas_press(SimpleNamespace(x=50, y=50))
            app._on_canvas_release(SimpleNamespace(x=350, y=350))
            assert app._dirty is True

            app.group_var.set(position_b)
            app._on_group_change()

            assert app._dirty is False
            assert app.current_shape == app.groups[position_b].shape
        finally:
            root.destroy()
