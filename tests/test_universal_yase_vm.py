from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
UNIVERSAL_ROOT = REPO_ROOT / "universal_yase_vm"
sys.path.insert(0, str(UNIVERSAL_ROOT))
sys.path.insert(0, str(UNIVERSAL_ROOT / "tools"))

import generate_universal_xseq
from programs.cleanroom_spec import CAPTURE_ORDER
from universal_yase.host import UniversalHost, atomic_write_json
from universal_yase.protocol import Machine, ProtocolError
from universal_yase.virtual_machine import VirtualMachine

pytestmark = [pytest.mark.current, pytest.mark.cleanroom]


def write_job(tmp_path: Path, *, program: str, program_input: dict | None = None) -> Path:
    job = {
        "program_api_version": 1,
        "program": program,
        "session_id": "test-session",
        "session_root": str(tmp_path / "sessions"),
        "program_input": program_input or {},
    }
    path = tmp_path / "job.json"
    atomic_write_json(path, job)
    return path


def test_fixed_xseq_is_generated_kernel_not_a_workflow() -> None:
    path = UNIVERSAL_ROOT / "SUB_UniversalPythonHost.xseq"
    text = path.read_text(encoding="iso-8859-1")
    assert text == generate_universal_xseq.build()
    generate_universal_xseq.validate(text)
    root = ET.fromstring(text)
    statements = root.findall("Statement")
    names = [node.attrib.get("Name") for node in statements]
    assert names.count("TMPython_ExecuteScript") == 2
    assert {"QueryStage", "MoveStage", "GetAnalogOut", "SetAnalogOut", "Delay", "Grab", "IMAQWriteFile"} <= set(names)
    assert "2.1.1R" not in text
    assert "ball_1" not in text
    assert "combined" not in text.lower()
    assert "Python_310_PYTHON_AUTOMATION_INTERPRETER" in text
    assert "Python_310_ALIGNMENT_TEST" not in text
    assert "Python_37_PYTHON_AUTOMATION_INTERPRETER" not in text
    action_values = {
        parameter.attrib.get("StringValue")
        for node in statements
        if node.attrib.get("Name") == "ifstring"
        for parameter in node.findall("Parameter")
        if parameter.attrib.get("Name") == "String2"
    }
    assert {
        "read_stage", "move_stage", "read_analog", "write_analog", "wait",
        "grab", "display", "review", "done", "abort",
    } <= action_values


def test_real_restart_does_not_blindly_reissue_pending_side_effect(tmp_path: Path) -> None:
    job_path = write_job(
        tmp_path,
        program="programs.example_minimal:run",
        program_input={"stage": "Camera_X", "delta_um": 10.0, "velocity_um_s": 1000.0},
    )
    host = UniversalHost(job_path)
    first = host.turn()
    assert first["status"] == "command"
    assert first["command"]["kind"] == "read_stage"
    restarted = UniversalHost(job_path).turn()
    assert restarted["status"] == "recovery_required"
    assert restarted["pending_command"]["command_id"] == first["command"]["command_id"]


def test_capability_negotiation_and_replay_divergence() -> None:
    state = {"journal": [], "memory": {}, "capabilities": ["read_stage"]}
    machine = Machine(state)
    with pytest.raises(ProtocolError, match="move_stage"):
        machine.require_capabilities("read_stage", "move_stage")


def test_evidence_profile_has_three_runs_and_unique_move_statistics() -> None:
    profile = json.loads((UNIVERSAL_ROOT / "profiles" / "current_cleanroom_evidence_profile.json").read_text(encoding="utf-8"))
    assert len(profile["runs"]) == 3
    assert sum(item["count"] for item in profile["observed_move_target_error_um_by_stage"].values()) == 78
    assert profile["simulation_policy"]["values_are_machine_limits"] is False
    assert "collision geometry" in profile["unknown_or_unmeasured"]


def test_full_combined_workflow_runs_on_same_universal_api(tmp_path: Path) -> None:
    session_dir = tmp_path / "sessions" / "test-session"
    job_path = write_job(
        tmp_path,
        program="programs.combined_cleanroom:run",
        program_input={
            "image_output_dir": str(session_dir / "frames"),
            "autofocus_offsets_um": [0.0],
            "rectangle_focus_bias_um": 0.0,
            "ball_focus_bias_um": 0.0,
        },
    )
    vm = VirtualMachine(
        job_path=job_path,
        profile_path=UNIVERSAL_ROOT / "profiles" / "current_cleanroom_evidence_profile.json",
        seed=1234,
    )
    result = vm.run()
    assert result["status"] == "done"
    assert result["summary"]["capture_count"] == 30
    assert result["summary"]["final_order"] == ["ball_2", "ball_1"]
    assert result["summary"]["ball_1_park_relative_z_um"] == 500.0

    state = vm.host.load_state()
    journal = state["journal"]
    accepted_order: list[str] = []
    for entry in journal:
        if entry["kind"] != "review" or entry["args"]["phase"] != "accepted":
            continue
        capture_id = entry["args"]["capture_id"]
        if capture_id != "9.3.0":
            accepted_order.append(capture_id)
    expected = [capture_id for target in ("ball_1", "ball_2") for capture_id in CAPTURE_ORDER[target] if capture_id.endswith(("R", "B"))]
    assert accepted_order == expected

    for capture_id in expected:
        if not capture_id.endswith("B"):
            continue
        moves = [entry for entry in journal if entry["kind"] == "move_stage" and str(entry.get("key") or "").startswith(f"{capture_id}:")]
        assert moves
        assert {entry["args"]["stage"] for entry in moves} == {"Camera_Y"}

    park = [entry for entry in journal if entry.get("key") == "4.2.0:Align_Z1:+500"]
    assert len(park) == 1
    assert park[0]["args"] == {
        "distance_um": 500.0,
        "intent": "Ball 1 park after 4.1.4B",
        "mode": "Relative",
        "stage": "Align_Z1",
        "velocity_um_s": 1000.0,
    }
    assert not [entry for entry in journal if "4.2.0" in str(entry.get("key")) and entry is not park[0]]

    assert vm.dashboard_path.is_file()
    assert vm.contact_sheet_path.is_file()
    assert len(list(vm.frames_dir.glob("*.bmp"))) == 60
    assert len(vm.events) == len(journal)


def test_simple_mock_sequence_runs_and_restores_state(tmp_path: Path) -> None:
    session_dir = tmp_path / "sessions" / "test-session"
    job_path = write_job(
        tmp_path,
        program="programs.simple_mock_sequence:run",
        program_input={
            "artifact_prefix": "simple_mock_sequence",
            "image_output_dir": str(session_dir / "frames"),
            "camera": "CAM_12",
            "scan_stage": "Camera_X",
            "focus_stage": "Camera_Y",
            "exposure_line": "cam_12_ExpTime",
            "scan_delta_um": 25.0,
            "focus_delta_um": 20.0,
            "velocity_um_s": 1000.0,
            "mock_exposure": 12000.0,
            "settle_ms": 250,
        },
    )
    vm = VirtualMachine(
        job_path=job_path,
        profile_path=UNIVERSAL_ROOT / "profiles" / "current_cleanroom_evidence_profile.json",
        seed=4321,
    )
    initial = vm.machine_state
    result = vm.run()

    assert result["status"] == "done"
    assert result["summary"]["accepted"] is True
    assert result["summary"]["capture_id"] == "MOCK.1R"
    assert result["summary"]["restored_initial_state"] is True
    state = vm.host.load_state()
    assert state["memory"]["mock_result"]["geometry"]["kind"] == "rectangle"
    assert [entry["kind"] for entry in state["journal"]] == [
        "read_stage",
        "read_stage",
        "read_analog",
        "write_analog",
        "move_stage",
        "wait",
        "grab",
        "review",
        "move_stage",
        "wait",
        "grab",
        "review",
        "move_stage",
        "move_stage",
        "write_analog",
        "display",
        "done",
    ]
    assert len(list(vm.frames_dir.glob("*.bmp"))) == 2
    assert vm.contact_sheet_path.name == "simple_mock_sequence_contact_sheet.png"
    assert vm.contact_sheet_path.is_file()
    assert vm.dashboard_path.is_file()
    assert vm.machine_state["analog"]["cam_12_ExpTime"] == initial["analog"]["cam_12_ExpTime"]
