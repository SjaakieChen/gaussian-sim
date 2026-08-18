import importlib.util
import sys
from dataclasses import fields
from pathlib import Path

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


def test_root_vision_lab_is_a_launcher_for_the_active_cleanroom_implementation():
    lab = load_launcher()

    assert Path(sys.modules[lab.VisionRecognitionLab.__module__].__file__).resolve() == ACTIVE_LAB.resolve()
    assert lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT == ROOT / "cleanroom code" / "reference_data" / "newhead"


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
