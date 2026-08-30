"""Requirement-level tests for the active root cleanroom tree."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

ROOT = Path(__file__).resolve().parents[1]
CLEANROOM_ROOT = ROOT / "cleanroom code"
CLEANROOM_PYTHON = CLEANROOM_ROOT / "python_env"
CLEANROOM_TOOLS = CLEANROOM_ROOT / "tools"
sys.path.insert(0, str(CLEANROOM_PYTHON))
sys.path.insert(0, str(CLEANROOM_TOOLS))

import cleanroom_manual_save as manual_save  # noqa: E402
import cleanroom_review_ui as review_ui  # noqa: E402
import cleanroom_run_replay as run_replay  # noqa: E402
import cleanroom_workflow as cw  # noqa: E402
import cleanroom_role_setter as role_setter  # noqa: E402
import demo_cleanroom_review_ui as demo_ui  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


generator = _load_module("cleanroom_generator_current_test", CLEANROOM_ROOT / "tools" / "generate_cleanroom_yase.py")
preflight = _load_module("cleanroom_preflight_current_test", CLEANROOM_PYTHON / "cleanroom_preflight_check.py")
TEST_RUN_ID = "root-current-complaints-test-run"


def pose(**updates):
    value = {
        "camera": {
            "machine_x_um": -38997.0,
            "machine_y_um": -45996.0,
            "machine_z_um": -97694.0,
        },
        "tower_1": {
            "machine_x_um": -26622.991842,
            "machine_y_um": 11199.999301,
            "machine_z_um": 50397.838237,
        },
        "tower_2": {
            "machine_x_um": 35300.00183,
            "machine_y_um": 11599.981292,
            "machine_z_um": -34100.009371,
        },
        "zoom": {"zoom_um": 0.0},
    }
    for stage, axes in updates.items():
        value[stage].update(axes)
    return value


def active_memory(records: dict | None = None):
    memory = {
        "schema_version": cw.SCHEMA_VERSION,
        "active_run": {
            "run_id": TEST_RUN_ID,
            "status": "active",
            "active_run_contract_version": cw.ACTIVE_RUN_CONTRACT_VERSION,
            "capture_contract_version": cw.CAPTURE_CONTRACT_VERSION,
            "overlay_snapshot_schema_version": cw.OVERLAY_SNAPSHOT_SCHEMA_VERSION,
            "started_at_utc": "2026-08-10T00:00:00Z",
            "latest_capture_revisions": {},
            "side_y_convention": cw.SIDE_Y_CONVENTION,
            "fine_xz_anchor_convention": cw.FINE_XZ_ANCHOR_CONVENTION,
            "final_x_target_convention": cw.FINAL_X_TARGET_CONVENTION,
            "top_x_coordinate_convention": cw.TOP_X_COORDINATE_CONVENTION,
        },
        "calibrations": {},
    }
    for key in cw.RUN_SCOPED_MEMORY_KEYS:
        memory[key] = {}
    expanded_records = json.loads(json.dumps(records or {}))
    for capture_id, source_record in list(expanded_records.items()):
        spec = cw.CAPTURE_SPECS.get(capture_id, {})
        pair_capture_id = str(spec.get("pair_capture_id") or "")
        if str(spec.get("target_kind") or "") == "ball" and pair_capture_id not in expanded_records:
            pair_record = json.loads(json.dumps(source_record))
            pair_record["capture_id"] = pair_capture_id
            if "session" in pair_record:
                pair_record["session"] = session_for_capture(pair_record["session"], pair_capture_id)
            expanded_records[pair_capture_id] = pair_record
    for capture_id, record in expanded_records.items():
        record["run_id"] = TEST_RUN_ID
        if capture_id in cw.ROLE_SPECS and "session" in record:
            record["session"] = session_for_capture(record["session"], capture_id)
        memory["capture_records"][capture_id] = record
        memory["active_run"]["latest_capture_revisions"][capture_id] = int(record.get("revision") or 1)
    return memory


def role_item(role: str, kind: str, shape: dict):
    return {
        role: [
            {
                "feature_role": role,
                "shape_kind": kind,
                "shape": shape,
                "source": "test-reviewed",
            }
        ]
    }


def reviewed_session(*items, capture_id: str = "", overhang_um: float | None = None):
    selected = {}
    for item in items:
        selected.update(item)
    session = {
        "action": "submitted",
        "capture_id": capture_id,
        "revision": 1,
        "image_width_px": 2000,
        "image_height_px": 1000,
        "selected_recognition": selected,
    }
    if overhang_um is not None:
        session["overhang_um"] = overhang_um
    return session


def session_for_capture(session: dict, capture_id: str) -> dict:
    filtered = json.loads(json.dumps(session))
    allowed = set(cw.ROLE_SPECS[capture_id])
    filtered["capture_id"] = capture_id
    filtered["selected_recognition"] = {
        role: value
        for role, value in filtered.get("selected_recognition", {}).items()
        if role in allowed
    }
    filtered["items"] = [
        item
        for item in filtered.get("items", [])
        if str(item.get("feature_role") or item.get("role") or "") in allowed
    ]
    return filtered


def _transform_shape(shape: dict, transform):
    result = dict(shape)
    if {"x", "y"} <= set(shape):
        result["x"], result["y"] = transform(float(shape["x"]), float(shape["y"]))
    if {"x1", "y1", "x2", "y2"} <= set(shape):
        result["x1"], result["y1"] = transform(float(shape["x1"]), float(shape["y1"]))
        result["x2"], result["y2"] = transform(float(shape["x2"]), float(shape["y2"]))
    return result


def side_session(
    target: str = "ball_1",
    *,
    overhang_um: float = 50.0,
    transform=lambda x, y: (x, y),
    ball_radius: float = 40.0,
    include_trench: bool = True,
    trench_x: float = 600.0,
):
    ball_role = f"{target}_side_ball"
    entries = [
        role_item(ball_role, "circle", _transform_shape({"x": 550.0, "y": 150.0, "radius": ball_radius}, transform)),
        role_item(
            "laser_lasing_edge_sideview",
            "line",
            _transform_shape({"x1": 500.0, "y1": 100.0, "x2": 100.0, "y2": 100.0}, transform),
        ),
        role_item(
            "laser_air_edge_sideview",
            "line",
            _transform_shape({"x1": 500.0, "y1": 250.0, "x2": 100.0, "y2": 250.0}, transform),
        ),
        role_item(
            "laser_short_edge_sideview",
            "line",
            _transform_shape({"x1": 500.0, "y1": 100.0, "x2": 500.0, "y2": 250.0}, transform),
        ),
    ]
    if include_trench:
        entries.append(
            role_item(
                "trench_left_edge_sideview",
                "line",
                _transform_shape({"x1": trench_x, "y1": 50.0, "x2": trench_x, "y2": 400.0}, transform),
            )
        )
    capture_id = "3.1.2B" if target == "ball_1" else "7.1.2B"
    return reviewed_session(*entries, capture_id=capture_id, overhang_um=overhang_um)


def top_session(target: str, capture_id: str | None = None):
    ball_number = "1" if target == "ball_1" else "2"
    wall_role = "trench_side_left" if target == "ball_1" else "trench_side_right"
    wall_x = 500.0 if target == "ball_1" else 1500.0
    return reviewed_session(
        role_item(f"ball_{ball_number}_gross_ball", "circle", {"x": 900.0, "y": 400.0, "radius": 50.0}),
        role_item("laser_top_long_edge_topview", "line", {"x1": 500.0, "y1": 100.0, "x2": 1500.0, "y2": 100.0}),
        role_item("laser_bottom_long_edge_topview", "line", {"x1": 500.0, "y1": 600.0, "x2": 1500.0, "y2": 600.0}),
        role_item("trench_side_left", "line", {"x1": 500.0, "y1": 0.0, "x2": 500.0, "y2": 800.0}),
        *(
            [role_item(wall_role, "line", {"x1": wall_x, "y1": 0.0, "x2": wall_x, "y2": 800.0})]
            if wall_role != "trench_side_left"
            else []
        ),
        capture_id=capture_id or ("2.1.1B" if target == "ball_1" else "6.1.1B"),
    )


def rectangle_session(target: str, capture_id: str):
    items = [
        role_item("laser_top_long_edge_topview", "line", {"x1": 500.0, "y1": 100.0, "x2": 1500.0, "y2": 100.0}),
        role_item("laser_bottom_long_edge_topview", "line", {"x1": 500.0, "y1": 600.0, "x2": 1500.0, "y2": 600.0}),
        role_item("trench_side_left", "line", {"x1": 500.0, "y1": 50.0, "x2": 500.0, "y2": 700.0}),
    ]
    if capture_id in {"4.1.1B", "4.1.2B", "8.1.1B", "8.1.2B"}:
        items.append(role_item(f"{target}_top_ball", "circle", {"x": 800.0, "y": 350.0, "radius": 40.0}))
    return reviewed_session(*items, capture_id=capture_id)


def record(capture_id: str, target: str, session: dict, machine_pose: dict | None = None):
    return {
        "run_id": TEST_RUN_ID,
        "capture_id": capture_id,
        "target": target,
        "revision": 1,
        "source_image_sha256": "a" * 64,
        "session": session,
        "machine_positions_um": machine_pose or pose(),
        "image_dimensions_px": {"image_width_px": 2000, "image_height_px": 1000},
    }


def test_canonical_ids_are_consistent_and_ball_2_has_no_retired_alias():
    assert cw.CALIBRATION_BY_TARGET == {
        "ball_1": {"pickup_position_id": "1.1", "entry_position_id": "2.1", "tower": "tower_1"},
        "ball_2": {"pickup_position_id": "5.1", "entry_position_id": "6.1", "tower": "tower_2"},
    }
    assert cw.CAPTURE_ORDER_BY_TARGET["ball_1"] == [
        "2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1",
        "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B", "4.1.1R",
        "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
    ]
    assert cw.CAPTURE_ORDER_BY_TARGET["ball_2"] == [
        "6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1",
        "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B", "8.1.1R",
        "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
    ]
    assert set(cw.TRANSITION_SPECS) == {"2.2.0", "4.1.0", "4.2.0", "6.2.0", "8.1.0", "9.1.0", "9.2.0"}
    assert cw.FINAL_PLACEMENT_TRANSITION_ORDER == ("9.1.0", "9.2.0")


def _generated_statement_rows(filename: str):
    root = ET.parse(CLEANROOM_ROOT / "SUB_cleanroom_vision_workflow" / filename).getroot()
    return list(root.findall("Statement"))


def _statement_stage(statement) -> str | None:
    if statement.attrib.get("Name") != "MoveStage":
        return None
    for parameter in statement.findall("Parameter"):
        if parameter.attrib.get("Name") == "Stage":
            return parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName")
    return None


def test_combined_xseq_has_exact_new_rb_order_park_and_final_placement():
    rows = _generated_statement_rows("SUB_CleanroomCombinedWorkflow_Guarded.xseq")
    labels = [(index, row.attrib.get("Label", "")) for index, row in enumerate(rows)]
    preset_order = [
        label.removeprefix("L_Capture_").removesuffix("_Preset").replace("_", ".")
        for _index, label in labels
        if label.startswith("L_Capture_") and label.endswith("_Preset")
    ]
    assert preset_order == [
        *cw.CAPTURE_ORDER_BY_TARGET["ball_1"],
        *cw.CAPTURE_ORDER_BY_TARGET["ball_2"],
    ]

    label_index = {label: index for index, label in labels if label}
    assert (
        label_index["L_Capture_4_1_4B_Done"]
        < label_index["L_Transition_4_2_0_Start"]
        < label_index["L_Capture_6_1_1R_Preset"]
        < label_index["L_Transition_9_1_0_Start"]
        < label_index["L_Transition_9_2_0_Start"]
    )
    constant_text = "\n".join(
        parameter.attrib.get("StringValue", "")
        for row in rows
        for parameter in row.findall("Parameter")
        if parameter.attrib.get("ValueType") == "Constant"
    )
    assert constant_text.count('"command":"next_transition_move"') >= 7
    assert constant_text.count('"transition_id":"4.2.0"') >= 1
    assert '"command":"final_ball_to_laser"' in constant_text
    assert '"command":"review_final_inspection"' in constant_text
    assert '"command":"complete_run"' in constant_text


def test_every_recognition_capture_reopens_same_review_after_autofocus_and_b_has_no_setup_motion():
    rows = _generated_statement_rows("SUB_CleanroomCombinedWorkflow_Guarded.xseq")
    label_index = {
        row.attrib.get("Label", ""): index
        for index, row in enumerate(rows)
        if row.attrib.get("Label")
    }
    recognition_ids = [
        capture_id
        for target in ("ball_1", "ball_2")
        for capture_id in cw.CAPTURE_ORDER_BY_TARGET[target]
        if cw.ROLE_SPECS[capture_id]
    ]
    for capture_id in recognition_ids:
        safe = capture_id.replace(".", "_")
        acquire = f"L_Capture_{safe}_Acquire"
        reacquire = f"L_Capture_{safe}_Reacquire"
        autofocus_start = f"L_Capture_{safe}_AutofocusStart"
        done = f"L_Capture_{safe}_Done"
        assert {acquire, reacquire, autofocus_start, done} <= set(label_index)
        segment = rows[label_index[reacquire] : label_index[done]]
        goto_targets = {
            parameter.attrib.get("StringValue")
            for row in segment
            if row.attrib.get("Name") == "Goto"
            for parameter in row.findall("Parameter")
            if parameter.attrib.get("Name") == "Label"
        }
        assert acquire in goto_targets
        assert reacquire in goto_targets

    for capture_id in (item for item in recognition_ids if item.endswith("B")):
        safe = capture_id.replace(".", "_")
        start = label_index[f"L_Capture_{safe}_Preset"]
        end = label_index[f"L_Capture_{safe}_Done"]
        stages = {
            stage
            for stage in (_statement_stage(row) for row in rows[start:end])
            if stage
        }
        assert stages <= {"Camera_Y"}


def test_ball_1_park_is_one_align_z1_move_of_positive_500_um_and_ball_2_has_no_park():
    memory = active_memory(
        {
            "4.1.4B": {
                "capture_id": "4.1.4B",
                "target": "ball_1",
                "revision": 1,
                "source_image_sha256": "a" * 64,
            }
        }
    )
    current = pose(tower_1={"machine_z_um": 1234.0})
    plan = cw.build_transition_plan(
        memory,
        "4.2.0",
        cw.TRANSITION_SPECS["4.2.0"],
        current,
    )
    assert len(plan["planned_moves"]) == 1
    assert plan["planned_moves"][0]["stage"] == "Align_Z1"
    assert plan["planned_moves"][0]["delta_um"] == pytest.approx(500.0)
    assert plan["planned_moves"][0]["target_um"] == pytest.approx(1734.0)
    assert plan["measurement"]["relative_align_z1_park_um"] == pytest.approx(500.0)
    assert plan["measurement"]["ball_1_x_y_park_motion"] is False
    assert [spec["kind"] for spec in cw.TRANSITION_SPECS.values()].count("park_ball_1") == 1
    assert not any(
        spec.get("target") == "ball_2" and spec.get("kind") == "park_ball_1"
        for spec in cw.TRANSITION_SPECS.values()
    )


def test_ball_1_final_placement_accounts_for_the_earlier_500_um_park():
    refined = record("3.1.2B", "ball_1", side_session("ball_1"))
    reference = record("4.1.3R", "ball_1", rectangle_session("ball_1", "4.1.3R"))
    ball_session = reviewed_session(
        role_item("ball_1_top_ball", "circle", {"x": 1200.0, "y": 400.0, "radius": 50.0}),
        capture_id="4.1.4B",
    )
    ball = record("4.1.4B", "ball_1", ball_session)
    memory = active_memory(
        {"3.1.2B": refined, "4.1.3R": reference, "4.1.4B": ball}
    )
    cw.update_position_anchors_after_capture(
        memory, "3.1.2B", memory["capture_records"]["3.1.2B"]
    )
    cw.update_position_anchors_after_capture(
        memory, "4.1.4B", memory["capture_records"]["4.1.4B"]
    )

    unparked_pose = pose()
    parked_pose = pose(
        tower_1={
            "machine_z_um": unparked_pose["tower_1"]["machine_z_um"]
            + cw.BALL_1_PARK_DELTA_Z_UM
        }
    )
    unparked = cw.final_place_deltas(
        memory, cw.TRANSITION_SPECS["9.2.0"], unparked_pose
    )
    parked = cw.final_place_deltas(
        memory, cw.TRANSITION_SPECS["9.2.0"], parked_pose
    )

    # The final absolute target remains unchanged. Starting 500 um higher
    # therefore subtracts exactly 500 um from the later Align_Z1 delta.
    assert parked["machine_z_um"] == pytest.approx(
        unparked["machine_z_um"] - cw.BALL_1_PARK_DELTA_Z_UM
    )
    assert (
        parked_pose["tower_1"]["machine_z_um"] + parked["machine_z_um"]
        == pytest.approx(
            unparked_pose["tower_1"]["machine_z_um"]
            + unparked["machine_z_um"]
        )
    )


def test_r_and_b_contracts_are_disjoint_and_detector_output_is_never_a_gate():
    for capture_id, spec in cw.CAPTURE_SPECS.items():
        roles = cw.ROLE_SPECS[capture_id]
        if spec.get("target_kind") == "rectangle":
            assert roles and all("ball" not in role for role in roles)
        elif spec.get("target_kind") == "ball":
            assert len(roles) == 1 and "ball" in roles[0]
    workflow_source = Path(cw.__file__).read_text(encoding="utf-8")
    review_source = Path(review_ui.__file__).read_text(encoding="utf-8")
    generator_source = Path(generator.__file__).read_text(encoding="utf-8")
    assert "rb_detection.confidence" not in workflow_source + review_source + generator_source
    assert "YELLOW_UNSUPPORTED" not in workflow_source + review_source + generator_source
    assert '"memory_updated": False' in workflow_source


def test_trusted_coordinates_and_black_geometry_settings_are_exact():
    positions = cw.DEFAULT_CLEANROOM_DATA["stored_positions"]
    assert set(positions) == {"1.1", "2.1", "2.2", "3.1", "4.1", "5.1", "6.1", "6.2", "7.1", "8.1"}
    assert positions["1.1"]["machine_positions_um"]["tower_1"] == pytest.approx(
        {"machine_x_um": -26622.991842, "machine_y_um": 11199.999301, "machine_z_um": 50397.838237}
    )
    assert positions["2.1"]["machine_positions_um"]["tower_1"] == pytest.approx(
        {"machine_x_um": 4376.941408, "machine_y_um": 12699.999263, "machine_z_um": 14398.140471}
    )
    assert positions["5.1"]["machine_positions_um"]["tower_2"] == pytest.approx(
        {"machine_x_um": 35300.00183, "machine_y_um": 11599.981292, "machine_z_um": -34100.009371}
    )
    assert positions["6.1"]["machine_positions_um"]["tower_2"] == pytest.approx(
        {"machine_x_um": 499.948286, "machine_y_um": 12599.939334, "machine_z_um": -14899.891906}
    )
    for capture_id, expected in preflight.EXPECTED_ACCEPTED_RUN_BLACK_SETTINGS.items():
        settings = cw.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][capture_id]
        actual = tuple(settings[key] for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2"))
        assert actual == pytest.approx(expected)
        assert settings["source"] == "explicit active cleanroom lighting regime"
    for top_id, side_id in (("2.1.1B", "2.1.2B"), ("6.1.1B", "6.1.2B")):
        expected = {"exposure": 200000.0, "Illu_Coax": 0.05, "Illu_1": 0.0, "Illu_2": 0.0}
        for key, value in expected.items():
            assert cw.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][top_id][key] == pytest.approx(value)
            assert cw.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][side_id][key] == pytest.approx(value)
        assert (
            cw.DEFAULT_CLEANROOM_DATA["capture_settings_overrides"][side_id]["source"]
            == "explicit active cleanroom lighting regime"
        )


def test_top_three_line_frame_uses_500um_span_and_trench_left_as_x_zero():
    frame = cw.top_line_frame(rectangle_session("ball_1", "4.1.3R"))
    assert frame["P_top_px"] == pytest.approx({"x": 500.0, "y": 100.0})
    assert frame["P_bottom_px"] == pytest.approx({"x": 500.0, "y": 600.0})
    assert frame["reference_span_px"] == pytest.approx(500.0)
    assert frame["um_per_pixel"] == pytest.approx(1.0)
    assert frame["trench_left_x_um"] == pytest.approx(0.0)
    assert frame["machine_x_axis_image_unit"] == pytest.approx({"x": 1.0, "y": 0.0})

    reference = record("4.1.3R", "ball_1", rectangle_session("ball_1", "4.1.3R"))
    ball_session = reviewed_session(
        role_item("ball_1_top_ball", "circle", {"x": 789.0, "y": 350.0, "radius": 30.0}),
        capture_id="4.1.4B",
    )
    ball = record("4.1.4B", "ball_1", ball_session)
    measured = cw.top_ball_measurement(
        active_memory({"4.1.3R": reference, "4.1.4B": ball}),
        reference_capture_id="4.1.3R",
        ball_capture_id="4.1.4B",
        target="ball_1",
    )
    assert measured["measured_machine_x_um"] == pytest.approx(289.0)
    assert measured["measured_machine_z_um"] == pytest.approx(0.0)
    assert cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == pytest.approx(339.0)
    assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] == pytest.approx(989.0)


@pytest.mark.parametrize(
    ("position_id", "calibration_id", "tower"),
    [("1.0", "1.1", "tower_1"), ("5.0", "5.1", "tower_2")],
)
def test_manual_approach_uses_calibration_final_y_and_20000_clearance(position_id, calibration_id, tower):
    approach = generator.HARDCODED_MOVE_TO_POSITIONS[position_id]
    saved = cw.DEFAULT_CLEANROOM_DATA["stored_positions"][calibration_id]
    tower_pose = saved["machine_positions_um"][tower]
    camera = saved["machine_positions_um"]["camera"]
    assert approach["tower_x_um"] == pytest.approx(tower_pose["machine_x_um"])
    assert approach["tower_y_um"] == pytest.approx(tower_pose["machine_y_um"] + 5000.0)
    assert approach["clearance_y_um"] == pytest.approx(tower_pose["machine_y_um"] + 20000.0)
    assert approach["tower_z_um"] == pytest.approx(tower_pose["machine_z_um"])
    assert approach["camera_x_um"] == pytest.approx(camera["machine_x_um"])
    assert approach["camera_y_um"] == pytest.approx(camera["machine_y_um"])
    assert approach["camera_z_um"] == pytest.approx(camera["machine_z_um"])
    xml = generator.move_to_standard_position_sequence(position_id)
    assert "20000 um" in xml
    assert all(approach[key] == pytest.approx(value) for key, value in {
        "exposure": 10000.0, "Illu_Coax": 0.9, "Illu_1": 0.9, "Illu_2": 0.9
    }.items())
    root = ET.fromstring(xml)
    active_y = f"Align_Y{1 if tower == 'tower_1' else 2}"
    active_y_moves = [
        statement
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") == "MoveStage"
        and any(
            parameter.attrib.get("Name") == "Stage"
            and parameter.attrib.get("StringValue") == active_y
            for parameter in statement.findall("Parameter")
        )
    ]
    assert len(active_y_moves) == 2


def test_manual_safe_position_sequence_lifts_both_arms_before_exact_relative_separation():
    expected = [
        ("Align_Y1", 20000.0),
        ("Align_X1", -40000.0),
        ("Align_Z1", 40000.0),
        ("Align_Y2", 20000.0),
        ("Align_X2", 40000.0),
        ("Align_Z2", -40000.0),
    ]
    assert list(generator.SAFE_POSITION_RELATIVE_MOVES) == expected
    xml = generator.safe_position_sequence()
    root = ET.fromstring(xml)
    moves = []
    for statement in root.findall("Statement[@Name='MoveStage']"):
        parameters = {item.attrib.get("Name"): item.attrib for item in statement.findall("Parameter")}
        moves.append(
            (
                parameters["Stage"].get("StringValue"),
                float(parameters["Distance [um]"].get("NumericValue")),
                parameters["rel/abs"].get("StringValue"),
            )
        )
    assert moves == [(stage, delta, "Relative") for stage, delta in expected]
    assert xml.count("validate_safe_position_relative_move") == 6
    assert xml.count('Name="SEQ::SUB_SYS_AxisWaitFinishList"') == 6
    for invented_policy_term in (
        "plan_manual_safe_position",
        "record_manual_safe_position_move",
        "complete_manual_safe_position",
        "manual_safe_position_state",
        "PredictedMoveSeconds",
        "L_Error_Duration",
        "DisplaySelectionDialog",
    ):
        assert invented_policy_term not in xml
    assert "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq" in generator.ENTRY_POINT_FILES
    assert "SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq" in generator.MANUAL_ENTRY_POINT_FILES


def test_safe_position_move_accepts_whatever_the_axis_did_and_continues():
    """The machine owns the limits; every observed result is accepted."""

    full = cw.validate_safe_position_relative_move(
        {
            "stage": "Align_X1",
            "before_um": 1000.0,
            "after_um": -39000.5,
            "requested_delta_um": -40000.0,
            "tolerance_um": 1.0,
        }
    )
    assert full["action"] == "safe_position_relative_move_validated"
    assert full["observed_delta_um"] == pytest.approx(-40000.5)
    assert full["clamped_by_controller_limit"] is False

    # The reported Align_Y1 case: already at the configured maximum, so it
    # barely moved. Previously an error; now accepted so the run continues.
    already_there = cw.validate_safe_position_relative_move(
        {
            "stage": "Align_Y1",
            "before_um": 39999.0,
            "after_um": 39998.983,
            "requested_delta_um": 20000.0,
            "tolerance_um": 1.0,
        }
    )
    assert already_there["ok"] is True
    assert already_there["clamped_by_controller_limit"] is True
    assert already_there["shortfall_um"] == pytest.approx(20000.017, abs=1e-3)

    for case in (
        {"before_um": 0.0, "after_um": 12345.0, "requested_delta_um": 40000.0},   # partial
        {"before_um": 0.0, "after_um": 500.0, "requested_delta_um": -40000.0},    # opposite
        {"before_um": 0.0, "after_um": -40500.0, "requested_delta_um": -40000.0}, # past it
    ):
        result = cw.validate_safe_position_relative_move({"stage": "Align_Z1", **case})
        assert result["ok"] is True

    with pytest.raises(ValueError, match="allowlist"):
        cw.validate_safe_position_relative_move(
            {"stage": "Imaginary_Axis", "before_um": 0.0, "after_um": 1.0, "requested_delta_um": 1.0}
        )


def test_review_ui_autoruns_a_saved_default_roi_without_confirming_it():
    payload = {
        "kind": "edges",
        "orientation": "left",
        "x1": 120.0,
        "y1": 80.0,
        "x2": 180.0,
        "y2": 340.0,
    }
    detections = []
    redraws = []
    app = SimpleNamespace(
        role_setter_mode=False,
        required_roles=["laser_short_edge_sideview"],
        image_size=(640, 480),
        rois=[],
        current_role=lambda: "laser_short_edge_sideview",
        saved_default_roi_for_role=lambda role: dict(payload) if role == "laser_short_edge_sideview" else None,
        make_vision_roi=lambda roi: dict(roi),
        run_roi_detection=lambda **kwargs: detections.append(kwargs),
        redraw_overlays=lambda: redraws.append(True),
    )

    activated = review_ui.CleanroomReviewApp.activate_saved_default_roi_for_current_role(app)

    assert activated is True
    assert app.rois == [payload]
    assert detections == [{"preferred_roi": payload}]
    assert redraws == [True]


def test_review_ui_does_not_invent_an_roi_when_no_saved_default_exists():
    app = SimpleNamespace(
        role_setter_mode=False,
        required_roles=["ball_2_top_ball"],
        current_role=lambda: "ball_2_top_ball",
        saved_default_roi_for_role=lambda _role: None,
    )

    assert review_ui.CleanroomReviewApp.activate_saved_default_roi_for_current_role(app) is False


def test_role_setter_applies_an_explicit_reviewed_radius_without_redrawing_the_circle():
    assert review_ui.DETECTION_IMPORT_ERROR is None
    active_vision_module = sys.modules[review_ui.VisionROI.__module__]
    assert Path(active_vision_module.__file__).resolve() == (
        CLEANROOM_PYTHON / "vision_recognition_lab.py"
    ).resolve()

    class Variable:
        def __init__(self, value=""):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    original_roi = {
        "kind": "circle",
        "orientation": "right",
        "x1": 100.0,
        "y1": 120.0,
        "x2": 420.0,
        "y2": 440.0,
    }
    detections = []
    status = Variable()
    app = SimpleNamespace(
        role_setter_mode=True,
        role_setter_dirty=False,
        role_rois={"ball_1_gross_ball": dict(original_roi)},
        current_role=lambda: "ball_1_gross_ball",
        expected_radius_px_var=Variable("62.5"),
        status_var=status,
        make_vision_roi=lambda roi: dict(roi),
        run_roi_detection=lambda **kwargs: detections.append(kwargs),
        refresh_confirmed_tree=lambda: None,
        redraw_overlays=lambda: None,
    )

    result = review_ui.CleanroomReviewApp.apply_reviewed_circle_radius(app)

    assert result == "break"
    assert app.role_rois["ball_1_gross_ball"] == {**original_roi, "expected_radius_px": 62.5}
    assert app.rois == [{**original_roi, "expected_radius_px": 62.5}]
    assert app.role_setter_dirty is True
    assert detections == [{"preferred_roi": {**original_roi, "expected_radius_px": 62.5}}]
    assert "62.500 px" in status.value


def test_review_confirmation_advances_and_autoruns_the_next_saved_default():
    state = {"role": "ball_1_gross_ball"}
    calls = []
    app = SimpleNamespace(
        role_setter_mode=False,
        selected_detection_index=0,
        auto_items=[
            {
                "shape_kind": "circle",
                "shape": {"x": 10.0, "y": 11.0, "radius": 4.0},
                "roi": {"kind": "circle", "x1": 5.0, "y1": 6.0, "x2": 15.0, "y2": 16.0},
                "source": "roi_detection",
            }
        ],
        required_roles=["ball_1_gross_ball", "laser_top_long_edge_topview"],
        confirmed={},
        current_role=lambda: state["role"],
        clear_next_position_preview=lambda: None,
        refresh_role_selector=lambda preserve_role: state.update(role=preserve_role),
        on_role_changed=lambda: calls.append("activate-next-default"),
        after_idle=lambda callback: calls.append(callback.__name__),
        open_role_dropdown=lambda: None,
        update_status=lambda: calls.append("update"),
        redraw_overlays=lambda: calls.append("redraw"),
    )

    review_ui.CleanroomReviewApp.confirm_selected_detection(app)

    assert state["role"] == "laser_top_long_edge_topview"
    assert "ball_1_gross_ball" in app.confirmed
    assert calls == ["activate-next-default", "<lambda>"]


@pytest.mark.parametrize(
    ("target", "pickup_id", "entry_id", "tower", "stages", "transition_id"),
    [
        ("ball_1", "1.1", "2.1", "tower_1", ["Align_Y1", "Align_Z1", "Align_X1", "Align_Y1"], "1.2.0"),
        ("ball_2", "5.1", "6.1", "tower_2", ["Align_Y2", "Align_Z2", "Align_X2", "Align_Y2"], "5.2.0"),
    ],
)
def test_entry_accepts_arbitrary_current_pose_and_uses_exact_20000_clearance(
    tmp_path, target, pickup_id, entry_id, tower, stages, transition_id
):
    memory_path = tmp_path / "memory.json"
    stored_pickup = cw.DEFAULT_CLEANROOM_DATA["stored_positions"][pickup_id]["machine_positions_um"]
    calibration_pose = pose(
        **{
            tower: {
                axis: stored_pickup[tower][axis] + offset
                for axis, offset in zip(cw.MACHINE_AXES, (11.0, 22.0, 33.0))
            }
        }
    )
    cw.record_calibration({"target": target, "memory_path": str(memory_path), "machine_positions_um": calibration_pose})
    cw.begin_run({"memory_path": str(memory_path), "run_name": "test_entry"})
    arbitrary = pose(**{tower: {"machine_x_um": 12345.0, "machine_y_um": -9876.0, "machine_z_um": 5555.0}})
    move = cw.next_entry_move(
        {"target": target, "memory_path": str(memory_path), "machine_positions_um": arbitrary}
    )
    entry = cw.DEFAULT_CLEANROOM_DATA["stored_positions"][entry_id]["machine_positions_um"][tower]
    expected = {
        axis: entry[axis] + offset for axis, offset in zip(cw.MACHINE_AXES, (11.0, 22.0, 33.0))
    }
    if target == "ball_2":
        expected["machine_y_um"] += cw.BALL_2_ENTRY_MACHINE_Y_BIAS_UM
    assert move["entry_position_id"] == entry_id
    assert move["target_axes_um"] == pytest.approx(expected)
    assert move["clearance_machine_y_um"] == pytest.approx(expected["machine_y_um"] + 20000.0)
    assert move["target4_um"] == pytest.approx(expected["machine_y_um"])
    assert move["delta4_um"] == pytest.approx(-20000.0)
    assert [move[f"stage{index}"] for index in range(1, 5)] == stages
    assert move["entry_start_rule"].startswith("fresh arbitrary")
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert transition_id in saved["transitions"]


def test_entry_offset_is_once_per_run_and_malformed_marker_fails_closed(tmp_path):
    memory_path = tmp_path / "memory.json"
    pickup = pose()
    cw.record_calibration({"target": "ball_1", "memory_path": str(memory_path), "machine_positions_um": pickup})
    cw.begin_run({"memory_path": str(memory_path), "run_name": "test_entry_retry"})
    params = {"target": "ball_1", "memory_path": str(memory_path), "machine_positions_um": pose()}
    cw.next_entry_move(params)
    with pytest.raises(ValueError, match="already planned"):
        cw.next_entry_move(params)

    memory = json.loads(memory_path.read_text(encoding="utf-8"))
    memory["transitions"]["1.2.0"] = "corrupt"
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    with pytest.raises(ValueError, match="malformed"):
        cw.next_entry_move(params)


def test_named_run_id_metadata_cancel_and_collision_are_fail_closed(tmp_path, monkeypatch):
    assert cw.normalize_run_name("  My   Run--01  ") == "My_Run-01"
    assert cw.new_run_id("My Run", local_now=cw.datetime(2026, 8, 20, 14, 5, 6)) == (
        "20260820T140506_My_Run"
    )
    for invalid in ("", "***", "a" * (cw.RUN_NAME_SLUG_MAX_LENGTH + 1)):
        with pytest.raises(ValueError):
            cw.normalize_run_name(invalid)

    memory_path = tmp_path / "memory.json"
    original = active_memory()
    memory_path.write_text(json.dumps(original, indent=2), encoding="utf-8")
    before_cancel = memory_path.read_bytes()
    monkeypatch.setattr(
        cw,
        "open_run_name_dialog",
        lambda _params: {"action": "cancelled", "cancelled": True},
    )
    cancelled = cw.begin_run({"memory_path": str(memory_path)})
    assert cancelled["action"] == "run_start_cancelled"
    assert memory_path.read_bytes() == before_cancel

    fixed_id = "20260820T140506_collision"
    evidence_root = tmp_path / "evidence"
    (evidence_root / fixed_id).mkdir(parents=True)
    monkeypatch.setattr(
        cw,
        "open_run_name_dialog",
        lambda _params: {"action": "submitted", "run_name": "collision"},
    )
    monkeypatch.setattr(cw, "new_run_id", lambda _name: fixed_id)
    with pytest.raises(ValueError, match="already exists"):
        cw.begin_run(
            {
                "memory_path": str(memory_path),
                "evidence_root_dir": str(evidence_root),
            }
        )
    assert memory_path.read_bytes() == before_cancel


def test_named_run_start_uses_one_id_for_metadata_and_folder_contract(tmp_path, monkeypatch):
    memory_path = tmp_path / "memory.json"
    fixed_id = "20260820T140506_shift_A"
    monkeypatch.setattr(cw, "new_run_id", lambda _name: fixed_id)
    result = cw.begin_run(
        {
            "memory_path": str(memory_path),
            "evidence_root_dir": str(tmp_path / "evidence"),
            "run_name": "shift A",
        }
    )
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    assert result["run_id"] == saved["active_run"]["run_id"] == fixed_id
    assert saved["active_run"]["run_name"] == "shift A"
    assert saved["active_run"]["run_name_slug"] == "shift_A"
    assert saved["active_run"]["capture_contract_version"] == cw.CAPTURE_CONTRACT_VERSION


def test_stage_readback_validation_is_allowlisted_and_exact():
    result = cw.validate_stage_readback(
        {"stage": "Camera_Y", "expected_target_um": -1000.0, "readback_um": -999.5, "tolerance_um": 1.0}
    )
    assert result["action"] == "stage_readback_validated"
    assert result["move_count"] == 0
    with pytest.raises(ValueError, match="allowlist"):
        cw.validate_stage_readback({"stage": "Imaginary_Axis", "expected_target_um": 0, "readback_um": 0})
    with pytest.raises(ValueError, match="differs from target"):
        cw.validate_stage_readback({"stage": "Camera_Y", "expected_target_um": 0, "readback_um": 1.1})


def test_side_geometry_uses_three_rectangle_lines_and_overhang_line():
    session = side_session()
    geometry = cw.side_geometry(session, "ball_1_side_ball")
    assert geometry["P_lasing_px"] == pytest.approx({"x": 500.0, "y": 100.0})
    assert geometry["P_air_px"] == pytest.approx({"x": 500.0, "y": 250.0})
    assert geometry["P_trench_px"] == pytest.approx({"x": 600.0, "y": 100.0})
    assert geometry["height_um_per_pixel"] == pytest.approx(1.0)
    assert geometry["side_y_down_image_unit"] == pytest.approx({"x": 0.0, "y": -1.0})
    assert geometry["overhang_um_per_pixel"] == pytest.approx(0.5)
    # side_y_down zero is P_lasing_short, so the ball 50 px below it reads -50.
    measured = cw.side_center_y_down_um(session, "ball_1_side_ball")
    assert measured["side_y_down_um"] == pytest.approx(-50.0)
    assert measured["origin_role"] == "P_lasing_short"
    assert measured["origin_px"] == pytest.approx(geometry["P_lasing_px"])
    assert geometry["scale_provenance"]["source_roles"] == [
        "laser_lasing_edge_sideview", "laser_air_edge_sideview", "laser_short_edge_sideview"
    ]


@pytest.mark.parametrize(
    "transform",
    [
        lambda x, y: (1000.0 - x, y),
        lambda x, y: (
            400.0 + math.cos(math.radians(17.0)) * x - math.sin(math.radians(17.0)) * y,
            100.0 + math.sin(math.radians(17.0)) * x + math.cos(math.radians(17.0)) * y,
        ),
    ],
)
def test_side_geometry_is_rotation_mirror_and_skew_safe(transform):
    session = side_session(transform=transform)
    y = cw.side_center_y_down_um(session, "ball_1_side_ball")
    assert y["side_y_down_um"] == pytest.approx(-50.0, abs=1e-6)


def test_final_side_y_zero_is_the_lasing_edge_and_scale_stays_150_um():
    """Complaint 6: final placement Y=0 must sit on the lasing/short intersection."""

    session = side_session()
    geometry = cw.side_geometry(session, "ball_1_side_ball")
    lasing = geometry["P_lasing_px"]
    air = geometry["P_air_px"]

    # A ball centred exactly on P_lasing is at Y=0 by definition.
    on_lasing = side_session()
    for item in on_lasing["selected_recognition"]["ball_1_side_ball"]:
        item["shape"].update({"x": lasing["x"], "y": lasing["y"]})
    assert cw.side_center_y_down_um(on_lasing, "ball_1_side_ball")["side_y_down_um"] == pytest.approx(0.0)

    # The lasing-to-air segment still supplies exactly the 150 um scale.
    separation_px = math.hypot(lasing["x"] - air["x"], lasing["y"] - air["y"])
    assert separation_px * geometry["height_um_per_pixel"] == pytest.approx(150.0)
    assert geometry["height_um"] == pytest.approx(cw.LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM)

    # No air-edge origin survives anywhere.
    assert "air_y_px" not in geometry
    assert cw.SIDE_Y_CONVENTION == "p_lasing_short_origin_air_to_lasing_signed_axis_v3"
    assert cw.AIR_EDGE_SIDE_Y_DOWN_UM == pytest.approx(-150.0)


def test_anchor_measured_against_the_retired_air_origin_fails_closed():
    """A 150 um placement error must be impossible to inherit from stale state."""

    records = {"3.1.2B": record("3.1.2B", "ball_1", side_session())}
    memory = active_memory(records)
    cw.update_position_anchors_after_capture(memory, "3.1.2B", records["3.1.2B"])
    entry = memory["y_position_tracking"]["ball_1"]
    for anchor in [entry, *entry.get("anchors", {}).values()]:
        anchor["side_y_convention"] = "p_air_short_to_p_lasing_short_signed_axis_v2"
    with pytest.raises(ValueError, match="incompatible side-Y convention"):
        cw.y_position_anchor(memory, "ball_1", required_precision="refined")


@pytest.mark.parametrize(
    ("target", "coarse_id", "coarse_side_id", "refined_id"),
    [
        ("ball_1", "2.1.1B", "2.1.2B", "3.1.2B"),
        ("ball_2", "6.1.1B", "6.1.2B", "7.1.2B"),
    ],
)
def test_lasing_origin_leaves_the_two_earlier_routes_commanding_identical_motion(
    target, coarse_id, coarse_side_id, refined_id
):
    """Only final placement may shift by 150 um.

    coarse-to-trench has just 100 um of trench-floor clearance, so a silent
    150 um shift there would risk contact. These numbers were captured from the
    air-origin implementation and must not move when the origin is restated.
    """

    records = {
        coarse_id: record(coarse_id, target, top_session(target)),
        coarse_side_id: record(coarse_side_id, target, side_session(target, include_trench=False)),
        refined_id: record(refined_id, target, side_session(target)),
    }

    coarse_memory = active_memory(records)
    cw.update_position_anchors_after_capture(coarse_memory, coarse_id, records[coarse_id])
    cw.update_position_anchors_after_capture(coarse_memory, coarse_side_id, records[coarse_side_id])
    coarse = cw.coarse_to_trench_deltas(
        coarse_memory, cw.TRANSITION_SPECS["2.2.0" if target == "ball_1" else "6.2.0"], pose()
    )

    rise_memory = active_memory(records)
    cw.update_position_anchors_after_capture(rise_memory, coarse_id, records[coarse_id])
    cw.update_position_anchors_after_capture(rise_memory, refined_id, records[refined_id])
    rise = cw.rise_and_clear_deltas(
        rise_memory, cw.TRANSITION_SPECS["4.1.0" if target == "ball_1" else "8.1.0"], pose()
    )

    assert coarse["machine_y_um"] == pytest.approx(150.0)
    assert coarse["machine_z_um"] == pytest.approx(-200.0)
    assert coarse["machine_x_um"] == pytest.approx(0.0 if target == "ball_1" else 200.0)
    assert rise["machine_y_um"] == pytest.approx(1050.0)
    assert rise["machine_x_um"] == pytest.approx(-700.0)
    assert rise["machine_z_um"] == pytest.approx(650.0 if target == "ball_1" else -550.0)


def test_side_geometry_rejects_a_transform_that_reverses_required_raw_pixel_order():
    with pytest.raises(ValueError, match="lasing edge must be above"):
        cw.side_geometry(side_session(transform=lambda x, y: (500.0 - y, x)), "ball_1_side_ball")


def test_overhang_input_changes_only_its_ruler_scale_and_ball_radius_is_not_fine_scale():
    base = side_session(overhang_um=50.0, ball_radius=20.0)
    changed = side_session(overhang_um=80.0, ball_radius=200.0)
    base_geometry = cw.side_geometry(base, "ball_1_side_ball")
    changed_geometry = cw.side_geometry(changed, "ball_1_side_ball")
    assert changed_geometry["height_um_per_pixel"] == pytest.approx(base_geometry["height_um_per_pixel"])
    assert changed_geometry["overhang_um_per_pixel"] == pytest.approx(base_geometry["overhang_um_per_pixel"] * 1.6)
    assert cw.side_center_y_down_um(changed, "ball_1_side_ball")["side_y_down_um"] == pytest.approx(-50.0)


def test_side_geometry_fails_closed_on_parallel_and_duplicate_rectangle_lines():
    parallel = side_session()
    parallel["selected_recognition"]["laser_short_edge_sideview"] = [
        {
            "feature_role": "laser_short_edge_sideview",
            "shape_kind": "line",
            "shape": {"x1": 50.0, "y1": 100.0, "x2": 450.0, "y2": 100.0},
        }
    ]
    with pytest.raises(ValueError, match="parallel"):
        cw.side_geometry(parallel, "ball_1_side_ball")

    duplicate = side_session()
    duplicate["selected_recognition"]["laser_lasing_edge_sideview"].append(
        duplicate["selected_recognition"]["laser_lasing_edge_sideview"][0]
    )
    with pytest.raises(ValueError, match="exactly one confirmed laser_lasing_edge_sideview"):
        cw.side_geometry(duplicate, "ball_1_side_ball")


def test_height_and_ball_2_side_targets_have_required_signs_and_sources():
    assert -(cw.RISE_AND_CLEAR_SURFACE_CLEARANCE_UM + cw.DEFAULT_BALL_RADIUS_UM) == pytest.approx(-950.0)
    assert cw.TRENCH_SIDE_SURFACE_GAP_UM + cw.DEFAULT_BALL_RADIUS_UM == pytest.approx(400.0)

    for target, transition_id, refined_id in (
        ("ball_1", "4.1.0", "3.1.2B"),
        ("ball_2", "8.1.0", "7.1.2B"),
    ):
        coarse_id = "2.1.1B" if target == "ball_1" else "6.1.1B"
        coarse_side_id = "2.1.2B" if target == "ball_1" else "6.1.2B"
        records = {
            coarse_id: record(coarse_id, target, top_session(target)),
            coarse_side_id: record(coarse_side_id, target, side_session(target, include_trench=False)),
            refined_id: record(refined_id, target, side_session(target)),
        }
        memory = active_memory(records)
        cw.update_position_anchors_after_capture(memory, coarse_id, records[coarse_id])
        cw.update_position_anchors_after_capture(memory, refined_id, records[refined_id])
        deltas = cw.rise_and_clear_deltas(memory, cw.TRANSITION_SPECS[transition_id], pose())
        # Restated against the lasing-edge zero (-950 under the old air-edge zero)
        # so the commanded motion is unchanged.
        assert deltas["target_side_y_down_um"] == pytest.approx(-1100.0)
        if target == "ball_2":
            assert deltas["measurement"]["target_laser_clear_z_um"] == pytest.approx(-600.0)
            assert deltas["measurement"]["pre_fine_surface_gap_um"] == pytest.approx(100.0)
            assert deltas["measurement"]["machine_z_source"].startswith("coarse top")


@pytest.mark.parametrize(
    ("source", "destination", "target"),
    [
        ("2.1.2B", "3.1.1R", "ball_1"),
        ("6.1.2B", "7.1.1R", "ball_2"),
        ("3.1.1B", "3.1.2R", "ball_1"),
        ("7.1.1B", "7.1.2R", "ball_2"),
        ("4.1.1B", "4.1.2R", "ball_1"),
        ("8.1.1B", "8.1.2R", "ball_2"),
        ("4.1.2B", "4.1.3R", "ball_1"),
        ("8.1.2B", "8.1.3R", "ball_2"),
    ],
)
def test_camera_prediction_chain_uses_canonical_capture_ids(source, destination, target):
    paired_top = None
    if source in {"2.1.2B", "6.1.2B"}:
        session = side_session(target, include_trench=False)
        paired_top = top_session(target)
    elif source in {"3.1.1B", "7.1.1B"}:
        session = side_session(target, include_trench=False)
    else:
        session = rectangle_session(target, source)
    prediction = cw.camera_center_prediction(source, session, paired_top_session=paired_top)
    assert prediction["destination_capture_id"] == destination
    assert prediction["target"] == target
    indicator = prediction.get("top_prediction_px") or prediction.get("side_prediction_px")
    if indicator is not None:
        assert indicator["kind"] == "recenter_target"
    else:
        assert prediction["prediction_kind"] == "top_ball_short_edge_midpoint"


@pytest.mark.parametrize(
    ("target", "capture_id", "ball_label"),
    (("ball_1", "4.1.2B", "Ball 1 center"), ("ball_2", "8.1.2B", "Ball 2 center")),
)
def test_ball_top_previews_have_identical_ordered_overlays_and_saved_rendering(
    target, capture_id, ball_label, tmp_path
):
    session = rectangle_session(target, capture_id)
    session["camera_center_prediction"] = cw.camera_center_prediction(capture_id, session)
    indicators = review_ui.next_position_indicators(capture_id, session)
    assert [item["kind"] for item in indicators] == [
        "geometry_point",
        "geometry_point",
        "geometry_line",
        "recenter_arrow",
        "recenter_target",
    ]
    assert indicators[0]["label"] == ball_label
    assert not any(item.get("kind") == "camera_frame" for item in indicators)
    overlay = review_ui.overlay_snapshot_payload(
        required_roles=[],
        defaults={},
        rois=[],
        detections=[],
        confirmed={},
        predictions=indicators,
        selected_detection_index=None,
    )
    source = tmp_path / "synthetic_source.png"
    cv2.imwrite(str(source), 255 * __import__("numpy").ones((240, 320), dtype="uint8"))
    destination = tmp_path / f"{target}_annotated.png"
    width, height = cw.render_annotated_image(source, overlay, destination)
    assert destination.is_file() and destination.stat().st_size > 0
    assert width > 0 and height > 0


def test_zoom_only_preview_uses_status_text_without_a_fabricated_marker():
    session = rectangle_session("ball_1", "4.1.3R")
    assert review_ui.next_position_indicators("4.1.3R", session) == []
    app = object.__new__(review_ui.CleanroomReviewApp)
    app.capture_id = "4.1.3R"
    app.data = cw.DEFAULT_CLEANROOM_DATA
    status = review_ui.CleanroomReviewApp.next_action_text(app)
    assert status == "Next step: no camera or tower movement preview is required."


def test_ball_2_fine_top_centers_ball_rectangle_midpoint_and_preserves_pose():
    session = rectangle_session("ball_2", "8.1.2B")
    source_pose = pose(camera={"machine_x_um": 100.0, "machine_y_um": 200.0, "machine_z_um": 300.0})
    source_record = record("8.1.2B", "ball_2", session, source_pose)
    prediction = cw.camera_center_prediction("8.1.2B", session)
    plan = cw.build_camera_centering_plan(source_record, active_memory({"8.1.2B": source_record}))
    assert prediction["ball_center_px"] == pytest.approx({"x": 800.0, "y": 350.0})
    assert prediction["short_edge_center_px"] == pytest.approx({"x": 500.0, "y": 350.0})
    assert prediction["camera_center_target_px"] == pytest.approx({"x": 650.0, "y": 350.0})
    assert plan["camera_delta_um"] == pytest.approx({"machine_x_um": -350.0, "machine_z_um": 150.0})
    assert plan["target_camera_pose_um"] == pytest.approx({"machine_x_um": -250.0, "machine_z_um": 450.0})
    assert plan["midpoint_framing_provenance"]["applied"] is True
    assert "ball_2_fine_top_framing_correction" not in plan
    assert "preserve_camera_pose_through_capture_id" not in plan
    assert cw.CAMERA_CENTERING_PRESERVE_THROUGH == {}


def test_ball_1_matching_fine_top_plan_uses_the_same_midpoint_contract():
    session = rectangle_session("ball_1", "4.1.2B")
    source_record = record("4.1.2B", "ball_1", session)
    plan = cw.build_camera_centering_plan(source_record, active_memory({"4.1.2B": source_record}))
    assert plan["destination_capture_id"] == "4.1.3R"
    assert plan["midpoint_framing_provenance"]["applied"] is True
    assert "ball_2_fine_top_framing_correction" not in plan
    assert "preserve_camera_pose_through_capture_id" not in plan
    assert cw.CAMERA_CENTERING_PRESERVE_THROUGH == {}


def test_fine_anchor_combines_top_center_with_side_overhang_and_never_ball_scale():
    refined = record("3.1.2B", "ball_1", side_session("ball_1"), pose(tower_1={"machine_z_um": 1000.0}))
    reference = record("4.1.3R", "ball_1", rectangle_session("ball_1", "4.1.3R"))
    ball_session = reviewed_session(
        role_item("ball_1_top_ball", "circle", {"x": 1200.0, "y": 400.0, "radius": 5.0}),
        capture_id="4.1.4B",
    )
    ball = record("4.1.4B", "ball_1", ball_session, pose(tower_1={"machine_x_um": 2000.0}))
    memory = active_memory({"3.1.2B": refined, "4.1.3R": reference, "4.1.4B": ball})
    anchor = cw.make_fine_xz_anchor(memory, ball)
    assert anchor["source_reference_capture_id"] == "4.1.3R"
    assert anchor["source_ball_capture_id"] == "4.1.4B"
    assert anchor["top_scale_provenance"]["physical_reference_um"] == pytest.approx(500.0)
    assert anchor["ball_center_policy"] == "top-view position only; the reviewed 500 um rectangle span supplies the fine X/Z scale"


def test_preview_binding_rejects_stale_image_roles_and_camera_pose():
    after = pose(camera={"machine_x_um": 1.0, "machine_y_um": 2.0, "machine_z_um": 3.0}, zoom={"zoom_um": 4000.0})
    session = reviewed_session(
        role_item("laser_top_long_edge_topview", "line", {"x1": 0, "y1": 0, "x2": 100, "y2": 0}),
        role_item("laser_bottom_long_edge_topview", "line", {"x1": 0, "y1": 20, "x2": 100, "y2": 20}),
        role_item("trench_side_left", "line", {"x1": 0, "y1": -10, "x2": 0, "y2": 30}),
        capture_id="4.1.3R",
    )
    session["next_position_indicators"] = [{"kind": "recenter_target"}]
    session["preview_binding"] = {
        "capture_id": "4.1.3R",
        "source_image_sha256": "hash",
        "accepted_roles": list(cw.TOP_VIEW_LINE_ROLES),
        "preview_generation": 1,
        "camera_and_zoom_readbacks": {
            "camera_machine_x_um": 1.0,
            "camera_machine_y_um": 2.0,
            "camera_machine_z_um": 3.0,
            "zoom_um": 4000.0,
        },
    }
    cw.validate_review_preview_binding("4.1.3R", session, after, "hash")
    with pytest.raises(ValueError, match="stale image"):
        cw.validate_review_preview_binding("4.1.3R", session, after, "other")
    session["preview_binding"]["source_image_sha256"] = "hash"
    session["preview_binding"]["camera_and_zoom_readbacks"]["camera_machine_z_um"] = 5.0
    with pytest.raises(ValueError, match="stale camera_machine_z_um"):
        cw.validate_review_preview_binding("4.1.3R", session, after, "hash")


def test_review_ui_has_active_roles_colors_and_autofocus_contract():
    assert review_ui.role_count_status("3.1.2B", set()) == "roles set: 0/1"
    assert cw.ROLE_SPECS["2.1.1R"] == list(cw.TOP_VIEW_LINE_ROLES)
    assert cw.ROLE_SPECS["2.1.1B"] == ["ball_1_gross_ball"]
    assert cw.ROLE_SPECS["2.1.2R"] == list(cw.SIDE_VIEW_LINE_ROLES)
    assert cw.ROLE_SPECS["2.1.2B"] == ["ball_1_side_ball"]
    assert cw.CAPTURE_SPECS["2.1.2R"]["live_pose_only"] is True
    assert "live_pose_only" not in cw.CAPTURE_SPECS["2.1.2B"]
    assert cw.CAPTURE_FOCUS_POLICY["2.1.1B"]["roi_kind"] == "rectangle"
    assert cw.CAPTURE_FOCUS_POLICY["2.1.2B"]["enabled"] is True
    assert cw.CAPTURE_FOCUS_POLICY["2.2.1"]["enabled"] is False
    assert review_ui.autofocus_ball_role("4.1.4B") == "ball_1_top_ball"
    assert review_ui.autofocus_ball_role("8.1.4B") == "ball_2_top_ball"
    assert review_ui.autofocus_ball_role("4.1.3R") is None
    assert "trench_left_edge_sideview" not in cw.ROLE_SPECS["3.1.2B"]
    assert "trench_left_edge_sideview" not in cw.ROLE_SPECS["7.1.2B"]
    assert review_ui.circle_shape_from_center_drag((10.0, 20.0), (13.0, 24.0))["radius"] == pytest.approx(5.0)
    source = Path(review_ui.__file__).read_text(encoding="utf-8")
    assert 'text="Autofocus + Retake"' in source
    assert 'text="Retake"' in source
    assert 'text="Detect shape"' not in source
    assert "overhang_var" not in source
    assert "open_autofocus_dialog(" in source
    assert '"action": "autofocus_requested"' in source
    assert 'request.get("demo_capture_sources")' in source
    assert "[PLACEHOLDER - UI PRACTICE ONLY]" in source
    assert 'text="Preview"' in source
    assert 'text="Submit preview"' not in source
    assert 'if not self.role_setter_mode:' in source
    assert 'if self.role_setter_mode and self.required_roles' in source
    assert 'text="Save selected role ROI only"' in source
    assert 'text="Delete selected saved default"' in source
    assert 'self.submit_button.configure(text="Execute", state="normal")' in source
    assert '"Save role ROIs" if self.role_setter_mode else "Execute"' in source
    assert 'self.result = self.pending_submit_result' in source
    assert 'text="Confirm submit"' not in source
    assert 'text="Submit review"' not in source
    assert review_ui.CONFIRMED_COLOR == "#ffd23f"
    app = object.__new__(review_ui.CleanroomReviewApp)
    app.demo_capture_sources = {
        "3.1.2B": {
            "source_kind": "placeholder",
            "source_label": "PLACEHOLDER from 3.1.1B",
            "placeholder": True,
            "warning": "PLACEHOLDER ONLY: practice",
        }
    }
    assert "PLACEHOLDER - UI PRACTICE ONLY" in app.demo_window_title("3.1.2B")
    assert app.demo_source_text("3.1.2B") == "PLACEHOLDER ONLY: practice"


class _WidgetState:
    def __init__(self):
        self.options = {}

    def configure(self, **options):
        self.options.update(options)


def _preview_gate_app(tmp_path):
    image_path = tmp_path / "capture.bmp"
    image_path.write_bytes(b"preview-binding-test")
    app = object.__new__(review_ui.CleanroomReviewApp)
    app.role_setter_mode = False
    app.capture_id = "2.2.1"
    app.required_roles = []
    app.confirmed = {}
    app.defaults = {}
    app.loaded_seeds = {}
    app.loaded_seed_provenance = {}
    app.paired_top_session = None
    app.paired_top_provenance = {}
    app.paired_rectangle_session = None
    app.paired_rectangle_provenance = {}
    app.final_reference_session = None
    app.final_reference_provenance = {}
    app.image_path = image_path
    app.image_size = (100, 80)
    app.request = {
        "after_camera_machine_x_um": 1.0,
        "after_camera_machine_y_um": 2.0,
        "after_camera_machine_z_um": 3.0,
        "after_zoom_um": 4000.0,
    }
    app.rois = []
    app.auto_items = []
    app.selected_detection_index = None
    app.next_position_indicators = []
    app.pending_submit_result = None
    app.pending_submit_generation = None
    app.preview_generation = 0
    app.result = None
    app.submit_button = _WidgetState()
    app.status_var = SimpleNamespace(value="", set=lambda value: setattr(app.status_var, "value", value))
    app.redraw_overlays = lambda: None
    app.destroyed = False
    app.destroy = lambda: setattr(app, "destroyed", True)
    return app


def test_review_submit_executes_only_an_explicitly_activated_preview(tmp_path, monkeypatch):
    app = _preview_gate_app(tmp_path)
    warnings = []
    monkeypatch.setattr(review_ui.messagebox, "showwarning", lambda title, text: warnings.append((title, text)))

    review_ui.CleanroomReviewApp.preview_next_position(
        app,
        show_messages=False,
        activate_submission=False,
    )
    assert app.pending_submit_result is None
    assert app.submit_button.options["state"] == "disabled"

    review_ui.CleanroomReviewApp.submit(app)
    assert warnings[-1][0] == "Preview required"
    assert app.result is None
    assert app.destroyed is False

    review_ui.CleanroomReviewApp.preview_next_position(app, show_messages=False)
    activated = app.pending_submit_result
    assert activated is not None
    assert activated["preview_binding"]["capture_id"] == "2.2.1"
    assert app.submit_button.options["state"] == "normal"

    review_ui.CleanroomReviewApp.submit(app)
    assert app.result is activated
    assert app.destroyed is True


def test_review_edit_invalidates_activated_preview(tmp_path):
    app = _preview_gate_app(tmp_path)
    review_ui.CleanroomReviewApp.preview_next_position(app, show_messages=False)
    assert app.pending_submit_result is not None

    review_ui.CleanroomReviewApp.clear_next_position_preview(app)
    assert app.pending_submit_result is None
    assert app.next_position_indicators == []
    assert app.submit_button.options["state"] == "disabled"


def test_grey_default_preview_cannot_unlock_review_submission(tmp_path):
    app = _preview_gate_app(tmp_path)
    role = "ball_1_top_ball"
    app.capture_id = "4.1.4B"
    app.required_roles = [role]
    app.final_reference_session = rectangle_session("ball_1", "4.1.3R")
    app.defaults = {
        role: {
            "shape_kind": "circle",
            "shape": {"x": 50.0, "y": 40.0, "radius": 10.0},
            "source": "grey_default_preview",
        }
    }

    review_ui.CleanroomReviewApp.preview_next_position(app, show_messages=False)

    assert app.pending_submit_result is None
    assert app.submit_button.options["state"] == "disabled"
    assert "grey default/blue loaded seed" in app.status_var.value


def test_manual_save_choices_are_canonical_and_approach_metadata_is_unambiguous():
    choices = {entry["save_label"]: entry for entry in manual_save.MANUAL_SAVE_CHOICES}
    assert choices["1.0"]["position_id"] == "1.0"
    assert choices["1.0"]["settings_source_position_id"] == "1.1"
    assert choices["5.0"]["position_id"] == "5.0"
    assert choices["5.0"]["settings_source_position_id"] == "5.1"
    assert choices["5.1"]["position_id"] == "5.1"
    assert set(choices) == {"1.0", "1.1", "5.0", "5.1", "9.0", *cw.CAPTURE_SPECS}


def test_demo_does_not_map_historical_images_into_new_rb_capture_names(tmp_path):
    sources = demo_ui.resolve_demo_sources(
        evidence_root=tmp_path / "cleanroom_run_evidence",
        manual_archive_root=tmp_path / "manual_saved_position_images",
        image_root=CLEANROOM_ROOT / "data" / "standard_images" / "newhead",
        placeholder_manifest=CLEANROOM_TOOLS / "demo_capture_placeholders.json",
    )

    assert tuple(demo_ui.ordered_demo_capture_ids(sources)) == ("2.2.1", "6.2.1")
    for capture_id, source in sources.items():
        assert Path(source["image_path"]).is_file(), capture_id
        assert source["placeholder"] is False
def _write_fake_run_evidence(root: Path, capture_id: str, contract: dict) -> Path:
    run_id = "20260810T120000Z_demo1234"
    revision = 1
    folder = root / run_id / "captures" / capture_id / "revision_001"
    folder.mkdir(parents=True)
    raw = folder / "raw_image.bmp"
    raw.write_bytes(b"BM-current-contract-demo")
    digest = role_setter.sha256_file(raw)
    entry = {
        "run_id": run_id,
        "capture_id": capture_id,
        "capture_contract": contract,
        "revision": revision,
        "recorded_at_utc": "2026-08-10T12:00:00Z",
    }
    (folder / "review.json").write_text(
        json.dumps(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "record_type": "cleanroom_accepted_capture_evidence",
                **entry,
                "saved_raw_image_sha256": digest,
            }
        ),
        encoding="utf-8",
    )
    (root / run_id / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": cw.SCHEMA_VERSION,
                "record_type": "cleanroom_run_evidence_manifest",
                "run_id": run_id,
                "updated_at_utc": "2026-08-10T12:00:00Z",
                "captures": [entry],
                "latest_by_capture": {capture_id: entry},
            }
        ),
        encoding="utf-8",
    )
    return raw


def test_demo_prefers_current_contract_run_and_rejects_legacy_reused_id(tmp_path):
    capture_id = "3.1.2B"
    evidence_root = tmp_path / "runs"
    expected_raw = _write_fake_run_evidence(
        evidence_root,
        capture_id,
        cw.capture_contract_payload(capture_id),
    )
    placeholders = demo_ui.load_placeholder_map(CLEANROOM_TOOLS / "demo_capture_placeholders.json")
    source = demo_ui.resolve_demo_source(
        capture_id,
        evidence_root=evidence_root,
        manual_archive_root=tmp_path / "manual",
        image_root=CLEANROOM_ROOT / "data" / "standard_images" / "newhead",
        placeholders=placeholders,
    )
    assert source is not None
    assert source["source_kind"] == "run_evidence"
    assert Path(source["image_path"]) == expected_raw

    expected_raw.write_bytes(b"BM-corrupt-after-manifest")
    corrupt_fallback = demo_ui.resolve_demo_source(
        capture_id,
        evidence_root=evidence_root,
        manual_archive_root=tmp_path / "manual",
        image_root=CLEANROOM_ROOT / "data" / "standard_images" / "newhead",
        placeholders=placeholders,
    )
    assert corrupt_fallback is None

    legacy_root = tmp_path / "legacy-runs"
    _write_fake_run_evidence(
        legacy_root,
        capture_id,
        {"capture_id": capture_id, "capture_id_scheme": "historical_reused_id"},
    )
    assert role_setter.discover_evidence_runs(legacy_root) == []
    fallback = demo_ui.resolve_demo_source(
        capture_id,
        evidence_root=legacy_root,
        manual_archive_root=tmp_path / "manual",
        image_root=CLEANROOM_ROOT / "data" / "standard_images" / "newhead",
        placeholders=placeholders,
    )
    assert fallback is None


def test_manual_save_defaults_to_portable_log_layout_and_becomes_demo_source(tmp_path, monkeypatch):
    python_env = tmp_path / "python_env"
    python_env.mkdir()
    monkeypatch.setattr(manual_save, "__file__", str(python_env / "cleanroom_manual_save.py"))
    image = tmp_path / "input.bmp"
    image.write_bytes(b"BM-manual-save-demo")
    result = manual_save.save_position_image_archive(
        {
            "schema_version": manual_save.SCHEMA_VERSION,
            "manual_save_contract_version": manual_save.MANUAL_SAVE_CONTRACT_VERSION,
            "command": manual_save.MANUAL_SAVE_COMMAND,
            "selected_save_label": "3.1.2B",
            "image_path": str(image),
            "machine_positions_before_grab_um": pose(),
            "machine_positions_after_grab_um": {
                **pose(),
                "camera": {
                    **pose()["camera"],
                    "machine_x_um": pose()["camera"]["machine_x_um"] + 0.25,
                },
            },
            "camera_settings": {"source": "local test", "exposure": 200000.0},
        }
    )

    assert result["archive_root_relative_to_python_env"] == "log/manual_saved_position_images"
    assert result["archive_folder_relative_to_python_env"].startswith(
        "log/manual_saved_position_images/3.1.2B/copy_001_"
    )
    assert result["saved_image_relative_to_python_env"].endswith("/image.bmp")
    metadata = json.loads(Path(result["saved_metadata_path"]).read_text(encoding="utf-8"))
    assert metadata["capture_contract"] == cw.capture_contract_payload("3.1.2B")
    assert metadata["saved_metadata_relative_to_python_env"].endswith("/metadata.json")
    assert metadata["manual_save_contract_version"] == 3
    assert metadata["pose_evidence_kind"] == "query_stage_before_and_after_grab"
    assert metadata["observed_machine_position_delta_during_grab_um"]["camera"]["machine_x_um"] == 0.25

    source = demo_ui.resolve_demo_source(
        "3.1.2B",
        evidence_root=tmp_path / "empty-runs",
        manual_archive_root=python_env / "log" / "manual_saved_position_images",
        image_root=CLEANROOM_ROOT / "data" / "standard_images" / "newhead",
        placeholders=demo_ui.load_placeholder_map(
            CLEANROOM_TOOLS / "demo_capture_placeholders.json"
        ),
    )
    assert source is not None
    assert source["source_kind"] == "manual_save"
    assert Path(source["image_path"]) == Path(result["saved_image_path"])


def test_tracked_manual_log_placeholder_matches_every_manual_save_choice():
    layout_path = (
        CLEANROOM_PYTHON
        / "log"
        / "manual_saved_position_images"
        / "layout_placeholder.json"
    )
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    assert layout["record_type"] == "cleanroom_manual_archive_layout_placeholder"
    assert layout["evidence"] is False
    assert layout["archive_root_relative_to_python_env"] == "log/manual_saved_position_images"
    assert layout["manual_save_contract_version"] == 3
    assert layout["save_labels"] == [
        str(choice["save_label"]) for choice in manual_save.MANUAL_SAVE_CHOICES
    ]


def test_modern_manual_save_xseq_brackets_one_grab_without_motion():
    import xml.etree.ElementTree as ET

    xseq_path = (
        CLEANROOM_ROOT
        / "SUB_cleanroom_manual"
        / "SUB_CleanroomManualSavePosition_ReadOnly.xseq"
    )
    text = xseq_path.read_text(encoding="utf-8")
    root = ET.fromstring(text)
    names = [statement.attrib.get("Name") for statement in root.findall("Statement")]
    assert names.count("QueryStage") == 20
    assert names.count("GetAnalogOut") == 4
    assert names.count("Grab") == 1
    assert names.count("IMAQWriteFile") == 1
    assert "MoveStage" not in names
    assert "SetAnalogOut" not in names
    assert "manual_save_contract_version&quot;:3" in text
    assert "before_camera_machine_x_um" in text
    assert "after_camera_machine_x_um" in text


def test_saved_run_evidence_records_current_capture_contract(tmp_path):
    source = CLEANROOM_ROOT / "data" / "standard_images" / "newhead" / "2.2.1.PNG"
    result = cw.save_capture_evidence(
        {
            "evidence_root_dir": str(tmp_path / "cleanroom_run_evidence"),
        },
        {
            "run_id": TEST_RUN_ID,
            "capture_id": "2.2.1",
            "revision": 1,
            "recorded_at_utc": "2026-08-10T12:00:00Z",
            "image_path": str(source),
            "session": {"selected_recognition": {}},
        },
    )
    review = json.loads(Path(result["saved_review_path"]).read_text(encoding="utf-8"))
    manifest = json.loads(
        (tmp_path / "cleanroom_run_evidence" / TEST_RUN_ID / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    expected = cw.capture_contract_payload("2.2.1")
    assert review["capture_contract"] == expected
    assert manifest["latest_by_capture"]["2.2.1"]["capture_contract"] == expected


@pytest.mark.parametrize("capture_id", ("2.2.1", "6.2.1"))
def test_no_review_captures_bypass_popup_and_keep_hashed_evidence(
    capture_id, tmp_path, monkeypatch
):
    memory_path = tmp_path / "memory.json"
    memory_path.write_text(json.dumps(active_memory()), encoding="utf-8")
    source_png = CLEANROOM_ROOT / "data" / "standard_images" / "newhead" / f"{capture_id}.PNG"
    source = tmp_path / f"{capture_id}.bmp"
    assert cv2.imwrite(str(source), cv2.imread(str(source_png), cv2.IMREAD_COLOR))
    monkeypatch.setattr(
        cw,
        "open_review_ui",
        lambda _params: pytest.fail("no-review capture must not open the role-review popup"),
    )
    result = cw.record_capture(
        {
            "capture_id": capture_id,
            "memory_path": str(memory_path),
            "evidence_root_dir": str(tmp_path / "evidence"),
            "image_path": str(source),
            "machine_positions_before_grab_um": pose(),
            "machine_positions_after_grab_um": pose(),
        }
    )
    saved = json.loads(memory_path.read_text(encoding="utf-8"))
    record_value = saved["capture_records"][capture_id]
    assert result["action"] == "capture_recorded"
    assert record_value["operator_review_required"] is False
    assert record_value["session"]["selected_recognition"] == {}
    assert record_value["source_image_sha256"] == cw.sha256_file(source)
    assert Path(result["evidence"]["saved_review_path"]).is_file()


@pytest.mark.parametrize("settings_location", ("direct", "nested"))
def test_final_replay_reapplies_exact_inspection_preset_after_camera_pose(
    settings_location, tmp_path
):
    run_id = "historical-v19-run"
    folder = tmp_path / "final_placement"
    folder.mkdir()
    image = folder / "final_image.bmp"
    image.write_bytes(b"final-inspection-image")
    image_hash = cw.sha256_file(image)
    transitions = {}
    for transition_id, stage in zip(run_replay.FINAL_TRANSITION_IDS, ("Align_X2", "Align_X1"), strict=True):
        move = {"stage": stage, "expected_target_um": 1.0, "observed_target_um": 1.0}
        transitions[transition_id] = {
            "run_id": run_id,
            "status": "complete",
            "planned_moves": [{"stage": stage, "target_um": 1.0}],
            "applied_moves": [move],
        }
    document = {
        "schema_version": 3,
        "record_type": "cleanroom_run_final_placement",
        "run_id": run_id,
        "saved_final_image_path": str(image),
        "saved_final_image_sha256": image_hash,
        "source_image_sha256": image_hash,
        "final_transition_order": list(run_replay.FINAL_TRANSITION_IDS),
        "final_transitions": transitions,
        "machine_positions_at_final_image_um": {
            "camera": {
                "machine_x_um": -1.0,
                "machine_y_um": -2.0,
                "machine_z_um": -3.0,
            },
            "zoom": {"zoom_um": 5000.0},
        },
    }
    if settings_location == "direct":
        document["final_inspection_settings"] = dict(cw.FINAL_INSPECTION_SETTINGS)
    else:
        document["final_diagnostics"] = {
            "final_inspection_settings": dict(cw.FINAL_INSPECTION_SETTINGS)
        }
    events, final_image = run_replay.final_placement_record_events(
        document,
        folder / "final_placement.json",
        run_id,
        include_final_placement=True,
        final_ids=set(),
    )
    setting_events = [item for item in events if item["source_kind"] == "final_inspection_setting_preset"]
    assert final_image == image
    assert [item["stage"] for item in setting_events] == list(run_replay.SETTING_CHANNEL_BY_KEY.values())
    assert [item["target_um"] for item in setting_events] == list(cw.FINAL_INSPECTION_SETTINGS.values())
    camera_orders = [item["source_order"] for item in events if item["source_kind"] == "final_inspection_camera_snapshot"]
    assert max(camera_orders) < min(item["source_order"] for item in setting_events)


def test_xseq_loader_accepts_utf8_and_yase_cp1252_but_rejects_malformed_bytes(tmp_path):
    utf_path = tmp_path / "utf8.xseq"
    cp_path = tmp_path / "cp1252.xseq"
    bad_path = tmp_path / "bad.xseq"
    source = generator.start_run_sequence()
    utf_path.write_text(source, encoding="utf-8")
    cp_path.write_bytes(source.replace("<Sequence>", "<Sequence><!-- YASE saved – accepted -->").encode("cp1252"))
    utf_text, utf_root, utf_encoding = preflight.load_xseq(utf_path)
    cp_text, cp_root, cp_encoding = preflight.load_xseq(cp_path)
    assert utf_encoding == "utf-8"
    assert cp_encoding == "windows-1252"
    assert [item.attrib.get("Name") for item in utf_root.findall("Statement")] == [
        item.attrib.get("Name") for item in cp_root.findall("Statement")
    ]
    assert "YASE saved" in cp_text and utf_text.startswith("<?xml")
    bad_path.write_bytes(b"<?xml version='1.0'?><Sequence>\x81</Sequence>")
    with pytest.raises(ValueError, match="malformed"):
        preflight.load_xseq(bad_path)


def test_missing_role_report_accepts_only_usable_role_specific_rois(tmp_path, capsys):
    defaults_path = tmp_path / "vision_role_defaults.json"
    defaults_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "capture_defaults": {
                    "2.1.1B": {
                        "ball_1_gross_ball": {
                            "roi": {
                                "kind": "circle",
                                "x1": 10.0,
                                "y1": 20.0,
                                "x2": 80.0,
                                "y2": 90.0,
                            }
                        },
                        "laser_top_long_edge_topview": {
                            "roi": {
                                "kind": "circle",
                                "x1": 10.0,
                                "y1": 10.0,
                                "x2": 40.0,
                                "y2": 40.0,
                            }
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    missing = role_setter.missing_role_defaults(defaults_path)

    assert "2.1.1B" not in missing
    assert "laser_top_long_edge_topview" in missing["2.1.1R"]
    assert set(missing["7.1.2B"]) == set(cw.ROLE_SPECS["7.1.2B"])
    assert role_setter.main(["--list-missing", "--defaults-path", str(defaults_path)]) == 0
    listed = capsys.readouterr().out
    assert "2.1.1B:" not in listed
    assert "2.1.1R:" in listed
    assert "laser_top_long_edge_topview" in listed
    assert role_setter.parse_args(["--missing-only"]).missing_only is True


def test_role_authoring_contract_allows_only_required_role_list_drift():
    current = cw.capture_contract_payload("8.1.1B")
    recorded = json.loads(json.dumps(current))
    recorded["required_roles"] = [
        role for role in recorded["required_roles"] if role != "ball_2_top_ball"
    ]

    assert role_setter.role_authoring_contract_compatibility(current, current) == "exact_current_contract"
    assert role_setter.role_authoring_contract_compatibility(recorded, current) == "required_roles_only"

    changed_focus_contract = json.loads(json.dumps(recorded))
    changed_focus_contract["focus_policy"]["roi_kind"] = "circle"
    assert role_setter.role_authoring_contract_compatibility(changed_focus_contract, current) is None

    missing_contract_field = json.loads(json.dumps(recorded))
    missing_contract_field.pop("view")
    assert role_setter.role_authoring_contract_compatibility(missing_contract_field, current) is None


def test_role_default_promotion_merges_selected_roles_and_clear_is_explicit(tmp_path):
    defaults_path = tmp_path / "vision_role_defaults.json"
    data_path = tmp_path / "cleanroom_data.json"
    preserved = {
        "roi": {"kind": "edges", "x1": 10.0, "y1": 10.0, "x2": 40.0, "y2": 40.0},
        "source": "existing",
    }
    defaults = {
        "schema_version": 3,
        "capture_id_scheme": cw.CAPTURE_ID_SCHEME,
        "capture_defaults": {
            "4.1.3R": {
                "laser_top_long_edge_topview": preserved,
                "laser_bottom_long_edge_topview": preserved,
            }
        },
    }
    data = json.loads(json.dumps(cw.DEFAULT_CLEANROOM_DATA))
    data["role_defaults"] = defaults
    defaults_path.write_text(json.dumps(defaults), encoding="utf-8")
    data_path.write_text(json.dumps(data), encoding="utf-8")
    promoted_roi = {"kind": "edges", "x1": 100.0, "y1": 100.0, "x2": 180.0, "y2": 160.0}
    saved = role_setter.save_capture_defaults(
        "4.1.3R",
        {
            "action": "submitted",
            "selected_roles": ["trench_side_left"],
            "role_rois": {"trench_side_left": promoted_roi},
        },
        defaults_path=defaults_path,
        data_path=data_path,
    )
    entries = saved["capture_defaults"]["4.1.3R"]
    assert saved["capture_id_scheme"] == cw.CAPTURE_ID_SCHEME
    assert entries["laser_top_long_edge_topview"] == preserved
    assert entries["laser_bottom_long_edge_topview"] == preserved
    assert entries["trench_side_left"]["roi"] == {**promoted_roi, "orientation": "right"}
    assert list((tmp_path / "role_default_backups").glob("*.json"))

    cleared = role_setter.clear_capture_default_roles(
        "4.1.3R",
        ["trench_side_left"],
        defaults_path=defaults_path,
        data_path=data_path,
    )
    remaining = cleared["capture_defaults"]["4.1.3R"]
    assert "trench_side_left" not in remaining
    assert set(remaining) == {"laser_top_long_edge_topview", "laser_bottom_long_edge_topview"}


def test_role_default_promotion_preserves_only_an_explicit_valid_circle_radius():
    roi = {
        "kind": "circle",
        "orientation": "right",
        "x1": 100.0,
        "y1": 120.0,
        "x2": 420.0,
        "y2": 440.0,
        "expected_radius_px": "62.5",
    }
    promoted = role_setter.defaults_from_review_result(
        "2.1.1B",
        {
            "action": "submitted",
            "selected_roles": ["ball_1_gross_ball"],
            "role_rois": {"ball_1_gross_ball": roi},
        },
    )

    assert promoted["ball_1_gross_ball"]["roi"]["expected_radius_px"] == pytest.approx(62.5)
    with pytest.raises(ValueError, match="expected_radius_px"):
        role_setter.defaults_from_review_result(
            "2.1.1B",
            {
                "action": "submitted",
                "selected_roles": ["ball_1_gross_ball"],
                "role_rois": {
                    "ball_1_gross_ball": {**roi, "expected_radius_px": float("nan")},
                },
            },
        )


def test_role_default_promotion_keeps_vision_lab_authority_provenance_explicit():
    promoted = role_setter.defaults_from_review_result(
        "2.1.1B",
        {
            "action": "submitted",
            "selected_roles": ["ball_1_gross_ball"],
            "role_rois": {
                "ball_1_gross_ball": {
                    "kind": "circle",
                    "x1": 100.0,
                    "y1": 120.0,
                    "x2": 420.0,
                    "y2": 440.0,
                }
            },
        },
        provenance={
            "run_id": "20260819T145001_local_p0200_ed3e4cb7",
            "capture_id": "2.1.1B",
            "revision": 1,
            "raw_image_sha256": "a" * 64,
            "capture_contract_compatibility": role_setter.VISION_LAB_AUTHORITY_SOURCE,
            "source_kind": role_setter.VISION_LAB_AUTHORITY_SOURCE,
            "source_chip": "chip_2",
        },
    )

    entry = promoted["ball_1_gross_ball"]
    assert entry["source_evidence_kind"] == role_setter.VISION_LAB_AUTHORITY_SOURCE
    assert entry["source_capture_contract_compatibility"] == role_setter.VISION_LAB_AUTHORITY_SOURCE
    assert entry["source_chip"] == "chip_2"


def test_role_setter_excludes_no_role_confirmation_captures():
    sources = {capture_id: {"capture_id": capture_id} for capture_id in role_setter.CAPTURE_ORDER}

    authoring_sources = role_setter.role_authoring_sources(sources)

    assert tuple(authoring_sources) == tuple(
        capture_id
        for capture_id in role_setter.CAPTURE_ORDER
        if cw.ROLE_SPECS[capture_id]
    )
    assert "2.2.1" not in authoring_sources
    assert "6.2.1" not in authoring_sources


def test_detection_tree_refresh_is_safe_for_a_capture_without_roles():
    class DetectionTreeStub:
        def __init__(self):
            self.deleted = None

        @staticmethod
        def get_children():
            return ("stale",)

        def delete(self, *items):
            self.deleted = items

    tree = DetectionTreeStub()
    app = SimpleNamespace(
        detected_tree=tree,
        required_roles=[],
        auto_items=[{"shape_kind": "line"}],
    )

    review_ui.CleanroomReviewApp.populate_detection_tree(app)

    assert tree.deleted == ("stale",)


def test_generated_entry_points_are_exact_nonmodal_and_preflight_clean():
    generator.main()
    workflow_names = {path.name for path in generator.WORKFLOW_DIR.glob("*.xseq")}
    manual_names = {path.name for path in generator.MANUAL_DIR.glob("*.xseq")}
    assert workflow_names == preflight.EXPECTED_WORKFLOW_FILES
    assert manual_names == preflight.EXPECTED_MANUAL_FILES
    generated_paths = [
        (generator.MANUAL_DIR if filename in generator.MANUAL_ENTRY_POINT_FILES else generator.WORKFLOW_DIR)
        / filename
        for filename in generator.ENTRY_POINT_FILES
    ]
    all_text = "\n".join(path.read_text(encoding="utf-8") for path in generated_paths)
    assert "DisplayExtdSelectionDialog" not in all_text
    assert "Python_310_PYTHON_AUTOMATION_INTERPRETER" in all_text
    assert "Python_310_ALIGNMENT_TEST" not in all_text
    assert "Input JSON" not in all_text
    assert "Result JSON" not in all_text
    assert "9.3.0" in all_text

    checks = [
        *preflight.check_yase_workflow(generator.WORKFLOW_DIR, preflight.EXPECTED_WORKFLOW_FILES, label="workflow"),
        *preflight.check_yase_workflow(generator.MANUAL_DIR, preflight.EXPECTED_MANUAL_FILES, label="manual"),
        *preflight.check_canonical_cleanroom_data(CLEANROOM_ROOT),
    ]
    assert [check for check in checks if check.status == "fail"] == []


def test_every_generated_move_has_wait_query_and_validated_statement_contract():
    for path in (*generator.WORKFLOW_DIR.glob("*.xseq"), *generator.MANUAL_DIR.glob("*.xseq")):
        tree = ET.parse(path)
        statements = tree.getroot().findall("Statement")
        names = [statement.attrib.get("Name") for statement in statements]
        for index, statement in enumerate(statements):
            if statement.attrib.get("Name") != "MoveStage":
                continue
            # Both optical loop sequences have four literal allowlist branches
            # that converge on one shared ten-axis readback block. Only one
            # branch executes, but the shared QueryStage statements are farther
            # away in the flat XML than for a single direct-move helper.
            lookahead = (
                90
                if path.name
                in {
                    "SUB_CleanroomOpticalAlignment_Guarded.xseq",
                    "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq",
                }
                else 12
            )
            following = names[index + 1 : index + lookahead]
            assert "SEQ::SUB_SYS_AxisWaitFinishList" in following, path.name
            assert "QueryStage" in following, path.name
        results = preflight.check_one_xseq(path)
        assert [result for result in results if result.status == "fail"] == []


def test_generated_autofocus_is_five_sample_camera_y_only_with_exact_action_gates():
    path = generator.MANUAL_DIR / "SUB_CleanroomAutofocus_Guarded.xseq"
    text = path.read_text(encoding="utf-8")
    assert "five-position" in text
    assert "d_AutofocusMoveCount" in text
    tree = ET.parse(path)
    moved_stages = []
    for statement in tree.getroot().findall("Statement"):
        if statement.attrib.get("Name") != "MoveStage":
            continue
        stage = next(
            parameter.attrib.get("StringValue")
            for parameter in statement.findall("Parameter")
            if parameter.attrib.get("Name") == "Stage"
        )
        moved_stages.append(stage)
    assert set(moved_stages) == {"Camera_Y"}
    assert "autofocus_record_step" in text
    assert "autofocus_batch_review" in text
    assert "autofocus_window_review" in text


@pytest.mark.parametrize("capture_id", ["2.1.2B", "6.1.2B"])
def test_split_coarse_side_block_adds_only_popup_confirmed_camera_y_autofocus_motion(capture_id):
    xml = "<Sequence>" + "".join(generator.capture_block(capture_id)) + "</Sequence>"
    root = ET.fromstring(xml)
    moved_stages = {
        parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName")
        for statement in root.findall("Statement")
        if statement.attrib.get("Name") == "MoveStage"
        for parameter in statement.findall("Parameter")
        if parameter.attrib.get("Name") == "Stage"
    }
    assert moved_stages == {"Camera_Y"}
    analog_lines = {
        parameter.attrib.get("StringValue")
        for statement in root.findall("Statement[@Name='SetAnalogOut']")
        for parameter in statement.findall("Parameter")
        if parameter.attrib.get("Name") == "Analog Line"
    }
    assert analog_lines == {"cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2"}
    assert "autofocus_start" in xml
    assert "autofocus_requested" in xml


def test_generated_python_error_path_surfaces_returned_status_before_fail_closed_branch():
    xml = generator.start_run_sequence()
    assert xml.index('StringValue="status"') < xml.index('StringValue="ok"')
    assert 'VariableName="s_PythonStatus"' in xml
    error_marker = 'Label="L_Error_Python"'
    assert error_marker in xml
    error_tail = xml[xml.index(error_marker):]
    assert 'VariableName="s_PythonStatus"' in error_tail
    assert "Python returned ok=false or an unsupported cleanroom action" not in xml


def test_capture_settings_store_actual_readbacks_not_only_requested_values():
    after = pose(zoom={"zoom_um": 4500.0})
    payload = cw.capture_settings_payload(
        {
            "capture_id": "3.1.2B",
            "actual_exposure": 200001.0,
            "actual_Illu_Coax": 0.21,
            "actual_Illu_1": 0.89,
            "actual_Illu_2": 0.88,
        },
        after,
    )
    assert payload["actual_readback_complete"] is True
    assert payload["actual_readbacks"] == pytest.approx(
        {"exposure": 200001.0, "Illu_Coax": 0.21, "Illu_1": 0.89, "Illu_2": 0.88}
    )
    assert payload["recorded_zoom_um"] == pytest.approx(4500.0)


def test_final_targets_and_run_completion_id_are_explicit(tmp_path):
    assert cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == pytest.approx(339.0)
    assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] == pytest.approx(989.0)
    assert cw.FINAL_TARGETS_UM["ball_2"]["machine_x_um"] - cw.FINAL_TARGETS_UM["ball_1"]["machine_x_um"] == pytest.approx(650.0)

    memory_path = tmp_path / "memory.json"
    all_records = {
        capture_id: {
            "capture_id": capture_id,
            "target": "ball_1" if capture_id in cw.CAPTURE_ORDER_BY_TARGET["ball_1"] else "ball_2",
            "revision": 1,
        }
        for capture_id in (*cw.CAPTURE_ORDER_BY_TARGET["ball_1"], *cw.CAPTURE_ORDER_BY_TARGET["ball_2"])
    }
    memory = active_memory(all_records)
    memory["active_run"]["final_placement_recorded_at_utc"] = "2026-08-10T00:01:00Z"
    completion_pose = pose()
    final_image = tmp_path / "final_inspection.bmp"
    final_image.write_bytes(b"accepted-final-inspection")
    memory["final_placement_diagnostics"] = {"run_id": TEST_RUN_ID}
    memory["final_inspection"] = {
        "run_id": TEST_RUN_ID,
        "accepted": True,
        "reviewed_at_utc": "2026-08-10T00:02:00Z",
        "source_image_path": str(final_image),
        "source_image_sha256": cw.sha256_file(final_image),
        "machine_positions_um": completion_pose,
    }
    memory["transitions"] = {}
    for transition_id, tower in (("9.2.0", "tower_1"), ("9.1.0", "tower_2")):
        stage = "Align_X1" if tower == "tower_1" else "Align_X2"
        target_um = completion_pose[tower]["machine_x_um"]
        planned = {"stage": stage, "target_um": target_um}
        applied = {
            "stage": stage,
            "expected_target_um": target_um,
            "observed_target_um": target_um,
            "post_move_positions_um": completion_pose,
        }
        memory["transitions"][transition_id] = {
            "run_id": TEST_RUN_ID,
            "status": "complete",
            "planned_moves": [planned],
            "applied_moves": [applied],
        }
    for target in ("ball_1", "ball_2"):
        memory["workflow_status"][target] = {
            "run_id": TEST_RUN_ID,
            "status": "ready_for_final",
            "latest_capture_revisions": {
                capture_id: 1 for capture_id in cw.CAPTURE_ORDER_BY_TARGET[target]
            },
        }
    memory_path.write_text(json.dumps(memory), encoding="utf-8")
    result = cw.complete_run(
        {
            "memory_path": str(memory_path),
            "image_path": str(final_image),
            "machine_positions_um": completion_pose,
            "evidence_root_dir": str(tmp_path / "evidence"),
        }
    )
    assert result["transition_id"] == "9.3.0"
    assert result["action"] == "run_completed"


def test_active_data_and_reference_images_have_only_canonical_names():
    data = json.loads((CLEANROOM_PYTHON / "cleanroom_data.json").read_text(encoding="utf-8"))
    assert set(data["stored_positions"]) == set(cw.DEFAULT_CLEANROOM_DATA["stored_positions"])
    assert set(data["capture_camera_pose_overrides"]) == set(cw.CAPTURE_SPECS)
    assert set(data["capture_settings_overrides"]) == set(cw.CAPTURE_SPECS)
    expected_reference_images = {
        "1.1.1.PNG", "2.1.1.PNG", "2.2.1.PNG", "3.1.1.PNG", "4.1.1.PNG", "4.1.3.PNG", "4.1.4.PNG",
        "6.1.1.PNG", "6.2.1.PNG", "7.1.1.PNG", "8.1.1.PNG", "8.1.3.PNG", "8.1.4.PNG",
    }
    assert {path.name for path in (CLEANROOM_ROOT / "reference_data" / "newhead").glob("*.PNG")} == expected_reference_images
    assert {path.name for path in (CLEANROOM_ROOT / "data" / "standard_images" / "newhead").glob("*.PNG")} == (
        {"2.2.1.PNG", "6.2.1.PNG"}
    )


def test_active_root_has_no_retired_capture_or_ball_2_entry_names():
    forbidden_tokens = {
        "2.2.2", "2.2.3", "2.3.1", "2.3.2", "2.4.1", "2.5.1", "2.6.1",
        "4.2.1", "4.2.2", "4.2.3", "4.3.1", "4.3.2", "4.4.1", "4.5.1", "4.6.1", "4.6.2",
        "SUB_CleanroomMoveToPosition_3.0", "SUB_CleanroomCalibrateBall2_At_3.1", "SUB_CleanroomCameraOnly_To_3.1",
    }
    checked_suffixes = {".py", ".md", ".json", ".xseq"}
    legacy_roi_provenance_files = {
        Path("python_env/cleanroom_data.json"),
        Path("reference_data/vision_role_defaults.json"),
    }
    offenders = []
    for path in CLEANROOM_ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in checked_suffixes:
            continue
        relative = path.relative_to(CLEANROOM_ROOT)
        if relative in legacy_roi_provenance_files:
            continue
        if "migration back" in {part.lower() for part in path.parts}:
            continue
        if "log" in {part.lower() for part in path.parts}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        found = sorted(token for token in forbidden_tokens if token in text)
        if found:
            offenders.append((str(relative), found))
    assert offenders == []


def test_measurement_plan_documents_clearance_overhang_camera_and_completion_rules():
    plan = json.loads((CLEANROOM_ROOT / "measurement_plan.json").read_text(encoding="utf-8"))
    assert plan["physical_constants_um"]["entry_clearance_above_entry_target_um"] == pytest.approx(20000.0)
    assert plan["physical_constants_um"]["rise_and_clear_surface_clearance_um"] == pytest.approx(700.0)
    assert plan["physical_constants_um"]["air_edge_side_y_down_um"] == pytest.approx(-150.0)
    assert plan["physical_constants_um"]["coarse_approach_above_air_edge_um"] == pytest.approx(50.0)
    assert "default_overhang_um" not in plan["physical_constants_um"]
    assert plan["final_surface_gaps_um"]["overhang_avoidance_shift_um"] == pytest.approx(50.0)
    assert plan["physical_constants_um"]["trench_side_surface_gap_um"] == pytest.approx(150.0)
    assert plan["motion_ordering_policy"]["entry_axis_order"] == [
        "machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"
    ]
    assert plan["motion_ordering_policy"]["final_ball_order"] == ["ball_2", "ball_1"]
    assert plan["camera_centering_policy"]["fine_top_lateral_pose_and_zoom_preserved_through"] == {}
    assert plan["physical_constants_um"]["laser_clearance_um"] == pytest.approx(100.0)
