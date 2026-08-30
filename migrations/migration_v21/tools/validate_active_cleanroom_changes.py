"""Repository-only regression checks for the active lighting/workflow update."""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import xml.etree.ElementTree as ET
from itertools import pairwise, product
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cleanroom_review_ui as review_ui
import cleanroom_rb_vision as rb_vision
import cleanroom_run_replay as replay
import cleanroom_optical_alignment as optical
import cleanroom_optical_strategies as optical_strategies
import cleanroom_optical_optimization_evaluation as optical_evaluation
import cleanroom_workflow as workflow
import generate_cleanroom_yase as generator
import vision_recognition_lab as vision_lab

SETTING_CHANNELS = ("cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2")
SETTING_KEYS = ("exposure", "Illu_Coax", "Illu_1", "Illu_2")


def parameter_value(statement: ET.Element, name: str) -> str:
    for parameter in statement.findall("Parameter"):
        if parameter.attrib.get("Name") == name:
            return (
                parameter.attrib.get("StringValue")
                or parameter.attrib.get("NumericValue")
                or parameter.attrib.get("VariableName")
                or ""
            )
    raise AssertionError(f"{statement.attrib.get('Name')} has no {name} parameter")


def parsed_block(capture_id: str) -> list[ET.Element]:
    xml = "<Sequence>" + "".join(generator.capture_block(capture_id)) + "</Sequence>"
    return list(ET.fromstring(xml).findall("Statement"))


def validate_capture_lighting_boundaries() -> None:
    assert set(workflow.CAPTURE_LIGHTING_PRESETS) == set(workflow.CAPTURE_SPECS)
    for capture_id, expected in workflow.CAPTURE_LIGHTING_PRESETS.items():
        settings = workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][
            capture_id
        ]
        assert tuple(float(settings[key]) for key in SETTING_KEYS) == expected
        statements = parsed_block(capture_id)
        safe = generator.safe_id(capture_id)

        def label_index(label_name: str) -> int:
            return next(
                index
                for index, statement in enumerate(statements)
                if statement.attrib.get("Label") == label_name
            )

        # The preset block runs once, on the way into the first image only.
        preset_index = label_index(f"L_Capture_{safe}_Preset")
        boundary = statements[preset_index + 1 : preset_index + 6]
        assert [statement.attrib.get("Name") for statement in boundary] == [
            "SetAnalogOut",
            "SetAnalogOut",
            "SetAnalogOut",
            "SetAnalogOut",
            "Delay",
        ]
        commanded = {
            parameter_value(statement, "Analog Line"): float(
                parameter_value(statement, "Value")
            )
            for statement in boundary[:4]
        }
        assert tuple(commanded[channel] for channel in SETTING_CHANNELS) == expected
        assert float(parameter_value(boundary[4], "Wait time [ms]")) == 200.0
        delays = [
            float(parameter_value(statement, "Wait time [ms]"))
            for statement in statements
            if statement.attrib.get("Name") == "Delay"
        ]
        assert set(delays) <= {50.0, 200.0}
        if workflow.CAPTURE_FOCUS_POLICY[capture_id]["enabled"]:
            assert 50.0 in delays
        else:
            assert 50.0 not in delays

        # Retake, post-autofocus recapture, and the autofocus-failure retake all
        # re-enter at the acquire label. Nothing there may command lighting, or
        # the operator's own adjustment would be discarded.
        acquire_index = label_index(f"L_Capture_{safe}_Acquire")
        grab_index = next(
            index
            for index, statement in enumerate(statements)
            if index > acquire_index and statement.attrib.get("Name") == "Grab"
        )
        assert not any(
            statement.attrib.get("Name") == "SetAnalogOut"
            for statement in statements[acquire_index:grab_index]
        )
        # Exactly one preset block exists per capture, and it is the one above.
        assert (
            sum(
                1
                for statement in statements
                if statement.attrib.get("Name") == "SetAnalogOut"
            )
            == 4
        )

    mismatched = workflow.validate_setting_readbacks(
        {
            "setpoint_exposure": 100000.0,
            "actual_exposure": 77777.0,
            "setpoint_Illu_Coax": 0.2,
            "actual_Illu_Coax": 0.45,
            "setpoint_Illu_1": 0.0,
            "actual_Illu_1": 0.7,
            "setpoint_Illu_2": 0.0,
            "actual_Illu_2": 0.8,
        }
    )
    assert mismatched["ok"] is True
    assert mismatched["setting_differences_allowed"] is True
    recorded = workflow.capture_settings_payload(
        {
            "capture_id": "4.1.1R",
            "camera_settings": workflow.DEFAULT_CLEANROOM_DATA[
                "capture_settings_overrides"
            ]["4.1.1R"],
            "commanded_setting_keys": list(SETTING_KEYS),
            "required_setting_readback_keys": list(SETTING_KEYS),
            "actual_exposure": 77777.0,
            "actual_Illu_Coax": 0.45,
            "actual_Illu_1": 0.7,
            "actual_Illu_2": 0.8,
        },
        {
            "camera": {"machine_x_um": 1.0, "machine_y_um": 2.0, "machine_z_um": 3.0},
            "zoom": {"zoom_um": 4.0},
        },
    )
    assert recorded["readbacks_recorded"] is True
    assert recorded["setting_differences_allowed"] is True
    source = inspect.getsource(workflow.validate_setting_readbacks)
    assert (
        "abs(" not in source
        and "math.isclose" not in source
        and "retry" not in source.lower()
    )


def role_item(
    role: str, kind: str, shape: dict[str, float]
) -> dict[str, list[dict[str, object]]]:
    return {
        role: [
            {
                "feature_role": role,
                "shape_kind": kind,
                "shape": shape,
                "source": "validator",
            }
        ]
    }


def session(
    *items: dict[str, list[dict[str, object]]], capture_id: str
) -> dict[str, object]:
    selected: dict[str, object] = {}
    for item in items:
        selected.update(item)
    return {
        "action": "submitted",
        "capture_id": capture_id,
        "image_width_px": 2000,
        "image_height_px": 1000,
        "selected_recognition": selected,
    }


def fine_top_session(
    target: str, capture_id: str, *, include_ball: bool = True
) -> dict[str, object]:
    items = [
        role_item(
            "laser_top_long_edge_topview",
            "line",
            {"x1": 500, "y1": 100, "x2": 1500, "y2": 100},
        ),
        role_item(
            "laser_bottom_long_edge_topview",
            "line",
            {"x1": 500, "y1": 600, "x2": 1500, "y2": 600},
        ),
        role_item(
            "trench_side_left", "line", {"x1": 500, "y1": 0, "x2": 500, "y2": 800}
        ),
    ]
    if include_ball:
        items.append(
            role_item(
                f"{target}_top_ball", "circle", {"x": 900, "y": 400, "radius": 50}
            )
        )
    return session(*items, capture_id=capture_id)


def validate_rb_split_and_geometry() -> None:
    expected_order = {
        "ball_1": [
            "2.1.1R",
            "2.1.1B",
            "2.1.2R",
            "2.1.2B",
            "2.2.1",
            "3.1.1R",
            "3.1.1B",
            "3.1.2R",
            "3.1.2B",
            "4.1.1R",
            "4.1.1B",
            "4.1.2R",
            "4.1.2B",
            "4.1.3R",
            "4.1.4B",
        ],
        "ball_2": [
            "6.1.1R",
            "6.1.1B",
            "6.1.2R",
            "6.1.2B",
            "6.2.1",
            "7.1.1R",
            "7.1.1B",
            "7.1.2R",
            "7.1.2B",
            "8.1.1R",
            "8.1.1B",
            "8.1.2R",
            "8.1.2B",
            "8.1.3R",
            "8.1.4B",
        ],
    }
    assert workflow.CAPTURE_ORDER_BY_TARGET == expected_order
    assert workflow.CAPTURE_ID_SCHEME == "cleanroom_r_b_capture_ids_v2"
    for capture_id, spec in workflow.CAPTURE_SPECS.items():
        roles = workflow.ROLE_SPECS[capture_id]
        if spec["target_kind"] == "rectangle":
            assert capture_id.endswith("R") and roles
            assert all("ball" not in role for role in roles)
        elif spec["target_kind"] == "ball":
            assert capture_id.endswith("B") and len(roles) == 1
            assert "ball" in roles[0]
        else:
            assert capture_id in {"2.2.1", "6.2.1"} and not roles

    assert "ball_1_top_ball" in workflow.ROLE_SPECS["4.1.1B"]
    assert "ball_1_top_ball" in workflow.ROLE_SPECS["4.1.2B"]
    assert "ball_2_top_ball" in workflow.ROLE_SPECS["8.1.1B"]
    assert "ball_2_top_ball" in workflow.ROLE_SPECS["8.1.2B"]
    for target, capture_ids in (
        ("ball_1", ("4.1.1B", "4.1.2B")),
        ("ball_2", ("8.1.1B", "8.1.2B")),
    ):
        for capture_id in capture_ids:
            prediction = workflow.camera_center_prediction(
                capture_id, fine_top_session(target, capture_id)
            )
            assert prediction["prediction_kind"] == "top_ball_short_edge_midpoint"
            assert prediction["camera_center_target_px"] == {"x": 700.0, "y": 375.0}
            try:
                workflow.camera_center_prediction(
                    capture_id,
                    fine_top_session(target, capture_id, include_ball=False),
                )
            except ValueError as exc:
                assert f"{target}_top_ball" in str(exc)
            else:
                raise AssertionError(f"{capture_id} accepted missing {target} geometry")

    for capture_id in (
        "2.1.1B",
        "2.1.2B",
        "3.1.1B",
        "3.1.2B",
        "4.1.1B",
        "4.1.2B",
        "4.1.4B",
        "6.1.1B",
        "6.1.2B",
        "7.1.1B",
        "7.1.2B",
        "8.1.1B",
        "8.1.2B",
        "8.1.4B",
    ):
        stages = {
            parameter_value(statement, "Stage")
            for statement in parsed_block(capture_id)
            if statement.attrib.get("Name") == "MoveStage"
        }
        assert stages <= {"Camera_Y"}, (capture_id, stages)

    setup_moves = [
        parameter_value(statement, "Stage")
        for statement in parsed_block("8.1.3R")
        if statement.attrib.get("Name") == "MoveStage"
    ]
    assert (
        setup_moves.index("Camera_X")
        < setup_moves.index("Camera_Z")
        < setup_moves.index("Zoom")
    )

    base = session(
        role_item("ball_1_side_ball", "circle", {"x": 550, "y": 150, "radius": 40}),
        role_item(
            "laser_lasing_edge_sideview",
            "line",
            {"x1": 500, "y1": 100, "x2": 100, "y2": 100},
        ),
        role_item(
            "laser_air_edge_sideview",
            "line",
            {"x1": 500, "y1": 250, "x2": 100, "y2": 250},
        ),
        role_item(
            "laser_short_edge_sideview",
            "line",
            {"x1": 500, "y1": 100, "x2": 500, "y2": 250},
        ),
        capture_id="3.1.2B",
    )
    legacy = dict(base)
    legacy["selected_recognition"] = dict(base["selected_recognition"])
    legacy["selected_recognition"].update(
        role_item(
            "trench_left_edge_sideview",
            "line",
            {"x1": 600, "y1": 50, "x2": 600, "y2": 400},
        )
    )
    legacy["overhang_um"] = 50.0
    active_geometry = workflow.side_geometry(base, "ball_1_side_ball")
    legacy_geometry = workflow.side_geometry(legacy, "ball_1_side_ball")
    for key in (
        "P_lasing_short_px",
        "P_air_short_px",
        "height_um_per_pixel",
        "signed_um_per_pixel",
        "side_y_down_image_unit",
    ):
        assert active_geometry[key] == legacy_geometry[key]
    assert "trench_left_edge_sideview" not in review_ui.ROLE_SHAPE_KIND
    assert "trench_left_edge_sideview" not in vision_lab.FEATURE_ROLE_CHOICES


def validate_combined_workflow_and_no_detector_gate() -> None:
    combined_path = (
        ROOT
        / "SUB_cleanroom_vision_workflow/SUB_CleanroomCombinedWorkflow_Guarded.xseq"
    )
    rows = list(ET.parse(combined_path).getroot().findall("Statement"))
    labels = [(index, row.attrib.get("Label", "")) for index, row in enumerate(rows)]
    preset_order = [
        label.removeprefix("L_Capture_").removesuffix("_Preset").replace("_", ".")
        for _index, label in labels
        if label.startswith("L_Capture_") and label.endswith("_Preset")
    ]
    assert preset_order == [
        *workflow.CAPTURE_ORDER_BY_TARGET["ball_1"],
        *workflow.CAPTURE_ORDER_BY_TARGET["ball_2"],
    ]
    label_index = {label: index for index, label in labels if label}
    assert (
        label_index["L_Capture_4_1_4B_Done"]
        < label_index["L_Transition_4_2_0_Start"]
        < label_index["L_Capture_6_1_1R_Preset"]
        < label_index["L_Transition_9_1_0_Start"]
        < label_index["L_Transition_9_2_0_Start"]
    )
    assert workflow.LASER_CLEARANCE_UM == 100.0
    assert workflow.BALL_1_PARK_DELTA_Z_UM == 500.0
    assert workflow.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0")
    assert [spec["kind"] for spec in workflow.TRANSITION_SPECS.values()].count(
        "park_ball_1"
    ) == 1
    sources = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (
            PYTHON_ENV / "cleanroom_workflow.py",
            PYTHON_ENV / "cleanroom_review_ui.py",
            ROOT / "tools/generate_cleanroom_yase.py",
        )
    )
    assert "rb_detection.confidence" not in sources
    assert "YELLOW_UNSUPPORTED" not in sources
    assert '"memory_updated": False' in sources


def validate_autofocus_and_accept_yellow() -> None:
    review_source = inspect.getsource(review_ui.CleanroomReviewApp)
    assert 'text="Autofocus + Retake"' in review_source
    assert '"action": "autofocus_requested"' in review_source
    assert 'text="Accept Yellow"' in review_source

    combined_path = (
        ROOT
        / "SUB_cleanroom_vision_workflow/SUB_CleanroomCombinedWorkflow_Guarded.xseq"
    )
    labels = {
        statement.attrib.get("Label", "")
        for statement in ET.parse(combined_path).getroot().findall("Statement")
    }
    for capture_id, policy in workflow.CAPTURE_FOCUS_POLICY.items():
        if not policy["enabled"]:
            continue
        safe = generator.safe_id(capture_id)
        assert f"L_Capture_{safe}_AutofocusStart" in labels
        assert f"L_Autofocus_Capture_{safe}_Step" in labels
        assert f"L_Capture_{safe}_AutofocusFailureRetake" in labels

    circle = review_ui.LabYellowCircle(
        kind="circle",
        center=(123.5, 456.25),
        radius_px=37.0,
        residual_px=1.0,
        visible_arc_fraction=0.8,
    )
    circle_entries = review_ui.accepted_yellow_role_entries("4.1.4B", circle)
    assert set(circle_entries) == {"ball_1_top_ball"}
    assert circle_entries["ball_1_top_ball"]["shape"] == {
        "x": 123.5,
        "y": 456.25,
        "radius": 37.0,
        "score": 1.0,
        "label": "operator-accepted yellow circle",
    }

    rectangle = review_ui.LabYellowRectangle(
        kind="rectangle",
        bounds=(100.0, 200.0, 500.0, 320.0),
    )
    top_entries = review_ui.accepted_yellow_role_entries("2.1.1R", rectangle)
    assert set(top_entries) == {
        "laser_top_long_edge_topview",
        "laser_bottom_long_edge_topview",
        "trench_side_left",
    }
    assert top_entries["trench_side_left"]["shape"]["x1"] == 500.0
    ball_2_top_entries = review_ui.accepted_yellow_role_entries("6.1.1R", rectangle)
    assert "trench_side_left" in ball_2_top_entries
    assert "trench_side_right" not in ball_2_top_entries

    side_entries = review_ui.accepted_yellow_role_entries("3.1.1R", rectangle)
    assert set(side_entries) == {
        "laser_lasing_edge_sideview",
        "laser_air_edge_sideview",
        "laser_short_edge_sideview",
    }
    assert side_entries["laser_lasing_edge_sideview"]["shape"]["y1"] == 200.0
    assert side_entries["laser_air_edge_sideview"]["shape"]["y1"] == 320.0
    assert side_entries["laser_short_edge_sideview"]["shape"]["x1"] == 500.0
    assert review_ui.accepted_yellow_role_entries("4.1.3R", None) == {}

    fine_top_entries = review_ui.accepted_yellow_role_entries("4.1.3R", rectangle)
    assert set(fine_top_entries) == {
        "laser_top_long_edge_topview",
        "laser_bottom_long_edge_topview",
        "trench_side_left",
    }

    profiles = rb_vision.load_lab_step_profiles()
    fine_top_profile = profiles["4.1.3R"]
    assert fine_top_profile["source_capture_id"] == "4.1.3R"
    assert fine_top_profile["profile_version"] == "rb-equivalent-transfer-2026-08-27-v1"
    assert fine_top_profile["search_prior"]["kind"] == "none"
    synthetic = np.full((1944, 2592), 220, dtype=np.uint8)
    synthetic[700:1220, 300:1900] = 35
    rb_vision.LAB_STEP_PROFILES.clear()
    detection = rb_vision.detect_lab_target(synthetic, "4.1.3R")
    assert detection.status == "OK"
    assert detection.yellow is not None


def validate_trench_relative_side_detection() -> None:
    affected = ("2.1.2R", "3.1.1R", "6.1.2R", "7.1.1R")
    profiles = rb_vision.load_lab_step_profiles()
    for capture_id in affected:
        profile = profiles[capture_id]
        expected_method = (
            "trench_relative_side_rectangle_v1"
            if capture_id in {"2.1.2R", "6.1.2R"}
            else "cyan_first_chip_horizon_side_rectangle_v2"
        )
        assert profile["detector_method"] == expected_method
        expected_context = {
            "reference_feature",
            "expected_pair_gap_height_ratio",
            "pair_gap_ratio_tolerance",
            "expected_laser_top_offset_height_ratio",
            "laser_top_offset_ratio_tolerance",
            "max_abs_slope",
            "max_interruption_height_ratio",
        }
        if capture_id in {"2.1.2R", "6.1.2R"}:
            expected_context.update(
                {
                    "fallback_pair_gap_height_ratio",
                    "fallback_pair_gap_ratio_tolerance",
                    "fallback_laser_top_offset_height_ratio",
                    "fallback_laser_top_offset_ratio_tolerance",
                    "expected_surface_to_lower_edge_height_ratio",
                    "surface_to_lower_edge_ratio_tolerance",
                }
            )
            assert profile["side_context"]["reference_feature"] == "bright_u_surface"
        else:
            assert profile["side_context"]["reference_feature"] == "cyan_chip_horizon"
            assert "20260827T140900_laser_working:3.1.1R" not in ",".join(
                profile["provenance"]
            )
        assert set(profile["side_context"]) == expected_context
        assert profile["search_prior"] == {
            "hard_crop": False,
            "kind": "none",
            "rationale": profile["search_prior"]["rationale"],
        }
    for capture_id in ("3.1.2R", "7.1.2R"):
        assert (
            profiles[capture_id]["detector_method"] == "cyan_consecutive_crossing_pairs"
        )
    refined_ball_2 = profiles["7.1.2B"]
    assert (
        refined_ball_2["profile_version"]
        == "rb-side-ball-sensitive-candidates-2026-08-28-v1"
    )
    assert refined_ball_2["detector_method"] == "radial_gradient_large_sensitive_v2"
    assert refined_ball_2["hough_accumulator_thresholds"] == [20.0, 16.0]
    assert refined_ball_2["search_prior"]["kind"] == "none"

    def synthetic_scene(
        *,
        shift_x: int = 0,
        shift_y: int = 0,
        slope: float = 0.0,
        ambiguous: bool = False,
    ):
        image = np.full((1944, 2592), 220, dtype=np.uint8)
        xs = np.arange(image.shape[1], dtype=float)
        center_x = 0.5 * float(image.shape[1] - 1)
        upper = 700.0 + shift_y + slope * (xs - center_x)
        lower = 750.0 + shift_y + slope * (xs - center_x)
        trench = (
            np.column_stack(
                (
                    np.r_[xs, xs[::-1]],
                    np.r_[upper, lower[::-1]],
                )
            )
            .round()
            .astype(np.int32)
        )
        cv2.fillPoly(image, [trench], 35)
        image[800 + shift_y :] = 30
        laser_top = 830 + shift_y
        laser_bottom = 867 + shift_y
        laser_left = 900 + shift_x
        laser_right = 1385 + shift_x
        image[laser_top:laser_bottom, laser_left:laser_right] = 245
        image[laser_top:laser_bottom, laser_left + 210 : laser_left + 235] = 30
        # A bright strip too close to the trench is a deliberate old-detector trap.
        image[770 + shift_y : 807 + shift_y, 40:460] = 250
        if ambiguous:
            image[laser_top:laser_bottom, 120:605] = 245
        return image, (laser_left, laser_top, laser_right, laser_bottom)

    rb_vision.LAB_STEP_PROFILES.clear()
    for kwargs in ({}, {"shift_x": 260, "shift_y": 180, "slope": 0.015}):
        image, expected = synthetic_scene(**kwargs)
        result = rb_vision.detect_lab_target(image, "2.1.2R")
        assert result.status in {"OK", "OK_AMBIGUOUS"}
        assert result.yellow is not None
        left, top, right, bottom = result.yellow.bounds
        assert abs(top - expected[1]) <= 12.0, (result.yellow.bounds, expected)
        assert abs(bottom - expected[3]) <= 12.0, (result.yellow.bounds, expected)
        assert abs(right - expected[2]) <= 16.0, (result.yellow.bounds, expected)
        cyan_ys = [point[1] for contour in result.cyan_contours for point in contour]
        assert min(cyan_ys) <= 720.0 + kwargs.get("shift_y", 0)
        assert max(cyan_ys) >= expected[3] - 8.0

    ambiguous_image, _expected = synthetic_scene(ambiguous=True)
    ambiguous_result = rb_vision.detect_lab_target(ambiguous_image, "2.1.2R")
    assert ambiguous_result.yellow is not None
    assert ambiguous_result.status == "OK_AMBIGUOUS"

    uniform = np.full((1944, 2592), 128, dtype=np.uint8)
    missing = rb_vision.detect_lab_target(uniform, "2.1.2R")
    assert missing.status == "NO_TRENCH_REFERENCE"
    assert missing.yellow is None

    def cyan_first_scene(
        *,
        shift_x: int = 0,
        shift_y: int = 0,
        slope: float = 0.0,
        ambiguous: bool = False,
    ):
        image = np.full((1944, 2592), 28, dtype=np.uint8)
        image[:460] = 248
        xs = np.arange(image.shape[1], dtype=float)
        center_x = 0.5 * float(image.shape[1] - 1)
        horizon_top = 670.0 + shift_y + slope * (xs - center_x)
        horizon_bottom = horizon_top + 110.0
        chip = (
            np.column_stack(
                (
                    np.r_[xs, xs[::-1]],
                    np.r_[horizon_top, horizon_bottom[::-1]],
                )
            )
            .round()
            .astype(np.int32)
        )
        cv2.fillPoly(image, [chip], 225)
        cv2.rectangle(
            image,
            (930 + shift_x, 650 + shift_y),
            (1010 + shift_x, 720 + shift_y),
            28,
            -1,
        )
        laser_top = 820.0 + shift_y + slope * (xs - center_x)
        laser_bottom = laser_top + 67.0
        spans = [(220 + shift_x, 1116 + shift_x)]
        if ambiguous:
            spans.append((1400 + shift_x, 2296 + shift_x))
        for left, right in spans:
            laser = (
                np.column_stack(
                    (
                        np.r_[xs[left:right], xs[left:right][::-1]],
                        np.r_[laser_top[left:right], laser_bottom[left:right][::-1]],
                    )
                )
                .round()
                .astype(np.int32)
            )
            cv2.fillPoly(image, [laser], 245)
            cv2.rectangle(
                image,
                (left + 390, 820 + shift_y),
                (left + 402, 887 + shift_y),
                28,
                -1,
            )
        # A bright upper strip and a circle are deliberate non-laser traps.
        cv2.rectangle(
            image,
            (1250 + shift_x, 740 + shift_y),
            (2110 + shift_x, 807 + shift_y),
            240,
            -1,
        )
        cv2.circle(
            image,
            (1800 + shift_x, 1050 + shift_y),
            90,
            180,
            10,
        )
        return image, (
            220.0 + shift_x,
            820.0 + shift_y,
            1116.0 + shift_x,
            887.0 + shift_y,
        )

    for kwargs in (
        {},
        {"shift_x": 180, "shift_y": 120, "slope": 0.003},
    ):
        image, expected = cyan_first_scene(**kwargs)
        result = rb_vision.detect_lab_target(image, "3.1.1R")
        assert result.status == "OK" and result.yellow is not None
        assert result.cyan_support >= rb_vision.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION
        left, top, right, bottom = result.yellow.bounds
        assert abs(left - expected[0]) <= 16.0, (result.yellow.bounds, expected)
        assert abs(top - expected[1]) <= 12.0, (result.yellow.bounds, expected)
        assert abs(right - expected[2]) <= 16.0, (result.yellow.bounds, expected)
        assert abs(bottom - expected[3]) <= 12.0, (result.yellow.bounds, expected)
        cyan_ys = [point[1] for contour in result.cyan_contours for point in contour]
        assert min(cyan_ys) <= top - 1.4 * profiles["3.1.1R"]["expected_height_px"]
        assert max(cyan_ys) >= bottom - 8.0

    ambiguous_image, _expected = cyan_first_scene(ambiguous=True)
    ambiguous_result = rb_vision.detect_lab_target(ambiguous_image, "3.1.1R")
    assert ambiguous_result.status == "OK_AMBIGUOUS"
    assert ambiguous_result.yellow is not None


def validate_paired_top_camera_plan_binding() -> None:
    run_id = "paired_top_binding_validator"
    run = {
        "run_id": run_id,
        "status": "active",
        "active_run_contract_version": workflow.ACTIVE_RUN_CONTRACT_VERSION,
        "capture_contract_version": workflow.CAPTURE_CONTRACT_VERSION,
        "side_y_convention": workflow.SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": workflow.FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": workflow.FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": workflow.TOP_X_COORDINATE_CONVENTION,
    }

    def record(capture_id: str, image_hash: str) -> dict[str, object]:
        return {
            "run_id": run_id,
            "capture_id": capture_id,
            "revision": 1,
            "source_image_sha256": image_hash,
        }

    current_pose = {
        "camera": {"machine_x_um": 100.0, "machine_y_um": 0.0, "machine_z_um": -50.0},
        "tower_1": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "tower_2": {"machine_x_um": 0.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
        "zoom": {"zoom_um": 0.0},
    }

    for (
        source_ball_id,
        destination_id,
    ) in workflow.CAMERA_CENTERING_DESTINATION_BY_SOURCE.items():
        source_rectangle_id = str(
            workflow.CAPTURE_SPECS[source_ball_id]["pair_capture_id"]
        )
        source_pair = [
            {
                "capture_id": source_rectangle_id,
                "revision": 1,
                "source_image_sha256": f"{source_rectangle_id}-hash",
            },
            {
                "capture_id": source_ball_id,
                "revision": 1,
                "source_image_sha256": f"{source_ball_id}-hash",
            },
        ]
        source_plan = {
            "source_capture_ids": [item["capture_id"] for item in source_pair],
            "source_capture_revisions": {
                item["capture_id"]: item["revision"] for item in source_pair
            },
            "source_image_sha256_by_capture": {
                item["capture_id"]: item["source_image_sha256"] for item in source_pair
            },
        }
        assert workflow.camera_plan_source_identity(
            source_plan
        ) == workflow.provenance_identity_by_capture(source_pair), destination_id
        source_plan["source_capture_revisions"][source_rectangle_id] = 2
        assert workflow.camera_plan_source_identity(
            source_plan
        ) != workflow.provenance_identity_by_capture(source_pair), destination_id

    def validate_transition(
        *,
        top_rectangle_id: str,
        top_ball_id: str,
        side_ball_id: str,
        destination_id: str,
    ) -> None:
        top_r_hash = f"{top_rectangle_id}-hash"
        top_b_hash = f"{top_ball_id}-hash"
        side_rectangle_id = str(workflow.CAPTURE_SPECS[side_ball_id]["pair_capture_id"])
        side_r_hash = f"{side_rectangle_id}-hash"
        side_b_hash = f"{side_ball_id}-hash"
        top_pair = [
            {
                "capture_id": top_rectangle_id,
                "revision": 1,
                "source_image_sha256": top_r_hash,
            },
            {
                "capture_id": top_ball_id,
                "revision": 1,
                "source_image_sha256": top_b_hash,
            },
        ]
        assert workflow.provenance_identity_by_capture(top_pair) == {
            top_rectangle_id: (1, top_r_hash),
            top_ball_id: (1, top_b_hash),
        }
        # This was the defect: coercing the valid two-record list to one
        # dictionary yielded an empty binding and rejected both coarse camera
        # transitions unconditionally.
        assert workflow.provenance_identity_by_capture({"captures": top_pair}) == {}

        plan = {
            "run_id": run_id,
            "source_capture_id": side_ball_id,
            "source_capture_revision": 1,
            "source_image_sha256": side_b_hash,
            "source_capture_ids": [side_rectangle_id, side_ball_id],
            "source_capture_revisions": {side_rectangle_id: 1, side_ball_id: 1},
            "source_image_sha256_by_capture": {
                side_rectangle_id: side_r_hash,
                side_ball_id: side_b_hash,
            },
            "destination_capture_id": destination_id,
            "paired_top_source": top_pair,
            "target_camera_pose_um": {"machine_x_um": 125.0, "machine_z_um": -75.0},
        }
        memory = {
            "schema_version": workflow.SCHEMA_VERSION,
            "active_run": run,
            "capture_records": {
                top_rectangle_id: record(top_rectangle_id, top_r_hash),
                top_ball_id: record(top_ball_id, top_b_hash),
                side_rectangle_id: record(side_rectangle_id, side_r_hash),
                side_ball_id: record(side_ball_id, side_b_hash),
            },
            "camera_centering_plans": {destination_id: plan},
        }
        with tempfile.TemporaryDirectory(
            prefix="paired_top_plan_validation_"
        ) as temp_dir:
            memory_path = Path(temp_dir) / "memory.json"
            memory_path.write_text(json.dumps(memory), encoding="utf-8")
            params = {
                "schema_version": workflow.SCHEMA_VERSION,
                "memory_path": str(memory_path),
                "capture_id": destination_id,
                "machine_positions_um": current_pose,
            }
            result = workflow.next_camera_center_move(params)
            assert result["action"] == "camera_center_move_requested"
            assert result["move_count"] == 2

            memory["capture_records"][side_rectangle_id]["revision"] = 2
            memory_path.write_text(json.dumps(memory), encoding="utf-8")
            try:
                workflow.next_camera_center_move(params)
            except ValueError as exc:
                assert "stale R/B source binding" in str(exc)
            else:
                raise AssertionError(
                    f"camera plan for {destination_id} accepted a stale source rectangle revision"
                )

            memory["capture_records"][side_rectangle_id]["revision"] = 1
            memory["capture_records"][top_ball_id]["revision"] = 2
            memory_path.write_text(json.dumps(memory), encoding="utf-8")
            try:
                workflow.next_camera_center_move(params)
            except ValueError as exc:
                assert "stale paired top binding" in str(exc)
            else:
                raise AssertionError(
                    f"camera plan for {destination_id} accepted a genuinely stale paired-top revision"
                )

    validate_transition(
        top_rectangle_id="2.1.1R",
        top_ball_id="2.1.1B",
        side_ball_id="2.1.2B",
        destination_id="3.1.1R",
    )
    validate_transition(
        top_rectangle_id="6.1.1R",
        top_ball_id="6.1.1B",
        side_ball_id="6.1.2B",
        destination_id="7.1.1R",
    )


def validate_replay_selector_and_waits() -> None:
    original = replay.discover_validated_replay_runs
    replay.discover_validated_replay_runs = lambda _root: [
        {"run_id": "newest", "path": "C:/validated/newest", "modified_time_ns": 2},
        {"run_id": "older", "path": "C:/validated/older", "modified_time_ns": 1},
    ]
    try:
        cancelled = replay.select_run(
            {
                "schema_version": 1,
                "evidence_root": str(ROOT),
                "selection_result": {"cancelled": True},
            }
        )
        assert cancelled["action"] == "replay_selection_cancelled"
        assert cancelled["move_count"] == 0
        selected = replay.select_run(
            {
                "schema_version": 1,
                "evidence_root": str(ROOT),
                "selection_result": {
                    "cancelled": False,
                    "confirmed": True,
                    "run_id": "newest",
                },
            }
        )
        assert selected["action"] == "replay_run_selected"
        assert selected["run_source"] == "C:/validated/newest"
    finally:
        replay.discover_validated_replay_runs = original

    replay_path = (
        ROOT / "SUB_cleanroom_manual" / "SUB_CleanroomReplaySavedRun_Guarded.xseq"
    )
    root = ET.parse(replay_path).getroot()
    default_source = next(
        parameter_value(statement, "Default value")
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") == "DeclareStrParam"
    )
    assert default_source == "CHOOSE"
    assert all(
        float(parameter_value(statement, "Wait time [ms]")) == 200.0
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") == "Delay"
    )

    with tempfile.TemporaryDirectory(prefix="cleanroom_replay_validation_") as temp_dir:
        state_path = Path(temp_dir) / "state.json"
        replay.write_json_atomic(
            state_path,
            {
                "schema_version": replay.SCHEMA_VERSION,
                "record_type": "cleanroom_run_replay_state",
                "run_id": "validator_run",
                "moves": [
                    {
                        "stage": "Illu_Coax",
                        "target_um": 0.2,
                        "operation_kind": "camera_setting",
                        "source_kind": "validator",
                    }
                ],
                "next_index": 0,
                "applied_moves": [],
            },
        )
        result = replay.record_replay_move(
            {
                "schema_version": replay.SCHEMA_VERSION,
                "replay_state_path": str(state_path),
                "stage": "Illu_Coax",
                "expected_target_um": 0.2,
                "readback_um": 0.9,
            }
        )
        assert result["ok"] is True
        state = replay.load_replay_state(state_path)
        assert state["applied_moves"][0]["readback_enforced"] is False

    active_xseqs = [
        *sorted((ROOT / "SUB_cleanroom_manual").glob("SUB_Cleanroom*.xseq")),
        *sorted((ROOT / "SUB_cleanroom_vision_workflow").glob("SUB_Cleanroom*.xseq")),
    ]
    assert active_xseqs
    for path in active_xseqs:
        delays = []
        for statement in ET.parse(path).getroot().findall("Statement"):
            if statement.attrib.get("Name") == "Delay":
                delays.append(float(parameter_value(statement, "Wait time [ms]")))
        assert set(delays) <= {50.0, 200.0}, path.name
        if path.name == "SUB_CleanroomAutofocus_Guarded.xseq":
            assert delays and set(delays) == {50.0}, path.name

def validate_unified_optical_optimizer() -> None:
    assert optical.SCHEMA_VERSION == 7
    assert optical_strategies.IMPLEMENTATION_VERSION == 2
    assert optical.SCORE_DEFINITION_VERSION == 2
    assert optical_strategies.STEP_SCHEDULE_UM == (1.0, 0.5, 0.25)
    assert tuple(
        value["id"] for value in optical_strategies.algorithm_specs()
    ) == optical_strategies.ALGORITHM_ORDER
    assert len(optical_strategies.ALGORITHM_ORDER) == 7
    assert [
        value["id"]
        for value in optical_strategies.algorithm_specs()
        if value["recommended"]
    ] == ["hybrid_pattern_quadratic"]

    for legacy_schema in (4, 5, 6):
        result = optical.CleanroomOpticalAlignmentStep().run(
            {"schema_version": legacy_schema, "command": "next_operation"}
        )
        assert result["action"] == "error"
        assert result["move_count"] == 0

    generated = generator.optical_alignment_sequence()
    canonical_path = (
        ROOT
        / "SUB_cleanroom_vision_workflow"
        / "SUB_CleanroomOpticalAlignment_Guarded.xseq"
    )
    assert canonical_path.read_text(encoding="utf-8") == generated
    generated_xml = ET.fromstring(generated)
    moved_stages = {
        parameter_value(statement, "Stage")
        for statement in generated_xml.findall("Statement")
        if statement.attrib.get("Name") == "MoveStage"
    }
    assert moved_stages == set(optical.OPTIMIZER_AXIS_ORDER)
    assert not (PYTHON_ENV / "cleanroom_optical_first_improvement.py").exists()
    assert not (
        ROOT
        / "SUB_cleanroom_vision_workflow"
        / "SUB_CleanroomOpticalAlignment_FirstImprovement_Guarded.xseq"
    ).exists()

    contract_path = (
        ROOT
        / "reference_data"
        / "cleanroom_optical_optimizer_contract_v7.schema.json"
    )
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    assert contract["$defs"]["response"]["properties"]["schema_version"] == {
        "const": 7
    }
    assert contract["$defs"]["session"]["properties"]["configuration"][
        "properties"
    ]["step_schedule_um"] == {"const": [1.0, 0.5, 0.25]}


def validate_optical_profile_evaluation() -> None:
    assert optical_evaluation.SCHEMA_VERSION == 2
    assert optical_evaluation.FRAMES_PER_PLACEMENT == 3
    assert optical_evaluation.MIN_INCREMENT_UM == 0.25
    assert optical_evaluation.MAX_PLACEMENTS == 1600
    assert [value["id"] for value in optical_evaluation.MODE_SPECS] == [
        "z_common",
        "z_differential",
        "y_common",
        "y_differential",
    ]
    rejected = optical_evaluation.CleanroomOpticalOptimizationEvaluationStep().run(
        {"schema_version": 1, "command": "next_operation"}
    )
    assert rejected["action"] == "error"
    assert rejected["move_count"] == 0

    generated = generator.optical_evaluation_sequence()
    canonical_path = (
        ROOT
        / "SUB_cleanroom_manual"
        / "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq"
    )
    assert canonical_path.read_text(encoding="utf-8") == generated
    generated_xml = ET.fromstring(generated)
    statements = generated_xml.findall("Statement")
    moved_stages = {
        parameter_value(statement, "Stage")
        for statement in statements
        if statement.attrib.get("Name") == "MoveStage"
    }
    assert moved_stages == set(optical_evaluation.AXIS_ORDER)
    assert sum(statement.attrib.get("Name") == "GetAnalogOut" for statement in statements) == 4
    assert all(
        parameter_value(statement, "Module")
        == "cleanroom_optical_optimization_evaluation"
        for statement in statements
        if statement.attrib.get("Name") == "TMPython_ExecuteScript"
    )
    contract = json.loads(
        (
            ROOT
            / "reference_data"
            / "cleanroom_optical_optimization_evaluation_contract_v2.schema.json"
        ).read_text(encoding="utf-8")
    )
    assert contract["$defs"]["response"]["properties"]["schema_version"] == {
        "const": 2
    }
    assert contract["$defs"]["session"]["properties"]["configuration"][
        "properties"
    ]["minimum_increment_um"] == {"const": 0.25}


def main() -> int:
    validate_capture_lighting_boundaries()
    validate_rb_split_and_geometry()
    validate_combined_workflow_and_no_detector_gate()
    validate_autofocus_and_accept_yellow()
    validate_trench_relative_side_detection()
    validate_paired_top_camera_plan_binding()
    validate_replay_selector_and_waits()
    validate_unified_optical_optimizer()
    validate_optical_profile_evaluation()
    print(
        "Active cleanroom lighting/workflow validation passed (repository only; no hardware motion)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
