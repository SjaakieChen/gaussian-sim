from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import cv2
import numpy as np


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = CLEANROOM_ROOT / "python_env"


def _load_module(name: str, filename: str):
    path = PYTHON_ENV / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _read_saved_xseq(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise AssertionError(f"unsupported XSEQ encoding: {path}")


def _normalized_xseq_statements(text: str):
    root = ET.fromstring(text)
    statements = []
    for statement in root.iter("Statement"):
        statement_attributes = tuple(
            sorted((key, value) for key, value in statement.attrib.items() if key != "Editable")
        )
        parameters = []
        for parameter in statement.findall("Parameter"):
            attributes = {
                key: value
                for key, value in parameter.attrib.items()
                if key != "Description"
            }
            if "NumericValue" in attributes:
                attributes["NumericValue"] = float(attributes["NumericValue"])
            parameters.append(tuple(sorted(attributes.items())))
        statements.append((statement_attributes, tuple(parameters)))
    return tuple(statements)


def _best_vertical_transition(lab, image: np.ndarray, algorithm_name: str = "large_transition_hough"):
    roi = lab.VisionROI("edges", 120, 5, 360, 315)
    result = lab.recognize_shapes(
        image,
        algorithm_name,
        [roi],
        geometry_sensitivity=0.65,
    )
    matches = []
    for line in result.lines:
        angle = abs(math.degrees(math.atan2(line.y2 - line.y1, line.x2 - line.x1)))
        midpoint_x = 0.5 * (line.x1 + line.x2)
        length = math.hypot(line.x2 - line.x1, line.y2 - line.y1)
        if abs(90.0 - angle) <= 8.0 and abs(midpoint_x - 240.0) <= 15.0 and length >= 180.0:
            matches.append(line)
    return max(matches, key=lambda line: line.score, default=None)


def test_complaint_8_uses_second_newest_saved_run_setpoints() -> None:
    workflow = _load_module("working_complaint_8_workflow", "cleanroom_workflow.py")
    expected = {
        "3.1.1": (200000.0, 0.2, 0.0, 0.0),
        "3.1.2": (200000.0, 0.2, 0.0, 0.0),
        "4.1.1": (100000.0, 0.2, 0.0, 0.0),
        "4.1.2": (100000.0, 0.2, 0.0, 0.0),
        "4.1.3": (100000.0, 0.2, 0.0, 0.0),
        "7.1.1": (200000.0, 0.2, 0.9, 0.9),
        "7.1.2": (500000.0, 0.2, 0.0, 0.0),
        "8.1.1": (100000.0, 0.2, 0.0, 0.0),
        "8.1.2": (100000.0, 0.2, 0.0, 0.0),
        "8.1.3": (200000.0, 0.2, 0.9, 0.9),
    }

    for capture_id, values in expected.items():
        settings = workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][capture_id]
        assert (
            settings["exposure"],
            settings["Illu_Coax"],
            settings["Illu_1"],
            settings["Illu_2"],
        ) == values
        assert workflow.ACCEPTED_LIGHTING_REFERENCE_RUN_ID in settings["source"]


def test_large_transition_hough_handles_extreme_blur_both_polarities() -> None:
    lab = _load_module("working_complaint_10_lab", "vision_recognition_lab.py")
    image = np.full((320, 480), 0.38, dtype=np.float64)
    image[:, 240:] = 0.62
    image[100:220, 210:270] = 0.50
    image = cv2.GaussianBlur(image, (0, 0), 30.0)

    assert _best_vertical_transition(lab, image) is not None
    assert _best_vertical_transition(lab, 1.0 - image) is not None
    assert _best_vertical_transition(lab, image, "blur_tolerant_hough") is None

    flat = np.full_like(image, 0.4)
    flat_roi = lab.VisionROI("edges", 120, 5, 360, 315)
    flat_result = lab.recognize_shapes(flat, "large_transition_hough", [flat_roi])
    assert flat_result.lines == ()


def test_generated_working_artifacts_match_the_patched_source() -> None:
    workflow = _load_module("working_artifact_workflow", "cleanroom_workflow.py")
    data = json.loads((PYTHON_ENV / "cleanroom_data.json").read_text(encoding="utf-8"))
    assert data["capture_settings_overrides"] == workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"]

    generator_path = CLEANROOM_ROOT / "tools" / "generate_cleanroom_yase.py"
    spec = importlib.util.spec_from_file_location("working_artifact_generator", generator_path)
    assert spec is not None and spec.loader is not None
    generator = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = generator
    spec.loader.exec_module(generator)

    for target, filename in (
        ("ball_1", "SUB_CleanroomBall1Workflow_Guarded.xseq"),
        ("ball_2", "SUB_CleanroomBall2Workflow_Guarded.xseq"),
    ):
        path = CLEANROOM_ROOT / "SUB_cleanroom_vision_workflow" / filename
        assert _normalized_xseq_statements(_read_saved_xseq(path)) == _normalized_xseq_statements(
            generator.ball_workflow_sequence(target)
        )
