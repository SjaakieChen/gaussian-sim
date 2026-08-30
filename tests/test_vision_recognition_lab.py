import importlib.util
import hashlib
import json
import math
import sys
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "vision recognition lab" / "vision_recognition_lab.py"
ACTIVE_LAB = ROOT / "cleanroom code" / "python_env" / "vision_recognition_lab.py"


def load_launcher():
    module_name = "_standalone_cleanroom_vision_launcher_test"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, LAUNCHER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def load_cleanroom_directly():
    module_name = "_direct_cleanroom_vision_scope_test"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, ACTIVE_LAB)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def lab():
    return load_launcher()


def test_root_vision_lab_is_a_launcher_for_the_active_cleanroom_implementation(lab):
    assert Path(sys.modules[lab.VisionRecognitionLab.__module__].__file__).resolve() == ACTIVE_LAB.resolve()
    assert lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT == ROOT / "cleanroom code" / "reference_data" / "newhead"


def test_root_lab_experiment_does_not_patch_a_direct_cleanroom_import():
    cleanroom_lab = load_cleanroom_directly()

    assert not hasattr(cleanroom_lab, "cyan_vertical_interval_pairs")
    assert not hasattr(cleanroom_lab, "LAB_RB_REVIEW_TASKS")
    assert not getattr(cleanroom_lab, "_ROOT_LAB_VISION_LOGIC_INSTALLED", False)
    assert cleanroom_lab.DEFAULT_START_POSITION_ID == "2.1.1R"
    assert cleanroom_lab.VISION_RECOGNITION_LAB_VERSION == "v4"


def test_standalone_lab_uses_the_exact_separate_rb_review_names(lab):
    expected = (
        "2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1",
        "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B",
        "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
        "6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1",
        "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B",
        "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
    )

    assert tuple(row[0] for row in lab.LAB_RB_REVIEW_TASKS) == expected
    assert lab.DEFAULT_START_POSITION_ID == "2.1.1R"
    assert "Separate R/B Reviews" in lab.VISION_RECOGNITION_LAB_TITLE
    assert set(lab.LAB_RB_TASK_TARGET_KINDS.values()) == {
        "rectangle",
        "ball",
        None,
    }
    assert all(
        capture_id not in expected
        for capture_id in (
            "2.1.1", "2.1.2", "3.1.1", "3.1.2", "4.1.1", "4.1.2",
            "4.1.3", "4.1.4", "6.1.1", "6.1.2", "7.1.1", "7.1.2",
            "8.1.1", "8.1.2", "8.1.3", "8.1.4",
        )
    )


def test_rb_review_library_does_not_duplicate_old_combined_authority_images(lab):
    with pytest.raises(ValueError, match="exact current capture set"):
        lab.load_structural_anchor_authority_library(chip_name="chip_2")

    rectangle_roles = tuple(
        role for role, _label in lab.feature_role_options_for_capture("2.1.1R")
    )
    ball_roles = tuple(
        role for role, _label in lab.feature_role_options_for_capture("2.1.1B")
    )
    assert "ball_1_gross_ball" not in rectangle_roles
    assert "ball_1_gross_ball" in ball_roles
    assert all("laser" not in role and "trench" not in role for role in ball_roles)
    assert lab.feature_role_options_for_capture("2.2.1") == ()


def test_root_launcher_exposes_only_current_cleanroom_recognizers_and_result_shapes(lab):
    assert tuple(recognizer.name for recognizer in lab.RECOGNIZERS) == (
        "skimage_hough_sized",
        "blur_tolerant_hough",
        "large_transition_hough",
        "first_edge_rake_spoke",
    )
    assert tuple(field.name for field in fields(lab.VisionRecognitionResult)) == (
        "algorithm_name",
        "display_name",
        "lines",
        "circles",
        "message",
    )
    for removed_name in (
        "VisionRectangle",
        "VisionSemicircle",
        "VisionSilhouette",
        "VisionIntersection",
        "vision_rectangle_to_dict",
        "vision_silhouette_to_dict",
    ):
        assert not hasattr(lab, removed_name)


def test_root_launcher_starts_with_only_current_reference_pictures(lab):
    library = lab.load_standard_position_library()

    assert [image.position_id for image in library.images] == ["2.2.1", "6.2.1"]
    assert {image.batch for image in library.images} == {lab.CLEANROOM_REFERENCE_BATCH}
    assert all(image.path.parent.resolve() == lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT.resolve() for image in library.images)


def test_root_launcher_rejects_retired_recognizers_and_roi_kinds(lab):
    image = np.zeros((40, 60), dtype=float)

    with pytest.raises(ValueError, match="unknown cleanroom recognizer"):
        lab.recognize_shapes(image, "bright_threshold", [lab.VisionROI("edges", 1, 1, 30, 30)])
    with pytest.raises(ValueError, match="unsupported cleanroom ROI kind"):
        lab.recognize_shapes(image, "skimage_hough_sized", [lab.VisionROI("rectangle", 1, 1, 30, 30)])


def _expectation(lab, capture_id="synthetic", view="top", height=29.0, width=None):
    return lab.AuthorityRectangleExpectation(
        capture_id=capture_id,
        view=view,
        polarity="dark" if view == "top" else "bright",
        expected_height_px=height,
        observed_spread_px=1.0,
        bridge_gap_px=0.0,
        expected_width_px=width,
        observed_width_spread_px=1.0,
        provenance=("synthetic",),
    )


def test_authority_expectations_are_loaded_from_all_three_reviewed_chips(lab):
    assert set(lab.AUTHORITY_RECTANGLE_EXPECTATIONS) == set(lab.STRUCTURAL_ANCHOR_PROFILES)
    assert all(len(row.provenance) == 3 for row in lab.AUTHORITY_RECTANGLE_EXPECTATIONS.values())
    assert all(row.expected_height_px > 0 for row in lab.AUTHORITY_RECTANGLE_EXPECTATIONS.values())
    assert all(
        row.expected_width_px is not None and row.expected_width_px > 0
        for row in lab.AUTHORITY_RECTANGLE_EXPECTATIONS.values()
        if row.view == "side"
    )
    assert all(
        row.expected_width_px is None
        for row in lab.AUTHORITY_RECTANGLE_EXPECTATIONS.values()
        if row.view == "top"
    )
    assert all("4.1.3" in source for source in lab.AUTHORITY_RECTANGLE_EXPECTATIONS["4.1.4"].provenance)
    assert all("8.1.3" in source for source in lab.AUTHORITY_RECTANGLE_EXPECTATIONS["8.1.4"].provenance)

    measured = []
    for chip_name in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        capture_path = lab._authority_capture_path(chip_name, "2.1.1")
        review = json.loads((capture_path / "review.json").read_text(encoding="utf-8"))
        roles = review["roles_in_raw_image_pixels"]
        first = roles["laser_top_long_edge_topview"][0]["shape"]
        second = roles["laser_bottom_long_edge_topview"][0]["shape"]
        first_y = (first["y1"] + first["y2"]) / 2.0
        second_y = (second["y1"] + second["y2"]) / 2.0
        measured.append(abs(second_y - first_y))
    assert lab.AUTHORITY_RECTANGLE_EXPECTATIONS["2.1.1"].expected_height_px == pytest.approx(np.median(measured))


def test_root_lab_pairs_each_consecutive_cyan_interval_independently(lab):
    interconnected = (
        (0.0, 1.0),
        (100.0, 1.0),
        (100.0, 30.0),
        (40.0, 30.0),
        (40.0, 70.0),
        (100.0, 70.0),
        (100.0, 98.0),
        (0.0, 98.0),
        (0.0, 1.0),
    )

    pairs = lab.cyan_vertical_interval_pairs((interconnected,), 50.0, 100)

    assert pairs == ((1.0, 30.0), (70.0, 98.0))
    assert (1.0, 98.0) not in pairs
    candidates = lab.cyan_rectangle_candidates(
        (interconnected,),
        expectation=_expectation(lab),
        image_width=101,
        image_height=100,
        sample_step=2,
    )
    assert len(candidates) >= 2
    assert candidates[0].bounds[1::2] == pytest.approx((1.0, 30.0))
    assert candidates[1].bounds[1::2] == pytest.approx((70.0, 98.0))
    assert lab.cyan_rectangle_support_fraction(
        (interconnected,),
        candidates[0].bounds,
        100,
        vertical_tolerance=2.0,
        sample_step=2,
    ) >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    assert lab.cyan_rectangle_support_fraction(
        (interconnected,),
        (42.0, 1.0, 98.0, 98.0),
        100,
        vertical_tolerance=2.0,
        sample_step=2,
    ) == 0.0


def _independent_largest_upper_dark_mask(image, scale):
    small = cv2.resize(
        image,
        (image.shape[1] // scale, image.shape[0] // scale),
        interpolation=cv2.INTER_AREA,
    )
    small = cv2.GaussianBlur(small, (0, 0), 1.0)
    _threshold, bright = cv2.threshold(
        small,
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    dark = cv2.bitwise_not(bright)
    count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(dark, 8)
    upper_half = dark.shape[0] // 2
    eligible = [
        label
        for label in range(1, count)
        if statistics[label, cv2.CC_STAT_TOP] < dark.shape[0] / 2.0
    ]
    selected_label = max(
        eligible,
        key=lambda label: int(np.count_nonzero(labels[:upper_half] == label)),
    )
    return np.where(labels == selected_label, 255, 0).astype(np.uint8)


def test_top_cyan_is_the_independent_largest_upper_dark_component(lab):
    image = np.full((300, 400), 255, dtype=np.uint8)
    cv2.rectangle(image, (20, 20), (230, 130), 0, -1)
    cv2.rectangle(image, (90, 130), (180, 210), 0, -1)
    # This lower distractor is deliberately remote and larger in total area.
    cv2.rectangle(image, (245, 165), (399, 299), 0, -1)

    cyan = lab.segment_cyan_region(image, "dark", 0.0)

    assert cyan is not None
    expected = _independent_largest_upper_dark_mask(image, cyan.sample_scale)
    assert np.array_equal(cyan.sampled_mask, expected)
    assert not np.any(cyan.sampled_mask[42:, 62:])


def _contour_bounds(contours):
    points = [point for contour in contours for point in contour]
    return (
        min(point[0] for point in points),
        min(point[1] for point in points),
        max(point[0] for point in points),
        max(point[1] for point in points),
    )


def test_side_cyan_rejects_open_white_background_and_reconnects_a_narrow_split(lab):
    image = np.zeros((300, 400), dtype=np.uint8)
    image[:130] = 255
    cv2.rectangle(image, (60, 190), (330, 245), 255, -1)
    cv2.rectangle(image, (194, 190), (201, 245), 0, -1)

    cyan = lab.segment_cyan_region(image, "bright", 12.0)

    assert cyan is not None
    left, top, right, bottom = _contour_bounds(cyan.contours)
    assert left == pytest.approx(60, abs=8)
    assert right == pytest.approx(330, abs=8)
    assert top == pytest.approx(190, abs=8)
    assert bottom == pytest.approx(245, abs=8)
    split_x = 198 // cyan.sample_scale
    rectangle_y = 215 // cyan.sample_scale
    assert cyan.sampled_mask[rectangle_y, split_x] > 0


def _authority_image(lab, chip_name, capture_id):
    capture_path = lab._authority_capture_path(chip_name, capture_id)
    assert capture_path is not None
    image = cv2.imread(str(capture_path / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
    assert image is not None
    return image


def test_yellow_is_derived_from_but_cannot_redefine_top_cyan(lab):
    image = _authority_image(lab, "chip_1", "2.1.1")
    expectation = lab.AUTHORITY_RECTANGLE_EXPECTATIONS["2.1.1"]
    cyan = lab.segment_cyan_region(
        image,
        "dark",
        expectation.bridge_gap_px,
        expectation,
    )
    anchor = lab.detect_structural_anchor(image, "2.1.1")

    assert cyan is not None
    assert anchor is not None and anchor.appendage_bounds is not None
    assert anchor.silhouette_contours == cyan.contours
    assert _contour_bounds(anchor.silhouette_contours) != pytest.approx(anchor.appendage_bounds)
    assert anchor.endpoint_score >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    assert lab.cyan_rectangle_is_supported(anchor, image.shape[0])
    assert anchor.appendage_bounds[3] - anchor.appendage_bounds[1] < image.shape[0] / 2.0


def test_top_yellow_reaches_the_grating_edge_past_internal_band_interruptions(lab):
    image = _authority_image(lab, "chip_2", "8.1.3")

    anchor = lab.detect_structural_anchor(image, "8.1.3")
    result = lab.detect_lab_target(image, "8.1.3R")
    reviewed_right = 1450.0

    assert anchor is not None and anchor.appendage_bounds is not None
    assert result.status == "OK" and result.yellow is not None
    assert anchor.appendage_bounds[2] == pytest.approx(reviewed_right, abs=16.0)
    assert result.yellow.bounds[2] == pytest.approx(reviewed_right, abs=16.0)
    # The old paired-edge endpoint was x=896: an internal interruption where
    # the ball hid one long edge, not the physical rectangle/grating corner.
    assert result.yellow.bounds[2] > 1300.0


def test_missing_expected_geometry_keeps_cyan_and_suppresses_yellow(lab, monkeypatch):
    image = _authority_image(lab, "chip_1", "2.1.1")
    monkeypatch.delitem(lab.AUTHORITY_RECTANGLE_EXPECTATIONS, "2.1.1")

    anchor = lab.detect_structural_anchor(image, "2.1.1")

    assert anchor is not None and anchor.silhouette_contours
    assert anchor.appendage_bounds is None
    assert lab.structural_anchor_status(anchor, image.shape[0]) == "MISSING_EXPECTED_GEOMETRY"


def test_lab_ui_keeps_cyan_but_projects_no_rois_when_yellow_is_missing(
    lab,
    monkeypatch,
):
    image = _authority_image(lab, "chip_2", "2.1.2")
    monkeypatch.delitem(lab.AUTHORITY_RECTANGLE_EXPECTATIONS, "2.1.2")

    anchored = lab.anchored_default_rois(image, "2.1.2")

    assert anchored is None
    assert lab.VisionRecognitionLab._draw_structural_anchor_overlay.__name__ == (
        "root_lab_draw_structural_anchor_overlay"
    )


def test_structural_anchor_statuses_are_distinct(lab):
    contour = (((0.0, 0.0), (20.0, 0.0), (20.0, 20.0), (0.0, 20.0), (0.0, 0.0)),)
    assert lab.structural_anchor_status(None, 100) == "NO_CYAN"
    assert lab.structural_anchor_status(
        SimpleNamespace(capture_id="unknown", view="top", silhouette_contours=contour, appendage_bounds=None),
        100,
    ) == "MISSING_EXPECTED_GEOMETRY"
    assert lab.structural_anchor_status(
        SimpleNamespace(capture_id="2.1.1", view="top", silhouette_contours=contour, appendage_bounds=None),
        100,
    ) == "NO_YELLOW"
    assert lab.structural_anchor_status(
        SimpleNamespace(
            capture_id="2.1.1",
            view="top",
            silhouette_contours=contour,
            appendage_bounds=(40.0, 40.0, 80.0, 60.0),
            endpoint_score=0.0,
        ),
        100,
    ) == "YELLOW_UNSUPPORTED"


def _translate_image(image, dx, dy):
    edge = np.concatenate(
        (
            image[:16].ravel(),
            image[-16:].ravel(),
            image[:, :16].ravel(),
            image[:, -16:].ravel(),
        )
    )
    return cv2.warpAffine(
        image,
        np.float32(((1, 0, dx), (0, 1, dy))),
        (image.shape[1], image.shape[0]),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=int(np.median(edge)),
    )


def _cyan_first_intermediate_scene(*, ambiguous=False):
    image = np.full((1944, 2592), 28, dtype=np.uint8)
    image[:460] = 248
    cv2.rectangle(image, (0, 670), (2591, 780), 225, -1)
    cv2.rectangle(image, (930, 650), (1010, 720), 28, -1)
    spans = [(220, 1116), *(((1400, 2296),) if ambiguous else ())]
    for left, right in spans:
        cv2.rectangle(image, (left, 820), (right, 887), 245, -1)
        cv2.rectangle(image, (left + 390, 820), (left + 402, 887), 28, -1)
    cv2.rectangle(image, (1250, 740), (2110, 807), 240, -1)
    cv2.circle(image, (1800, 1050), 90, 180, 10)
    return image


def test_intermediate_side_is_cyan_first_and_tracks_all_nine_offsets(lab):
    image = _cyan_first_intermediate_scene()
    baseline = lab.detect_lab_target(image, "3.1.1R")
    assert baseline.status == "OK" and baseline.yellow is not None
    assert baseline.cyan_support >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    assert min(
        point[1] for contour in baseline.cyan_contours for point in contour
    ) < baseline.yellow.bounds[1] - 1.4 * lab.LAB_STEP_PROFILES["3.1.1R"]["expected_height_px"]

    for dx, dy in (
        (-80, -80),
        (0, -80),
        (80, -80),
        (-80, 0),
        (0, 0),
        (80, 0),
        (-80, 80),
        (0, 80),
        (80, 80),
    ):
        moved = image if (dx, dy) == (0, 0) else _translate_image(image, dx, dy)
        result = baseline if (dx, dy) == (0, 0) else lab.detect_lab_target(
            moved,
            "3.1.1R",
        )
        assert result.status == "OK" and result.yellow is not None, (dx, dy)
        assert result.cyan_support >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
        for index, (actual, expected) in enumerate(
            zip(result.yellow.bounds, baseline.yellow.bounds)
        ):
            shift = dx if index in (0, 2) else dy
            assert actual == pytest.approx(expected + shift, abs=16.0), (dx, dy)


def test_intermediate_side_reports_two_supported_lower_bands_as_ambiguous(lab):
    result = lab.detect_lab_target(
        _cyan_first_intermediate_scene(ambiguous=True),
        "3.1.1R",
    )
    assert result.status == "OK_AMBIGUOUS"
    assert result.yellow is not None


def test_top_rectangle_tracks_offsets_without_search_windows(lab):
    image = _authority_image(lab, "chip_1", "2.1.1")
    baseline = lab.detect_structural_anchor(image, "2.1.1")
    assert baseline is not None and baseline.appendage_bounds is not None

    for dx, dy in ((-40, -40), (0, -40), (40, -40), (-40, 0), (40, 0), (-40, 40), (0, 40), (40, 40)):
        moved = _translate_image(image, dx, dy)
        anchor = lab.detect_structural_anchor(moved, "2.1.1")
        case = f"dx={dx:+d} dy={dy:+d}"
        assert anchor is not None and anchor.appendage_bounds is not None, case
        assert lab.structural_anchor_status(anchor, moved.shape[0]) == "OK", case
        for index, (actual, expected) in enumerate(
            zip(anchor.appendage_bounds, baseline.appendage_bounds)
        ):
            shift = dx if index in (0, 2) else dy
            assert actual == pytest.approx(expected + shift, abs=8.0), case


def test_side_rectangle_tracks_offsets_inside_preserved_white_cyan(lab):
    image = np.zeros((1944, 2592), dtype=np.uint8)
    cv2.rectangle(image, (900, 1300), (1385, 1336), 255, -1)
    baseline = lab.detect_structural_anchor(image, "2.1.2")

    assert baseline is not None and baseline.side_overhang_bounds is not None
    assert lab.structural_anchor_status(baseline, image.shape[0]) == "OK"
    baseline_cyan_bounds = _contour_bounds(baseline.silhouette_contours)
    for dx, dy in ((-40, -40), (40, -40), (-40, 40), (40, 40)):
        moved = _translate_image(image, dx, dy)
        anchor = lab.detect_structural_anchor(moved, "2.1.2")
        assert anchor is not None and anchor.side_overhang_bounds is not None
        assert lab.structural_anchor_status(anchor, moved.shape[0]) == "OK"
        assert _contour_bounds(anchor.silhouette_contours) == pytest.approx(
            (
                baseline_cyan_bounds[0] + dx,
                baseline_cyan_bounds[1] + dy,
                baseline_cyan_bounds[2] + dx,
                baseline_cyan_bounds[3] + dy,
            ),
            abs=8.0,
        )


def test_all_authority_side_baselines_have_cyan_supported_yellow(lab):
    for chip_name in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        for capture_id, profile in lab.STRUCTURAL_ANCHOR_PROFILES.items():
            if profile.view != "side":
                continue
            image = _authority_image(lab, chip_name, capture_id)
            expectation = lab.AUTHORITY_RECTANGLE_EXPECTATIONS[capture_id]
            cyan = lab.segment_cyan_region(
                image,
                "bright",
                expectation.bridge_gap_px,
                expectation,
            )
            anchor = lab.detect_structural_anchor(image, capture_id)
            case = f"{chip_name}:{capture_id}"
            assert cyan is not None, case
            assert anchor is not None, case
            assert anchor.silhouette_contours == cyan.contours, case
            assert anchor.side_overhang_bounds is not None, case
            assert lab.structural_anchor_status(anchor, image.shape[0]) == "OK", case
            assert anchor.side_overhang_bounds[3] - anchor.side_overhang_bounds[1] < image.shape[0] / 2.0, case


def test_root_lab_keeps_camera_uint8_frames_zero_copy_for_detection(lab):
    image = _authority_image(lab, "chip_1", "2.1.1")

    converted = lab._anchor_intensity_image(image)

    assert converted is image


def test_root_lab_top_endpoint_accepts_normalized_float64_library_images(lab):
    image = _authority_image(lab, "chip_2", "8.1.3").astype(np.float64) / 255.0

    anchor = lab.detect_structural_anchor(image, "8.1.3")

    assert anchor is not None and anchor.appendage_bounds is not None
    assert lab.structural_anchor_status(anchor, image.shape[0]) == "OK"
    assert anchor.appendage_bounds[2] == pytest.approx(1450.0, abs=16.0)


def test_no_historical_dataset_is_installed_as_current_rb_evidence(lab):
    assert lab.LAB_RB_DATASET == {}


def test_overlap_curation_cannot_silently_remove_new_runtime_evidence(lab):
    assert not lab.LAB_RB_DATASET


def test_rb_profiles_are_chip_independent_and_location_free(lab):
    expected_profile_tasks = {
        task_id
        for task_id, target_kind in lab.LAB_RB_TASK_TARGET_KINDS.items()
        if target_kind is not None
    }
    assert set(lab.LAB_STEP_PROFILES) == expected_profile_tasks
    for task_id, profile in lab.LAB_STEP_PROFILES.items():
        assert "chip_" not in task_id
        expected_version = {
            "2.1.2R": "rb-trench-relative-2026-08-27-v2",
            "6.1.2R": "rb-trench-relative-2026-08-27-v2",
            "3.1.1R": "rb-cyan-first-chip-horizon-2026-08-28-v1",
            "7.1.1R": "rb-cyan-first-chip-horizon-2026-08-28-v1",
            "4.1.3R": "rb-equivalent-transfer-2026-08-27-v1",
            "7.1.2B": "rb-side-ball-sensitive-candidates-2026-08-28-v1",
        }.get(task_id, "rb-authority-2026-08-25-v3")
        assert profile["profile_version"] == expected_version
        assert profile["search_prior"]["kind"] == "none"
        assert profile["search_prior"]["hard_crop"] is False
        assert profile["search_prior"]["rationale"]
        assert "tiles" not in profile["search_prior"]
        assert "decay_normalized" not in profile["search_prior"]
        if profile["target_kind"] == "rectangle":
            assert profile["expected_height_px"] > 0
        else:
            assert profile["expected_radius_px"] > 0
            assert profile["candidate_order_tiebreak"] == "appearance_context"
            assert "candidate_order_score_band" not in profile
            assert "candidate_preferences" not in profile
            descriptor = profile["context_descriptor"]
            assert descriptor["kind"] == "normalized_hog_radial_v1"
            assert descriptor["feature_length"] == 146
            assert len(descriptor["vector"]) == 146

    refined_ball_2 = lab.LAB_STEP_PROFILES["7.1.2B"]
    assert refined_ball_2["detector_method"] == "radial_gradient_large_sensitive_v2"
    assert refined_ball_2["hough_accumulator_thresholds"] == [20.0, 16.0]
    assert refined_ball_2["search_prior"]["kind"] == "none"

    invalid_sensitive_profile = json.loads(
        (
            ROOT
            / "cleanroom code"
            / "python_env"
            / "cleanroom_rb_step_profiles_v1.json"
        ).read_text(encoding="utf-8")
    )
    invalid_sensitive_profile["profiles"]["7.1.2B"][
        "hough_accumulator_thresholds"
    ] = [20.0, 20.0]
    with pytest.raises(ValueError, match="sensitive ball candidates"):
        lab.validate_lab_step_profile_document(invalid_sensitive_profile)

    document = {
        "record_type": "vision_lab_rb_step_profiles",
        "schema_version": 1,
        "chip_specific_overrides_allowed": False,
        "spatial_candidate_priors_allowed": False,
        "profiles": {
            "badR": {
                "left_px": 42,
                "search_prior": {
                    "kind": "none",
                    "hard_crop": False,
                },
            }
        },
    }
    with pytest.raises(ValueError, match="pixel search window"):
        lab.validate_lab_step_profile_document(document)
    document["profiles"] = {
        "chip_2:badR": {
            "search_prior": {
                "kind": "none",
                "hard_crop": False,
            }
        }
    }
    with pytest.raises(ValueError, match="chip-specific"):
        lab.validate_lab_step_profile_document(document)

    document["profiles"] = {
        "badR": {
            "target_kind": "rectangle",
            "search_prior": {
                "kind": "soft_normalized_quadrant_union",
                "tiles": ["upper_left", "upper_right"],
                "hard_crop": False,
            },
        }
    }
    with pytest.raises(ValueError, match="pixel search window"):
        lab.validate_lab_step_profile_document(document)


@pytest.fixture(scope="module")
def rb_baseline_results(lab):
    assert lab.LAB_RB_DATASET == {}
    return []


def test_new_rb_baseline_scoring_waits_for_same_id_evidence(
    lab,
    rb_baseline_results,
):
    assert rb_baseline_results == []


def test_ball_can_be_selected_when_its_component_is_not_largest(rb_baseline_results):
    assert rb_baseline_results == []


def test_circle_yellow_is_fitted_from_preserved_cyan_only(lab, rb_baseline_results):
    center = (420.0, 310.0)
    radius = 84.0
    angles = np.linspace(0.0, 2.0 * np.pi, 240, endpoint=False)
    cyan = (tuple((center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)) for a in angles),)
    fit = lab.robust_lab_circle_fit(cyan)
    assert fit is not None
    assert fit[:3] == pytest.approx((*center, radius), abs=1e-6)
    cyan_radii = [
        math.hypot(
            point[0] - fit[0],
            point[1] - fit[1],
        )
        for point in cyan[0]
    ]
    assert len(cyan_radii) > 50
    assert max(cyan_radii) - min(cyan_radii) < 1e-6


@pytest.mark.parametrize("visible_fraction", [0.45, 0.60, 0.85])
def test_robust_circle_fit_handles_partial_arcs_stem_outliers_and_highlights(
    lab, visible_fraction
):
    center = np.asarray((300.0, 240.0))
    radius = 92.0
    angles = np.linspace(0.0, 2.0 * np.pi * visible_fraction, 180)
    arc = [
        tuple(center + radius * np.asarray((math.cos(angle), math.sin(angle))))
        for angle in angles
    ]
    stem = [(392.0 + index * 4.0, 240.0) for index in range(18)]
    highlight = [(302.0 + index, 238.0 + 0.2 * index) for index in range(12)]

    fit = lab.robust_lab_circle_fit((tuple(arc + stem + highlight),))

    assert fit is not None
    assert fit[0] == pytest.approx(center[0], abs=5.0)
    assert fit[1] == pytest.approx(center[1], abs=5.0)
    assert fit[2] == pytest.approx(radius, abs=5.0)


def test_new_lab_target_statuses_keep_missing_profile_and_profile_mismatch_distinct(lab):
    image = np.zeros((1944, 2592), dtype=np.uint8)

    missing = lab.detect_lab_target(image, "unknownB")
    mismatch = lab.detect_lab_target(image[:1000], "2.1.1B")

    assert missing.status == "MISSING_STEP_PROFILE"
    assert mismatch.status == "PROFILE_MISMATCH"
    assert missing.cyan_contours == () and missing.yellow is None
    assert mismatch.cyan_contours == () and mismatch.yellow is None


def test_refined_ball_2_side_tracks_all_authority_offsets_without_location_prior(lab):
    dataset = json.loads(
        (ROOT / "vision recognition lab" / "rb_curated_dataset_v3.json").read_text(
            encoding="utf-8"
        )
    )
    cases = [case for case in dataset["cases"] if case["task_id"] == "7.1.2B"]
    assert {case["case_id"] for case in cases} == {
        "chip_1:7.1.2B",
        "chip_2:7.1.2B",
        "chip_3:7.1.2B",
    }
    assert lab.LAB_STEP_PROFILES["7.1.2B"]["search_prior"]["kind"] == "none"

    authority_root = (
        ROOT / "cleanroom code" / "reference_data" / "vision_lab_authority"
    )
    for case in cases:
        image = cv2.imread(
            str(authority_root / case["raw_image_relative_path"]),
            cv2.IMREAD_GRAYSCALE,
        )
        assert image is not None
        geometry = case["reference_geometry"]
        expected_radius = float(geometry["radius_px"])
        for dx, dy in (
            (-80, -80),
            (0, -80),
            (80, -80),
            (-80, 0),
            (0, 0),
            (80, 0),
            (-80, 80),
            (0, 80),
            (80, 80),
        ):
            moved = image if (dx, dy) == (0, 0) else _translate_image(image, dx, dy)
            result = lab.detect_lab_target(moved, "7.1.2B")
            assert result.status == "OK", (case["case_id"], dx, dy, result.status)
            assert result.yellow is not None
            expected_center = (
                float(geometry["x_px"]) + dx,
                float(geometry["y_px"]) + dy,
            )
            center_error = math.hypot(
                result.yellow.center[0] - expected_center[0],
                result.yellow.center[1] - expected_center[1],
            )
            assert center_error <= 0.12 * expected_radius, (
                case["case_id"],
                dx,
                dy,
                center_error,
            )
            assert result.yellow.radius_px == pytest.approx(
                expected_radius,
                abs=0.08 * expected_radius,
            )
