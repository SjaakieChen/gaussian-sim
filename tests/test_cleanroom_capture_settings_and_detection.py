"""Active capture-setting, detector, and generated-artifact regressions."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

CLEANROOM_ROOT = Path(__file__).resolve().parents[1] / "cleanroom code"
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))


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


def _write_saved_run_capture(
    evidence_root: Path,
    workflow,
    *,
    run_id: str,
    capture_id: str = "2.1.1B",
    pixel_value: int = 64,
    manifest_schema_version: int | None = None,
    include_capture_contract: bool = True,
    recorded_contract: dict | None = None,
    saved_hash: str | None = None,
) -> Path:
    """Write the minimum portable evidence records used by the real loaders."""

    run_root = evidence_root / run_id
    revision_dir = run_root / "captures" / capture_id / "revision_001"
    revision_dir.mkdir(parents=True)
    raw_path = revision_dir / "raw_image.bmp"
    assert cv2.imwrite(
        str(raw_path),
        np.full((12, 16), pixel_value, dtype=np.uint8),
    )
    raw_hash = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    contract = (
        deepcopy(recorded_contract)
        if recorded_contract is not None
        else deepcopy(workflow.capture_contract_payload(capture_id))
    )
    schema_version = (
        workflow.SCHEMA_VERSION
        if manifest_schema_version is None
        else manifest_schema_version
    )
    entry = {
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": 1,
        "recorded_at_utc": "2026-08-17T12:00:00Z",
        "raw_image": f"captures/{capture_id}/revision_001/raw_image.bmp",
        "review": f"captures/{capture_id}/revision_001/review.json",
    }
    review = {
        "schema_version": schema_version,
        "record_type": "cleanroom_accepted_capture_evidence",
        "operational_use": True,
        "run_id": run_id,
        "capture_id": capture_id,
        "revision": 1,
        "recorded_at_utc": "2026-08-17T12:00:00Z",
        "saved_raw_image_sha256": saved_hash or raw_hash,
    }
    if include_capture_contract:
        entry["capture_contract"] = deepcopy(contract)
        review["capture_contract"] = deepcopy(contract)
    (revision_dir / "review.json").write_text(
        json.dumps(review),
        encoding="utf-8",
    )
    (run_root / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": schema_version,
                "record_type": "cleanroom_run_evidence_manifest",
                "run_id": run_id,
                "updated_at_utc": "2026-08-17T12:00:00Z",
                "latest_by_capture": {capture_id: entry},
            }
        ),
        encoding="utf-8",
    )
    return raw_path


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


def test_capture_settings_use_the_explicit_active_lighting_regime() -> None:
    workflow = _load_module("active_capture_settings_workflow", "cleanroom_workflow.py")
    expected = {
        "2.1.1R": (200000.0, 0.05, 0.0, 0.0),
        "2.1.1B": (200000.0, 0.05, 0.0, 0.0),
        "2.1.2R": (200000.0, 0.05, 0.0, 0.0),
        "2.1.2B": (200000.0, 0.05, 0.0, 0.0),
        "2.2.1": (10990.0, 0.9, 0.9, 0.9),
        # Refined side captures inherit the move-back 2e5 exposure. Ball 2's
        # fine rectangle keeps both auxiliary illuminators on, also unchanged.
        "3.1.1R": (100000.0, 0.2, 0.0, 0.0),
        "3.1.1B": (100000.0, 0.2, 0.0, 0.0),
        "3.1.2R": (200000.0, 0.2, 0.0, 0.0),
        "3.1.2B": (200000.0, 0.2, 0.0, 0.0),
        "4.1.1R": (100000.0, 0.2, 0.0, 0.0),
        "4.1.1B": (100000.0, 0.2, 0.0, 0.0),
        "4.1.2R": (100000.0, 0.2, 0.0, 0.0),
        "4.1.2B": (100000.0, 0.2, 0.0, 0.0),
        "4.1.3R": (200000.0, 0.2, 0.0, 0.0),
        "4.1.4B": (75005.0, 0.9, 0.0, 0.0),
        "6.1.1R": (200000.0, 0.05, 0.0, 0.0),
        "6.1.1B": (200000.0, 0.05, 0.0, 0.0),
        "6.1.2R": (200000.0, 0.05, 0.0, 0.0),
        "6.1.2B": (200000.0, 0.05, 0.0, 0.0),
        "6.2.1": (10990.0, 0.9, 0.9, 0.9),
        "7.1.1R": (100000.0, 0.2, 0.0, 0.0),
        "7.1.1B": (100000.0, 0.2, 0.0, 0.0),
        "7.1.2R": (200000.0, 0.2, 0.0, 0.0),
        "7.1.2B": (200000.0, 0.2, 0.0, 0.0),
        "8.1.1R": (100000.0, 0.2, 0.0, 0.0),
        "8.1.1B": (100000.0, 0.2, 0.0, 0.0),
        "8.1.2R": (100000.0, 0.2, 0.0, 0.0),
        "8.1.2B": (100000.0, 0.2, 0.0, 0.0),
        "8.1.3R": (200000.0, 0.2, 0.9, 0.9),
        "8.1.4B": (75005.0, 0.9, 0.0, 0.0),
    }

    assert workflow.CAPTURE_LIGHTING_PRESETS == expected
    for capture_id, values in expected.items():
        settings = workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][capture_id]
        assert (
            settings["exposure"],
            settings["Illu_Coax"],
            settings["Illu_1"],
            settings["Illu_2"],
        ) == values
        assert settings["source"] == "explicit active cleanroom lighting regime"


def test_large_transition_hough_handles_extreme_blur_both_polarities() -> None:
    lab = _load_module("active_large_transition_lab", "vision_recognition_lab.py")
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


def test_active_recognition_requires_rois_and_masks_only_roi_crops(monkeypatch) -> None:
    lab = _load_module("active_roi_only_lab", "vision_recognition_lab.py")
    image = np.zeros((480, 640), dtype=np.float64)
    roi = lab.VisionROI("edges", 50, 60, 150, 180)
    observed_shapes = []
    original_recognition_mask = lab.recognition_mask

    def observed_recognition_mask(gray_image, recognizer, *, sensitivity=None):
        observed_shapes.append(gray_image.shape)
        return original_recognition_mask(gray_image, recognizer, sensitivity=sensitivity)

    monkeypatch.setattr(lab, "recognition_mask", observed_recognition_mask)
    lab.recognize_shapes(image, "skimage_hough_sized", [roi])

    assert observed_shapes == [(185, 165)]
    assert observed_shapes[0] != image.shape
    with pytest.raises(ValueError, match=lab.ROI_REQUIRED_MESSAGE):
        lab.recognize_shapes(image, "skimage_hough_sized")


def test_first_edge_rake_spoke_finds_outer_edges_before_internal_reflections() -> None:
    lab = _load_module("active_first_edge_lab", "vision_recognition_lab.py")
    image = np.full((180, 220), 220, dtype=np.uint8)

    # The outside-in line search starts at the bright right side.  The strong
    # outer edge at x=70 must win over the second transition at x=48.
    image[:, :70] = 40
    image[:, :48] = 165

    # The radial search starts outside the ball.  Its outer edge must win over
    # the deliberately visible internal ring.
    cv2.circle(image, (160, 90), 40, 45, thickness=-1)
    cv2.circle(image, (160, 90), 24, 165, thickness=-1)
    image = cv2.GaussianBlur(image, (0, 0), 2.0)

    result = lab.recognize_shapes(
        image,
        "first_edge_rake_spoke",
        (
            lab.VisionROI("edges", 25, 8, 92, 172, orientation="left"),
            lab.VisionROI("circle", 118, 48, 202, 132, expected_radius_px=40.0),
        ),
        feature_role="ball_2_side_ball",
    )

    assert any(abs((line.x1 + line.x2) / 2.0 - 69.5) <= 3.0 for line in result.lines)
    assert any(
        abs(circle.x - 160.0) <= 3.0
        and abs(circle.y - 90.0) <= 3.0
        and abs(circle.radius - 40.0) <= 3.0
        for circle in result.circles
    )
    normalized_result = lab.recognize_shapes(
        image.astype(np.float64) / 255.0,
        "first_edge_rake_spoke",
        (
            lab.VisionROI("edges", 25, 8, 92, 172, orientation="left"),
            lab.VisionROI("circle", 118, 48, 202, 132, expected_radius_px=40.0),
        ),
        feature_role="ball_2_side_ball",
    )
    assert any(abs((line.x1 + line.x2) / 2.0 - 69.5) <= 3.0 for line in normalized_result.lines)
    assert any(abs(circle.radius - 40.0) <= 3.0 for circle in normalized_result.circles)
    broad_roi_result = lab.recognize_shapes(
        image.astype(np.float64) / 255.0,
        "first_edge_rake_spoke",
        (lab.VisionROI("circle", 80, 10, 240, 170),),
        feature_role="ball_2_side_ball",
    )
    assert broad_roi_result.circles == ()
    assert "lack the required operator-reviewed expected_radius_px calibration" in broad_roi_result.message
    assert lab._first_edge_role_direction("laser_top_long_edge_topview") == "down"
    assert lab._first_edge_role_direction("laser_bottom_long_edge_topview") == "up"
    assert lab._first_edge_role_direction("laser_lasing_edge_sideview") == "down"
    assert lab._first_edge_role_direction("laser_air_edge_sideview") == "up"
    assert lab._first_edge_role_direction("trench_side_left") == "right"
    assert lab._first_edge_role_direction("trench_side_right") == "left"
    assert lab._first_edge_role_direction("laser_short_edge_sideview") == "left"


def test_first_edge_rake_rejects_a_fit_outside_the_five_degree_axis_band() -> None:
    lab = _load_module("active_first_edge_angle_gate_lab", "vision_recognition_lab.py")
    yy, xx = np.indices((140, 220))
    image = np.where(yy >= 42.0 + 0.25 * xx, 35, 225).astype(np.uint8)

    result = lab.recognize_shapes(
        image,
        "first_edge_rake_spoke",
        (lab.VisionROI("edges", 20, 30, 200, 115, orientation="down"),),
        feature_role="laser_top_long_edge_topview",
    )

    assert result.lines == ()


def test_active_lab_ui_exposes_only_cleanroom_shape_tools_and_current_algorithms() -> None:
    lab = _load_module("active_cleanroom_ui_contract_lab", "vision_recognition_lab.py")

    expected_recognizer_names = (
        "skimage_hough_sized",
        "blur_tolerant_hough",
        "large_transition_hough",
        "first_edge_rake_spoke",
    )
    assert lab.DEFAULT_GEOMETRY_RECOGNIZER_NAME == expected_recognizer_names[0]
    assert lab.DEFAULT_CIRCLE_RECOGNIZER_NAME == expected_recognizer_names[1]
    assert lab.GEOMETRY_RECOGNIZER_NAMES == expected_recognizer_names
    assert tuple(recognizer.name for recognizer in lab.RECOGNIZERS) == expected_recognizer_names
    assert tuple(lab.RECOGNIZER_BY_NAME) == expected_recognizer_names
    assert lab.CLEANROOM_AUTOMATIC_RECOGNIZER_LABEL == "Automatic (cleanroom defaults)"
    assert tuple(lab.VisionRecognitionResult.__dataclass_fields__) == (
        "algorithm_name",
        "display_name",
        "lines",
        "circles",
        "message",
    )

    assert lab.CLEANROOM_UI_ROI_KINDS == frozenset({"edges", "circle"})
    assert lab.CLEANROOM_UI_SHAPE_KINDS == frozenset({"line", "circle"})

    class EmptyTree:
        @staticmethod
        def get_children():
            return ()

        @staticmethod
        def delete(_item_id):
            raise AssertionError("empty tree should not delete an item")

    app = object.__new__(lab.VisionRecognitionLab)
    app.recognition_tree = EmptyTree()
    app._recognition_tree_items = {}
    app._recognition_item_role_overrides = {}
    app._selected_recognition_item_ids = set()
    app._selected_recognition_item_order = []
    app._active_recognition_item_ids = set()
    visible_shape_kinds = []

    def record_visible_shape(row, *, shape_kind, **_kwargs):
        visible_shape_kinds.append(shape_kind)
        return row + 1

    app._insert_recognition_tree_rows = record_visible_shape
    result = lab.VisionRecognitionResult(
        algorithm_name="ui-contract-probe",
        display_name="UI contract probe",
        lines=(lab.VisionLine(1, 2, 3, 4, 0.9, "line"),),
        circles=(lab.VisionCircle(5, 6, 7, 0.9, "circle"),),
        message="probe",
    )

    lab.VisionRecognitionLab._populate_recognition_tree(app, result)
    assert visible_shape_kinds == ["line", "circle"]


def test_active_lab_default_roi_loader_accepts_only_edge_and_circle_kinds(tmp_path) -> None:
    lab = _load_module("active_cleanroom_default_roi_kind_lab", "vision_recognition_lab.py")

    def roi(kind: str) -> dict[str, object]:
        return {
            "kind": kind,
            "x1": 1,
            "y1": 2,
            "x2": 21,
            "y2": 22,
            "orientation": "right",
        }

    defaults_path = tmp_path / "mixed_roi_defaults.json"
    defaults_path.write_text(
        json.dumps(
            {
                "capture_defaults": {
                    "2.1.1B": {
                        "ball_1_gross_ball": {"roi": roi("circle")},
                    },
                    "2.1.1R": {
                        "laser_top_long_edge_topview": {"roi": roi("edges")},
                        "laser_bottom_long_edge_topview": {"roi": roi("unsupported")},
                        "trench_side_left": {"roi": roi("unsupported")},
                    },
                    "2.1.2B": {
                        "ball_1_side_ball": {"roi": roi("unsupported")},
                        "laser_lasing_edge_sideview": {"roi": roi("unsupported")},
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    loaded = lab.load_role_default_rois(defaults_path)

    assert tuple((role, parsed_roi.kind) for role, parsed_roi in loaded["2.1.1B"]) == (
        ("ball_1_gross_ball", "circle"),
    )
    assert tuple((role, parsed_roi.kind) for role, parsed_roi in loaded["2.1.1R"]) == (
        ("laser_top_long_edge_topview", "edges"),
    )
    assert "2.1.2B" not in loaded


def test_active_lab_session_preload_accepts_only_edge_and_circle_rois() -> None:
    lab = _load_module("active_cleanroom_session_roi_kind_lab", "vision_recognition_lab.py")

    class Variable:
        def set(self, value):
            self.value = value

    app = object.__new__(lab.VisionRecognitionLab)
    app._rois = []
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    app.run_recognition = lambda: None
    app._preselect_nearest_initial_features = lambda _session: None
    app._render_current_image = lambda: None
    app.tool_status_var = Variable()
    raw_rois = [
        {
            "kind": kind,
            "x1": 1,
            "y1": 2,
            "x2": 21,
            "y2": 22,
        }
        for kind in ("edges", "circle", "unsupported")
    ]

    lab.VisionRecognitionLab.preload_review_session(app, {"rois": raw_rois})

    assert tuple(roi.kind for roi in app._rois) == ("edges", "circle")


def test_active_lab_add_roi_accepts_only_edge_and_circle_kinds() -> None:
    lab = _load_module("active_cleanroom_add_roi_kind_lab", "vision_recognition_lab.py")
    app = object.__new__(lab.VisionRecognitionLab)
    app._rois = []
    app._recognition_result = None
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    app.run_recognition = lambda **_kwargs: None
    app._render_current_image = lambda: None

    for kind in ("edges", "circle", "unsupported"):
        lab.VisionRecognitionLab.add_roi(app, lab.VisionROI(kind, 1, 2, 21, 22))

    assert tuple(roi.kind for roi in app._rois) == ("edges", "circle")


def test_active_lab_drawn_roi_immediately_runs_shape_recognition() -> None:
    lab = _load_module("active_cleanroom_drawn_roi_detection_lab", "vision_recognition_lab.py")
    app = object.__new__(lab.VisionRecognitionLab)
    app._rois = []
    app._recognition_result = None
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    app._render_current_image = lambda: None
    recognition_calls = []
    app.run_recognition = lambda **kwargs: recognition_calls.append(kwargs)

    lab.VisionRecognitionLab.add_roi(
        app,
        lab.VisionROI("edges", 1, 2, 21, 22),
        detect_shapes=True,
    )

    assert tuple(roi.kind for roi in app._rois) == ("edges",)
    assert recognition_calls == [{"preserve_view": True}]


def test_cleanroom_review_ui_auto_items_expose_only_line_and_circle(monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(PYTHON_ENV))
    monkeypatch.delitem(sys.modules, "_cleanroom_active_vision_recognition_lab", raising=False)
    review = _load_module("active_cleanroom_review_shape_filter", "cleanroom_review_ui.py")
    assert review.DETECTION_IMPORT_ERROR is None

    app = object.__new__(review.CleanroomReviewApp)
    app.roi_for_shape = lambda _shape_kind, _shape: None
    app.roi_payload = lambda _roi: None
    result = SimpleNamespace(
        algorithm_name="mixed-result",
        circles=({"x": 5.0, "y": 6.0, "radius": 7.0, "score": 0.9},),
        lines=({"x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0, "score": 0.8},),
    )

    items = review.CleanroomReviewApp.auto_items_from_result(app, result)

    assert [item["shape_kind"] for item in items] == ["circle", "line"]


def test_cleanroom_review_ui_automatic_dispatches_to_cleanroom_defaults(monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(PYTHON_ENV))
    monkeypatch.delitem(sys.modules, "_cleanroom_active_vision_recognition_lab", raising=False)
    review = _load_module("active_cleanroom_review_automatic_dispatch", "cleanroom_review_ui.py")
    assert review.DETECTION_IMPORT_ERROR is None

    app = object.__new__(review.CleanroomReviewApp)
    app.capture_id = "8.1.2B"
    app.rois = (review.VisionROI("circle", 2, 2, 20, 20),)
    app.demo_mode = True
    app.demo_algorithm_var = SimpleNamespace(get=lambda: review.DEMO_AUTOMATIC_ALGORITHM_LABEL)
    app.demo_algorithm_display_to_name = {review.DEMO_AUTOMATIC_ALGORITHM_LABEL: ""}
    app.current_role = lambda: "ball_2_top_ball"
    expected = object()
    calls = []

    def recognize_defaults(*args, **kwargs):
        calls.append((args, kwargs))
        return expected

    monkeypatch.setattr(review, "recognize_cleanroom_defaults", recognize_defaults)
    monkeypatch.setattr(
        review,
        "recognize_shapes",
        lambda *_args, **_kwargs: pytest.fail("Automatic review dispatch used a dropdown recognizer"),
    )

    result = review.CleanroomReviewApp.recognize_current_rois(
        app,
        np.zeros((24, 24), dtype=np.uint8),
    )

    assert result is expected
    assert len(calls) == 1
    assert calls[0][0][1] == app.rois
    assert calls[0][0][2] == "8.1.2B"
    assert calls[0][1]["feature_role"] == "ball_2_top_ball"


def test_cleanroom_review_ui_explicit_dropdown_dispatches_only_selected_recognizer(monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(PYTHON_ENV))
    monkeypatch.delitem(sys.modules, "_cleanroom_active_vision_recognition_lab", raising=False)
    review = _load_module("active_cleanroom_review_explicit_dispatch", "cleanroom_review_ui.py")
    assert review.DETECTION_IMPORT_ERROR is None

    selected_name = "first_edge_rake_spoke"
    selected_label = next(
        recognizer.display_name for recognizer in review.RECOGNIZERS if recognizer.name == selected_name
    )
    app = object.__new__(review.CleanroomReviewApp)
    app.capture_id = "4.1.3R"
    app.rois = (review.VisionROI("edges", 2, 2, 20, 20, orientation="down"),)
    app.demo_mode = True
    app.demo_algorithm_var = SimpleNamespace(get=lambda: selected_label)
    app.demo_algorithm_display_to_name = {
        review.DEMO_AUTOMATIC_ALGORITHM_LABEL: "",
        selected_label: selected_name,
    }
    app.current_role = lambda: "laser_lasing_edge_sideview"
    expected = object()
    calls = []

    def recognize_selected(*args, **kwargs):
        calls.append((args, kwargs))
        return expected

    monkeypatch.setattr(review, "recognize_shapes", recognize_selected)
    monkeypatch.setattr(
        review,
        "recognize_cleanroom_defaults",
        lambda *_args, **_kwargs: pytest.fail("Explicit review dispatch used Automatic"),
    )

    result = review.CleanroomReviewApp.recognize_current_rois(
        app,
        np.zeros((24, 24), dtype=np.uint8),
    )

    assert result is expected
    assert len(calls) == 1
    assert calls[0][0][1] == selected_name
    assert calls[0][0][2] == app.rois
    assert calls[0][1]["feature_role"] == "laser_lasing_edge_sideview"


def test_cleanroom_review_ui_accepts_only_edge_and_circle_roi_kinds(monkeypatch) -> None:
    monkeypatch.syspath_prepend(str(PYTHON_ENV))
    monkeypatch.delitem(sys.modules, "_cleanroom_active_vision_recognition_lab", raising=False)
    review = _load_module("active_cleanroom_review_roi_contract", "cleanroom_review_ui.py")
    assert review.DETECTION_IMPORT_ERROR is None
    assert set(review.ROI_COLORS) == {"edges", "circle"}
    assert {
        review.roi_kind_for_role(role)
        for roles in review.ROLE_SPECS.values()
        for role in roles
    } == {"edges", "circle"}

    app = object.__new__(review.CleanroomReviewApp)
    for kind in ("edges", "circle"):
        roi = review.CleanroomReviewApp.make_vision_roi(
            app,
            {"kind": kind, "x1": 1, "y1": 2, "x2": 20, "y2": 22},
        )
        assert roi.kind == kind
    with pytest.raises(ValueError, match="unsupported cleanroom ROI kind"):
        review.CleanroomReviewApp.make_vision_roi(
            app,
            {"kind": "rectangle", "x1": 1, "y1": 2, "x2": 20, "y2": 22},
        )


def test_active_lab_has_no_legacy_shape_result_classes_or_detector_helpers() -> None:
    lab = _load_module("active_cleanroom_removed_legacy_symbols", "vision_recognition_lab.py")
    forbidden_symbols = {
        "VisionIntersection",
        "VisionRectangle",
        "VisionSemicircle",
        "VisionSilhouette",
        "VisionRectangleShortEdge",
        "VisionCircleReference",
        "VisionRectangleCircleMeasurement",
        "VisionSelectedMeasurement",
        "_roi_bright_rectangles",
        "_bright_rectangle_from_component",
        "_roi_rectangles",
        "_roi_semicircles",
        "_component_silhouettes",
        "_line_intersections",
    }
    assert forbidden_symbols.isdisjoint(vars(lab))
    payload = lab.vision_session_payload(
        image_path="capture.bmp",
        rois=(),
        result=None,
        status="audit",
    )
    assert {"measurement", "measurements", "relative_measurement"}.isdisjoint(payload)


def test_active_lab_role_options_exactly_match_the_cleanroom_capture_contract() -> None:
    workflow = _load_module("active_role_contract_workflow", "cleanroom_workflow.py")
    lab = _load_module("active_role_contract_lab", "vision_recognition_lab.py")

    assert set(lab.CAPTURE_FEATURE_ROLE_OPTIONS) == set(workflow.ROLE_SPECS)
    for capture_id, required_roles in workflow.ROLE_SPECS.items():
        offered_roles = [role for role, _label in lab.CAPTURE_FEATURE_ROLE_OPTIONS[capture_id]]
        assert len(offered_roles) == len(set(offered_roles))
        assert set(offered_roles) - {"ignore"} == set(required_roles)

    assert lab.expected_role_for_capture("8.1.1B", "circle") == "ball_2_top_ball"
    assert lab.expected_role_for_capture("8.1.2B", "circle") == "ball_2_top_ball"
    assert lab.expected_role_for_capture("8.1.1B", "line") == "ignore"
    assert lab.expected_role_for_capture("8.1.1R", "line") == "trench_side_left"


def test_active_lab_default_library_startup_excludes_saved_run_evidence(
    tmp_path,
    monkeypatch,
) -> None:
    workflow = _load_module("active_default_library_workflow", "cleanroom_workflow.py")
    lab = _load_module("active_default_library_lab", "vision_recognition_lab.py")
    reference_root = tmp_path / "reference"
    reference_root.mkdir()
    assert cv2.imwrite(
        str(reference_root / "2.1.1B.PNG"),
        np.zeros((12, 16), dtype=np.uint8),
    )
    evidence_root = tmp_path / "cleanroom_run_evidence"
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120000_valid_but_not_automatic",
        pixel_value=220,
    )

    app = object.__new__(lab.VisionRecognitionLab)
    app._captured_image_path = None
    app._loaded_run_directory = None
    app.image_root = reference_root
    app._install_library = lambda library: setattr(app, "library", library)
    monkeypatch.setattr(lab, "DEFAULT_STANDARD_POSITION_IMAGE_ROOT", reference_root)
    monkeypatch.setattr(lab, "DEFAULT_RUN_EVIDENCE_ROOT", evidence_root)

    app.reload_library()

    assert [(image.position_id, image.batch) for image in app.library.images] == [
        ("2.1.1B", "reference")
    ]
    assert all(not image.batch.startswith(lab.RUN_EVIDENCE_BATCH_PREFIX) for image in app.library.images)


def test_active_lab_no_argument_library_is_exactly_the_current_reference_pictures() -> None:
    lab = _load_module("active_default_reference_inventory_lab", "vision_recognition_lab.py")

    library = lab.load_standard_position_library()
    defaults = lab.load_role_default_rois()

    assert [image.path.name for image in library.images] == [
        "2.2.1.PNG",
        "6.2.1.PNG",
    ]
    assert {image.batch for image in library.images} == {lab.CLEANROOM_REFERENCE_BATCH}
    assert all(image.path.parent.resolve() == lab.DEFAULT_STANDARD_POSITION_IMAGE_ROOT.resolve() for image in library.images)
    for image in library.images:
        expected = defaults.get(image.position_id, ())
        assert image.default_roi_roles == tuple(role for role, _roi in expected)
        assert image.default_rois == tuple(roi for _role, roi in expected)


def test_active_lab_loading_new_r_image_uses_only_same_id_defaults(monkeypatch, tmp_path) -> None:
    lab = _load_module("active_reference_default_roi_autorun_lab", "vision_recognition_lab.py")
    image_path = tmp_path / "2.1.1R.PNG"
    assert cv2.imwrite(str(image_path), np.zeros((12, 16), dtype=np.uint8))
    image = lab.VisionPositionImage(
        position_id="2.1.1R",
        position_label="Ball 1 coarse top rectangle",
        batch="test",
        path=image_path,
        default_rois=(lab.VisionROI("edges", 1, 1, 8, 8),),
        default_roi_roles=("laser_top_long_edge_topview",),
    )
    assert image.default_rois

    class Variable:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    app = object.__new__(lab.VisionRecognitionLab)
    app._capture_id = ""
    app._pending_recognition_after_id = None
    app._selected_image = None
    app._source_gray_image = None
    app._source_photo_image = None
    app._photo_image = None
    app._image_canvas_item = None
    app._view_scale = None
    app._recognition_result = None
    app._rois = []
    app.image_canvas = SimpleNamespace(delete=lambda *_args: None)
    app.tool_status_var = Variable()
    app._cancel_pending_recognition = lambda: None
    app._apply_capture_context = lambda capture_id: setattr(app, "applied_capture_id", capture_id)
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    app._populate_recognition_tree = lambda _result: None
    app._render_current_image = lambda: None
    recognition_calls = []
    app.run_recognition = lambda: recognition_calls.append(tuple(app._rois))
    anchored_rois = (
        ("laser_top_long_edge_topview", lab.VisionROI("edges", 10, 20, 80, 40, orientation="down")),
    )
    anchor = lab.StructuralAnchor(
        capture_id="2.1.1R",
        view="top",
        x=50.0,
        y=30.0,
        span=20.0,
        edge_pair_score=100.0,
        endpoint_score=100.0,
    )
    monkeypatch.setattr(lab, "read_grayscale_image", lambda _path: np.zeros((12, 16), dtype=np.uint8))
    monkeypatch.setattr(lab, "load_display_photo_image", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        lab,
        "anchored_default_rois",
        lambda _gray, _capture_id: lab.AnchoredROIResult(anchor=anchor, role_rois=anchored_rois),
    )

    lab.VisionRecognitionLab._load_image(app, image)

    assert app.applied_capture_id == "2.1.1R"
    assert tuple(app._rois) == image.default_rois
    assert recognition_calls == [image.default_rois]
    assert app._structural_anchor is None
    assert "Loaded and ran 1 saved default ROI" in app.tool_status_var.value


def test_active_lab_without_adapter_does_not_invent_new_id_structural_templates(monkeypatch, tmp_path) -> None:
    lab = _load_module("active_reference_silhouette_only_lab", "vision_recognition_lab.py")
    image_path = tmp_path / "2.1.1R.PNG"
    assert cv2.imwrite(str(image_path), np.zeros((12, 16), dtype=np.uint8))
    image = lab.VisionPositionImage(
        position_id="2.1.1R",
        position_label="Ball 1 coarse top rectangle",
        batch="test",
        path=image_path,
    )

    class Variable:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    app = object.__new__(lab.VisionRecognitionLab)
    app._capture_id = ""
    app._manual_roi_detection_mode = True
    app._pending_recognition_after_id = None
    app._selected_image = None
    app._source_gray_image = None
    app._source_photo_image = None
    app._photo_image = None
    app._image_canvas_item = None
    app._view_scale = None
    app._recognition_result = None
    app._structural_anchor = None
    app._rois = []
    app.image_canvas = SimpleNamespace(delete=lambda *_args: None)
    app.tool_status_var = Variable()
    app._cancel_pending_recognition = lambda: None
    app._apply_capture_context = lambda capture_id: setattr(app, "applied_capture_id", capture_id)
    app._update_roi_count = lambda: None
    app._refresh_parameter_visibility = lambda: None
    app._populate_recognition_tree = lambda _result: None
    app._render_current_image = lambda: None
    recognition_calls = []
    app.run_recognition = lambda: recognition_calls.append(tuple(app._rois))
    anchor = lab.StructuralAnchor(
        capture_id="2.1.1R",
        view="top",
        x=50.0,
        y=30.0,
        span=20.0,
        edge_pair_score=100.0,
        endpoint_score=100.0,
    )
    monkeypatch.setattr(lab, "read_grayscale_image", lambda _path: np.zeros((12, 16), dtype=np.uint8))
    monkeypatch.setattr(lab, "load_display_photo_image", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(lab, "detect_structural_anchor", lambda _gray, _capture_id: anchor)
    monkeypatch.setattr(
        lab,
        "anchored_default_rois",
        lambda *_args, **_kwargs: pytest.fail("standalone lab must not project automatic ROIs"),
    )

    lab.VisionRecognitionLab._load_image(app, image)

    assert app.applied_capture_id == "2.1.1R"
    assert app._structural_anchor is None
    assert app._rois == []
    assert recognition_calls == []
    assert "draw an ROI to detect shapes" in app.tool_status_var.value


def test_active_lab_explicitly_loads_validated_run_image_with_saved_default_rois(
    tmp_path,
    monkeypatch,
) -> None:
    workflow = _load_module("active_run_log_workflow", "cleanroom_workflow.py")
    monkeypatch.setitem(sys.modules, "cleanroom_workflow", workflow)
    lab = _load_module("active_run_log_lab", "vision_recognition_lab.py")
    evidence_root = tmp_path / "cleanroom_run_evidence"
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="run-newest",
    )

    defaults_path = tmp_path / "vision_role_defaults.json"
    defaults_path.write_text(
        json.dumps(
            {
                "capture_defaults": {
                    "2.1.1B": {
                        "ball_1_gross_ball": {
                            "roi": {
                                "kind": "circle",
                                "orientation": "right",
                                "x1": 2,
                                "y1": 2,
                                "x2": 10,
                                "y2": 10,
                                "expected_radius_px": 4,
                            }
                        }
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    library = lab.load_compatible_run_picture_library(
        evidence_root / "run-newest",
        role_defaults_path=defaults_path,
    )
    images = library.images_for_position("2.1.1B")

    assert len(images) == 1
    assert images[0].batch == "run:run-newest"
    assert images[0].default_roi_roles == ("ball_1_gross_ball",)
    assert images[0].default_rois == (
        lab.VisionROI("circle", 2.0, 2.0, 10.0, 10.0, expected_radius_px=4.0),
    )


def test_active_lab_explicit_run_loading_requires_current_acquisition_compatibility(
    tmp_path,
    monkeypatch,
) -> None:
    workflow = _load_module("active_run_compatibility_workflow", "cleanroom_workflow.py")
    monkeypatch.setitem(sys.modules, "cleanroom_workflow", workflow)
    lab = _load_module("active_run_compatibility_lab", "vision_recognition_lab.py")
    evidence_root = tmp_path / "cleanroom_run_evidence"
    exact_contract = workflow.capture_contract_payload("2.1.1B")
    wrong_acquisition_contract = deepcopy(exact_contract)
    wrong_acquisition_contract["view"] = "obsolete_view"

    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120005_valid_exact",
        pixel_value=40,
        recorded_contract=exact_contract,
    )
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120004_reject_bad_hash",
        pixel_value=80,
        recorded_contract=exact_contract,
        saved_hash="0" * 64,
    )
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120002_reject_schema_2",
        pixel_value=120,
        manifest_schema_version=2,
        recorded_contract=exact_contract,
    )
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120001_reject_missing_contract",
        pixel_value=160,
        include_capture_contract=False,
    )
    _write_saved_run_capture(
        evidence_root,
        workflow,
        run_id="20260817T120000_reject_acquisition_mismatch",
        pixel_value=200,
        recorded_contract=wrong_acquisition_contract,
    )

    library = lab.load_compatible_run_picture_library(
        evidence_root / "20260817T120005_valid_exact",
        role_defaults_path=tmp_path / "missing-defaults.json",
    )

    assert {image.batch for image in library.images} == {"run:20260817T120005_valid_exact"}
    assert {image.position_id for image in library.images} == {"2.1.1B"}

    for rejected_run_id in (
        "20260817T120004_reject_bad_hash",
        "20260817T120002_reject_schema_2",
        "20260817T120001_reject_missing_contract",
        "20260817T120000_reject_acquisition_mismatch",
    ):
        with pytest.raises((FileNotFoundError, OSError, TypeError, ValueError)):
            lab.load_compatible_run_picture_library(
                evidence_root / rejected_run_id,
                role_defaults_path=tmp_path / "missing-defaults.json",
            )


def test_active_lab_flat_reference_directory_loads_only_current_capture_ids(tmp_path) -> None:
    lab = _load_module("active_flat_reference_filter_lab", "vision_recognition_lab.py")
    reference_root = tmp_path / "reference"
    reference_root.mkdir()
    current_capture_ids = set(lab.CAPTURE_REVIEW_CONTEXT_LABELS)
    for capture_id in sorted(current_capture_ids | {"1.1.1", "9.9.9"}):
        assert cv2.imwrite(
            str(reference_root / f"{capture_id}.PNG"),
            np.zeros((12, 16), dtype=np.uint8),
        )
    assert cv2.imwrite(
        str(reference_root / "unknown.PNG"),
        np.zeros((12, 16), dtype=np.uint8),
    )

    library = lab.load_standard_position_library(reference_root)

    assert {position.id for position in library.positions} == current_capture_ids
    assert {image.position_id for image in library.images} == current_capture_ids
    assert {image.batch for image in library.images} == {"reference"}


def test_active_lab_direct_capture_loads_canonical_defaults_and_capture_context(tmp_path) -> None:
    lab = _load_module("active_direct_capture_defaults_lab", "vision_recognition_lab.py")

    class Variable:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    class Widget:
        def __init__(self):
            self.options = {}

        def configure(self, **options):
            self.options.update(options)

    app = object.__new__(lab.VisionRecognitionLab)
    app._capture_id = "2.1.1B"
    app._recognition_item_role_overrides = {"stale": "ignore"}
    app.position_combobox = Widget()
    app.refresh_button = Widget()
    app.reference_button = Widget()
    app.load_run_button = Widget()
    app.feature_role_combobox = Widget()
    app.position_var = Variable()
    app.position_summary_var = Variable()
    app.feature_role_context_var = Variable()
    app.feature_role_var = Variable()
    app.title = lambda value: setattr(app, "window_title", value)
    populated = []
    app._populate_images = lambda images: populated.extend(images)

    lab.VisionRecognitionLab.load_captured_image(app, tmp_path / "frame.bmp")
    image = populated[0]
    assert image.position_id == "2.1.1B"
    assert image.default_roi_roles == ()

    lab.VisionRecognitionLab._apply_capture_context(app, image.position_id)
    assert app._capture_id == "2.1.1B"
    assert app._feature_role_keys == tuple(
        role for role, _label in lab.CAPTURE_FEATURE_ROLE_OPTIONS["2.1.1B"]
    )
    assert "BALL 1 - COARSE TOP BALL" in app.feature_role_context_var.value
    assert app._recognition_item_role_overrides == {}


def test_active_lab_explicit_dropdown_choice_bypasses_automatic_cleanroom_helpers(monkeypatch) -> None:
    lab = _load_module("active_dropdown_dispatch_lab", "vision_recognition_lab.py")

    class Variable:
        def __init__(self):
            self.value = ""

        def set(self, value):
            self.value = value

    app = object.__new__(lab.VisionRecognitionLab)
    app._source_gray_image = np.zeros((32, 32), dtype=np.uint8)
    app._rois = [lab.VisionROI("edges", 2, 2, 28, 12, orientation="down")]
    app._selected_image = None
    app._capture_id = "2.1.1B"
    app._recognizer_explicitly_selected = False
    app.tool_status_var = Variable()
    app._refresh_parameter_visibility = lambda: None
    app._clear_stale_recognition = lambda _message: None
    lab.VisionRecognitionLab._on_recognizer_selected(app)
    assert app._recognizer_explicitly_selected is True

    app._cancel_pending_recognition = lambda: None
    app.selected_recognizer_name = lambda: "first_edge_rake_spoke"
    app.selected_geometry_sensitivity = lambda: 0.65
    app._populate_recognition_tree = lambda _result: None
    app._render_current_image = lambda: None

    expected = lab.VisionRecognitionResult(
        algorithm_name="first_edge_rake_spoke",
        display_name="First edge rake + radial spoke",
        lines=(),
        circles=(),
        message="explicit dropdown result",
    )
    calls = []

    def recognize_shapes(*args, **kwargs):
        calls.append((args, kwargs))
        return expected

    monkeypatch.setattr(lab, "recognize_shapes", recognize_shapes)
    monkeypatch.setattr(
        lab,
        "recognize_coarse_top_ball",
        lambda *_args, **_kwargs: pytest.fail("automatic coarse helper replaced an explicit dropdown choice"),
    )
    monkeypatch.setattr(
        lab,
        "detect_side_trench_ruler_lines",
        lambda *_args, **_kwargs: pytest.fail("automatic trench helper mixed into an explicit dropdown choice"),
    )

    result = lab.VisionRecognitionLab.run_recognition(app)

    assert result is expected
    assert len(calls) == 1
    assert calls[0][0][1] == "first_edge_rake_spoke"
    assert app.tool_status_var.value == (
        "First edge rake + radial spoke: 0 edge lines, 0 circles inside 1 ROI(s)"
    )


def test_active_lab_automatic_mode_uses_cleanroom_circle_and_edge_defaults(monkeypatch) -> None:
    lab = _load_module("active_automatic_dispatch_lab", "vision_recognition_lab.py")
    calls = []

    def recognize_shapes(_gray, algorithm_name, rois, **kwargs):
        calls.append((algorithm_name, tuple(roi.kind for roi in rois), kwargs))
        return lab.VisionRecognitionResult(
            algorithm_name=algorithm_name,
            display_name=algorithm_name,
            lines=(),
            circles=(),
            message=algorithm_name,
        )

    monkeypatch.setattr(lab, "recognize_shapes", recognize_shapes)
    result = lab.recognize_cleanroom_defaults(
        np.zeros((32, 32), dtype=np.uint8),
        (
            lab.VisionROI("circle", 2, 2, 12, 12),
            lab.VisionROI("edges", 16, 2, 30, 14, orientation="down"),
        ),
        "8.1.2B",
    )

    assert [(algorithm, kinds) for algorithm, kinds, _kwargs in calls] == [
        (lab.DEFAULT_CIRCLE_RECOGNIZER_NAME, ("circle",)),
        (lab.DEFAULT_GEOMETRY_RECOGNIZER_NAME, ("edges",)),
    ]
    assert all(set(kwargs) == {"geometry_sensitivity", "feature_role"} for _algorithm, _kinds, kwargs in calls)
    assert result.algorithm_name == (
        f"{lab.DEFAULT_CIRCLE_RECOGNIZER_NAME}+{lab.DEFAULT_GEOMETRY_RECOGNIZER_NAME}"
    )


def test_canonical_edge_default_directions_follow_the_supplied_first_edge_plan() -> None:
    defaults = json.loads(
        (CLEANROOM_ROOT / "reference_data" / "vision_role_defaults.json").read_text(encoding="utf-8")
    )["capture_defaults"]
    for roles in defaults.values():
        if "laser_top_long_edge_topview" in roles:
            assert roles["laser_top_long_edge_topview"]["roi"]["orientation"] == "down"
        if "laser_bottom_long_edge_topview" in roles:
            assert roles["laser_bottom_long_edge_topview"]["roi"]["orientation"] == "up"
        if "laser_lasing_edge_sideview" in roles:
            assert roles["laser_lasing_edge_sideview"]["roi"]["orientation"] == "down"
        if "laser_air_edge_sideview" in roles:
            assert roles["laser_air_edge_sideview"]["roi"]["orientation"] == "up"
        if "trench_side_left" in roles:
            assert roles["trench_side_left"]["roi"]["orientation"] == "right"
        if "trench_side_right" in roles:
            assert roles["trench_side_right"]["roi"]["orientation"] == "left"
        if "laser_short_edge_sideview" in roles:
            assert roles["laser_short_edge_sideview"]["roi"]["orientation"] == "left"


def test_generated_capture_artifacts_match_the_active_source() -> None:
    workflow = _load_module("active_artifact_workflow", "cleanroom_workflow.py")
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
