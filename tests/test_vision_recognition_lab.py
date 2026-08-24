import importlib.util
import sys
from dataclasses import fields
from pathlib import Path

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


def test_root_vision_lab_is_a_launcher_for_the_active_cleanroom_implementation():
    lab = load_launcher()

    assert Path(sys.modules[lab.VisionRecognitionLab.__module__].__file__).resolve() == ACTIVE_LAB.resolve()
    assert lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT == ROOT / "cleanroom code" / "reference_data" / "newhead"


def test_root_lab_experiment_does_not_patch_a_direct_cleanroom_import():
    cleanroom_lab = load_cleanroom_directly()

    assert not hasattr(cleanroom_lab, "cyan_vertical_interval_pairs")
    assert not getattr(cleanroom_lab, "_ROOT_LAB_VISION_LOGIC_INSTALLED", False)


def test_root_launcher_exposes_only_current_cleanroom_recognizers_and_result_shapes():
    lab = load_launcher()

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


def test_root_launcher_starts_with_only_the_twelve_current_reference_pictures():
    lab = load_launcher()

    library = lab.load_standard_position_library()

    assert len(library.images) == 12
    assert {image.batch for image in library.images} == {lab.CLEANROOM_REFERENCE_BATCH}
    assert all(image.path.parent.resolve() == lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT.resolve() for image in library.images)


def test_root_launcher_rejects_retired_recognizers_and_roi_kinds():
    lab = load_launcher()
    image = np.zeros((40, 60), dtype=float)

    with pytest.raises(ValueError, match="unknown cleanroom recognizer"):
        lab.recognize_shapes(image, "bright_threshold", [lab.VisionROI("edges", 1, 1, 30, 30)])
    with pytest.raises(ValueError, match="unsupported cleanroom ROI kind"):
        lab.recognize_shapes(image, "skimage_hough_sized", [lab.VisionROI("rectangle", 1, 1, 30, 30)])


def test_root_lab_pairs_each_cyan_interval_instead_of_using_outer_extrema():
    lab = load_launcher()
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
    assert all(
        bottom - top < 100 * lab.LASER_RECTANGLE_MAX_HEIGHT_FRACTION
        for top, bottom in pairs
    )

    candidates = lab.cyan_rectangle_candidates(
        (interconnected,),
        anchor_x=100.0,
        coarse_y=15.5,
        expected_span=29.0,
        image_width=101,
        image_height=100,
        sample_step=2,
    )
    assert candidates
    assert candidates[0].bounds[1] == pytest.approx(1.0)
    assert candidates[0].bounds[3] == pytest.approx(30.0)
    assert candidates[0].support_fraction >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    assert lab.cyan_rectangle_support_fraction(
        (interconnected,),
        candidates[0].bounds,
        100,
    ) >= lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
    assert lab.cyan_rectangle_support_fraction(
        (interconnected,),
        (42.0, 1.0, 98.0, 98.0),
        100,
    ) == 0.0


def _chip_one_coarse_top_image(lab):
    capture_path = lab._authority_capture_path("chip_1", "2.1.1")
    assert capture_path is not None
    image = cv2.imread(str(capture_path / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
    assert image is not None
    return image


def _authority_top_image(lab, chip_name, capture_id):
    capture_path = lab._authority_capture_path(chip_name, capture_id)
    assert capture_path is not None
    image = cv2.imread(str(capture_path / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
    assert image is not None
    return image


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


def test_root_lab_cyan_pair_rectangle_tracks_the_full_offset_grid():
    lab = load_launcher()
    image = _chip_one_coarse_top_image(lab)
    lab._AUTHORITY_ANCHOR_CACHE.pop(("chip_1", "2.1.1"), None)
    baseline = lab.detect_structural_anchor(image, "2.1.1")
    assert baseline is not None and baseline.appendage_bounds is not None
    expected_centre_y = (623.0 + 745.0) / 2.0
    assert baseline.y == pytest.approx(expected_centre_y, abs=8.0)

    for dy in range(-80, 81, 20):
        for dx in range(-80, 81, 20):
            moved = image if (dx, dy) == (0, 0) else _translate_image(image, dx, dy)
            anchor = lab.detect_structural_anchor(moved, "2.1.1")
            case = f"dx={dx:+d} dy={dy:+d}"
            assert anchor is not None and anchor.appendage_bounds is not None, case
            left, top, right, bottom = anchor.appendage_bounds
            assert anchor.y == pytest.approx(baseline.y + dy, abs=3.0), case
            assert top == pytest.approx(baseline.appendage_bounds[1] + dy, abs=3.0), case
            assert bottom == pytest.approx(baseline.appendage_bounds[3] + dy, abs=3.0), case
            assert right == pytest.approx(baseline.appendage_bounds[2] + dx, abs=3.0), case
            assert bottom - top < image.shape[0] / 2.0, case
            assert left < right, case
            assert lab.cyan_rectangle_is_supported(anchor, image.shape[0]), case


def test_root_lab_chip_two_fine_top_rectangle_cannot_reuse_a_pair_at_another_x():
    lab = load_launcher()
    image = _authority_top_image(lab, "chip_2", "8.1.3")
    lab._AUTHORITY_ANCHOR_CACHE.clear()
    baseline = lab.detect_structural_anchor(image, "8.1.3")

    assert baseline is not None and baseline.appendage_bounds is not None
    assert lab.cyan_rectangle_is_supported(baseline, image.shape[0])
    assert baseline.appendage_bounds[2] < baseline.x
    cyan_points = [
        point
        for contour in baseline.silhouette_contours
        for point in contour
    ]
    cyan_left = min(point[0] for point in cyan_points)
    cyan_top = min(point[1] for point in cyan_points)
    cyan_right = max(point[0] for point in cyan_points)
    cyan_bottom = max(point[1] for point in cyan_points)
    yellow_left, _yellow_top, yellow_right, _yellow_bottom = (
        baseline.appendage_bounds
    )
    assert 0.0 < cyan_left <= yellow_left
    assert yellow_right <= cyan_right < image.shape[1] - 1.0
    assert 0.0 < cyan_top < cyan_bottom < image.shape[0] - 1.0

    # This is the cross-location box the previous implementation accepted:
    # its Y pair came from cyan on the left, while its X range sat on the
    # unrelated trench-side edges on the right.
    previously_accepted_cross_location_bounds = (1185.0, 330.0, 1450.0, 852.0)
    assert lab.cyan_rectangle_support_fraction(
        baseline.silhouette_contours,
        previously_accepted_cross_location_bounds,
        image.shape[0],
    ) < lab.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION

    for dy in range(-80, 81, 20):
        for dx in range(-80, 81, 20):
            moved = image if (dx, dy) == (0, 0) else _translate_image(image, dx, dy)
            anchor = lab.detect_structural_anchor(moved, "8.1.3")
            case = f"dx={dx:+d} dy={dy:+d}"
            assert anchor is not None and anchor.appendage_bounds is not None, case
            assert lab.cyan_rectangle_is_supported(anchor, moved.shape[0]), case
            assert anchor.appendage_bounds[0] == pytest.approx(
                max(0.0, baseline.appendage_bounds[0] + dx),
                abs=3.0,
            ), case
            assert anchor.appendage_bounds[2] == pytest.approx(
                min(image.shape[1] - 1.0, baseline.appendage_bounds[2] + dx),
                abs=3.0,
            ), case


def test_root_lab_keeps_camera_uint8_frames_zero_copy_for_detection():
    lab = load_launcher()
    image = _chip_one_coarse_top_image(lab)

    converted = lab._anchor_intensity_image(image)

    assert converted is image
