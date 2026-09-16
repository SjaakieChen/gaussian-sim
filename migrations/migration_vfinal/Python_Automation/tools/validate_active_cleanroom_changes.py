"""Repository-only regression checks for the active lighting/workflow update."""

from __future__ import annotations

import inspect
import json
import sys
import tempfile
import xml.etree.ElementTree as ET
from itertools import pairwise, product
from pathlib import Path
from types import SimpleNamespace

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
import standard_cleanroom_run_storage as run_storage
import standard_cleanroom_xseq_adapter as xseq_adapter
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
        assert float(parameter_value(boundary[4], "Wait time [ms]")) == float(
            workflow.CAPTURE_SETTINGS_SETTLE_DELAY_MS
        )
        delays = [
            float(parameter_value(statement, "Wait time [ms]"))
            for statement in statements
            if statement.attrib.get("Name") == "Delay"
        ]
        expected_delays = {float(workflow.CAPTURE_SETTINGS_SETTLE_DELAY_MS)}
        if bool(workflow.CAPTURE_FOCUS_POLICY[capture_id].get("enabled")):
            expected_delays.add(float(generator.AUTOFOCUS_SETTLE_DELAY_MS))
        assert delays and set(delays) == expected_delays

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
    target: str,
    capture_id: str,
    *,
    include_ball: bool = True,
    include_trench_right: bool = False,
) -> dict[str, object]:
    reference_role = (
        "trench_left_laser_topview"
        if capture_id in {"2.1.1R", "4.1.1R", "6.1.1R", "8.1.1R"}
        else "laser_short_edge_topview"
    )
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
            reference_role,
            "line",
            {"x1": 500, "y1": 0, "x2": 500, "y2": 800},
        ),
    ]
    if include_trench_right:
        items.append(
            role_item(
                "trench_side_right",
                "line",
                {"x1": 1728, "y1": 0, "x2": 1728, "y2": 800},
            )
        )
    if include_ball:
        items.append(
            role_item(
                f"{target}_top_ball", "circle", {"x": 900, "y": 400, "radius": 50}
            )
        )
    result = session(*items, capture_id=capture_id)
    result["placement_parameters"] = workflow.placement_parameters_snapshot()
    return result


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
    combined_program = json.loads(
        (ROOT / "programs/combined_workflow.json").read_text(encoding="utf-8")
    )
    assert combined_program["entry_id"] == "combined_workflow"
    label_index = {
        str(label): int(index)
        for label, index in combined_program["labels"].items()
    }
    labels = sorted(label_index.items(), key=lambda item: item[1])
    preset_order = [
        label.removeprefix("L_Capture_").removesuffix("_Preset").replace("_", ".")
        for label, _index in labels
        if label.startswith("L_Capture_") and label.endswith("_Preset")
    ]
    assert preset_order == [
        *workflow.CAPTURE_ORDER_BY_TARGET["ball_1"],
        *workflow.CAPTURE_ORDER_BY_TARGET["ball_2"],
    ]
    assert (
        label_index["L_AfterEntry_ball_1"]
        < label_index["L_AfterEntry_ball_2"]
        < label_index["L_Capture_2_1_1R_Preset"]
        < label_index["L_Capture_4_1_4B_Done"]
        < label_index["L_Transition_4_2_0_Start"]
        < label_index["L_Capture_6_1_1R_Preset"]
        < label_index["L_Transition_9_1_0_Start"]
        < label_index["L_Transition_9_2_0_Start"]
    )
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
    autofocus_dialog_source = inspect.getsource(review_ui.AutofocusRoiDialog)
    assert '"Draw Autofocus ROI"' in review_source
    assert 'text="Confirm ROI and Start Autofocus"' in autofocus_dialog_source
    assert 'text="Clear autofocus ROI"' in autofocus_dialog_source
    assert 'text="Redraw"' in autofocus_dialog_source
    assert 'text="Cancel"' in autofocus_dialog_source
    assert "No Camera-Y motion occurs until you confirm this box" in autofocus_dialog_source
    assert '"operator_confirmed_focus_roi"' in review_source
    assert '"action": "autofocus_requested"' in review_source
    assert '"Accept Yellow + Execute"' in review_source
    assert 'text="Retake and Autofocus"' in review_source
    assert review_source.index('text="Retake"') < review_source.index(
        'text="Retake and Autofocus"'
    )
    assert "self.has_required_roles and not self.autofocus_setup_only" not in review_source
    assert workflow.ALLOWED_AUTOFOCUS_ROI_SOURCES == {"operator_confirmed_focus_roi"}

    expected_mandatory = {
        "3.1.2R",
        "3.1.2B",
        "4.1.3R",
        "4.1.4B",
        "7.1.2R",
        "7.1.2B",
        "8.1.3R",
        "8.1.4B",
    }
    expected_available = {
        capture_id
        for capture_id, spec in workflow.CAPTURE_SPECS.items()
        if spec.get("operator_review_required", True)
    }
    assert workflow.WORKFLOW_AUTOFOCUS_CAPTURE_IDS == expected_available
    assert {
        capture_id
        for capture_id, policy in workflow.CAPTURE_FOCUS_POLICY.items()
        if policy["enabled"]
    } == expected_available
    assert {
        capture_id
        for capture_id, policy in workflow.CAPTURE_FOCUS_POLICY.items()
        if policy["mandatory_before_review"]
    } == expected_mandatory
    assert {
        policy["roi_kind"] for policy in workflow.CAPTURE_FOCUS_POLICY.values()
    } == {"rectangle"}

    combined_program = json.loads(
        (ROOT / "programs/combined_workflow.json").read_text(encoding="utf-8")
    )
    labels = set(combined_program["labels"])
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
        "trench_left_laser_topview",
    }
    assert top_entries["trench_left_laser_topview"]["shape"]["x1"] == 500.0
    ball_2_top_entries = review_ui.accepted_yellow_role_entries("6.1.1R", rectangle)
    assert "trench_left_laser_topview" in ball_2_top_entries
    assert "laser_short_edge_topview" not in ball_2_top_entries
    assert "trench_side_right" not in ball_2_top_entries
    fine_top_entries = review_ui.accepted_yellow_role_entries("4.1.2R", rectangle)
    assert "laser_short_edge_topview" in fine_top_entries
    assert "trench_left_laser_topview" not in fine_top_entries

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

    selected_seed = review_ui.autofocus_rectangle_from_display_drag(
        (30.0, 40.0),
        (180.0, 90.0),
        display_scale=3,
        image_size=(1000, 800),
    )
    assert selected_seed == {
        "kind": "rectangle",
        "x1": 90.0,
        "y1": 120.0,
        "x2": 540.0,
        "y2": 270.0,
    }
    assert review_ui.autofocus_rectangle_from_display_drag(
        (-20.0, -10.0),
        (600.0, 500.0),
        display_scale=2,
        image_size=(1000, 800),
    ) == {
        "kind": "rectangle",
        "x1": 0.0,
        "y1": 0.0,
        "x2": 1000.0,
        "y2": 800.0,
    }
    assert review_ui.autofocus_rectangle_from_display_drag(
        (10.0, 10.0),
        (11.0, 11.0),
        display_scale=2,
        image_size=(1000, 800),
    ) is None

    gate = object.__new__(review_ui.CleanroomReviewApp)
    gate.capture_id = "4.1.3R"
    gate.image_path = Path(__file__)
    gate.image_size = (1000, 800)
    gate.photo = object()
    gate.result = None
    gate.destroy = lambda: None
    original_dialog = review_ui.AutofocusRoiDialog

    class FakeAutofocusRoiDialog:
        def __init__(self, owner, *, capture_id, photo, image_size):
            assert owner is gate
            assert capture_id == gate.capture_id
            assert photo is gate.photo
            assert image_size == gate.image_size

        def show(self):
            return selected_seed

    review_ui.AutofocusRoiDialog = FakeAutofocusRoiDialog
    try:
        gate.autofocus_and_retake()
    finally:
        review_ui.AutofocusRoiDialog = original_dialog
    assert gate.result == {
        "action": "autofocus_requested",
        "capture_id": gate.capture_id,
        "roi": selected_seed,
        "roi_source": "operator_confirmed_focus_roi",
        "source_image_sha256": review_ui.sha256_path(Path(__file__)),
        "memory_updated": False,
    }

    finest_top_entries = review_ui.accepted_yellow_role_entries("4.1.3R", rectangle)
    assert set(finest_top_entries) == {
        "laser_top_long_edge_topview",
        "laser_bottom_long_edge_topview",
        "laser_short_edge_topview",
    }

    trench_session = fine_top_session(
        "ball_2", "6.1.1R", include_ball=False, include_trench_right=True
    )
    trench_measurement = workflow.laser_short_edge_to_trench_right_measurement(
        trench_session
    )
    assert abs(trench_measurement["raw_trench_left_to_trench_right_um"] - 1228.0) < 1e-9
    assert trench_measurement[workflow.LASER_OVERHEAD_KEY] == 50.0
    assert abs(trench_measurement["distance_machine_x_um"] - 1178.0) < 1e-9
    assert trench_measurement["laser_short_edge_midpoint_px"]["x"] == 550.0
    assert abs(trench_measurement["residual_machine_z_um"]) < 1e-9
    trench_indicators = review_ui.measurement_scale_indicators(
        "6.1.1R", trench_session
    )
    span_indicator = next(
        item
        for item in trench_indicators
        if item.get("measurement_kind")
        == "laser_short_edge_to_trench_right_machine_x"
    )
    assert span_indicator["physical_distance_um"] == 1178.0
    assert "1178.0 um" in span_indicator["label"]
    assert "1228.0 - 50.0 overhead" in span_indicator["label"]
    assert span_indicator["line_offset_px"] == 8.0
    raw_span_indicator = next(
        item
        for item in trench_indicators
        if item.get("measurement_kind") == "trench_left_to_trench_right_machine_x"
    )
    assert raw_span_indicator["physical_distance_um"] == 1228.0
    assert raw_span_indicator["line_offset_px"] == -8.0
    assert raw_span_indicator["label_dy"] < 0 < span_indicator["label_dy"]

    final_targets = workflow.final_targets_from_trench_span_um(1228.0, 45.0, 50.0)
    assert final_targets["ball_1"]["machine_x_um"] == 295.0
    assert final_targets["ball_2"]["machine_x_um"] == 883.0
    assert final_targets["target_ball_1_to_ball_2_surface_gap_um"] == 88.0
    placement_parameters = workflow.placement_parameters_snapshot(45.0, 50.0)
    final_preview = review_ui.next_position_indicators(
        "8.1.4B",
        {
            "final_reference_session": fine_top_session(
                "ball_2", "8.1.3R", include_ball=False
            ),
            "final_target_coordinates_um": {
                "ball_2": final_targets["ball_2"]
            },
            "placement_parameters": placement_parameters,
        },
    )
    assert len(final_preview) == 1
    assert final_preview[0]["label"] == (
        "Final Ball 2 center X=883.0 um; surface gap=45 um left of trench right"
    )
    assert "6.1.1R" in workflow.source_capture_ids_for_transition(
        workflow.TRANSITION_SPECS["9.1.0"]
    )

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


def validate_run_storage_directory_routing() -> None:
    with tempfile.TemporaryDirectory(prefix="cleanroom_storage_route_") as folder:
        python_root = Path(folder) / "python_env"
        evidence_root = python_root / "log" / "cleanroom_run_evidence"
        evidence_root.mkdir(parents=True)
        state = {
            "program_id": "combined_workflow",
            "run_storage": {
                "schema_version": 1,
                "layout_version": 2,
                "session_id": "test_session",
                "directory_id": "combined_workflow_20260908_1412",
                "program_id": "combined_workflow",
                "owner_kind": "run",
                "owner_id": "test_run",
            },
        }
        storage = run_storage.RunStorage(state, python_root)
        assert storage.route(evidence_root) == evidence_root
        assert storage.route(python_root / "log" / "flat_projection.json") == (
            storage.runtime / "flat_projection.json"
        )
        stale_run_root = (
            python_root
            / "log"
            / "cleanroom_run_evidence"
            / "operation_combined_workflow_20260908_1412"
            / "runtime"
            / "cleanroom_run_evidence"
            / "test_run"
        )
        with run_storage.activate(storage):
            corrected = xseq_adapter._runtime_params(
                json.dumps(
                    {
                        "run_id": "test_run",
                        "run_evidence_dir": stale_run_root.as_posix(),
                        "evidence_root_dir": evidence_root.as_posix(),
                    }
                ),
                state,
            )
        assert corrected["evidence_root_dir"] == storage.evidence_root.as_posix()
        assert corrected["run_evidence_dir"] == storage.owner_root.as_posix()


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
        "placement_parameters": workflow.placement_parameters_snapshot(),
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
        float(parameter_value(statement, "Wait time [ms]")) == 50.0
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
        assert set(delays) <= {50.0}, path.name
        if path.name == "SUB_CleanroomAutofocus_Guarded.xseq":
            assert delays and set(delays) == {50.0}, path.name

def validate_unified_optical_optimizer() -> None:
    assert optical.SCHEMA_VERSION == 9
    assert optical_strategies.IMPLEMENTATION_VERSION == 2
    assert optical.SCORE_DEFINITION_VERSION == 2
    assert optical_strategies.STEP_SCHEDULE_UM == (1.0, 0.5, 0.25)
    assert optical_strategies.REQUEST_BOUNDARY_TOLERANCE_UM == 0.25
    projected_block = {"serial": 1, "request_counter": 0, "step_um": 1.0}
    projected_instruction = optical_strategies._request(
        projected_block,
        "quadratic_prediction",
        [0.9313204999998561, 1.0104135000001406, -0.9579235000001063, -0.9874509999990551],
    )
    projected_request = projected_instruction["request"]
    assert projected_request["offset"] == [
        0.9313204999998561,
        1.0,
        -0.9579235000001063,
        -0.9874509999990551,
    ]
    assert abs(
        projected_request["boundary_projection"]["maximum_overshoot_um"]
        - 0.01041350000014063
    ) < 1e-12
    assert projected_request["boundary_projection"]["tolerance_um"] == 0.25
    try:
        optical_strategies._request(
            {"serial": 1, "request_counter": 0, "step_um": 1.0},
            "invalid_prediction",
            [1.250001, 0.0, 0.0, 0.0],
        )
    except ValueError as exc:
        assert "allowed readback tolerance is 0.25 um" in str(exc)
    else:
        raise AssertionError("a proposal beyond the physical boundary tolerance was accepted")
    timing_state = {
        "started_at_utc": "2026-09-03T09:00:00Z",
        "completed_at_utc": None,
        "duration_seconds": None,
    }
    assert optical.session_elapsed_seconds(
        timing_state,
        ended_at_utc="2026-09-03T09:01:30.250000Z",
    ) == 90.25
    optical.finalize_session_timing(
        timing_state,
        completed_at_utc="2026-09-03T09:01:30.250000Z",
    )
    assert timing_state["duration_seconds"] == 90.25
    assert optical.format_duration_seconds(timing_state["duration_seconds"]) == "1m 30s"
    assert tuple(
        value["id"] for value in optical_strategies.algorithm_specs()
    ) == optical_strategies.ALGORITHM_ORDER
    assert len(optical_strategies.ALGORITHM_ORDER) == 7
    assert [
        value["id"]
        for value in optical_strategies.algorithm_specs()
        if value["recommended"]
    ] == ["hybrid_pattern_quadratic"]

    for legacy_schema in range(1, optical.SCHEMA_VERSION):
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
    assert generator.read_xseq_text(canonical_path) == generated
    generated_xml = ET.fromstring(generated)
    statements = generated_xml.findall("Statement")
    set_analog = [
        statement
        for statement in statements
        if statement.attrib.get("Name") == "SetAnalogOut"
    ]
    assert len(set_analog) == 4
    get_analog_indices = [
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "GetAnalogOut"
    ]
    assert len(get_analog_indices) == 8
    assert {
        parameter_value(statement, "Analog Line"): float(parameter_value(statement, "Value"))
        for statement in set_analog
    } == {
        "cam_12_ExpTime": 10000.0,
        "Illu_Coax": 0.0,
        "Illu_1": 0.0,
        "Illu_2": 0.0,
    }
    setup_index = next(
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "TMPython_ExecuteScript"
        and parameter_value(statement, "Class") == "CleanroomOpticalAlignmentStep"
    )
    run_context_index = next(
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Name") == "TMPython_ExecuteScript"
        and parameter_value(statement, "Class") == "CleanroomWorkflowStep"
    )
    first_setting_index = statements.index(set_analog[0])
    last_setting_index = statements.index(set_analog[-1])
    loop_index = next(
        index
        for index, statement in enumerate(statements)
        if statement.attrib.get("Label") == "L_Optical_Loop"
    )
    start_readback_indices = [
        index for index in get_analog_indices if index < setup_index
    ]
    assert len(start_readback_indices) == 4
    assert {
        parameter_value(statements[index], "Analog Line")
        for index in start_readback_indices
    } == {"cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"}
    assert run_context_index < setup_index < first_setting_index <= last_setting_index < loop_index
    assert statements[last_setting_index + 1].attrib.get("Name") == "Delay"
    assert float(parameter_value(statements[last_setting_index + 1], "Wait time [ms]")) == 50.0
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
        / "cleanroom_optical_optimizer_contract_v9.schema.json"
    )
    contract = json.loads(contract_path.read_text(encoding="utf-8"))
    assert contract["$defs"]["response"]["properties"]["schema_version"] == {
        "const": 9
    }
    assert contract["$defs"]["session"]["properties"]["configuration"][
        "properties"
    ]["step_schedule_um"] == {"const": [1.0, 0.5, 0.25]}
    assert contract["$defs"]["startPreset"]["properties"]["schema_version"] == {
        "const": 9
    }
    assert contract["$defs"]["session"]["properties"]["duration_seconds"] == {
        "type": ["number", "null"],
        "minimum": 0,
    }
    assert contract["$defs"]["startPreset"]["properties"]["rois_at_save"] == {
        "$ref": "#/$defs/optimizerRois"
    }
    assert contract["$defs"]["comparisonRoi"]["properties"]["source"] == {
        "enum": ["operator_drawn", "saved_run_default", "fixed_v22_default"]
    }
    assert optical.fixed_comparison_rois((3000, 4096)) == optical.FIXED_COMPARISON_ROIS


def validate_optimizer_auto_continue() -> None:
    with tempfile.TemporaryDirectory(prefix="optimizer_auto_continue_") as temp_dir:
        state = {
            "selection": {"algorithm_id": "hybrid_pattern_quadratic"},
            "pending_recommendation": {"action": "refine"},
            "active_block": {"serial": 3},
            "evidence_dir": temp_dir,
        }
        approval_sources: list[str] = []
        original_apply = optical.apply_recommendation

        def fake_apply(
            _state: dict[str, object], *, approval_source: str = "operator_review"
        ) -> None:
            approval_sources.append(approval_source)

        optical.apply_recommendation = fake_apply  # type: ignore[assignment]
        try:
            assert optical.auto_continue_intermediate_recommendation(state) is True
        finally:
            optical.apply_recommendation = original_apply

        assert approval_sources == ["automatic_until_final"]
        assert state["review_history"][0]["record_type"] == (
            "optimizer_block_auto_continue"
        )
        assert (Path(temp_dir) / "events.jsonl").is_file()

        stop_state = {
            "selection": {"algorithm_id": "hybrid_pattern_quadratic"},
            "pending_recommendation": {"action": "stop"},
            "active_block": {"serial": 4},
            "evidence_dir": temp_dir,
        }
        assert optical.auto_continue_intermediate_recommendation(stop_state) is False
        assert "review_history" not in stop_state

        persisted_review_state = {
            "review": {"kind": "block"},
            "phase": "block_review",
            "status": "running",
        }
        interception_calls: list[str] = []
        original_load = optical.load_state
        original_positions = optical.machine_positions_from_params
        original_persist = optical.persist_state
        original_auto = optical.auto_continue_intermediate_recommendation
        original_handle = optical.handle_review
        original_final_readback = optical.handle_final_pose_readback

        def fake_auto_persisted(value: dict[str, object]) -> bool:
            interception_calls.append("auto")
            value["phase"] = "final_pose_readback"
            return True

        def stop_after_readback_dispatch(_state: dict[str, object]) -> None:
            raise RuntimeError("validator reached automatic final pose readback")

        def reject_ui(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("persisted intermediate review reached the UI")

        optical.load_state = lambda _params: persisted_review_state  # type: ignore[assignment]
        optical.machine_positions_from_params = lambda _params: {}  # type: ignore[assignment]
        optical.persist_state = lambda _state, _params: None  # type: ignore[assignment]
        optical.auto_continue_intermediate_recommendation = fake_auto_persisted  # type: ignore[assignment]
        optical.handle_review = reject_ui  # type: ignore[assignment]
        optical.handle_final_pose_readback = stop_after_readback_dispatch  # type: ignore[assignment]
        try:
            try:
                optical.next_operation({})
            except RuntimeError as exc:
                assert "reached automatic final pose readback" in str(exc)
            else:
                raise AssertionError("persisted-review integration check did not terminate")
        finally:
            optical.load_state = original_load
            optical.machine_positions_from_params = original_positions
            optical.persist_state = original_persist
            optical.auto_continue_intermediate_recommendation = original_auto
            optical.handle_review = original_handle
            optical.handle_final_pose_readback = original_final_readback
        assert interception_calls == ["auto"]


def optical_visual_visit(
    sequence: int,
    request_offset: tuple[float, float, float, float],
    *,
    step_um: float = 1.0,
    block_serial: int = 1,
    center: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
    score: float | None = None,
    role: str = "probe",
) -> dict[str, object]:
    z1_request, y1_request, z2_request, y2_request = request_offset
    z1 = center[0] + z1_request * step_um
    y1 = center[1] + y1_request * step_um
    z2 = center[2] + z2_request * step_um
    y2 = center[3] + y2_request * step_um
    return {
        "sequence": sequence,
        "score": float(score if score is not None else sequence),
        "mad": 0.0,
        "role": role,
        "movement_class": optical_strategies.classify_offset(list(request_offset)),
        "block_serial": block_serial,
        "block_kind": "validator",
        "step_um": step_um,
        "projected_x_um": 3.0 * z2 + z1,
        "projected_y_um": 3.0 * y2 + y1,
        "block_center_z1_um": center[0],
        "block_center_y1_um": center[1],
        "block_center_z2_um": center[2],
        "block_center_y2_um": center[3],
        "request_z1": z1_request,
        "request_y1": y1_request,
        "request_z2": z2_request,
        "request_y2": y2_request,
        "request_z1_um": z1_request * step_um,
        "request_y1_um": y1_request * step_um,
        "request_z2_um": z2_request * step_um,
        "request_y2_um": y2_request * step_um,
        "target_z1_um": z1,
        "target_y1_um": y1,
        "target_z2_um": z2,
        "target_y2_um": y2,
        "z1_um": z1,
        "y1_um": y1,
        "z2_um": z2,
        "y2_um": y2,
    }


def validate_optical_visualizations() -> None:
    cheap_offsets = [
        (0.0, 0.0, 0.0, 0.0),
        *[
            tuple(float(sign if axis == index else 0.0) for axis in range(4))
            for index in range(4)
            for sign in (-1, 1)
        ],
        (0.2, 0.1, 0.8, 0.8),
        (0.0, 0.0, 0.0, 0.0),
    ]
    cheap = [
        optical_visual_visit(index, offset, role="hybrid_probe")
        for index, offset in enumerate(cheap_offsets, start=1)
    ]
    cheap_layout = optical.current_block_heatmap_layout(cheap)
    assert len(cheap_layout["panels"]) == 6
    center_panel = next(
        panel
        for panel in cheap_layout["panels"]
        if panel["z2_low_um"] == panel["z2_high_um"] == 0.0
        and panel["y2_low_um"] == panel["y2_high_um"] == 0.0
    )
    assert len(center_panel["points"]) == 5
    assert max(point["stack_count"] for point in center_panel["points"]) == 2
    center_cell = next(
        point
        for point in center_panel["points"]
        if point["panel_z1_um"] == point["panel_y1_um"] == 0.0
    )
    assert center_cell["is_ball1_block_center_cell"] is True
    assert center_cell["ball1_center_block_serials"] == [1]
    assert center_cell["ball1_center_offsets_from_optical_start"] == [
        {"block_serial": 1, "z1_um": 0.0, "y1_um": 0.0}
    ]
    assert "BALL 1 BLOCK-CENTER CELL" in optical.current_stack_detail(
        center_panel, center_cell
    )
    assert cheap_layout["ball1_center_cell_border_color"] == "#ff5fd7"
    assert cheap_layout["ball1_center_cell_border_scale"] == (
        "2_to_7_px_at_2_px_per_um"
    )
    assert center_cell["ball1_center_distance_from_optical_start_um"] == 0.0
    assert optical.ball1_center_border_width(center_cell) == 2.0
    assert cheap_layout["ball1_center_cell_rule"] == (
        "contains_exact_zero_ball1_request_from_block_center"
    )

    complete_grid = [
        optical_visual_visit(index, tuple(float(value) for value in offset))
        for index, offset in enumerate(product((-1, 0, 1), repeat=4), start=1)
    ]
    grid_layout = optical.current_block_heatmap_layout(complete_grid)
    assert len(grid_layout["panels"]) == 9
    assert {len(panel["points"]) for panel in grid_layout["panels"]} == {9}
    assert grid_layout["panel_half_span_um"] == 1.5
    assert grid_layout["cell_half_span_um"] == 0.5
    assert all(
        sum(bool(point["is_ball1_block_center_cell"]) for point in panel["points"])
        == 1
        for panel in grid_layout["panels"]
    )
    middle_row = sorted(
        [
            panel
            for panel in grid_layout["panels"]
            if panel["center_y2_um"] == 0.0
        ],
        key=lambda panel: panel["center_z2_um"],
    )
    assert middle_row[0]["display_right_um"] == middle_row[1]["display_left_um"]
    assert middle_row[1]["display_right_um"] == middle_row[2]["display_left_um"]
    for panel in grid_layout["panels"]:
        for point in panel["points"]:
            assert (
                float(point["display_x_um"]) - grid_layout["cell_half_span_um"]
                >= float(panel["display_left_um"])
            )
            assert (
                float(point["display_x_um"]) + grid_layout["cell_half_span_um"]
                <= float(panel["display_right_um"])
            )
            assert (
                float(point["display_y_um"]) - grid_layout["cell_half_span_um"]
                >= float(panel["display_bottom_um"])
            )
            assert (
                float(point["display_y_um"]) + grid_layout["cell_half_span_um"]
                <= float(panel["display_top_um"])
            )

    merge_visits = [
        optical_visual_visit(1, (0.0, 0.0, 0.0, 0.0)),
        optical_visual_visit(2, (0.0, 0.0, 0.4, 0.3)),
        optical_visual_visit(3, (0.0, 0.0, 0.6, 0.0)),
    ]
    merge_layout = optical.current_block_heatmap_layout(merge_visits)
    assert merge_layout["merge_limit_um"] == 0.5
    assert len(merge_layout["panels"]) == 2
    merged = next(
        panel for panel in merge_layout["panels"] if panel["ball2_position_count"] == 2
    )
    assert merged["z2_high_um"] - merged["z2_low_um"] <= 0.5
    assert merged["y2_high_um"] - merged["y2_low_um"] <= 0.5
    assert len(merged["points"]) == 1
    assert merged["points"][0]["stack_count"] == 2
    assert merged["placement_rule"] == "nearest_ball2_step_slot"
    assert merged["center_z2_um"] == 0.0
    assert merged["center_y2_um"] == 0.0

    merged_cross_visits = [
        optical_visual_visit(index, offset)
        for index, offset in enumerate(
            [
                (0.0, 0.0, 0.0, 0.0),
                (-1.0, 0.0, 0.0, 0.0),
                (1.0, 0.0, 0.0, 0.0),
                (0.0, -1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0, 0.0),
                (0.0, 0.0, 0.225, 0.160),
            ],
            start=1,
        )
    ]
    merged_cross = optical.current_block_heatmap_layout(merged_cross_visits)
    assert len(merged_cross["panels"]) == 1
    assert len(merged_cross["panels"][0]["points"]) == 5
    assert sum(
        point["stack_count"] for point in merged_cross["panels"][0]["points"]
    ) == 6

    adaptive_ball1 = optical.current_block_heatmap_layout(
        [
            optical_visual_visit(1, (1.24, -1.16, 0.0, 0.0), step_um=0.25),
            optical_visual_visit(2, (1.20, -1.12, 0.0, 0.0), step_um=0.25),
        ]
    )
    adaptive_ball1_panel = adaptive_ball1["panels"][0]
    adaptive_ball1_point = adaptive_ball1_panel["points"][0]
    assert adaptive_ball1_panel["cell_placement_rule"] == "nearest_ball1_step_slot"
    assert adaptive_ball1_point["panel_z1_um"] == 0.25
    assert adaptive_ball1_point["panel_y1_um"] == -0.25
    assert adaptive_ball1_point["stack_count"] == 2
    assert adaptive_ball1_point["is_ball1_block_center_cell"] is False
    assert adaptive_ball1_point["ball1_center_block_serials"] == []
    assert (
        adaptive_ball1_point["display_x_um"] + adaptive_ball1["cell_half_span_um"]
        <= adaptive_ball1_panel["display_right_um"]
    )
    assert (
        adaptive_ball1_point["display_y_um"] - adaptive_ball1["cell_half_span_um"]
        >= adaptive_ball1_panel["display_bottom_um"]
    )

    aligned_adaptive_visits = [
        optical_visual_visit(1, (0.0, 0.0, -1.0, 1.0), step_um=0.5),
        optical_visual_visit(2, (0.0, 0.0, 1.0, 1.0), step_um=0.5),
        optical_visual_visit(3, (0.0, 0.0, 0.108, 0.936), step_um=0.5),
    ]
    aligned_adaptive = optical.current_block_heatmap_layout(aligned_adaptive_visits)
    adaptive_panel = next(
        panel
        for panel in aligned_adaptive["panels"]
        if panel["z2_low_um"] == panel["z2_high_um"] == 0.054
    )
    assert adaptive_panel["center_z2_um"] == 0.0
    assert adaptive_panel["center_y2_um"] == 0.5
    aligned_row = sorted(
        aligned_adaptive["panels"], key=lambda panel: panel["display_left_um"]
    )
    assert aligned_row[0]["display_right_um"] == aligned_row[1]["display_left_um"]
    assert aligned_row[1]["display_right_um"] == aligned_row[2]["display_left_um"]

    history_visits = [
        optical_visual_visit(
            1,
            (0.0, 0.0, 1.0, 0.0),
            step_um=1.0,
            block_serial=1,
        ),
        optical_visual_visit(
            2,
            (1.0, 0.0, 0.0, 0.0),
            step_um=0.5,
            block_serial=2,
            center=(0.0, 0.0, 1.0, 0.0),
        ),
        optical_visual_visit(
            3,
            (0.0, 0.0, 0.0, 0.0),
            step_um=0.5,
            block_serial=3,
            center=(0.5, 0.0, 1.0, 0.0),
        ),
        optical_visual_visit(
            4,
            (0.0, 0.0, 0.0, 0.0),
            step_um=0.25,
            block_serial=4,
            center=(1.4, -1.2, -1.0, 0.0),
        ),
    ]
    history = optical.history_overlay_layout(history_visits)
    assert history["ball1_center_limit_um"] == 1.0
    assert history["panel_half_span_um"] == 1.5
    assert history["panel_size_policy"] == "three_by_three_cells_at_each_panel_step"
    assert history["panel_identity_policy"] == (
        "commanded_ball2_target_nearest_step_slot"
    )
    assert len(history["panels"]) == 3
    assert [value["coordinate_um"] for value in history["z2_axis"]] == [-1.0, 1.0]
    assert [value["coordinate_um"] for value in history["y2_axis"]] == [0.0]
    assert history["outer_layout"] == (
        "shared_nearest_commanded_ball2_step_slots"
    )
    assert history["outer_scale"] == 3.0
    assert [value["coordinate_um"] for value in history["z2_major_ticks"]] == [
        -1.0,
        -0.5,
        0.0,
        0.5,
        1.0,
    ]
    coarse_panel = next(
        panel
        for panel in history["panels"]
        if panel["step_um"] == 1.0
    )
    half_panel = next(
        panel for panel in history["panels"] if panel["step_um"] == 0.5
    )
    quarter_panel = next(
        panel for panel in history["panels"] if panel["step_um"] == 0.25
    )
    assert half_panel["block_serials"] == [2, 3]
    assert len(half_panel["points"]) == 2
    half_center = next(
        point for point in half_panel["points"] if point["is_ball1_block_center_cell"]
    )
    assert half_center["ball1_center_block_serials"] == [3]
    assert half_center["ball1_center_offsets_from_optical_start"] == [
        {"block_serial": 3, "z1_um": 0.5, "y1_um": 0.0}
    ]
    assert half_center["ball1_center_distance_from_optical_start_um"] == 0.5
    assert optical.ball1_center_border_width(half_center) == 3.0
    assert optical.ball1_origin_canvas_direction(half_center) == (-1.0, 0.0)
    assert "ΔZ1 +0.500" in optical.ball1_center_offset_detail(half_center)
    assert "BALL 1 BLOCK-CENTER CELL" in optical.history_stack_detail(
        half_panel, half_center
    )
    assert coarse_panel["display_right_um"] - coarse_panel["display_left_um"] == 3.0
    assert half_panel["display_right_um"] - half_panel["display_left_um"] == 1.5
    assert quarter_panel["display_right_um"] - quarter_panel["display_left_um"] == 0.75
    assert coarse_panel["display_center_x_um"] == 3.0
    assert half_panel["display_center_x_um"] == 3.0
    assert quarter_panel["display_center_x_um"] == -3.0
    assert quarter_panel["display_center_y_um"] == 0.0
    assert all(point["outlier"] is False for point in history["points"])
    assert {point["marker_half_um"] for point in history["points"]} == {
        0.5,
        0.25,
        0.125,
    }
    assert history["marker_half_step_factor"] == 0.5
    assert history["marker_size_policy"] == "half_step_coarse_first_fine_last"
    assert history["ball1_center_cell_border_color"] == "#ff5fd7"
    assert history["ball1_center_cell_border_scale"] == (
        "2_to_7_px_at_2_px_per_um"
    )
    assert history["ball1_center_cell_rule"] == (
        "contains_exact_zero_ball1_request_from_block_center"
    )
    assert sum(
        bool(point["is_ball1_block_center_cell"]) for point in history["points"]
    ) == 3
    assert sorted(point["sequence"] for point in history["points"]) == [1, 2, 3, 4]
    for point in history["points"]:
        panel = next(
            value for value in history["panels"] if value["panel_id"] == point["panel_id"]
        )
        assert point["display_x_um"] - point["marker_half_um"] >= panel["display_left_um"]
        assert point["display_x_um"] + point["marker_half_um"] <= panel["display_right_um"]
        assert point["display_y_um"] - point["marker_half_um"] >= panel["display_bottom_um"]
        assert point["display_y_um"] + point["marker_half_um"] <= panel["display_top_um"]
        assert point["display_y_um"] - point["marker_half_um"] >= history["y_low_um"]
        assert point["display_y_um"] + point["marker_half_um"] <= history["y_high_um"]

    contained_edge = optical.history_overlay_layout(
        [optical_visual_visit(1, (1.0, 0.0, 0.0, 0.0), step_um=1.0)]
    )
    edge_panel = contained_edge["panels"][0]
    edge_point = edge_panel["points"][0]
    assert edge_point["outlier"] is False
    assert (
        edge_point["display_x_um"] + edge_point["marker_half_um"]
        == edge_panel["display_right_um"]
    )

    wide_history = optical.history_overlay_layout(
        [
            optical_visual_visit(
                index,
                (0.0, 0.0, float(index), 0.0),
                step_um=1.0,
                block_serial=index,
            )
            for index in range(12)
        ]
    )
    wide_geometry = optical.history_canvas_geometry(wide_history)
    assert wide_geometry["content_width"] > 1000.0
    assert wide_geometry["pixels_per_um"] * 3.0 == optical.HISTORY_PANEL_SIZE_PX

    class FakeCanvas:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

        def pack(self, *_args: object, **_kwargs: object) -> None:
            return None

        def configure(self, *args: object, **kwargs: object) -> int:
            return self._record("configure", *args, **kwargs)

        def _record(self, name: str, *args: object, **kwargs: object) -> int:
            self.calls.append((name, args, kwargs))
            return len(self.calls)

        def create_text(self, *args: object, **kwargs: object) -> int:
            return self._record("text", *args, **kwargs)

        def create_rectangle(self, *args: object, **kwargs: object) -> int:
            return self._record("rectangle", *args, **kwargs)

        def create_line(self, *args: object, **kwargs: object) -> int:
            return self._record("line", *args, **kwargs)

        def create_oval(self, *args: object, **kwargs: object) -> int:
            return self._record("oval", *args, **kwargs)

        def bind(self, *args: object, **kwargs: object) -> int:
            return self._record("bind", *args, **kwargs)

        def itemconfigure(self, *args: object, **kwargs: object) -> int:
            return self._record("itemconfigure", *args, **kwargs)

        def bbox(self, *_args: object) -> tuple[float, float, float, float]:
            return (0.0, 0.0, 1000.0, 680.0)

        def scale(self, *args: object, **kwargs: object) -> int:
            return self._record("scale", *args, **kwargs)

        def move(self, *args: object, **kwargs: object) -> int:
            return self._record("move", *args, **kwargs)

        def delete(self, *args: object, **kwargs: object) -> int:
            return self._record("delete", *args, **kwargs)

        def tag_raise(self, *args: object, **kwargs: object) -> int:
            return self._record("tag_raise", *args, **kwargs)

        def canvasx(self, value: float) -> float:
            return value

        def canvasy(self, value: float) -> float:
            return value

    import tkinter as tk
    from tkinter import ttk

    class FakeWidget:
        def __init__(self, *_args: object, **kwargs: object) -> None:
            self.kwargs = kwargs

        def pack(self, *_args: object, **_kwargs: object) -> None:
            return None

        def place(self, *_args: object, **_kwargs: object) -> None:
            return None

        def lift(self) -> None:
            return None

        def pack_propagate(self, *_args: object, **_kwargs: object) -> None:
            return None

        def set(self, *_args: object, **_kwargs: object) -> None:
            return None

        def configure(self, **kwargs: object) -> None:
            self.kwargs.update(kwargs)

        def tag_configure(self, *_args: object, **_kwargs: object) -> None:
            return None

        def delete(self, *_args: object, **_kwargs: object) -> None:
            return None

        def insert(self, *_args: object, **_kwargs: object) -> None:
            return None

        def yview(self, *_args: object, **_kwargs: object) -> None:
            return None

        def yview_moveto(self, *_args: object, **_kwargs: object) -> None:
            return None

    original_canvas = tk.Canvas
    original_tk_frame = tk.Frame
    original_text = tk.Text
    original_frame = ttk.Frame
    original_label = ttk.Label
    original_button = ttk.Button
    original_scrollbar = ttk.Scrollbar
    created: list[FakeCanvas] = []

    def fake_canvas(*args: object, **kwargs: object) -> FakeCanvas:
        value = FakeCanvas(*args, **kwargs)
        created.append(value)
        return value

    tk.Canvas = fake_canvas  # type: ignore[assignment]
    tk.Frame = FakeWidget  # type: ignore[assignment]
    tk.Text = FakeWidget  # type: ignore[assignment]
    ttk.Frame = FakeWidget  # type: ignore[assignment]
    ttk.Label = FakeWidget  # type: ignore[assignment]
    ttk.Button = FakeWidget  # type: ignore[assignment]
    ttk.Scrollbar = FakeWidget  # type: ignore[assignment]
    try:
        optical.draw_current_heatmap_matrix(object(), cheap_layout)
        optical.draw_history_overlay(object(), history)
    finally:
        tk.Canvas = original_canvas
        tk.Frame = original_tk_frame
        tk.Text = original_text
        ttk.Frame = original_frame
        ttk.Label = original_label
        ttk.Button = original_button
        ttk.Scrollbar = original_scrollbar
    assert len(created) == 2
    assert any(call[0] == "rectangle" for call in created[0].calls)
    assert any(
        call[0] == "rectangle" and call[2].get("width") == 0
        for call in created[0].calls
    )
    assert any(
        call[0] == "rectangle"
        and call[2].get("outline") == optical.BALL1_CENTER_CELL_BORDER_COLOR
        and call[2].get("width") == 2.0
        for call in created[0].calls
    )
    current_texts = [
        str(call[2].get("text") or "")
        for call in created[0].calls
        if call[0] == "text"
    ]
    assert not any(
        len(text) > 1 and text[0] == "P" and text[1].isdigit()
        for text in current_texts
    )
    assert any("thick border side faces origin" in text for text in current_texts)
    assert not any("ΔZ1" in text or "ΔY1" in text for text in current_texts)
    assert not any(
        call[0] == "line" and call[2].get("dash") == (2, 3)
        for call in created[1].calls
    )
    history_texts = [
        str(call[2].get("text") or "")
        for call in created[1].calls
        if call[0] == "text"
    ]
    assert "+1.000" in history_texts
    assert "-1.000" in history_texts
    assert not any(
        len(text) > 1 and text[0] == "P" and text[1].isdigit()
        for text in history_texts
    )
    assert any(
        call[0] == "rectangle" and call[2].get("width") == 0
        for call in created[1].calls
    )
    history_magenta_widths = {
        round(float(call[2].get("width") or 0.0), 3)
        for call in created[1].calls
        if call[0] == "line"
        and call[2].get("fill") == optical.BALL1_CENTER_CELL_BORDER_COLOR
    }
    assert len(history_magenta_widths) > 1
    assert any("thick border side faces origin" in text for text in history_texts)
    assert not any("ΔZ1" in text or "ΔY1" in text for text in history_texts)
    history_bindings = {
        str(call[1][0]) for call in created[1].calls if call[0] == "bind"
    }
    assert "<MouseWheel>" in history_bindings
    assert {
        "<ButtonPress-1>",
        "<B1-Motion>",
        "<ButtonRelease-1>",
    } <= history_bindings
    assert "<Shift-MouseWheel>" not in history_bindings
    assert "<Control-MouseWheel>" not in history_bindings
    assert sum(
        1
        for call in created[1].calls
        if call[0] == "rectangle" and call[2].get("outline") == "#3f4a58"
    ) == sum(
        1
        for panel in history["panels"]
        if float(panel.get("coarsest_step_um") or 0.0)
        >= optical.OPTIMIZER_INITIAL_STEP_UM - 1e-12
    )
    assert any(
        call[0] == "rectangle"
        and call[2].get("outline") == "#29313b"
        and call[2].get("dash") == (2, 5)
        for call in created[1].calls
    )
    assert not any(
        call[0] == "line" and call[2].get("fill") == "#28323e"
        for call in created[1].calls
    )
    history_configuration = next(
        call for call in created[1].calls if call[0] == "configure"
    )
    assert history_configuration[2]["cursor"] == "fleur"
    expected_history_geometry = optical.history_canvas_geometry(history)
    assert history_configuration[2]["scrollregion"] == (
        0.0,
        0.0,
        expected_history_geometry["content_width"],
        expected_history_geometry["content_height"],
    )
    assert expected_history_geometry["content_width"] >= 1400.0
    assert expected_history_geometry["content_height"] >= 1050.0
    history_left, history_top, history_right, history_bottom = (
        expected_history_geometry["plot_box"]
    )
    assert abs(
        history_left
        - (expected_history_geometry["content_width"] - history_right)
    ) <= 1e-9
    assert abs(
        history_top
        - (expected_history_geometry["content_height"] - history_bottom)
    ) <= 1e-9


def validate_optical_profile_evaluation() -> None:
    assert optical_evaluation.SCHEMA_VERSION == 3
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
    assert generator.read_xseq_text(canonical_path) == generated
    generated_xml = ET.fromstring(generated)
    statements = generated_xml.findall("Statement")
    moved_stages = {
        parameter_value(statement, "Stage")
        for statement in statements
        if statement.attrib.get("Name") == "MoveStage"
    }
    assert moved_stages == set(optical_evaluation.AXIS_ORDER)
    assert sum(statement.attrib.get("Name") == "GetAnalogOut" for statement in statements) == 4
    assert sum(statement.attrib.get("Name") == "SetAnalogOut" for statement in statements) == 0
    python_statements = [
        statement
        for statement in statements
        if statement.attrib.get("Name") == "TMPython_ExecuteScript"
    ]
    assert parameter_value(python_statements[0], "Module") == "cleanroom_workflow"
    assert parameter_value(python_statements[0], "Class") == "CleanroomWorkflowStep"
    assert all(
        parameter_value(statement, "Module")
        == "cleanroom_optical_optimization_evaluation"
        for statement in python_statements[1:]
    )
    contract = json.loads(
        (
            ROOT
            / "reference_data"
            / "cleanroom_optical_optimization_evaluation_contract_v3.schema.json"
        ).read_text(encoding="utf-8")
    )
    assert contract["$defs"]["response"]["properties"]["schema_version"] == {
        "const": 3
    }
    assert contract["$defs"]["session"]["properties"]["configuration"][
        "properties"
    ]["minimum_increment_um"] == {"const": 0.25}


def validate_repeatable_run_scoped_optical_procedures() -> None:
    run_id = "20260831T120000Z_repeatability"
    completed_run = {
        "run_id": run_id,
        "status": "completed",
        "active_run_contract_version": workflow.ACTIVE_RUN_CONTRACT_VERSION,
        "capture_contract_version": workflow.CAPTURE_CONTRACT_VERSION,
        "side_y_convention": workflow.SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": workflow.FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": workflow.FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": workflow.TOP_X_COORDINATE_CONVENTION,
        "started_at_utc": "2026-08-31T12:00:00+00:00",
        "completed_at_utc": "2026-08-31T12:30:00+00:00",
        "placement_parameters": workflow.placement_parameters_snapshot(),
    }
    assert (
        workflow.require_current_run(
            {"active_run": completed_run}, allow_completed=True
        )["run_id"]
        == run_id
    )
    try:
        workflow.require_active_run({"active_run": completed_run})
    except ValueError as exc:
        assert "workflow motion" in str(exc)
    else:
        raise AssertionError("completed runs must remain closed to workflow motion")

    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        run_root = root / run_id
        image_path = root / "frame.bmp"
        assert cv2.imwrite(str(image_path), np.zeros((32, 32), dtype=np.uint8))
        machine_positions = {
            "camera": {
                "machine_x_um": 0.0,
                "machine_y_um": 0.0,
                "machine_z_um": 0.0,
            },
            "tower_1": {
                "machine_x_um": 0.0,
                "machine_y_um": 10.0,
                "machine_z_um": 20.0,
            },
            "tower_2": {
                "machine_x_um": 0.0,
                "machine_y_um": 30.0,
                "machine_z_um": 40.0,
            },
            "zoom": {"zoom_um": 0.0},
        }
        rois = {
            "grating_spot_roi": {"x1": 4, "y1": 4, "x2": 28, "y2": 28}
        }
        optimizer_ids = []
        for index in range(2):
            response_value = optical.dispatch(
                {
                    "schema_version": optical.SCHEMA_VERSION,
                    "command": "start_session",
                    "image_path": str(image_path),
                    "state_path": str(root / f"optimizer_state_{index}.json"),
                    "output_path": str(root / f"optimizer_result_{index}.json"),
                    "run_id": run_id,
                    "run_evidence_dir": str(run_root),
                    "camera_id": optical.CAMERA_ID,
                    "commanded_camera_settings": {
                        "exposure": 10000.0,
                        "Illu_Coax": 0.0,
                        "Illu_1": 0.0,
                        "Illu_2": 0.0,
                    },
                    "machine_positions_um": machine_positions,
                    "camera_exposure": 10010.0,
                    "camera_exposure_last_change_time": 1.0,
                    "illu_coax": 0.0,
                    "illu_coax_last_change_time": 2.0,
                    "illu_1": 0.0,
                    "illu_1_last_change_time": 3.0,
                    "illu_2": 0.0,
                    "illu_2_last_change_time": 4.0,
                    "setup_result": {
                        "algorithm_id": "hybrid_pattern_quadratic",
                        "start_choice": (
                            optical.START_CHOICE_CURRENT
                            if index == 0
                            else optical.START_CHOICE_SAVED
                        ),
                        "rois": rois,
                    },
                }
            )
            optimizer_ids.append(response_value["session_id"])
        assert len(set(optimizer_ids)) == 2
        run_start_path = run_root / optical.START_PRESET_FILENAME
        assert run_start_path.is_file()
        run_start = json.loads(run_start_path.read_text(encoding="utf-8"))
        assert run_start["schema_version"] == optical.SCHEMA_VERSION
        assert run_start["source_session_id"] == optimizer_ids[0]
        assert run_start["rois_at_save"] == optical.validate_rois(
            rois, (32, 32)
        )
        saved_default = optical.saved_comparison_rois(run_start, (32, 32))
        assert saved_default == run_start["rois_at_save"]
        reused_state = json.loads(
            (root / "optimizer_state_1.json").read_text(encoding="utf-8")
        )
        assert reused_state["optimization_start"]["choice"] == optical.START_CHOICE_SAVED
        first_state = json.loads(
            (root / "optimizer_state_0.json").read_text(encoding="utf-8")
        )
        assert first_state["comparison_roi"]["source"] == optical.ROI_SOURCE_OPERATOR
        assert (
            reused_state["comparison_roi"]["source"]
            == optical.ROI_SOURCE_SAVED_DEFAULT
        )
        assert first_state["comparison_roi"]["sha256"] == reused_state[
            "comparison_roi"
        ]["sha256"]

        run_manifest_path = run_root / "manifest.json"
        run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
        first_optimizer = next(
            entry
            for entry in run_manifest["procedures"]
            if entry["procedure_id"] == optimizer_ids[0]
        )
        first_optimizer["status"] = "complete"
        run_manifest_path.write_text(
            json.dumps(run_manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

        evaluation_ids = []
        for index in range(2):
            response_value = optical_evaluation.dispatch(
                {
                    "schema_version": optical_evaluation.SCHEMA_VERSION,
                    "command": "start_session",
                    "image_path": str(image_path),
                    "state_path": str(root / f"evaluation_state_{index}.json"),
                    "output_path": str(root / f"evaluation_result_{index}.json"),
                    "run_id": run_id,
                    "run_evidence_dir": str(run_root),
                    "camera_id": optical.CAMERA_ID,
                    "machine_positions_um": machine_positions,
                    "setup_result": {
                        "confirmed_good_alignment": True,
                        "common_half_range_um": 1.0,
                        "common_increment_um": 0.25,
                        "differential_half_range_um": 1.0,
                        "differential_increment_um": 0.25,
                        "rois": rois,
                    },
                }
            )
            evaluation_ids.append(response_value["session_id"])
        assert len(set(evaluation_ids)) == 2

        run_manifest = json.loads(run_manifest_path.read_text(encoding="utf-8"))
        procedure_types = [entry["procedure_type"] for entry in run_manifest["procedures"]]
        assert procedure_types.count(optical.PROCEDURE_TYPE) == 2
        assert procedure_types.count(optical_evaluation.PROCEDURE_TYPE) == 2
        assert all(Path(entry["folder"]).is_dir() for entry in run_manifest["procedures"])
        latest_evaluation_state = json.loads(
            (root / "evaluation_state_1.json").read_text(encoding="utf-8")
        )
        assert latest_evaluation_state["source_optimization"]["procedure_id"] == optimizer_ids[0]


def validate_alignment_review_presentations() -> None:
    source = inspect.getsource(optical)
    assert '"visualization": visualization_data(state)' in source
    assert 'text="Current nested 4D block - measured alignment scores"' in source
    assert "show_terminal_history_once(state, params)" in source
    assert "notebook.select(history_tab)" in source

    algorithm_id = optical_strategies.ALGORITHM_ORDER[0]
    with tempfile.TemporaryDirectory(prefix="alignment_review_ui_") as folder:
        evidence_dir = Path(folder)
        base_state = {
            "session_id": "presentation_test",
            "selection": {"algorithm_id": algorithm_id},
            "strategy_state": optical_strategies.new_strategy_state(
                algorithm_id, "presentation_seed"
            ),
            "optimizer_origin_pose": {
                stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER
            },
            "best_confirmed_pose": {
                stage: 0.0 for stage in optical.OPTIMIZER_AXIS_ORDER
            },
            "best_observed_score": 1.0,
            "best_confirmed_score": 1.0,
            "samples": [],
            "exposure_control": optical.default_exposure_control(),
            "duration_seconds": 1.0,
            "evidence_dir": str(evidence_dir),
            "review_history": [],
        }
        requests: list[dict[str, object]] = []
        approvals: list[str] = []
        original_ui = optical.run_ui_subprocess
        original_apply = optical.apply_recommendation

        def fake_ui(request: dict[str, object]) -> dict[str, object]:
            requests.append(request)
            if request.get("mode") == "abort_countdown":
                return {
                    "action": "continue",
                    "resolution": "timeout",
                    "timeout_ms": optical.ABORT_COUNTDOWN_MS,
                }
            return {"action": "close"}

        def fake_apply(
            _state: dict[str, object], *, approval_source: str = "operator_review"
        ) -> None:
            approvals.append(approval_source)

        optical.run_ui_subprocess = fake_ui  # type: ignore[assignment]
        optical.apply_recommendation = fake_apply  # type: ignore[assignment]
        try:
            terminal_state = {
                **base_state,
                "status": "complete",
                "terminal_reason": "presentation test complete",
                "terminal_history_ui_status": "pending",
            }
            optical.show_terminal_history_once(terminal_state, {})
            optical.show_terminal_history_once(terminal_state, {})
            assert terminal_state["terminal_history_ui_status"] == "shown"
            assert len(requests) == 1
            assert requests[0]["mode"] == "review"
            assert requests[0]["kind"] == "final_history"
            assert "history_layout" in requests[0]["visualization"]

            abort_state = {
                **base_state,
                "pending_recommendation": {
                    "action": "refine",
                    "reason": "presentation test",
                },
                "active_block": {
                    "serial": 2,
                    "kind": "presentation_test",
                    "step_um": 0.5,
                },
                "review_history": [],
            }
            optical.handle_review(abort_state, {}, {"kind": "abort_countdown"})
            assert len(requests) == 2
            assert requests[1]["mode"] == "abort_countdown"
            assert "current_layout" in requests[1]["visualization"]
            assert approvals == ["three_second_countdown_timeout"]
        finally:
            optical.run_ui_subprocess = original_ui
            optical.apply_recommendation = original_apply


def main() -> int:
    validate_capture_lighting_boundaries()
    validate_rb_split_and_geometry()
    validate_combined_workflow_and_no_detector_gate()
    validate_autofocus_and_accept_yellow()
    validate_run_storage_directory_routing()
    validate_trench_relative_side_detection()
    validate_paired_top_camera_plan_binding()
    validate_replay_selector_and_waits()
    validate_unified_optical_optimizer()
    validate_optimizer_auto_continue()
    validate_optical_visualizations()
    validate_optical_profile_evaluation()
    validate_repeatable_run_scoped_optical_procedures()
    validate_alignment_review_presentations()
    print(
        "Active cleanroom lighting/workflow validation passed (repository only; no hardware motion)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
