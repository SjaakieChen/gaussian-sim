"""Repository-only regression checks for the active lighting/workflow update."""

from __future__ import annotations

import inspect
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cleanroom_review_ui as review_ui
import cleanroom_run_replay as replay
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
        settings = workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][capture_id]
        assert tuple(float(settings[key]) for key in SETTING_KEYS) == expected
        statements = parsed_block(capture_id)
        safe = generator.safe_id(capture_id)

        def label_index(label_name: str) -> int:
            return next(
                index for index, statement in enumerate(statements)
                if statement.attrib.get("Label") == label_name
            )

        # The preset block runs once, on the way into the first image only.
        preset_index = label_index(f"L_Capture_{safe}_Preset")
        boundary = statements[preset_index + 1 : preset_index + 6]
        assert [statement.attrib.get("Name") for statement in boundary] == [
            "SetAnalogOut", "SetAnalogOut", "SetAnalogOut", "SetAnalogOut", "Delay"
        ]
        commanded = {
            parameter_value(statement, "Analog Line"): float(parameter_value(statement, "Value"))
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
            index for index, statement in enumerate(statements)
            if index > acquire_index and statement.attrib.get("Name") == "Grab"
        )
        assert not any(
            statement.attrib.get("Name") == "SetAnalogOut"
            for statement in statements[acquire_index:grab_index]
        )
        # Exactly one preset block exists per capture, and it is the one above.
        assert sum(
            1 for statement in statements if statement.attrib.get("Name") == "SetAnalogOut"
        ) == 4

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
            "capture_id": "4.1.1",
            "camera_settings": workflow.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"]["4.1.1"],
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
    assert "abs(" not in source and "math.isclose" not in source and "retry" not in source.lower()


def role_item(role: str, kind: str, shape: dict[str, float]) -> dict[str, list[dict[str, object]]]:
    return {
        role: [{"feature_role": role, "shape_kind": kind, "shape": shape, "source": "validator"}]
    }


def session(*items: dict[str, list[dict[str, object]]], capture_id: str) -> dict[str, object]:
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


def fine_top_session(target: str, capture_id: str, *, include_ball: bool = True) -> dict[str, object]:
    items = [
        role_item("laser_top_long_edge_topview", "line", {"x1": 500, "y1": 100, "x2": 1500, "y2": 100}),
        role_item("laser_bottom_long_edge_topview", "line", {"x1": 500, "y1": 600, "x2": 1500, "y2": 600}),
        role_item("trench_side_left", "line", {"x1": 500, "y1": 0, "x2": 500, "y2": 800}),
    ]
    if include_ball:
        items.append(role_item(f"{target}_top_ball", "circle", {"x": 900, "y": 400, "radius": 50}))
    return session(*items, capture_id=capture_id)


def validate_symmetric_midpoint_and_side_isolation() -> None:
    assert "ball_1_top_ball" in workflow.ROLE_SPECS["4.1.1"]
    assert "ball_1_top_ball" in workflow.ROLE_SPECS["4.1.2"]
    assert "ball_2_top_ball" in workflow.ROLE_SPECS["8.1.1"]
    assert "ball_2_top_ball" in workflow.ROLE_SPECS["8.1.2"]
    for target, capture_ids in (("ball_1", ("4.1.1", "4.1.2")), ("ball_2", ("8.1.1", "8.1.2"))):
        for capture_id in capture_ids:
            prediction = workflow.camera_center_prediction(capture_id, fine_top_session(target, capture_id))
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

    record = {
        "run_id": "validator_run",
        "capture_id": "8.1.2",
        "target": "ball_2",
        "revision": 1,
        "source_image_sha256": "a" * 64,
        "session": fine_top_session("ball_2", "8.1.2"),
        "machine_positions_um": {
            "camera": {"machine_x_um": 100.0, "machine_y_um": 200.0, "machine_z_um": 300.0},
            "zoom": {"zoom_um": 2000.0},
        },
        "image_dimensions_px": {"image_width_px": 2000, "image_height_px": 1000},
    }
    plan = workflow.build_camera_centering_plan(record, {})
    assert "ball_2_fine_top_framing_correction" not in plan
    assert plan["midpoint_framing_provenance"]["applied"] is True

    moves = [
        parameter_value(statement, "Stage")
        for statement in parsed_block("8.1.2")
        if statement.attrib.get("Name") == "MoveStage"
    ]
    assert moves.index("Camera_X") < moves.index("Camera_Z") < moves.index("Zoom")
    preserved = [
        parameter_value(statement, "Stage")
        for statement in parsed_block("8.1.4")
        if statement.attrib.get("Name") == "MoveStage"
    ]
    assert not ({"Camera_X", "Camera_Z", "Zoom"} & set(preserved))

    base = session(
        role_item("ball_1_side_ball", "circle", {"x": 550, "y": 150, "radius": 40}),
        role_item("laser_lasing_edge_sideview", "line", {"x1": 500, "y1": 100, "x2": 100, "y2": 100}),
        role_item("laser_air_edge_sideview", "line", {"x1": 500, "y1": 250, "x2": 100, "y2": 250}),
        role_item("laser_short_edge_sideview", "line", {"x1": 500, "y1": 100, "x2": 500, "y2": 250}),
        capture_id="3.1.2",
    )
    legacy = dict(base)
    legacy["selected_recognition"] = dict(base["selected_recognition"])
    legacy["selected_recognition"].update(
        role_item("trench_left_edge_sideview", "line", {"x1": 600, "y1": 50, "x2": 600, "y2": 400})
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


def validate_replay_selector_and_waits() -> None:
    original = replay.discover_validated_replay_runs
    replay.discover_validated_replay_runs = lambda _root: [
        {"run_id": "newest", "path": "C:/validated/newest", "modified_time_ns": 2},
        {"run_id": "older", "path": "C:/validated/older", "modified_time_ns": 1},
    ]
    try:
        cancelled = replay.select_run(
            {"schema_version": 1, "evidence_root": str(ROOT), "selection_result": {"cancelled": True}}
        )
        assert cancelled["action"] == "replay_selection_cancelled"
        assert cancelled["move_count"] == 0
        selected = replay.select_run(
            {
                "schema_version": 1,
                "evidence_root": str(ROOT),
                "selection_result": {"cancelled": False, "confirmed": True, "run_id": "newest"},
            }
        )
        assert selected["action"] == "replay_run_selected"
        assert selected["run_source"] == "C:/validated/newest"
    finally:
        replay.discover_validated_replay_runs = original

    replay_path = ROOT / "SUB_cleanroom_manual" / "SUB_CleanroomReplaySavedRun_Guarded.xseq"
    root = ET.parse(replay_path).getroot()
    default_source = next(
        parameter_value(statement, "Default value")
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") == "DeclareStrParam"
    )
    assert default_source == "CHOOSE"
    assert all(
        float(parameter_value(statement, "Wait time [ms]")) == 200.0
        for statement in root.findall("Statement") if statement.attrib.get("Name") == "Delay"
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


def main() -> int:
    validate_capture_lighting_boundaries()
    validate_symmetric_midpoint_and_side_isolation()
    validate_replay_selector_and_waits()
    print("Active cleanroom lighting/workflow validation passed (repository only; no hardware motion).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
