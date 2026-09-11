"""Test-only in-memory executor for host/receipt contracts, never TestMaster.

Recovered from Git 8928c2f, migrations/migration_v23/template yase cleanroom/
python_env/standard_cleanroom_virtual_machine.py (source SHA-256
e83ec2985d02e44e0839d053848a3814d65e2ce616edfc3d87c47fcb1dd8a11a).
The support copy reads today's canonical axis/velocity configuration and follows
the existing failure-receipt tests. It is not deployed to python_env and has no
visual scene, dynamics, calibration or hardware fidelity claim. Zero positions
and initial settings are deterministic test-fixture values only.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from typing import Any

from standard_cleanroom_kernel_config import (
    ALL_10_STAGES, KERNEL_NUMERIC_VALUES, OPTICAL_STAGES, STAGE_ALLOWLIST,
    STAGE_LIST_PROFILES, STAGE_RESULT_FIELDS,
)
from standard_cleanroom_protocol import COMMAND_KINDS, normalize_observation, validate_entry_id

JsonDict = dict[str, Any]

SETTING_WIRE_FIELDS = {
    "Exposure": ("set_exposure", "exposure"),
    "Illu_Coax": ("set_illu_coax", "illu_coax"),
    "Illu_1": ("set_illu_1", "illu_1"),
    "Illu_2": ("set_illu_2", "illu_2"),
}
SETTING_RESULT_FIELDS = {
    "Exposure": ("camera_exposure", "camera_exposure_last_change_time"),
    "Illu_Coax": ("illu_coax", "illu_coax_last_change_time"),
    "Illu_1": ("illu_1", "illu_1_last_change_time"),
    "Illu_2": ("illu_2", "illu_2_last_change_time"),
}


class OfflineVirtualMachine:
    """Deterministic in-memory implementation of the eight wire commands."""

    def __init__(
        self,
        *,
        positions_um: Mapping[str, float] | None = None,
        user_offsets: Mapping[str, float] | None = None,
        settings: Mapping[str, float] | None = None,
        fiducialed: bool = True,
        choice_index: int = 1,
        capture_hook: Callable[[int, JsonDict], None] | None = None,
    ) -> None:
        self.positions_um = {
            stage: float(dict(positions_um or {}).get(stage, 0.0))
            for stage in STAGE_ALLOWLIST
        }
        self.user_offsets = {stage: float(dict(user_offsets or {}).get(stage, 0.0)) for stage in STAGE_ALLOWLIST}
        self.settings = {
            "Exposure": 500.0,
            "Illu_Coax": 0.0,
            "Illu_1": 0.0,
            "Illu_2": 0.0,
            **{key: float(value) for key, value in dict(settings or {}).items()},
        }
        self.last_change = {key: 0.0 for key in SETTING_WIRE_FIELDS}
        self.velocities = dict(KERNEL_NUMERIC_VALUES)
        self.fiducialed = bool(fiducialed)
        self.choice_index = int(choice_index)
        self.capture_hook = capture_hook
        self.capture_count = 0
        self.effect_count_by_action: dict[str, int] = {}
        self.trace: list[JsonDict] = []

    def execute(
        self,
        envelope: Mapping[str, Any],
        *,
        outcome: str = "succeeded",
        error: str = "",
        apply_effect: bool | None = None,
        recoverable: bool = True,
    ) -> JsonDict:
        response = copy.deepcopy(dict(envelope))
        if response.get("status") != "command":
            raise ValueError("only command envelopes can be executed")
        command = dict(response["command"])
        payload = dict(command.get("payload") or {})
        if command["kind"] not in COMMAND_KINDS:
            raise ValueError(f"unsupported virtual command {command['kind']!r}")
        entry_id = validate_entry_id(response["entry_id"])
        observation = normalize_observation({
            "session_id": response["session_id"], "turn": response["turn"],
            "action_id": response["action_id"], "attempt": response.get("attempt", 1),
            "outcome": outcome, "result": {}, "error": error,
        })
        if type(recoverable) is not bool:
            raise ValueError("recoverable must be a boolean")
        if apply_effect is not None and type(apply_effect) is not bool:
            raise ValueError("apply_effect must be a boolean or None")
        if outcome == "indeterminate":
            if apply_effect is None:
                raise ValueError("indeterminate test injection requires explicit apply_effect")
            effect_applied = apply_effect
        else:
            effect_applied = outcome != "failed_before_effect"
            if apply_effect is not None and apply_effect != effect_applied:
                raise ValueError("apply_effect conflicts with the outcome")
        action_id = observation["action_id"]
        result = (self._apply(str(command["kind"]), payload, action_id)
                  if effect_applied else {"recoverable": recoverable})
        observation["result"] = result
        self.trace.append(
            {
                "action_id": action_id,
                "attempt": int(response.get("attempt") or 0),
                "kind": command["kind"],
                "payload": payload,
                "outcome": outcome,
                "effect_applied": effect_applied,
                "result": copy.deepcopy(result),
            }
        )
        return {
            "schema_version": 1,
            "entry_id": entry_id,
            "observation": observation,
        }

    def _effect(self, action_id: str) -> None:
        self.effect_count_by_action[action_id] = (
            self.effect_count_by_action.get(action_id, 0) + 1
        )

    def _apply(self, kind: str, payload: JsonDict, action_id: str) -> JsonDict:
        if kind == "snapshot_pose":
            profile = str(payload.get("profile") or "")
            if profile in {"fiducial_status", "axis_fiducial_status"}:
                return {"fiducialed": self.fiducialed}
            if profile == "kernel_numeric":
                return {"value": self.velocities[str(payload["variable"])]}
            if profile == "single_stage":
                return {"position_um": self.positions_um[str(payload["stage"])]}
            if profile == "single_stage_offset":
                return {"position_um": self.user_offsets[str(payload["stage"])]}
            if profile == "stage_list":
                stages = STAGE_LIST_PROFILES[str(payload["stages"])]
                return {
                    STAGE_RESULT_FIELDS[stage]: self.positions_um[stage]
                    for stage in stages
                }
        if kind == "snapshot_settings":
            return self._settings_result()
        if kind == "move_stage":
            stage = str(payload["stage"])
            target = float(payload["target_um"])
            if str(payload["mode"]) == "Relative":
                self.positions_um[stage] += target
            else:
                self.positions_um[stage] = target
            self._effect(action_id)
            return {
                "position_um": self.positions_um[stage],
                "velocity_um_s": float(payload["velocity_um_s"]),
                "wait_timeout_ms": int(payload["wait_timeout_ms"]),
            }
        if kind == "set_optics":
            for line, (flag, value) in SETTING_WIRE_FIELDS.items():
                if bool(payload[flag]):
                    self.settings[line] = float(payload[value])
                    self.last_change[line] += 1.0
            self._effect(action_id)
            return self._settings_result()
        if kind == "capture_frame":
            bracket_pose = bool(payload.get("bracket_pose", False))
            pose_profile = str(payload.get("pose_stages") or "none")
            settings_profile = str(payload.get("setting_lines") or "none")
            if bracket_pose:
                if pose_profile not in {"all_10", "optical_4"}:
                    raise ValueError("composite capture requires a fixed pose profile")
                if settings_profile != "fixed_4":
                    raise ValueError(
                        "composite capture requires the fixed settings profile"
                    )
                settings = {
                    "cam_12_ExpTime": self.settings["Exposure"],
                    "Illu_Coax": self.settings["Illu_Coax"],
                    "Illu_1": self.settings["Illu_1"],
                    "Illu_2": self.settings["Illu_2"],
                }
                last_change_times = {
                    "cam_12_ExpTime": self.last_change["Exposure"],
                    "Illu_Coax": self.last_change["Illu_Coax"],
                    "Illu_1": self.last_change["Illu_1"],
                    "Illu_2": self.last_change["Illu_2"],
                }
            elif pose_profile != "none" or settings_profile != "none":
                raise ValueError(
                    "plain capture must not request pose or settings profiles"
                )
            self.capture_count += 1
            self._effect(action_id)
            if self.capture_hook is not None:
                self.capture_hook(self.capture_count, payload)
            result = {
                "camera": "CAM_12",
                "filename": "python_vision_input.bmp",
                "image_path": "python_vision_input.bmp",
                "image_ref": "python_vision_input.bmp",
            }
            if bracket_pose:
                stages = (
                    ALL_10_STAGES
                    if pose_profile == "all_10"
                    else OPTICAL_STAGES
                )
                result.update(
                    {
                        "settings": settings,
                        "last_change_times": last_change_times,
                        "after_pose": {
                            stage: self.positions_um[stage] for stage in stages
                        },
                    }
                )
            return result
        if kind == "delay":
            return {"milliseconds": int(payload["milliseconds"])}
        if kind == "message":
            return {}
        if kind == "choice":
            return {"selected_index": self.choice_index}
        raise ValueError(f"unsupported virtual command {kind!r}")

    def _settings_result(self) -> JsonDict:
        result: JsonDict = {}
        for line, (value_key, changed_key) in SETTING_RESULT_FIELDS.items():
            result[value_key] = self.settings[line]
            result[changed_key] = self.last_change[line]
        return result


def run_to_terminal(
    host: Any,
    entry_id: str,
    machine: OfflineVirtualMachine,
    *,
    entry_input: Mapping[str, Any] | None = None,
    maximum_commands: int = 10_000,
) -> JsonDict:
    request: JsonDict = {
        "schema_version": 1,
        "entry_id": entry_id,
        "entry_input": dict(entry_input or {}),
        "observation": None,
    }
    for _ in range(maximum_commands + 1):
        response = host.run(request)
        if response.get("status") != "command":
            return response
        request = machine.execute(response)
    raise RuntimeError(f"{entry_id} exceeded the offline command ceiling")


__all__ = ["OfflineVirtualMachine", "run_to_terminal"]
