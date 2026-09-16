"""Versioned protocol shared by the experimental cleanroom host and YASE.

The module deliberately describes *semantic* machine operations.  It never
imports a hardware driver and it has no generic "execute statement" escape
hatch.  The universal YASE wrapper remains the sole owner of TestMaster
statements, stage references, camera references, and analogue outputs.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

PROTOCOL_NAME = "standard-cleanroom"
PROTOCOL_SCHEMA = 1
HOST_STATUSES = frozenset({"command", "done", "cancelled", "error"})
OBSERVATION_OUTCOMES = frozenset(
    {"succeeded", "failed_before_effect", "failed_after_effect", "indeterminate"}
)

# Shared kernel-owned configuration is also used by the generator and offline VM.
from standard_cleanroom_kernel_config import (
    STAGE_ALLOWLIST, STAGE_LIST_PROFILES, STAGE_RESULT_FIELDS, STAGE_UNITS,
    KERNEL_NUMERIC_NAMES, ALL_10_STAGES,
)
ANALOG_ALLOWLIST = ("cam_12_ExpTime", "Illu_Coax", "Illu_1", "Illu_2")
CAMERA_ALLOWLIST = ("CAM_12",)
FIXED_CAPTURE_FILENAME = "python_vision_input.bmp"

COMMAND_KINDS = frozenset(
    {
        "snapshot_pose",
        "snapshot_settings",
        "move_stage",
        "set_optics",
        "capture_frame",
        "delay",
        "message",
        "choice",
    }
)

SNAPSHOT_POSE_PROFILES = frozenset(
    {"fiducial_status", "axis_fiducial_status", "kernel_numeric", "single_stage", "single_stage_offset", "stage_list"}
)
SNAPSHOT_SETTINGS_PROFILES = frozenset({"single", "bundle"})
ANALOG_RESULT_FIELDS = {
    "cam_12_ExpTime": ("camera_exposure", "camera_exposure_last_change_time"),
    "Illu_Coax": ("illu_coax", "illu_coax_last_change_time"),
    "Illu_1": ("illu_1", "illu_1_last_change_time"),
    "Illu_2": ("illu_2", "illu_2_last_change_time"),
}


class ProtocolError(ValueError):
    """Raised when data does not conform to protocol schema 1."""


class ReceiptConflict(ProtocolError):
    """Raised when an action/attempt receives two different observations."""


def canonical_json(value: Any) -> str:
    """Return the one serialization used for hashes and equality checks."""

    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"value is not canonical JSON: {exc}") from exc


def json_copy(value: Any) -> Any:
    return json.loads(canonical_json(value))


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ProtocolError(f"{name} must be an object")
    return json_copy(dict(value))


def _text(value: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ProtocolError(f"{name} must be a string")
    result = value.strip()
    if not allow_empty and not result:
        raise ProtocolError(f"{name} is required")
    if "\x00" in result:
        raise ProtocolError(f"{name} must not contain NUL")
    return result


def _identifier(value: Any, name: str) -> str:
    result = _text(value, name)
    if len(result) > 160 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", result):
        raise ProtocolError(
            f"{name} must contain only letters, digits, dot, underscore, colon, or hyphen"
        )
    return result


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ProtocolError(f"{name} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ProtocolError(f"{name} must be a finite number") from exc
    if not math.isfinite(result):
        raise ProtocolError(f"{name} must be a finite number")
    return result


def _integer(value: Any, name: str, *, allow_zero: bool = False, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(f"{name} must be an integer")
    if value < 0 or (not allow_zero and value == 0):
        comparator = "non-negative" if allow_zero else "positive"
        raise ProtocolError(f"{name} must be {comparator}")
    if maximum is not None and value > maximum:
        raise ProtocolError(f"{name} exceeds the YASE U32 maximum {maximum}")
    return value


def _boolean(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ProtocolError(f"{name} must be a boolean")
    return value


def _string_list(value: Any, name: str, allowlist: tuple[str, ...]) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ProtocolError(f"{name} must be a non-empty array")
    result = [_text(item, f"{name} item") for item in value]
    if len(result) != len(set(result)):
        raise ProtocolError(f"{name} must not contain duplicates")
    unsupported = [item for item in result if item not in allowlist]
    if unsupported:
        raise ProtocolError(f"{name} contains unsupported names: {unsupported}")
    return result


def _only(payload: Mapping[str, Any], allowed: set[str], name: str) -> None:
    unexpected = sorted(set(payload) - allowed)
    if unexpected:
        raise ProtocolError(f"{name} has unsupported fields: {unexpected}")


def _metadata(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(payload.get("metadata", {}), "metadata")


@dataclass(frozen=True)
class SemanticCommand:
    """A validated, JSON-safe command before session identifiers are attached."""

    kind: str
    payload: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "payload": json_copy(self.payload)}


def normalize_command(value: SemanticCommand | Mapping[str, Any]) -> SemanticCommand:
    if isinstance(value, SemanticCommand):
        kind = value.kind
        payload = value.payload
    else:
        raw = _mapping(value, "command")
        _only(raw, {"kind", "payload", "args"}, "command")
        kind = raw.get("kind")
        # ``args`` is accepted as a source-level convenience.  The wire form
        # is always ``payload``.
        if "payload" in raw and "args" in raw:
            raise ProtocolError("command must use payload or args, not both")
        payload = raw.get("payload", raw.get("args"))
    kind_text = _text(kind, "command.kind")
    if kind_text not in COMMAND_KINDS:
        raise ProtocolError(f"unsupported command kind {kind_text!r}")
    clean_payload = _mapping(payload, "command.payload")
    validator = _COMMAND_VALIDATORS[kind_text]
    return SemanticCommand(kind_text, validator(clean_payload))


def _validate_snapshot_pose(payload: dict[str, Any]) -> dict[str, Any]:
    _only(
        payload,
        {"profile", "stages", "stage", "variable", "name", "label", "metadata"},
        "snapshot_pose payload",
    )
    profile = _text(payload.get("profile", "stage_list"), "snapshot_pose.profile")
    # Keep existing developer programs valid while emitting only the new,
    # kernel-owned wire profile. This alias never reads a machine variable.
    if profile == "system_numeric":
        profile = "kernel_numeric"
    if profile not in SNAPSHOT_POSE_PROFILES:
        raise ProtocolError(f"unsupported snapshot_pose profile {profile!r}")
    result: dict[str, Any] = {"profile": profile, "metadata": _metadata(payload)}
    if "label" in payload:
        result["label"] = _text(payload["label"], "snapshot_pose.label")
    if profile in {"single_stage", "single_stage_offset", "axis_fiducial_status"}:
        stage = _text(payload.get("stage"), "snapshot_pose.stage")
        if stage not in STAGE_ALLOWLIST:
            raise ProtocolError(f"unsupported stage {stage!r}")
        result["stage"] = stage
    elif profile == "stage_list":
        stages = payload.get("stages")
        if isinstance(stages, str):
            token = _text(stages, "snapshot_pose.stages")
            if token not in STAGE_LIST_PROFILES:
                raise ProtocolError(
                    f"unsupported snapshot_pose stage-list profile {token!r}"
                )
        else:
            explicit = tuple(
                _string_list(stages, "snapshot_pose.stages", STAGE_ALLOWLIST)
            )
            matches = [
                name
                for name, members in STAGE_LIST_PROFILES.items()
                if members == explicit
            ]
            if not matches:
                raise ProtocolError(
                    "snapshot_pose stage_list must use a configured ordered stage set"
                )
            token = matches[0]
        result["stages"] = token
    elif profile == "kernel_numeric":
        # A fixed kernel constant branch; unknown names are rejected here and
        # independently by the generated YASE wrapper.
        result["variable"] = _identifier(
            payload.get("variable", payload.get("name")), "snapshot_pose.variable"
        )
        if result["variable"] not in KERNEL_NUMERIC_NAMES:
            raise ProtocolError(
                f"unsupported kernel numeric setting {result['variable']!r}"
            )
    return result


def _validate_snapshot_settings(payload: dict[str, Any]) -> dict[str, Any]:
    _only(
        payload,
        {"profile", "lines", "line", "label", "metadata"},
        "snapshot_settings payload",
    )
    profile = _text(payload.get("profile", "bundle"), "snapshot_settings.profile")
    if profile not in SNAPSHOT_SETTINGS_PROFILES:
        raise ProtocolError(f"unsupported snapshot_settings profile {profile!r}")
    result: dict[str, Any] = {"profile": profile, "metadata": _metadata(payload)}
    if "label" in payload:
        result["label"] = _text(payload["label"], "snapshot_settings.label")
    if profile == "single":
        line = _text(payload.get("line"), "snapshot_settings.line")
        if line not in ANALOG_ALLOWLIST:
            raise ProtocolError(f"unsupported analogue line {line!r}")
        result["line"] = line
    else:
        lines = payload.get("lines", list(ANALOG_ALLOWLIST))
        normalized_lines = _string_list(
            lines, "snapshot_settings.lines", ANALOG_ALLOWLIST
        )
        if tuple(normalized_lines) != ANALOG_ALLOWLIST:
            raise ProtocolError(
                "snapshot_settings bundle must use the ordered four-line bundle"
            )
        result["lines"] = normalized_lines
    return result


def _validate_move_stage(payload: dict[str, Any]) -> dict[str, Any]:
    _only(
        payload,
        {
            "stage",
            "mode",
            "distance_um",
            "delta_um",
            "start_position_um",
            "target_position_um",
            "target_um",
            "start_um",
            "velocity_um_s",
            "requested_velocity_um_s",
            "wait_timeout_ms",
            "intent",
            "metadata",
        },
        "move_stage payload",
    )
    stage = _text(payload.get("stage"), "move_stage.stage")
    if stage not in STAGE_ALLOWLIST:
        raise ProtocolError(f"unsupported stage {stage!r}")
    mode = _text(payload.get("mode"), "move_stage.mode").lower()
    if mode not in {"absolute", "relative"}:
        raise ProtocolError("move_stage.mode must be absolute or relative")
    velocity = _finite(
        payload.get("velocity_um_s", payload.get("requested_velocity_um_s")),
        "move_stage.velocity_um_s",
    )
    if velocity <= 0:
        raise ProtocolError("move_stage.velocity_um_s must be positive")
    # Zero is the honest sentinel for the commissioned system axis-wait
    # subsequence: its configured timeout is not exposed by the active entry
    # ABI, and the experimental wrapper must not invent or add another one.
    timeout = _integer(
        payload.get("wait_timeout_ms"),
        "move_stage.wait_timeout_ms",
        allow_zero=True,
    )
    result: dict[str, Any] = {
        "stage": stage,
        "mode": mode,
        "velocity_um_s": velocity,
        "wait_timeout_ms": timeout,
        "intent": str(payload.get("intent") or ""),
        "metadata": _metadata(payload),
    }
    if mode == "relative":
        start = _finite(
            payload.get("start_position_um", payload.get("start_um")),
            "move_stage.start_position_um",
        )
        delta_source = payload.get(
            "delta_um", payload.get("target_um", payload.get("distance_um"))
        )
        delta = _finite(delta_source, "move_stage.delta_um")
        target = _finite(start + delta, "move_stage computed target_position_um")
        if "target_position_um" in payload:
            supplied = _finite(
                payload["target_position_um"], "move_stage.target_position_um"
            )
            if supplied != target:
                raise ProtocolError(
                    "relative move target_position_um must equal start_position_um + delta_um"
                )
        result.update(
            {
                "distance_um": delta,
                "delta_um": delta,
                "start_position_um": start,
                "target_position_um": target,
            }
        )
    else:
        target_source = payload.get(
            "target_position_um", payload.get("target_um", payload.get("distance_um"))
        )
        target = _finite(target_source, "move_stage.target_position_um")
        result.update({"distance_um": target, "target_position_um": target})
    return result


def _validate_set_optics(payload: dict[str, Any]) -> dict[str, Any]:
    wire_fields = {
        "set_exposure",
        "exposure",
        "set_illu_coax",
        "illu_coax",
        "set_illu_1",
        "illu_1",
        "set_illu_2",
        "illu_2",
        "write_exposure",
        "write_illu_coax",
        "write_illu_1",
        "write_illu_2",
    }
    _only(
        payload,
        {"settings", "settle_ms", "readback", "metadata"} | wire_fields,
        "set_optics payload",
    )
    if "settings" in payload:
        settings = _mapping(payload.get("settings"), "set_optics.settings")
        if "Exposure" in settings:
            if "cam_12_ExpTime" in settings:
                raise ProtocolError("set_optics.settings contains two exposure aliases")
            settings["cam_12_ExpTime"] = settings.pop("Exposure")
    else:
        settings = {}
        pairs = (
            ("set_exposure", "write_exposure", "exposure", "cam_12_ExpTime"),
            ("set_illu_coax", "write_illu_coax", "illu_coax", "Illu_Coax"),
            ("set_illu_1", "write_illu_1", "illu_1", "Illu_1"),
            ("set_illu_2", "write_illu_2", "illu_2", "Illu_2"),
        )
        for enabled_name, alias_name, value_name, line_name in pairs:
            enabled = _boolean(
                payload.get(enabled_name, payload.get(alias_name, False)), enabled_name
            )
            if enabled:
                settings[line_name] = _finite(payload.get(value_name), value_name)
    if not settings:
        raise ProtocolError("set_optics.settings must not be empty")
    unsupported = sorted(set(settings) - set(ANALOG_ALLOWLIST))
    if unsupported:
        raise ProtocolError(f"unsupported analogue settings: {unsupported}")
    ordered = {
        name: _finite(settings[name], f"set_optics.settings.{name}")
        for name in ANALOG_ALLOWLIST
        if name in settings
    }
    return {
        "settings": ordered,
        "settle_ms": _integer(
            payload.get("settle_ms", 0), "set_optics.settle_ms", allow_zero=True,
            maximum=2**32 - 1,
        ),
        "readback": _boolean(payload.get("readback", True), "set_optics.readback"),
        "metadata": _metadata(payload),
    }


def _validate_capture_frame(payload: dict[str, Any]) -> dict[str, Any]:
    _only(
        payload,
        {
            "camera",
            "filename",
            "capture_id",
            "pose_stages",
            "setting_lines",
            "bracket_pose",
            "metadata",
        },
        "capture_frame payload",
    )
    camera = _text(payload.get("camera", "CAM_12"), "capture_frame.camera")
    if camera not in CAMERA_ALLOWLIST:
        raise ProtocolError(f"unsupported camera {camera!r}")
    filename = _text(
        payload.get("filename", FIXED_CAPTURE_FILENAME), "capture_frame.filename"
    )
    if filename != FIXED_CAPTURE_FILENAME:
        raise ProtocolError(
            f"capture_frame.filename must be the fixed relative path {FIXED_CAPTURE_FILENAME!r}"
        )
    result: dict[str, Any] = {
        "camera": camera,
        "filename": filename,
        "capture_id": _identifier(
            payload.get("capture_id", "capture"), "capture_frame.capture_id"
        ),
        "bracket_pose": _boolean(
            payload.get("bracket_pose", False), "capture_frame.bracket_pose"
        ),
        "metadata": _metadata(payload),
    }
    pose_stages = payload.get("pose_stages", [])
    setting_lines = payload.get("setting_lines", [])
    if pose_stages:
        normalized_pose = tuple(
            _string_list(pose_stages, "capture_frame.pose_stages", STAGE_ALLOWLIST)
        )
        if normalized_pose not in (STAGE_LIST_PROFILES["all_10"], STAGE_LIST_PROFILES["optical_4"]):
            raise ProtocolError(
                "capture_frame.pose_stages must be the ordered all_10 or optical_4 set"
            )
        result["pose_stages"] = list(normalized_pose)
    else:
        result["pose_stages"] = []
    if setting_lines:
        normalized_settings = _string_list(
            setting_lines, "capture_frame.setting_lines", ANALOG_ALLOWLIST
        )
        if tuple(normalized_settings) != ANALOG_ALLOWLIST:
            raise ProtocolError(
                "capture_frame.setting_lines must be the ordered fixed four-line bundle"
            )
        result["setting_lines"] = normalized_settings
    else:
        result["setting_lines"] = []
    if result["bracket_pose"]:
        if not result["pose_stages"] or not result["setting_lines"]:
            raise ProtocolError(
                "bracketed capture requires fixed pose_stages and setting_lines bundles"
            )
    elif result["pose_stages"] or result["setting_lines"]:
        raise ProtocolError(
            "plain capture must not request composite pose or setting readbacks"
        )
    return result


def _validate_delay(payload: dict[str, Any]) -> dict[str, Any]:
    _only(payload, {"milliseconds", "reason", "metadata"}, "delay payload")
    return {
        "milliseconds": _integer(
            payload.get("milliseconds"), "delay.milliseconds", allow_zero=True,
            maximum=2**32 - 1,
        ),
        "reason": str(payload.get("reason") or ""),
        "metadata": _metadata(payload),
    }


def _validate_message(payload: dict[str, Any]) -> dict[str, Any]:
    _only(payload, {"text", "level", "metadata"}, "message payload")
    level = _text(payload.get("level", "info"), "message.level").lower()
    if level not in {"info", "warning", "error"}:
        raise ProtocolError("message.level must be info, warning, or error")
    return {
        "text": _text(payload.get("text"), "message.text"),
        "level": level,
        "metadata": _metadata(payload),
    }


def _validate_choice(payload: dict[str, Any]) -> dict[str, Any]:
    _only(
        payload,
        {
            "prompt",
            "options",
            "default",
            "metadata",
            "text",
            "title",
            "option_1",
            "option_2",
        },
        "choice payload",
    )
    raw_options = payload.get("options")
    if raw_options is None and ("option_1" in payload or "option_2" in payload):
        raw_options = [payload.get("option_1"), payload.get("option_2")]
    if not isinstance(raw_options, list) or len(raw_options) < 2:
        raise ProtocolError("choice.options must contain at least two strings")
    options = [_text(item, "choice option") for item in raw_options]
    if len(options) != len(set(options)):
        raise ProtocolError("choice.options must not contain duplicates")
    default = payload.get("default")
    if default is not None:
        default = _text(default, "choice.default")
        if default not in options:
            raise ProtocolError("choice.default must be one of choice.options")
    return {
        "prompt": _text(payload.get("prompt", payload.get("text")), "choice.prompt"),
        "title": str(payload.get("title") or ""),
        "options": options,
        "default": default,
        "metadata": _metadata(payload),
    }


_COMMAND_VALIDATORS = {
    "snapshot_pose": _validate_snapshot_pose,
    "snapshot_settings": _validate_snapshot_settings,
    "move_stage": _validate_move_stage,
    "set_optics": _validate_set_optics,
    "capture_frame": _validate_capture_frame,
    "delay": _validate_delay,
    "message": _validate_message,
    "choice": _validate_choice,
}


def validate_protocol_schema(value: Any) -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value != PROTOCOL_SCHEMA
    ):
        raise ProtocolError(f"schema_version must be the integer {PROTOCOL_SCHEMA}")
    return value


def validate_entry_id(value: Any) -> str:
    return _identifier(value, "entry_id")


def validate_session_id(value: Any, *, allow_empty: bool = False) -> str:
    if allow_empty and (value is None or value == ""):
        return ""
    return _identifier(value, "session_id")


def _result_mapping(result: Mapping[str, Any], *keys: str) -> Mapping[str, Any]:
    for key in keys:
        nested = result.get(key)
        if isinstance(nested, Mapping):
            return nested
    return result


def _require_result_number(
    result: Mapping[str, Any], aliases: tuple[str, ...], name: str
) -> float:
    for alias in aliases:
        if alias in result:
            return _finite(result[alias], name)
    raise ProtocolError(f"{name} is required")


def _validate_setting_readbacks(
    result: Mapping[str, Any], lines: tuple[str, ...]
) -> None:
    values = _result_mapping(result, "values", "settings")
    times = _result_mapping(result, "last_change_times")
    nested_times = times is not result
    single = len(lines) == 1
    for line in lines:
        value_key, time_key = ANALOG_RESULT_FIELDS[line]
        value_aliases = (line, value_key, "value") if single else (line, value_key)
        time_aliases = (
            (line, time_key, "last_change_time")
            if nested_times and single
            else (line, time_key)
            if nested_times
            else (time_key, "last_change_time")
            if single
            else (time_key,)
        )
        _require_result_number(
            values, value_aliases, f"observation.result value for {line}"
        )
        _require_result_number(
            times,
            time_aliases,
            f"observation.result last-change time for {line}",
        )


def validate_observation_result(
    command: SemanticCommand | Mapping[str, Any],
    outcome: str,
    result: Mapping[str, Any],
) -> None:
    """Validate the success receipt against the persisted semantic command.

    The kernel's current field names and the small set of active legacy names
    consumed by the compatibility adapter are accepted.  Extra evidence fields
    remain available to entry code, but a required typed value may not be
    missing or malformed.
    """

    semantic = normalize_command(command)
    if outcome != "succeeded":
        if "recoverable" in result:
            _boolean(result["recoverable"], "observation.result.recoverable")
        return

    payload = semantic.payload
    if semantic.kind == "snapshot_pose":
        profile = payload["profile"]
        if profile in {"fiducial_status", "axis_fiducial_status"}:
            value = result.get("fiducialed", result.get("all_fiducialed"))
            _boolean(value, "observation.result.fiducialed")
        elif profile == "kernel_numeric":
            _require_result_number(result, ("value",), "observation.result.value")
        elif profile in {"single_stage", "single_stage_offset"}:
            stage = payload["stage"]
            _require_result_number(
                result,
                (
                    "position_um",
                    "readback_um",
                    "observed_position_um",
                    stage,
                    STAGE_RESULT_FIELDS[stage],
                ),
                f"observation.result position for {stage}",
            )
        else:
            positions = _result_mapping(result, "positions")
            for stage in STAGE_LIST_PROFILES[payload["stages"]]:
                _require_result_number(
                    positions,
                    (stage, STAGE_RESULT_FIELDS[stage]),
                    f"observation.result position for {stage}",
                )
        return

    if semantic.kind == "snapshot_settings":
        lines = (
            (payload["line"],)
            if payload["profile"] == "single"
            else tuple(payload["lines"])
        )
        _validate_setting_readbacks(result, lines)
        return

    if semantic.kind == "move_stage":
        _require_result_number(
            result,
            ("position_um", "readback_um", "observed_position_um"),
            "observation.result stage readback",
        )
        if "velocity_um_s" in result:
            velocity = _finite(
                result["velocity_um_s"], "observation.result.velocity_um_s"
            )
            if velocity <= 0:
                raise ProtocolError("observation.result.velocity_um_s must be positive")
        if "wait_timeout_ms" in result:
            _integer(
                result["wait_timeout_ms"],
                "observation.result.wait_timeout_ms",
                allow_zero=True,
            )
        return

    if semantic.kind == "set_optics":
        _validate_setting_readbacks(result, tuple(payload["settings"]))
        return

    if semantic.kind == "capture_frame":
        image_ref = result.get("image_ref", result.get("image_path"))
        _text(image_ref, "observation.result image reference")
        if "camera" in result and result["camera"] != payload["camera"]:
            raise ProtocolError(
                "observation.result camera does not match capture command"
            )
        if "filename" in result and result["filename"] != payload["filename"]:
            raise ProtocolError(
                "observation.result filename does not match capture command"
            )
        if payload["bracket_pose"]:
            _validate_setting_readbacks(result, tuple(payload["setting_lines"]))
            positions = _result_mapping(result, "after_pose")
            for stage in payload["pose_stages"]:
                _require_result_number(
                    positions,
                    (stage, STAGE_RESULT_FIELDS[stage]),
                    f"observation.result after-pose position for {stage}",
                )
        return

    if semantic.kind == "delay":
        milliseconds = _integer(
            result.get("milliseconds"),
            "observation.result.milliseconds",
            allow_zero=True,
        )
        if milliseconds != payload["milliseconds"]:
            raise ProtocolError(
                "observation.result milliseconds does not match delay command"
            )
        return

    if semantic.kind == "message":
        if result:
            raise ProtocolError("observation.result for message must be empty")
        return

    if semantic.kind == "choice":
        selected = _integer(
            result.get("selected_index", result.get("choice")),
            "observation.result.selected_index",
        )
        if selected > min(2, len(payload["options"])):
            raise ProtocolError(
                "observation.result.selected_index is outside the choice"
            )


def normalize_observation(
    value: Mapping[str, Any],
    *,
    expected_attempt: int | None = None,
    expected_command: SemanticCommand | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _mapping(value, "observation")
    _only(
        raw,
        {
            "session_id",
            "action_id",
            "turn",
            "attempt",
            "outcome",
            "result",
            "error",
            "kind",
        },
        "observation",
    )
    outcome = _text(raw.get("outcome"), "observation.outcome")
    if outcome not in OBSERVATION_OUTCOMES:
        raise ProtocolError(f"unsupported observation outcome {outcome!r}")
    attempt_value = raw.get("attempt", expected_attempt)
    attempt = _integer(attempt_value, "observation.attempt")
    result = _mapping(raw.get("result", {}), "observation.result")
    if expected_command is not None:
        validate_observation_result(expected_command, outcome, result)
    normalized = {
        "action_id": _identifier(raw.get("action_id"), "observation.action_id"),
        "turn": _integer(raw.get("turn"), "observation.turn", allow_zero=True),
        "attempt": attempt,
        "outcome": outcome,
        "result": result,
        "error": _text(raw.get("error", ""), "observation.error", allow_empty=True),
    }
    if "session_id" in raw:
        normalized["session_id"] = validate_session_id(raw["session_id"])
    if "kind" in raw:
        kind = _text(raw["kind"], "observation.kind")
        if kind not in COMMAND_KINDS:
            raise ProtocolError(f"unsupported observation kind {kind!r}")
        normalized["kind"] = kind
    return normalized


def action_id_for(session_id: str, turn: int, command: SemanticCommand) -> str:
    digest = sha256_json(
        {
            "schema_version": PROTOCOL_SCHEMA,
            "session_id": validate_session_id(session_id),
            "turn": _integer(turn, "turn", allow_zero=True),
            "command": command.as_dict(),
        }
    )[:20]
    return f"act-{turn:05d}-{digest}"


def recovery_policy(command: SemanticCommand) -> str:
    if command.kind in {"snapshot_pose", "snapshot_settings", "delay", "message"}:
        return "repeat"
    if command.kind == "move_stage":
        if command.payload["mode"] == "relative":
            return "absolute_endpoint"
        return "repeat_absolute"
    if command.kind == "set_optics":
        return "readback_then_apply_absolute"
    if command.kind == "capture_frame":
        return "repeat_new_attempt"
    if command.kind == "choice":
        return "reuse_committed_or_reopen"
    raise ProtocolError(f"no recovery policy for {command.kind!r}")


def render_command(
    *,
    session_id: str,
    entry_id: str,
    turn: int,
    action_id: str,
    command: SemanticCommand,
    attempt: int,
) -> dict[str, Any]:
    """Render a persisted command for its initial or recovery dispatch.

    A relative move is emitted as relative exactly once.  Every subsequent
    dispatch uses the durable absolute endpoint, preventing a lost receipt
    from applying the relative delta twice.
    """

    attempt = _integer(attempt, "attempt")
    source = json_copy(command.payload)
    policy = recovery_policy(command)
    is_recovery = attempt > 1
    if command.kind == "snapshot_pose":
        payload = {"profile": source["profile"]}
        if source["profile"] == "stage_list":
            payload["stages"] = source["stages"]
        elif source["profile"] in {"single_stage", "single_stage_offset", "axis_fiducial_status"}:
            payload["stage"] = source["stage"]
        elif source["profile"] == "kernel_numeric":
            payload["variable"] = source["variable"]
    elif command.kind == "snapshot_settings":
        # The universal kernel snapshots the fixed four-line bundle in one
        # branch; it does not need to parse an array.
        payload = {}
    elif command.kind == "move_stage":
        relative_first = source["mode"] == "relative" and not is_recovery
        payload = {
            "stage": source["stage"],
            "target_um": source["delta_um"]
            if relative_first
            else source["target_position_um"],
            "mode": "Relative" if relative_first else "Absolute",
            "velocity_um_s": source["velocity_um_s"],
            "wait_timeout_ms": source["wait_timeout_ms"],
        }
    elif command.kind == "set_optics":
        settings = source["settings"]
        payload = {
            "set_exposure": "cam_12_ExpTime" in settings,
            "exposure": settings.get("cam_12_ExpTime", 0.0),
            "set_illu_coax": "Illu_Coax" in settings,
            "illu_coax": settings.get("Illu_Coax", 0.0),
            "set_illu_1": "Illu_1" in settings,
            "illu_1": settings.get("Illu_1", 0.0),
            "set_illu_2": "Illu_2" in settings,
            "illu_2": settings.get("Illu_2", 0.0),
            "settle_ms": source["settle_ms"],
        }
    elif command.kind == "capture_frame":
        pose_profile = "none"
        for profile, stages in STAGE_LIST_PROFILES.items():
            if tuple(source["pose_stages"]) == tuple(stages):
                pose_profile = profile
                break
        payload = {
            "camera": source["camera"],
            "filename": source["filename"],
            "capture_id": source["capture_id"],
            "bracket_pose": source["bracket_pose"],
            "pose_stages": pose_profile,
            "setting_lines": "fixed_4" if source["setting_lines"] else "none",
        }
    elif command.kind == "delay":
        payload = {"milliseconds": source["milliseconds"]}
    elif command.kind == "message":
        payload = {"text": source["text"]}
    elif command.kind == "choice":
        payload = {
            "text": source["prompt"],
            "title": source["title"],
            "option_1": source["options"][0],
            "option_2": source["options"][1],
        }
    else:  # pragma: no cover - normalize_command closes this set.
        raise ProtocolError(f"unsupported command kind {command.kind!r}")
    return {
        "schema_version": PROTOCOL_SCHEMA,
        "session_id": validate_session_id(session_id),
        "entry_id": validate_entry_id(entry_id),
        "turn": _integer(turn, "turn", allow_zero=True),
        "action_id": _identifier(action_id, "action_id"),
        "attempt": attempt,
        "kind": command.kind,
        "payload": payload,
        "recovery": {
            "is_recovery": is_recovery,
            "policy": policy,
            "attempt": attempt,
        },
    }


__all__ = [
    "ANALOG_ALLOWLIST",
    "CAMERA_ALLOWLIST",
    "COMMAND_KINDS",
    "FIXED_CAPTURE_FILENAME",
    "HOST_STATUSES",
    "OBSERVATION_OUTCOMES",
    "PROTOCOL_NAME",
    "PROTOCOL_SCHEMA",
    "STAGE_ALLOWLIST",
    "KERNEL_NUMERIC_NAMES",
    "ProtocolError",
    "ReceiptConflict",
    "SemanticCommand",
    "action_id_for",
    "canonical_json",
    "json_copy",
    "normalize_command",
    "normalize_observation",
    "recovery_policy",
    "render_command",
    "sha256_json",
    "validate_entry_id",
    "validate_observation_result",
    "validate_protocol_schema",
    "validate_session_id",
]
