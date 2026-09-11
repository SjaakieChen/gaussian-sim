"""Offline checks for the fixed one-frame composite capture contract."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

STANDARD_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

from standard_cleanroom_protocol import (
    ANALOG_ALLOWLIST,
    STAGE_LIST_PROFILES,
    normalize_command,
    render_command,
)
from standard_cleanroom_virtual_machine import (
    OPTICAL_STAGES,
    STAGE_RESULT_FIELDS,
    OfflineVirtualMachine,
)


def envelope(action_id: str, payload: dict[str, object]) -> dict[str, object]:
    return {
        "status": "command",
        "entry_id": "composite_capture_test",
        "session_id": "session-1",
        "turn": 0,
        "action_id": action_id,
        "attempt": 1,
        "command": {"kind": "capture_frame", "payload": payload},
    }


def composite_payload(pose_profile: str) -> dict[str, object]:
    return {
        "camera": "CAM_12",
        "filename": "python_vision_input.bmp",
        "capture_id": "optical_sample",
        "bracket_pose": True,
        "pose_stages": pose_profile,
        "setting_lines": "fixed_4",
    }


def test_protocol_persists_fixed_lists_and_renders_closed_wire_tokens() -> None:
    command = normalize_command(
        {
            "kind": "capture_frame",
            "payload": {
                "camera": "CAM_12",
                "filename": "python_vision_input.bmp",
                "capture_id": "optical_sample",
                "bracket_pose": True,
                "pose_stages": list(STAGE_LIST_PROFILES["all_10"]),
                "setting_lines": list(ANALOG_ALLOWLIST),
            },
        }
    )
    assert command.payload["pose_stages"] == list(STAGE_LIST_PROFILES["all_10"])
    assert command.payload["setting_lines"] == list(ANALOG_ALLOWLIST)

    rendered = render_command(
        session_id="session-1",
        entry_id="entry-1",
        turn=0,
        action_id="action-1",
        command=command,
        attempt=1,
    )
    assert rendered["payload"] == composite_payload("all_10")


def test_composite_capture_reads_settings_before_grab_and_pose_after() -> None:
    machine = OfflineVirtualMachine(
        positions_um={
            stage: float(index) for index, stage in enumerate(STAGE_RESULT_FIELDS)
        },
        settings={"Exposure": 500.0, "Illu_Coax": 0.1, "Illu_1": 0.2, "Illu_2": 0.3},
    )

    def mutate_at_grab(_count: int, _payload: dict) -> None:
        machine.settings["Exposure"] = 999.0
        machine.positions_um["Camera_X"] = 123.0

    machine.capture_hook = mutate_at_grab
    receipt = machine.execute(envelope("capture-all", composite_payload("all_10")))
    result = receipt["observation"]["result"]

    assert result["settings"] == {
        "cam_12_ExpTime": 500.0,
        "Illu_Coax": 0.1,
        "Illu_1": 0.2,
        "Illu_2": 0.3,
    }
    assert result["last_change_times"] == {
        "cam_12_ExpTime": 0.0,
        "Illu_Coax": 0.0,
        "Illu_1": 0.0,
        "Illu_2": 0.0,
    }
    assert tuple(result["after_pose"]) == STAGE_LIST_PROFILES["all_10"]
    assert result["after_pose"]["Camera_X"] == 123.0
    assert result["image_ref"] == "python_vision_input.bmp"
    assert machine.capture_count == 1
    assert machine.effect_count_by_action == {"capture-all": 1}


def test_composite_capture_supports_only_the_fixed_optical_pose_subset() -> None:
    machine = OfflineVirtualMachine()
    receipt = machine.execute(
        envelope("capture-optical", composite_payload("optical_4"))
    )
    result = receipt["observation"]["result"]
    assert tuple(result["after_pose"]) == OPTICAL_STAGES

    with pytest.raises(ValueError, match="fixed pose profile"):
        machine.execute(envelope("capture-invalid", composite_payload("Camera_X")))
