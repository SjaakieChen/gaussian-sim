import importlib.util
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
ACTIVE_LAB = ROOT / "cleanroom code" / "python_env" / "vision_recognition_lab.py"
CHIP_ROOT = ROOT / "migrations" / "move back" / "chips"


def load_lab():
    module_name = "_active_vision_roi_anchor_test"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, ACTIVE_LAB)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _authoritative_runs(lab):
    if not CHIP_ROOT.is_dir():
        pytest.skip("three-chip saved-run authority corpus is not present")
    runs = []
    for chip_directory in sorted(CHIP_ROOT.glob("chip_*")):
        candidates = tuple(chip_directory.glob("cleanroom_run_evidence/*"))
        assert len(candidates) == 1
        run_directory = candidates[0]
        manifest = json.loads((run_directory / "manifest.json").read_text(encoding="utf-8"))
        runs.append((run_directory, manifest))
    assert tuple(manifest["run_id"] for _run, manifest in runs) == lab.STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS
    return tuple(runs)


def _capture_directory(run_directory, manifest, capture_id):
    revision = int(manifest["latest_by_capture"][capture_id]["revision"])
    return run_directory / "captures" / capture_id / f"revision_{revision:03d}"


def _first_selected(value):
    return value[0] if isinstance(value, list) else value


def _selected_line(selected, role):
    shape = _first_selected(selected[role])["shape"]
    return tuple(float(shape[key]) for key in ("x1", "y1", "x2", "y2"))


def _line_intersection(first, second):
    x1, y1, x2, y2 = first
    x3, y3, x4, y4 = second
    denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    assert abs(denominator) > 1e-9
    return (
        ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4))
        / denominator,
        ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4))
        / denominator,
    )


def _reviewed_anchor(selected, view):
    roles = (
        (
            "laser_top_long_edge_topview",
            "laser_bottom_long_edge_topview",
            "trench_side_left",
        )
        if view == "top"
        else (
            "laser_lasing_edge_sideview",
            "laser_air_edge_sideview",
            "laser_short_edge_sideview",
        )
    )
    if not all(role in selected for role in roles):
        return None
    first = _line_intersection(_selected_line(selected, roles[0]), _selected_line(selected, roles[2]))
    second = _line_intersection(_selected_line(selected, roles[1]), _selected_line(selected, roles[2]))
    return ((first[0] + second[0]) / 2.0, (first[1] + second[1]) / 2.0)


def test_structural_anchor_tracks_all_reviewed_geometry_in_exactly_the_three_chip_runs():
    lab = load_lab()
    errors = {"top": [], "side": []}
    detected_by_run = {}

    for run_directory, manifest in _authoritative_runs(lab):
        run_anchors = {}
        for capture_id, profile in lab.STRUCTURAL_ANCHOR_PROFILES.items():
            capture_directory = _capture_directory(run_directory, manifest, capture_id)
            gray = cv2.imread(str(capture_directory / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
            assert gray is not None
            anchor = lab.detect_structural_anchor(gray, capture_id)
            anchored = lab.anchored_default_rois(gray, capture_id)
            assert anchor is not None
            assert anchored is not None
            assert anchored.anchor == anchor
            if profile.view == "top":
                assert anchor.area_score is not None
                assert anchor.area_score >= lab.TOP_DARK_MIN_SCORE
                assert anchor.dark_threshold is not None
                assert anchor.silhouette_contours
                assert anchor.appendage_bounds is not None
                appendage_left, appendage_top, appendage_right, appendage_bottom = (
                    anchor.appendage_bounds
                )
                assert appendage_left < appendage_right
                assert appendage_top < appendage_bottom
                assert appendage_right == pytest.approx(anchor.x)
                assert (appendage_top + appendage_bottom) / 2.0 == pytest.approx(anchor.y)
            else:
                assert anchor.area_score is not None
                assert anchor.area_score >= lab.SIDE_BRIGHT_MIN_SCORE
                assert anchor.bright_threshold is not None
                assert anchor.silhouette_contours
                assert anchor.side_overhang_bounds is not None
                overhang_left, overhang_top, overhang_right, overhang_bottom = (
                    anchor.side_overhang_bounds
                )
                assert overhang_left < overhang_right
                assert overhang_top < overhang_bottom
                assert abs(overhang_right - anchor.x) <= 10.0
                assert all(
                    0.0 <= x < gray.shape[1] and 0.0 <= y < gray.shape[0]
                    for contour in anchor.silhouette_contours
                    for x, y in contour
                )
            run_anchors[capture_id] = anchor

            roles = tuple(role for role, _roi in anchored.role_rois)
            assert roles == tuple(row[0] for row in lab.STRUCTURAL_ANCHOR_ROI_TEMPLATES[capture_id])
            for _role, roi in anchored.role_rois:
                normalized = roi.normalized
                assert 0.0 <= normalized.x1 < normalized.x2 <= gray.shape[1]
                assert 0.0 <= normalized.y1 < normalized.y2 <= gray.shape[0]

            review = json.loads((capture_directory / "review.json").read_text(encoding="utf-8"))
            selected = review["review_session"]["selected_recognition"]
            reviewed = _reviewed_anchor(selected, profile.view)
            if reviewed is not None:
                errors[profile.view].append((abs(anchor.x - reviewed[0]), abs(anchor.y - reviewed[1])))
        detected_by_run[manifest["run_id"]] = run_anchors

    assert len(errors["top"]) == 24
    assert len(errors["side"]) == 18
    assert max(error[0] for error in errors["top"]) <= 14.0
    assert max(error[1] for error in errors["top"]) <= 10.0
    assert max(error[0] for error in errors["side"]) <= 7.0
    assert max(error[1] for error in errors["side"]) <= 13.0

    # The ball-focused images are blurred and have no accepted line roles.
    # Their detected chip anchor must nevertheless agree with the preceding
    # sharp image from the same camera pose.
    for run_anchors in detected_by_run.values():
        for focused, sharp in (("4.1.4", "4.1.3"), ("8.1.4", "8.1.3")):
            assert abs(run_anchors[focused].x - run_anchors[sharp].x) <= 30.0
            assert abs(run_anchors[focused].y - run_anchors[sharp].y) <= 20.0


def test_lab_authority_selector_loads_each_of_the_three_runs_separately():
    lab = load_lab()

    assert lab.DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_CHIP == "chip_2"
    assert lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER == ("chip_2", "chip_3", "chip_1")
    for chip_name in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        library = lab.load_structural_anchor_authority_library(CHIP_ROOT, chip_name=chip_name)
        assert len(library.positions) == 18
        assert len(library.images) == 18
        assert {image.batch for image in library.images} == {
            f"{lab.STRUCTURAL_ANCHOR_AUTHORITY_BATCH_PREFIX}{chip_name}"
        }
        assert all(
            CHIP_ROOT / chip_name in image.path.parents
            and not any(
                CHIP_ROOT / other_chip in image.path.parents
                for other_chip in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS
                if other_chip != chip_name
            )
            for image in library.images
        )


def test_authority_run_selector_switches_one_library_at_a_time():
    lab = load_lab()

    class Variable:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

    app = object.__new__(lab.VisionRecognitionLab)
    app.authority_chip_name = "chip_2"
    app._authority_run_display_to_chip = {
        f"{chip} | {run_id}": chip
        for chip, run_id in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS.items()
    }
    app.authority_run_var = Variable(
        next(display for display, chip in app._authority_run_display_to_chip.items() if chip == "chip_3")
    )
    app._loaded_run_directory = Path("old")
    reloads = []
    app.reload_library = lambda: reloads.append(app.authority_chip_name)

    lab.VisionRecognitionLab._on_authority_run_selected(app)

    assert app.authority_chip_name == "chip_3"
    assert app._loaded_run_directory is None
    assert reloads == ["chip_3"]


def test_structural_anchor_preserves_translation_and_fails_closed_without_a_shape():
    lab = load_lab()
    height = lab.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[1]
    width = lab.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[0]

    cases = (
        ("4.1.3", 1564, 1420, 525, 40, 240),
        ("3.1.2", 1016, 650, 182, 240, 20),
    )
    for capture_id, anchor_x, anchor_y, span, foreground, background in cases:
        source = np.full((height, width), background, dtype=np.uint8)
        y1 = round(anchor_y - span / 2)
        y2 = round(anchor_y + span / 2)
        source[y1:y2, :anchor_x] = foreground
        shifted = np.full_like(source, background)
        shifted[y1 + 60 : y2 + 60, : anchor_x + 80] = foreground
        if capture_id == "4.1.3":
            # Top-view contract: long dark rectangle to the left plus
            # independently sized upper and lower arms, with no right arm.
            source[anchor_y - 440 : anchor_y + 390, anchor_x : anchor_x + 360] = foreground
            shifted[
                anchor_y - 440 + 60 : anchor_y + 390 + 60,
                anchor_x + 80 : anchor_x + 360 + 80,
            ] = foreground

        first = lab.detect_structural_anchor(source, capture_id)
        second = lab.detect_structural_anchor(shifted, capture_id)
        assert first is not None and second is not None
        assert math.isclose(second.x - first.x, 80.0, abs_tol=1.0)
        assert math.isclose(second.y - first.y, 60.0, abs_tol=1.0)

    assert lab.detect_structural_anchor(np.zeros((height, width), dtype=np.uint8), "4.1.3") is None
    assert lab.detect_structural_anchor(np.zeros((12, 16), dtype=np.uint8), "4.1.3") is None
    assert lab.detect_structural_anchor(np.zeros((height, width), dtype=np.uint8), "2.2.1") is None


def test_top_dark_rectangle_segmentation_tolerates_nonproportional_clutter():
    lab = load_lab()
    height = lab.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[1]
    width = lab.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[0]
    anchor_x = 1564
    anchor_y = 1400

    clean = np.full((height, width), 235, dtype=np.uint8)
    clean[1260:1540, 250:anchor_x] = 35  # long left rectangular arm
    clean[720:1770, anchor_x : anchor_x + 310] = 48  # unequal upper/lower arms plus junction
    baseline = lab.detect_structural_anchor(clean, "4.1.3")
    assert baseline is not None
    assert baseline.area_score is not None and baseline.area_score >= lab.TOP_DARK_MIN_SCORE

    cluttered = clean.copy()
    for x in range(300, anchor_x + 310, 37):
        cv2.line(cluttered, (x, 650), (x, 1800), 245, 3)
    for y in range(780, 1740, 53):
        cv2.line(cluttered, (200, y), (anchor_x + 420, y), 12, 2)
    noisy = lab.detect_structural_anchor(cluttered, "4.1.3")
    assert noisy is not None
    assert abs(noisy.x - baseline.x) <= 12.0
    assert abs(noisy.y - baseline.y) <= 12.0


def test_three_chip_templates_do_not_invent_unreviewed_ball_one_top_rois():
    lab = load_lab()

    assert "ball_1_top_ball" not in {
        row[0]
        for capture_id in ("4.1.1", "4.1.2")
        for row in lab.STRUCTURAL_ANCHOR_ROI_TEMPLATES[capture_id]
    }
    assert tuple(row[0] for row in lab.STRUCTURAL_ANCHOR_ROI_TEMPLATES["4.1.4"]) == (
        "ball_1_top_ball",
    )


def test_lab_can_visibly_redetect_the_silhouette_and_restore_anchored_rois(monkeypatch):
    lab = load_lab()

    class Variable:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    app = object.__new__(lab.VisionRecognitionLab)
    app._source_gray_image = np.zeros((1944, 2592), dtype=np.uint8)
    app._selected_image = lab.VisionPositionImage("4.1.3", "", "test", Path("frame.bmp"))
    app._capture_id = "4.1.3"
    app._rois = [lab.VisionROI("edges", 1, 1, 5, 5)]
    app._structural_anchor = None
    app._recognition_item_role_overrides = {"old": "ignore"}
    app._selected_recognition_item_ids = {"old"}
    app._selected_recognition_item_order = ["old"]
    app._active_recognition_item_ids = {"old"}
    app._recognition_result = object()
    app.tool_status_var = Variable()
    app._populate_recognition_tree = lambda _result: None
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    recognition_calls = []
    app.run_recognition = lambda **kwargs: recognition_calls.append(kwargs)
    anchor = lab.StructuralAnchor("4.1.3", "top", 1500, 900, 500, 100, 100)
    role_rois = (("trench_side_left", lab.VisionROI("edges", 1400, 300, 1600, 1400)),)
    result = lab.AnchoredROIResult(anchor=anchor, role_rois=role_rois)
    monkeypatch.setattr(lab, "anchored_default_rois", lambda _image, _capture: result)

    returned = lab.VisionRecognitionLab.reanchor_current_image(app)

    assert returned == result
    assert app._structural_anchor == anchor
    assert app._rois == [role_rois[0][1]]
    assert recognition_calls == [{"preserve_view": True}]
    assert not app._recognition_item_role_overrides
    assert "top largest dark object and rectangle appendage" in app.tool_status_var.value


def test_top_anchor_overlay_draws_the_actual_dark_mask_and_junction():
    lab = load_lab()

    class BooleanVariable:
        def get(self):
            return True

    class Canvas:
        def __init__(self):
            self.lines = []
            self.text = []

        def create_line(self, *coordinates, **options):
            self.lines.append((coordinates, options))

        def create_text(self, *coordinates, **options):
            self.text.append((coordinates, options))

        def tag_raise(self, _tag):
            return None

    app = object.__new__(lab.VisionRecognitionLab)
    app._structural_anchor = lab.StructuralAnchor(
        "4.1.3",
        "top",
        1500,
        900,
        500,
        100,
        100,
        area_score=0.82,
        dark_threshold=153.0,
        silhouette_contours=(
            ((400.0, 650.0), (1500.0, 650.0), (1500.0, 1150.0), (400.0, 1150.0), (400.0, 650.0)),
        ),
        appendage_bounds=(900.0, 650.0, 1500.0, 1150.0),
    )
    app.show_structural_anchor_var = BooleanVariable()
    app._display_subsample = 1.0
    app._image_to_canvas_point = lambda x, y: (x, y)
    app.image_canvas = Canvas()

    lab.VisionRecognitionLab._draw_structural_anchor_overlay(app)

    assert len(app.image_canvas.lines) == 4
    assert len(app.image_canvas.lines[0][0]) == 10
    assert "dash" not in app.image_canvas.lines[0][1]
    assert len(app.image_canvas.lines[1][0]) == 10
    assert app.image_canvas.lines[1][1]["dash"] == (7, 3)
    assert app.image_canvas.lines[1][1]["fill"] == "#ffe45c"
    labels = [options["text"] for _coordinates, options in app.image_canvas.text]
    assert labels == [
        "TOP RECTANGLE / ROI GUIDE",
        "LARGEST BLACK OBJECT <= 153 | 0.82",
    ]


def test_side_anchor_overlay_draws_the_actual_bright_chip_contour():
    lab = load_lab()

    class BooleanVariable:
        def get(self):
            return True

    class Canvas:
        def __init__(self):
            self.lines = []
            self.text = []

        def create_line(self, *coordinates, **options):
            self.lines.append((coordinates, options))

        def create_text(self, *coordinates, **options):
            self.text.append((coordinates, options))

        def tag_raise(self, _tag):
            return None

    app = object.__new__(lab.VisionRecognitionLab)
    app._structural_anchor = lab.StructuralAnchor(
        "2.1.2",
        "side",
        1428,
        1400,
        36,
        100,
        100,
        area_score=0.88,
        bright_threshold=141.0,
        silhouette_contours=(
            ((900.0, 1380.0), (1428.0, 1382.0), (1426.0, 1420.0), (900.0, 1418.0), (900.0, 1380.0)),
        ),
        side_overhang_bounds=(900.0, 1380.0, 1428.0, 1420.0),
    )
    app.show_structural_anchor_var = BooleanVariable()
    app._display_subsample = 1.0
    app._image_to_canvas_point = lambda x, y: (x, y)
    app.image_canvas = Canvas()

    lab.VisionRecognitionLab._draw_structural_anchor_overlay(app)

    assert len(app.image_canvas.lines) == 4
    assert len(app.image_canvas.lines[0][0]) == 10
    assert "dash" not in app.image_canvas.lines[0][1]
    labels = [options["text"] for _coordinates, options in app.image_canvas.text]
    assert labels == [
        "SIDE OVERHANG / ROI GUIDE",
        "BRIGHT CHIP IN BLACK CAVITY >= 141 | 0.88",
    ]


def test_fit_and_actual_size_controls_switch_view_modes():
    lab = load_lab()
    app = object.__new__(lab.VisionRecognitionLab)
    app._source_photo_image = object()
    app._fit_to_window = False
    app._view_scale = 2.0
    renders = []
    app._render_current_image = lambda: renders.append((app._fit_to_window, app._view_scale))

    lab.VisionRecognitionLab._fit_image_to_window(app)
    assert renders[-1] == (True, None)

    lab.VisionRecognitionLab._show_actual_size(app)
    assert renders[-1] == (False, 1.0)
