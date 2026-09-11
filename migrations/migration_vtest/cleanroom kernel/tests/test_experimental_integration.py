from __future__ import annotations

import hashlib
import importlib
import json
import shutil
import sqlite3
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
import pytest

STANDARD_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

import cleanroom_optical_alignment as optical
import cleanroom_optical_strategies as strategies
import cleanroom_workflow as workflow
import standard_cleanroom_entries as entries
import standard_cleanroom_xseq_adapter as adapter
from xseq_program_source import PROGRAM_SOURCES, load_program, source_path
from standard_cleanroom_host import (
    EntryDecision,
    EntryRegistry,
    StandardCleanroomHost,
)
from standard_cleanroom_virtual_machine import (
    OfflineVirtualMachine,
    run_to_terminal,
)
from standard_cleanroom_run_storage import RunStorage


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _isolated_python_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "python_env"
    (root / "log").mkdir(parents=True)
    shutil.copy2(PYTHON_ROOT / "cleanroom_data.json", root / "cleanroom_data.json")
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    monkeypatch.setattr(
        adapter, "LOCAL_IMAGE_PATH", root / "log" / "python_vision_input.bmp"
    )
    return root


def test_projection_atomic_write_retries_a_transient_windows_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "projection.json"
    real_replace = adapter.os.replace
    attempts = 0

    def transiently_locked(source: str, destination: Path) -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("simulated transient OneDrive lock")
        real_replace(source, destination)

    monkeypatch.setattr(adapter.os, "replace", transiently_locked)
    monkeypatch.setattr(adapter.time, "sleep", lambda _seconds: None)
    adapter._atomic_write(target, '{"ok":true}\n')

    assert attempts == 3
    assert target.read_text(encoding="utf-8") == '{"ok":true}\n'


def test_inventory_reads_authoritative_yase_without_generated_programs() -> None:
    assert len(PROGRAM_SOURCES) == 13
    assert set(entries.ENTRY_PROGRAMS.values()) == set(PROGRAM_SOURCES)
    direct = json.loads((PYTHON_ROOT / "program_entries.json").read_text())["entries"]
    assert set(entries.ENTRY_PROGRAMS) | {entry["entry_id"] for entry in direct} == {
        path.stem
        for path in (
            *((STANDARD_ROOT / "SUB_cleanroom_vision_workflow").glob("*.xseq")),
            *((STANDARD_ROOT / "SUB_cleanroom_manual").glob("*.xseq")),
        )
    }
    for program_id in PROGRAM_SOURCES:
        program = load_program(program_id)
        assert program["source_sha256"] == _sha256(source_path(program_id))
        assert program["statement_count"] == len(ET.parse(source_path(program_id)).getroot().findall("Statement"))
    assert not list((STANDARD_ROOT / "programs").glob("*.json"))


def test_combined_program_retains_exact_order_capture_and_park_contract() -> None:
    program = load_program("combined_workflow")
    statements = program["statements"]
    values = [
        str(parameter.get("StringValue") or "")
        for statement in statements
        for parameter in statement["parameters"]
    ]
    review_calls = 0
    for statement in statements:
        if statement["name"] != "TMPython_ExecuteScript":
            continue
        params = {value["Name"]: value for value in statement["parameters"]}
        review_calls += (
            params.get("Class", {}).get("StringValue") == "CleanroomVisionReviewStep"
        )
    assert review_calls == 30
    # Every one of the 28 editable review captures now offers optional AF;
    # the other two review calls are final inspection, not another AF scan.
    assert sum('"command":"autofocus_start"' in value for value in values) == 28
    assert sum(statement["name"] == "Grab" for statement in statements) == 59
    assert workflow.BALL_1_PARK_DELTA_Y_UM == 1500.0
    assert workflow.BALL_1_PARK_DELTA_Z_UM == 1500.0
    assert workflow.FINAL_INSPECTION_CAMERA_POSE_UM["zoom_um"] == 6000.0
    # All support imports must resolve to this working kernel after the rename.
    # Behavioral recovery and review checks cover their contracts separately.
    for name in (
        "cleanroom_autofocus.py",
        "cleanroom_manual_save.py",
    ):
        module = importlib.import_module(Path(name).stem)
        assert Path(module.__file__).resolve() == (PYTHON_ROOT / name).resolve()


@pytest.mark.parametrize(
    "entry_id",
    [
        "SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly",
        "SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly",
        "SUB_CleanroomCameraOnly_To_1.1",
        "SUB_CleanroomCameraOnly_To_2.1",
        "SUB_CleanroomCameraOnly_To_5.1",
        "SUB_CleanroomCameraOnly_To_6.1",
        "SUB_CleanroomMoveBothBallsToSafePosition_Guarded",
        "SUB_CleanroomMoveToPosition_1.0",
        "SUB_CleanroomMoveToPosition_5.0",
    ],
)
def test_lower_risk_entries_complete_through_host_and_virtual_kernel(
    entry_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolated_python_root(tmp_path, monkeypatch)
    host = StandardCleanroomHost(tmp_path / "host.sqlite3")
    machine = OfflineVirtualMachine()
    result = run_to_terminal(
        host,
        entry_id,
        machine,
        entry_input={"path_mode": "local_experimental"},
    )
    assert result["status"] == "done", result
    assert result["error_type"] == 0
    assert machine.trace


def test_optical_bytecode_has_current_schema_settings_and_settle_delay() -> None:
    program = load_program("optical_alignment")
    values = [
        str(parameter.get("StringValue") or "")
        for statement in program["statements"]
        for parameter in statement["parameters"]
    ]
    assert any('"schema_version":12' in value for value in values)
    assert not any('"schema_version":11' in value for value in values)
    set_group = [
        statement
        for statement in program["statements"]
        if statement["library"] == "IO" and statement["name"] == "SetAnalogOut"
    ]
    settings = {}
    dynamic_exposure = []
    for statement in set_group:
        params = {value["Name"]: value for value in statement["parameters"]}
        if params["Value"].get("ValueType") == "Variable":
            dynamic_exposure.append(params)
            continue
        settings[params["Analog Line"]["StringValue"]] = float(
            params["Value"]["NumericValue"]
        )
    assert settings == {
        "cam_12_ExpTime": 10000.0,
        "Illu_Coax": 0.0,
        "Illu_1": 0.0,
        "Illu_2": 0.0,
    }
    assert len(dynamic_exposure) == 1
    assert dynamic_exposure[0]["Analog Line"]["StringValue"] == "cam_12_ExpTime"
    assert dynamic_exposure[0]["Value"]["VariableName"] == "d_OpticalExposureTarget"
    delays = [
        int(
            float(
                next(
                    value
                    for value in statement["parameters"]
                    if value["Name"] == "Wait time [ms]"
                )["NumericValue"]
            )
        )
        for statement in program["statements"]
        if statement["name"] == "Delay"
    ]
    assert 50 in delays
    assert optical.SCHEMA_VERSION == 12
    assert optical.SCORE_DEFINITION_VERSION == 3
    assert optical.FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"] == 10000.0
    assert strategies.IMPLEMENTATION_VERSION == 6
    assert strategies.FRAMES_PER_SAMPLE == 2


def test_optical_entry_runs_current_compass_and_orderly_abort_restores_pre_position(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    experimental_python = _isolated_python_root(tmp_path, monkeypatch)
    run_id = "20260904T120000_integration"
    memory = {
        "schema_version": workflow.SCHEMA_VERSION,
        "created_at_utc": "2026-09-04T12:00:00Z",
        "calibrations": {},
        "active_run": {
            "run_id": run_id,
            "status": "completed",
            "started_at_utc": "2026-09-04T12:00:00Z",
            "completed_at_utc": "2026-09-04T12:10:00Z",
            "active_run_contract_version": workflow.ACTIVE_RUN_CONTRACT_VERSION,
            "capture_contract_version": workflow.CAPTURE_CONTRACT_VERSION,
            "side_y_convention": workflow.SIDE_Y_CONVENTION,
            "fine_xz_anchor_convention": workflow.FINE_XZ_ANCHOR_CONVENTION,
            "final_x_target_convention": workflow.FINAL_X_TARGET_CONVENTION,
            "top_x_coordinate_convention": workflow.TOP_X_COORDINATE_CONVENTION,
            "placement_parameters": workflow.placement_parameters_snapshot(),
        },
    }
    image = np.zeros((256, 256), dtype=np.uint8)
    cv2.circle(image, (128, 128), 8, 180, -1)
    cv2.GaussianBlur(image, (0, 0), 2.0, dst=image)

    def capture(_count: int, _payload: dict) -> None:
        adapter.LOCAL_IMAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
        assert cv2.imwrite(str(adapter.LOCAL_IMAGE_PATH), image)

    monkeypatch.setattr(
        optical,
        "open_setup_ui",
        lambda **_kwargs: {
            "cancelled": False,
            "algorithm_id": "adaptive_paired_compass",
            "start_choice": optical.START_CHOICE_CURRENT,
            "rois": {
                "grating_spot_roi": {"x1": 90.0, "y1": 90.0, "x2": 166.0, "y2": 166.0}
            },
        },
    )
    monkeypatch.setattr(
        optical,
        "run_ui_subprocess",
        lambda request: (
            {"action": "abort", "resolution": "operator"}
            if request.get("mode") == "abort_countdown"
            else {}
        ),
    )

    registry = EntryRegistry()
    registry.register(
        "seed_shared_state",
        lambda context: EntryDecision.done(
            {"message": "seeded"},
            domain_state={
                "compatibility_json_projections": {
                    "log/cleanroom_vision_memory.json": memory
                }
            },
        ),
    )
    optical_entry = "SUB_CleanroomOpticalAlignment_Guarded"
    registry.register(optical_entry, entries.ENTRY_HANDLERS[optical_entry])
    database = tmp_path / "optical.sqlite3"
    host = StandardCleanroomHost(database, registry)
    seeded = host.run(
        {
            "schema_version": 1,
            "entry_id": "seed_shared_state",
            "entry_input": {},
            "observation": None,
        }
    )
    assert seeded["status"] == "done"
    machine = OfflineVirtualMachine(capture_hook=capture)

    class RestartOnceHost:
        def __init__(self, initial: StandardCleanroomHost) -> None:
            self.current = initial
            self.restarted = False

        def run(self, request: dict) -> dict:
            response = self.current.run(request)
            if (
                not self.restarted
                and response.get("status") == "command"
                and int(response.get("turn") or 0) >= 60
            ):
                self.current.close()
                # Delete the non-canonical compatibility checkpoint as well as
                # rebuilding the host/store connection. The next turn must
                # resume from SQLite's passed domain state.
                with sqlite3.connect(database) as connection:
                    state_json = connection.execute(
                        "SELECT domain_state_json FROM sessions WHERE session_id = ?",
                        (response["session_id"],),
                    ).fetchone()[0]
                persisted_state = json.loads(state_json)
                checkpoint = RunStorage(persisted_state, experimental_python).runtime / "cleanroom_optical_alignment_state.json"
                assert checkpoint.is_file(), "restart must delete a real compatibility projection"
                checkpoint.unlink()
                assert not checkpoint.exists()
                self.current = StandardCleanroomHost(database, registry)
                self.restarted = True
            return response

        def close(self) -> None:
            self.current.close()

    restarting_host = RestartOnceHost(host)
    result = run_to_terminal(
        restarting_host,
        optical_entry,
        machine,
        entry_input={"path_mode": "local_experimental"},
        maximum_commands=1000,
    )
    restarting_host.close()
    # A clean, restored operator abort is an ErrorType=0 completion at the
    # universal wrapper boundary; the domain session preserves "cancelled".
    assert result["status"] == "done", result
    assert "cancelled" in result["summary"]["ErrorMessage"].lower()
    assert restarting_host.restarted is True
    connection = sqlite3.connect(database)
    try:
        row = connection.execute(
            "SELECT domain_state_json FROM sessions WHERE entry_id = ?",
            (optical_entry,),
        ).fetchone()
    finally:
        connection.close()
    state = json.loads(row[0])
    projections = state["compatibility_json_projections"]
    optical_state = projections["log/cleanroom_optical_alignment_state.json"]
    assert optical_state["schema_version"] == 12
    assert optical_state["status"] == "cancelled"
    assert optical_state["selection"] == {
        "algorithm_id": "adaptive_paired_compass",
        "algorithm_implementation_version": 6,
    }
    assert optical_state["configuration"]["frames_per_sample"] == 2
    assert optical_state["configuration"]["score_definition_version"] == 3
    assert (
        optical_state["configuration"]["commanded_camera_settings"]["camera_exposure"]
        == 10000.0
    )
    assert optical_state["pre_position_committed"] is True
    assert len(optical_state["samples"]) == 14
    assert all(sample["frame_count"] == 2 for sample in optical_state["samples"])
    assert all(sample["measurement_valid"] is True for sample in optical_state["samples"])
    assert all(sample["low_flux_censored"] is False for sample in optical_state["samples"])
    roi_digest = optical_state["comparison_roi"]["sha256"]
    assert all(
        frame["analysis"]["score_definition_version"] == 3
        for sample in optical_state["samples"]
        for frame in sample["frames"]
    )
    assert optical_state["pre_position"]["comparison_roi"]["sha256"] == roi_digest
    verification = optical_state["final_pose_verification"]
    assert verification["intended_outcome"] == "cancelled"
    assert verification["readback_recorded"] is True
    assert verification["observed_pose"] == verification["requested_pose"]
    assert verification["requested_pose"] == optical_state["pre_position"][
        "optimizer_axis_pose_um"
    ]
    assert machine.capture_count == 1 + 2 * len(optical_state["samples"])
    bracketed_captures = [
        item
        for item in machine.trace
        if item["kind"] == "capture_frame"
        and item["payload"].get("bracket_pose") is True
    ]
    assert len(bracketed_captures) == 2 * len(optical_state["samples"])
    assert all(
        item["payload"]["pose_stages"] == "all_10"
        and item["payload"]["setting_lines"] == "fixed_4"
        for item in bracketed_captures
    )
    set_optics_commands = [
        item for item in machine.trace if item["kind"] == "set_optics"
    ]
    assert len(set_optics_commands) == 1
    assert set_optics_commands[0]["payload"]["settle_ms"] == 50
    assert machine.settings == {
        "Exposure": 10000.0,
        "Illu_Coax": 0.0,
        "Illu_1": 0.0,
        "Illu_2": 0.0,
    }
    checkpoint = json.loads(
        (
            RunStorage(state, experimental_python).runtime / "cleanroom_optical_alignment_state.json"
        ).read_text(encoding="utf-8")
    )
    assert checkpoint == optical_state


def _command_matrix_handler(context):
    commands = (
        ("snapshot_pose", {"profile": "fiducial_status"}),
        ("snapshot_settings", {}),
        (
            "move_stage",
            {
                "stage": "Align_Y1",
                "mode": "relative",
                "start_position_um": 10.0,
                "delta_um": 5.0,
                "velocity_um_s": 1000.0,
                "wait_timeout_ms": 0,
            },
        ),
        (
            "set_optics",
            {
                "settings": {
                    "Exposure": 500.0,
                    "Illu_Coax": 0.0,
                    "Illu_1": 0.0,
                    "Illu_2": 0.0,
                },
                "settle_ms": 50,
                "readback": True,
            },
        ),
        ("capture_frame", {}),
        ("delay", {"milliseconds": 50}),
        ("message", {"text": "offline"}),
        ("choice", {"prompt": "continue", "options": ["yes", "no"], "default": "yes"}),
    )
    state = dict(context.domain_state)
    index = int(state.get("index") or 0)
    if context.observation is not None:
        index += 1
    state["index"] = index
    if index == len(commands):
        return EntryDecision.done({"message": "matrix complete"}, domain_state=state)
    kind, payload = commands[index]
    return EntryDecision.command_next(kind, payload, domain_state=state)


def test_restart_before_each_effect_and_after_each_receipt_is_idempotent(
    tmp_path: Path,
) -> None:
    registry = EntryRegistry()
    entry_id = "restart_matrix"
    registry.register(entry_id, _command_matrix_handler)
    database = tmp_path / "restart.sqlite3"
    machine = OfflineVirtualMachine(positions_um={"Align_Y1": 10.0})
    first = StandardCleanroomHost(database, registry).run(
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "entry_input": {},
            "observation": None,
        }
    )
    session_id = first["session_id"]
    # Lose the first response before execution and recover it after restart.
    response = StandardCleanroomHost(database, registry).run(
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "session_id": session_id,
            "observation": None,
        }
    )
    assert response["attempt"] == 2
    kinds: list[str] = []
    while response["status"] == "command":
        kinds.append(response["command"]["kind"])
        receipt = machine.execute(response)
        next_response = StandardCleanroomHost(database, registry).run(receipt)
        if next_response["status"] != "command":
            terminal = StandardCleanroomHost(database, registry).run(receipt)
            assert terminal == next_response
            break
        # Lose the next response after the prior receipt was committed.  The
        # identical duplicate receipt must recover that already-pending action.
        response = StandardCleanroomHost(database, registry).run(receipt)
        assert response["attempt"] == 2
    assert kinds == [
        "snapshot_pose",
        "snapshot_settings",
        "move_stage",
        "set_optics",
        "capture_frame",
        "delay",
        "message",
        "choice",
    ]
    assert machine.positions_um["Align_Y1"] == 15.0
    connection = sqlite3.connect(database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 8
        assert connection.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 10
    finally:
        connection.close()


def _parameter(
    name: str,
    type_name: str,
    direction: str,
    *,
    string: str = "",
    numeric: str = "0.0",
    variable: str | None = None,
) -> dict[str, str]:
    value = {"Name": name, "Type": type_name, "Direction": direction}
    if variable is None:
        value.update(
            {
                "ValueType": "Constant",
                "StringValue": string,
                "NumericValue": numeric,
            }
        )
    else:
        value.update({"ValueType": "Variable", "VariableName": variable})
    return value


def test_adapter_relative_move_lost_receipt_recovers_to_endpoint_not_delta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    program_root = tmp_path / "programs"
    program_root.mkdir()
    program_id = "relative_probe"
    program = {
        "bytecode_schema_version": 1,
        "entry_id": program_id,
        "source_relative_path": "test-only",
        "source_sha256": "0" * 64,
        "statement_count": 5,
        "labels": {},
        "statements": [
            {
                "index": 0,
                "label": "",
                "name": "MoveStage",
                "library": "Stage",
                "parameters": [
                    _parameter("Stage", "String", "Input", string="Align_Y1"),
                    _parameter("Velocity [um/s]", "DBL", "Input", numeric="1000"),
                    _parameter("Distance [um]", "DBL", "Input", numeric="5"),
                    _parameter("Sync", "Enum Word", "Input", string="No sync"),
                    _parameter("rel/abs", "Enum Word", "Input", string="Relative"),
                ],
            },
            {
                "index": 1,
                "label": "",
                "name": "SEQ::SUB_SYS_AxisWaitFinishList",
                "library": "system..",
                "parameters": [
                    _parameter("AxisList [CSV Format]", "String", "Input", string="Align_Y1"),
                ],
            },
            {
                "index": 2,
                "label": "",
                "name": "ReturnNumParam",
                "library": "XSEQDefinition",
                "parameters": [
                    _parameter("Name", "String", "Input", string="ErrorType"),
                    _parameter("Value", "DBL", "Input", numeric="0"),
                ],
            },
            {
                "index": 3,
                "label": "",
                "name": "ReturnStrParam",
                "library": "XSEQDefinition",
                "parameters": [
                    _parameter("Name", "String", "Input", string="ErrorMessage"),
                    _parameter("Value", "String", "Input", string=""),
                ],
            },
            {
                "index": 4,
                "label": "",
                "name": "EndSeq",
                "library": "Standard",
                "parameters": [],
            },
        ],
    }
    source = ET.Element("Sequence")
    for statement in program["statements"]:
        node = ET.SubElement(source, "Statement", {"Name": statement["name"], "Library": statement["library"], "Label": statement["label"]})
        for parameter in statement["parameters"]:
            ET.SubElement(node, "Parameter", parameter)
    path = program_root / f"{program_id}.xseq"
    path.write_bytes(ET.tostring(source, encoding="utf-8", xml_declaration=True))
    monkeypatch.setattr(adapter, "_program_path", lambda _program_id: path)
    entry_id = "relative_adapter_test"
    registry = EntryRegistry()
    registry.register(
        entry_id,
        lambda context: adapter.advance(
            program_id,
            context.domain_state,
            context.entry_input,
            context.observation,
        ),
    )
    database = tmp_path / "adapter.sqlite3"
    machine = OfflineVirtualMachine(positions_um={"Align_Y1": 10.0})
    host = StandardCleanroomHost(database, registry)
    snapshot = host.run(
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "entry_input": {},
            "observation": None,
        }
    )
    assert snapshot["command"] == {
        "kind": "snapshot_pose",
        "payload": {"profile": "single_stage", "stage": "Align_Y1"},
    }
    relative = host.run(machine.execute(snapshot))
    assert relative["command"]["payload"]["mode"] == "Relative"
    assert relative["command"]["payload"]["target_um"] == 5.0
    lost_receipt = machine.execute(relative)
    assert machine.positions_um["Align_Y1"] == 15.0
    recovered = StandardCleanroomHost(database, registry).run(
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "session_id": relative["session_id"],
            "observation": None,
        }
    )
    assert recovered["action_id"] == relative["action_id"]
    assert recovered["command"]["payload"]["mode"] == "Absolute"
    assert recovered["command"]["payload"]["target_um"] == 15.0
    terminal = StandardCleanroomHost(database, registry).run(machine.execute(recovered))
    assert terminal["status"] == "done"
    assert machine.positions_um["Align_Y1"] == 15.0
    assert lost_receipt["observation"]["result"]["position_um"] == 15.0
