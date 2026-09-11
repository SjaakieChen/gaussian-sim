"""Failure receipts must describe which offline effects actually occurred."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python_env"))
from standard_cleanroom_protocol import normalize_command, normalize_observation, render_command
from standard_cleanroom_virtual_machine import OfflineVirtualMachine


def command_and_envelope(kind: str):
    payloads = {
        "move_stage": {"stage": "Align_Z1", "mode": "relative", "start_position_um": 10.0,
                       "delta_um": 2.5, "velocity_um_s": 1000.0, "wait_timeout_ms": 0},
        "set_optics": {"settings": {"Exposure": 555.0, "Illu_1": 0.5}, "settle_ms": 0},
        "capture_frame": {},
        "snapshot_pose": {"profile": "single_stage", "stage": "Align_Z1"},
    }
    semantic = normalize_command({"kind": kind, "payload": payloads[kind]})
    wire = render_command(session_id="fault-session", entry_id="fault-test", turn=0,
                          action_id="fault-action", command=semantic, attempt=1)
    return semantic, {"status": "command", "entry_id": "fault-test", "session_id": "fault-session",
                      "turn": 0, "action_id": "fault-action", "attempt": 1,
                      "command": {"kind": wire["kind"], "payload": wire["payload"]}}


def state(machine: OfflineVirtualMachine) -> dict:
    return copy.deepcopy({"positions": machine.positions_um, "settings": machine.settings,
                          "last_change": machine.last_change, "capture_count": machine.capture_count,
                          "effect_count": machine.effect_count_by_action})


@pytest.mark.parametrize("kind", ["move_stage", "set_optics", "capture_frame"])
@pytest.mark.parametrize("outcome,apply_effect,expected_effect", [
    ("succeeded", None, True), ("failed_before_effect", None, False),
    ("failed_after_effect", None, True), ("indeterminate", False, False),
    ("indeterminate", True, True),
])
def test_fault_outcome_controls_state_and_external_capture_hook(kind: str, outcome: str,
        apply_effect: bool | None, expected_effect: bool) -> None:
    hooks = []
    machine = OfflineVirtualMachine(positions_um={"Align_Z1": 10.0},
                                   capture_hook=lambda count, payload: hooks.append(count))
    before = state(machine)
    semantic, envelope = command_and_envelope(kind)
    receipt = machine.execute(envelope, outcome=outcome, apply_effect=apply_effect, error="injected")
    observed = normalize_observation(receipt["observation"], expected_command=semantic)
    assert observed["outcome"] == outcome
    assert machine.trace[-1]["effect_applied"] is expected_effect
    if not expected_effect:
        assert state(machine) == before
        assert hooks == []
        assert observed["result"] == {"recoverable": True}
    else:
        assert machine.effect_count_by_action == {"fault-action": 1}
        if kind == "move_stage":
            assert machine.positions_um["Align_Z1"] == 12.5
            assert observed["result"]["position_um"] == 12.5
        elif kind == "set_optics":
            assert machine.settings["Exposure"] == 555.0
            assert machine.settings["Illu_1"] == 0.5
            assert machine.last_change["Exposure"] == 1.0
        else:
            assert machine.capture_count == 1
            assert hooks == [1]


@pytest.mark.parametrize("kwargs", [
    {"outcome": "not-an-outcome"}, {"outcome": "indeterminate"},
    {"outcome": "indeterminate", "apply_effect": "false"},
    {"outcome": "failed_before_effect", "apply_effect": True},
    {"outcome": "failed_after_effect", "apply_effect": False},
    {"outcome": "succeeded", "apply_effect": False},
    {"outcome": "failed_before_effect", "recoverable": "false"},
])
def test_invalid_or_ambiguous_fault_configuration_fails_before_effect(kwargs: dict) -> None:
    machine = OfflineVirtualMachine(positions_um={"Align_Z1": 10.0})
    before = state(machine)
    _semantic, envelope = command_and_envelope("move_stage")
    with pytest.raises(ValueError):
        machine.execute(envelope, **kwargs)
    assert state(machine) == before
    assert machine.trace == []


def test_failed_read_has_no_fabricated_readback_and_preserves_unrecoverable_flag() -> None:
    machine = OfflineVirtualMachine(positions_um={"Align_Z1": 10.0})
    semantic, envelope = command_and_envelope("snapshot_pose")
    receipt = machine.execute(envelope, outcome="failed_before_effect", recoverable=False)
    observed = normalize_observation(receipt["observation"], expected_command=semantic)
    assert observed["result"] == {"recoverable": False}


def test_unsupported_command_or_bad_identity_cannot_mutate_state() -> None:
    machine = OfflineVirtualMachine(positions_um={"Align_Z1": 10.0})
    before = state(machine)
    _semantic, envelope = command_and_envelope("move_stage")
    invalid_command = copy.deepcopy(envelope)
    invalid_command["command"]["kind"] = "MoveStages"
    with pytest.raises(ValueError, match="unsupported virtual command"):
        machine.execute(invalid_command, outcome="failed_before_effect")
    envelope["turn"] = 0.5
    with pytest.raises(ValueError, match="turn must be an integer"):
        machine.execute(envelope)
    assert state(machine) == before
    assert machine.trace == []
