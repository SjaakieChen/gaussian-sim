"""Interpreter for the thirteen retained cleanroom YASE source programs.

This module reads each authoritative XSEQ directly and yields only closed
semantic machine commands to the universal YASE kernel. Original TMPython
calls use the self-contained production modules in the same deployment.
There is no generated JSON program or separate instruction definition.
"""

from __future__ import annotations

import importlib
import json
import math
import os
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import standard_cleanroom_run_storage as run_storage
from xseq_program_source import SOURCE_ROOT, source_path, load_source

JsonDict = dict[str, Any]
PROGRAM_ROOT = SOURCE_ROOT
PYTHON_ROOT = Path(__file__).resolve().parent
LOCAL_IMAGE_PATH = PYTHON_ROOT / "log" / "python_vision_input.bmp"
MACHINE_PYTHON_ROOTS = (
    "D:/TestMasterData/Process/Python_Automation/python_env",
    "D:\\TestMasterData\\Process\\Python_Automation\\python_env",
)
MACHINE_IMAGE_PATHS = (
    "D:/TestMasterData/data/Python_Automation/python_vision_input.bmp",
    "D:\\TestMasterData\\data\\Python_Automation\\python_vision_input.bmp",
)
from standard_cleanroom_kernel_config import (
    STAGE_ALLOWLIST, STAGE_RESULT_FIELDS, STAGE_LIST_PROFILES,
    KERNEL_NUMERIC_NAMES, ALL_10_STAGES,
)
ALLOWED_STAGES = frozenset(STAGE_ALLOWLIST)
ALLOWED_ANALOG_LINES = (
    "cam_12_ExpTime",
    "Illu_Coax",
    "Illu_1",
    "Illu_2",
)
ACTIVE_TO_PROTOCOL_ANALOG = {
    "cam_12_ExpTime": "Exposure",
    "Illu_Coax": "Illu_Coax",
    "Illu_1": "Illu_1",
    "Illu_2": "Illu_2",
}
ANALOG_RESULT_FIELDS = {
    "cam_12_ExpTime": ("camera_exposure", "camera_exposure_last_change_time"),
    "Illu_Coax": ("illu_coax", "illu_coax_last_change_time"),
    "Illu_1": ("illu_1", "illu_1_last_change_time"),
    "Illu_2": ("illu_2", "illu_2_last_change_time"),
}
# The installed SEQ::SUB_SYS_AxisWaitFinishList owns its timeout internally;
# the active entries do not expose that configured duration.  Zero therefore
# means "system-owned/unexposed" and does not add a second timeout guard.
SYSTEM_AXIS_WAIT_TIMEOUT_UNEXPOSED_MS = 0
SYSTEM_NUMERIC_NAMES = frozenset(KERNEL_NUMERIC_NAMES)
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05


class BytecodeError(RuntimeError):
    """YASE program is malformed or diverged from the supported subset."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _program_digest(path: Path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _program_path(program_id: str) -> Path:
    if not program_id or any(
        ch not in "abcdefghijklmnopqrstuvwxyz0123456789_" for ch in program_id
    ):
        raise BytecodeError("invalid program id")
    try:
        return source_path(program_id, PROGRAM_ROOT)
    except (ValueError, OSError) as exc:
        raise BytecodeError(str(exc)) from exc


def load_program(program_id: str) -> JsonDict:
    path = _program_path(program_id)
    try:
        relative = path.relative_to(PROGRAM_ROOT).as_posix()
    except ValueError:
        relative = path.name
    return load_source(path, program_id=program_id, source_relative_path=relative)


def initial_state(
    program_id: str, entry_input: Mapping[str, Any] | None = None
) -> JsonDict:
    path = _program_path(program_id)
    return {
        "adapter_schema_version": 1,
        "program_id": program_id,
        "program_digest": _program_digest(path),
        "pc": 0,
        "variables": {},
        "entry_input": dict(entry_input or {}),
        "awaiting": None,
        "ui_text": "",
        "returns": {"ErrorType": 0.0, "ErrorMessage": ""},
        "internal_steps": 0,
    }


def _parameters(statement: Mapping[str, Any]) -> dict[str, JsonDict]:
    parameters = {
        str(value.get("Name") or ""): dict(value)
        for value in statement.get("parameters", [])
    }
    if len(parameters) != len(statement.get("parameters", [])) or "" in parameters:
        raise BytecodeError(f"{statement.get('name')}: duplicate or empty parameter name")
    return parameters


def _default_for_type(type_name: str) -> Any:
    if type_name in {"String", "Enum Word"}:
        return ""
    if type_name == "Boolean":
        return False
    return 0.0


def _value(parameter: Mapping[str, Any], variables: Mapping[str, Any]) -> Any:
    type_name = str(parameter.get("Type") or "")
    if parameter.get("ValueType") == "Variable":
        name = str(parameter.get("VariableName") or "")
        if name not in variables:
            raise BytecodeError(f"input variable {name!r} is uninitialized")
        raw = variables[name]
        if type_name in {"String", "Enum Word"}:
            return raw
        if not isinstance(raw, (int, float)):
            raise BytecodeError(f"numeric input variable {name!r} does not contain a number")
    else:
        if type_name in {"String", "Enum Word"}:
            return str(parameter.get("StringValue") or "")
        raw = parameter.get("NumericValue")
        if raw in (None, ""):
            raw = parameter.get("StringValue")
    number = float(raw or 0.0)
    if not math.isfinite(number):
        raise BytecodeError(f"parameter {parameter.get('Name')!r} is not finite")
    if type_name == "Boolean":
        return bool(number)
    if type_name in {"I32", "U32"}:
        low, high = (0, 2**32 - 1) if type_name == "U32" else (-2**31, 2**31 - 1)
        if not number.is_integer() or not low <= number <= high:
            raise BytecodeError(f"parameter {parameter.get('Name')!r} is outside {type_name} integer domain")
        return int(number)
    return number


def _set_output(parameter: Mapping[str, Any], variables: JsonDict, value: Any) -> None:
    if (
        parameter.get("Direction") != "Output"
        or parameter.get("ValueType") != "Variable"
    ):
        raise BytecodeError(
            f"parameter {parameter.get('Name')!r} is not a variable output"
        )
    variables[str(parameter.get("VariableName") or "")] = value


def _compare(left: Any, operator: str, right: Any) -> bool:
    if operator == "=":
        return left == right
    if operator == "<>":
        return left != right
    if operator == "<":
        return left < right
    if operator == ">":
        return left > right
    if operator == "<=":
        return left <= right
    if operator == ">=":
        return left >= right
    raise BytecodeError(f"unsupported comparison operator {operator!r}")


def _json_field(value: str, path: str) -> Any:
    current: Any = json.loads(value)
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise BytecodeError(f"JSON path {path!r} is absent")
        current = current[part]
    return current


def _replace_machine_paths(value: Any, *, use_local_image: bool) -> Any:
    if isinstance(value, dict):
        return {
            key: _replace_machine_paths(item, use_local_image=use_local_image)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _replace_machine_paths(item, use_local_image=use_local_image)
            for item in value
        ]
    if not isinstance(value, str):
        return value
    result = value
    # The experimental host must never share the operational Python/log root.
    # Resolve the compiled machine root to the directory containing this copy
    # both offline and after an experimental deployment.
    for source in MACHINE_PYTHON_ROOTS:
        result = result.replace(source, PYTHON_ROOT.as_posix())
    if use_local_image:
        for source in MACHINE_IMAGE_PATHS:
            result = result.replace(source, LOCAL_IMAGE_PATH.as_posix())
    return result


def _runtime_params(text: str, state: Mapping[str, Any]) -> JsonDict:
    value = json.loads(text)
    if not isinstance(value, dict):
        raise BytecodeError("TMPython ParamIn must decode to an object")
    value = _replace_machine_paths(
        value,
        use_local_image=(
            str(state.get("entry_input", {}).get("path_mode") or "")
            == "local_experimental"
        ),
    )
    storage = run_storage.current()
    if storage is None:
        return value
    def route(item: Any) -> Any:
        if isinstance(item, dict):
            return {key: route(child) for key, child in item.items()}
        if isinstance(item, list):
            return [route(child) for child in item]
        if isinstance(item, str) and item.replace("\\", "/").startswith(storage.log_root.as_posix() + "/"):
            return storage.route(Path(item)).as_posix()
        return item
    value = route(value)
    # Directory roots are identity-bearing inputs, not disposable JSON
    # projections.  Canonicalize them after recursive routing so an in-flight
    # state created by the old router can recover on its next kernel step.
    if "evidence_root_dir" in value:
        value["evidence_root_dir"] = storage.evidence_root.as_posix()
    run_id = str(value.get("run_id") or "")
    if (
        run_id
        and storage.record.get("owner_kind") == "run"
        and storage.record.get("owner_id") == run_id
        and "run_evidence_dir" in value
    ):
        value["run_evidence_dir"] = storage.owner_root.as_posix()
    image_path = value.get("image_path")
    if image_path in MACHINE_IMAGE_PATHS or image_path == (storage.runtime / "scratch" / "python_vision_input.bmp").as_posix():
        source = LOCAL_IMAGE_PATH if str(state.get("entry_input", {}).get("path_mode") or "") == "local_experimental" else Path(MACHINE_IMAGE_PATHS[0])
        value["image_path"] = storage.copy_camera_scratch(source).as_posix()
    # Defaults used by legacy modules must not follow memory_path into a nested
    # evidence root, nor accidentally fall back to the deployed flat log folder.
    if not value.get("evidence_root_dir") and not value.get("record_folder_root"):
        value["evidence_root_dir"] = storage.evidence_root.as_posix()
    if state.get("program_id") == "replay_saved_run":
        value.setdefault("live_log_dir", storage.runtime.as_posix())
    return value


def _projection_key(path: Path) -> str:
    storage = run_storage.current()
    return storage.logical_key(path) if storage is not None else path.relative_to(PYTHON_ROOT).as_posix()


def _compatibility_projection_paths(params: Mapping[str, Any]) -> list[Path]:
    """Return JSON projections confined to this experimental log directory."""

    storage = run_storage.current()
    log_root = storage.runtime.resolve() if storage is not None else (PYTHON_ROOT / "log").resolve()
    paths: list[Path] = []
    for key, value in params.items():
        if not (
            str(key).endswith("_path") or str(key) in {"memory_path", "state_path"}
        ):
            continue
        if not isinstance(value, str) or not value.lower().endswith(".json"):
            continue
        candidate = Path(value).resolve()
        try:
            candidate.relative_to(log_root)
        except ValueError:
            continue
        if candidate not in paths:
            paths.append(candidate)
    return paths


def _restore_compatibility_projections(
    params: Mapping[str, Any],
    state: JsonDict,
    *,
    skip_paths: frozenset[Path] = frozenset(),
) -> None:
    documents = dict(state.get("compatibility_json_projections") or {})
    for path in _compatibility_projection_paths(params):
        if path in skip_paths:
            continue
        key = _projection_key(path)
        if key in documents:
            projection_text = _canonical(documents[key]) + "\n"
            try:
                unchanged = path.read_bytes() == projection_text.encode("utf-8")
            except OSError:
                unchanged = False
            if not unchanged:
                _atomic_write(path, projection_text)
        elif path.is_file():
            # A projection with no SQLite revision is stale by definition.
            # The path is already resolved and confined to this copy's log.
            path.unlink()


def _capture_compatibility_projections(
    params: Mapping[str, Any],
    state: JsonDict,
    *,
    skip_paths: frozenset[Path] = frozenset(),
) -> None:
    documents = dict(state.get("compatibility_json_projections") or {})
    for path in _compatibility_projection_paths(params):
        if path in skip_paths:
            continue
        if not path.is_file():
            continue
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        documents[_projection_key(path)] = value
    state["compatibility_json_projections"] = documents


def _invoke_tmpython(statement: Mapping[str, Any], state: JsonDict) -> None:
    parameters = _parameters(statement)
    module_name = str(_value(parameters["Module"], state["variables"]))
    class_name = str(_value(parameters["Class"], state["variables"]))
    if not module_name or "." in module_name or not class_name:
        raise BytecodeError(
            "compiled TMPython target must be a bare local module and class"
        )
    input_text = str(_value(parameters["ParamIn"], state["variables"]))
    params = _runtime_params(input_text, state)
    module = importlib.import_module(module_name)
    target = getattr(module, class_name, None)
    if target is None:
        raise BytecodeError(
            f"TMPython target {module_name}.{class_name} is unavailable"
        )
    passed_state_path: Path | None = None
    passed_state_key = ""
    if bool(getattr(module, "STANDARD_PASSED_STATE_BRIDGE", False)):
        raw_state_path = params.get("state_path")
        if isinstance(raw_state_path, str) and raw_state_path.lower().endswith(".json"):
            candidate = Path(raw_state_path).resolve()
            if candidate in _compatibility_projection_paths(params):
                passed_state_path = candidate
                passed_state_key = _projection_key(candidate)
                params["_standard_cleanroom_state_bridge"] = True
                documents = dict(state.get("compatibility_json_projections") or {})
                if passed_state_key in documents:
                    params["_standard_cleanroom_state_document"] = documents[
                        passed_state_key
                    ]
    skipped_paths = (
        frozenset({passed_state_path}) if passed_state_path is not None else frozenset()
    )
    _restore_compatibility_projections(params, state, skip_paths=skipped_paths)
    try:
        result = target().run(params)
    finally:
        passed_state = params.get("_standard_cleanroom_state_document")
        if passed_state_key and isinstance(passed_state, dict):
            documents = dict(state.get("compatibility_json_projections") or {})
            documents[passed_state_key] = passed_state
            state["compatibility_json_projections"] = documents
    if not isinstance(result, dict):
        raise BytecodeError(f"{module_name}.{class_name} returned a non-object")
    _capture_compatibility_projections(params, state, skip_paths=skipped_paths)
    _set_output(parameters["ParamOut"], state["variables"], _canonical(result))


def _mapped_path(text: str, state: Mapping[str, Any]) -> Path:
    text = str(
        _replace_machine_paths(
            text,
            use_local_image=(
                str(state.get("entry_input", {}).get("path_mode") or "")
                == "local_experimental"
            ),
        )
    )
    storage = run_storage.current()
    return storage.route(Path(text)) if storage is not None else Path(text)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(temp_name, path)
                break
            except PermissionError:
                if attempt + 1 >= ATOMIC_REPLACE_ATTEMPTS:
                    raise
                time.sleep(ATOMIC_REPLACE_RETRY_SECONDS)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _command(
    state: JsonDict,
    *,
    kind: str,
    payload: JsonDict,
    resume_pc: int,
    bindings: JsonDict | None = None,
) -> JsonDict:
    state["awaiting"] = {
        "kind": kind,
        "resume_pc": int(resume_pc),
        "bindings": dict(bindings or {}),
    }
    return {
        "status": "command",
        "domain_state": state,
        "command": {"kind": kind, "payload": payload},
        "ui": {"text": str(state.get("ui_text") or "")},
    }


def _result_value(result: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in result:
            return result[name]
    return default


def _compiled_capture_bundle(
    statements: list[JsonDict],
    pc: int,
    variables: Mapping[str, Any],
) -> JsonDict | None:
    """Recognize the exact settings-before/grab/pose-after legacy recipe.

    The active optical optimizer emits four consecutive analogue reads, one
    CAM_12 grab/write, and all ten stage reads.  Yielding these as one closed
    command preserves that statement order inside the universal kernel while
    avoiding two extra TMPython/SQLite round trips for every one-frame visit.
    """

    cursor = int(pc)
    analogue_statements: list[JsonDict] = []
    while (
        cursor < len(statements)
        and statements[cursor]["library"] == "IO"
        and statements[cursor]["name"] == "GetAnalogOut"
    ):
        analogue_statements.append(statements[cursor])
        cursor += 1
    analogue_lines = [
        str(_value(_parameters(item)["Analog Line"], variables))
        for item in analogue_statements
    ]
    if tuple(analogue_lines) != ALLOWED_ANALOG_LINES:
        return None
    if cursor >= len(statements):
        return None
    grab = statements[cursor]
    if grab["library"] != "AdvancedIMAQ" or grab["name"] != "Grab":
        return None
    grab_params = _parameters(grab)
    if str(_value(grab_params["Camera"], variables)) != "CAM_12":
        return None
    cursor += 1
    if cursor >= len(statements):
        return None
    write = statements[cursor]
    if write["library"] != "AdvancedIMAQ" or write["name"] != "IMAQWriteFile":
        return None
    write_params = _parameters(write)
    filename = str(_value(write_params["FileName"], variables))
    if Path(filename).is_absolute() or Path(filename).name != "python_vision_input.bmp":
        return None
    cursor += 1

    pose_statements: list[JsonDict] = []
    while (
        cursor < len(statements)
        and statements[cursor]["library"] == "Stage"
        and statements[cursor]["name"] == "QueryStage"
    ):
        pose_statements.append(statements[cursor])
        cursor += 1
    pose_stages = [
        str(_value(_parameters(item)["Stage"], variables)) for item in pose_statements
    ]
    if tuple(pose_stages) != ALL_10_STAGES:
        return None

    settings_bindings: JsonDict = {}
    for line, item in zip(analogue_lines, analogue_statements):
        item_params = _parameters(item)
        settings_bindings[line] = {
            "value": item_params["Value"]["VariableName"],
            "last_change": item_params["LastChangeTime"]["VariableName"],
        }
    position_bindings: JsonDict = {}
    message_bindings: JsonDict = {}
    for stage, item in zip(pose_stages, pose_statements):
        item_params = _parameters(item)
        position_bindings[stage] = item_params["Position [um]"]["VariableName"]
        message_bindings[stage] = item_params["Message"]["VariableName"]
    return {
        "resume_pc": cursor,
        "payload": {
            "camera": "CAM_12",
            "filename": "python_vision_input.bmp",
            "capture_id": "compiled_capture",
            # Historical name retained by protocol schema 1.  For this fixed
            # recipe it means settings-before + grab/write + pose-after; no
            # additional pose-before query is introduced.
            "bracket_pose": True,
            "pose_stages": list(ALL_10_STAGES),
            "setting_lines": list(ALLOWED_ANALOG_LINES),
        },
        "bindings": {
            "composite_capture": True,
            "settings": settings_bindings,
            "image_output": grab_params["Image Out"]["VariableName"],
            "after_positions": position_bindings,
            "after_messages": message_bindings,
        },
    }


def apply_observation(state: JsonDict, observation: Mapping[str, Any]) -> None:
    awaiting = state.get("awaiting")
    if not isinstance(awaiting, dict):
        raise BytecodeError("observation received with no awaited bytecode action")
    outcome = str(observation.get("outcome") or "")
    if outcome != "succeeded":
        raise BytecodeError(
            str(observation.get("error") or f"{awaiting['kind']} did not succeed")
        )
    result = observation.get("result") or {}
    if not isinstance(result, dict):
        raise BytecodeError("observation.result must be an object")
    variables = state["variables"]
    bindings = dict(awaiting.get("bindings") or {})
    kind = str(awaiting["kind"])
    if kind == "snapshot_pose":
        profile = str(bindings.get("profile") or "")
        if profile in {"fiducial_status", "axis_fiducial_status"}:
            variables[str(bindings["output"])] = bool(
                _result_value(result, "fiducialed", "all_fiducialed")
            )
        elif profile == "kernel_numeric":
            variables[str(bindings["output"])] = float(
                _result_value(result, "value", default=0.0)
            )
        else:
            positions = (
                result.get("positions")
                if isinstance(result.get("positions"), dict)
                else result
            )
            for stage, output in dict(bindings.get("positions") or {}).items():
                raw = positions.get(stage, positions.get(STAGE_RESULT_FIELDS[stage]))
                if raw is None and len(dict(bindings.get("positions") or {})) == 1:
                    raw = _result_value(result, "position_um", "readback_um")
                variables[str(output)] = float(raw)
            for output in dict(bindings.get("messages") or {}).values():
                variables[str(output)] = str(result.get("message") or "")
    elif kind == "snapshot_settings":
        values = (
            result.get("values") if isinstance(result.get("values"), dict) else result
        )
        times = (
            result.get("last_change_times")
            if isinstance(result.get("last_change_times"), dict)
            else result
        )
        for line, outputs in dict(bindings.get("lines") or {}).items():
            value_key, time_key = ANALOG_RESULT_FIELDS[line]
            variables[str(outputs["value"])] = float(
                values.get(line, values.get(value_key, values.get("value", 0.0)))
            )
            variables[str(outputs["last_change"])] = float(
                times.get(line, times.get(time_key, times.get("last_change_time", 0.0)))
            )
    elif kind == "move_stage":
        variables["Timeout"] = 0.0
        output = bindings.get("readback_output")
        if output:
            variables[str(output)] = float(
                _result_value(result, "readback_um", "position_um")
            )
        message_output = bindings.get("message_output")
        if message_output:
            variables[str(message_output)] = str(result.get("message") or "")
    elif kind == "set_optics":
        times = (
            result.get("last_change_times")
            if isinstance(result.get("last_change_times"), dict)
            else result
        )
        for line, output in dict(bindings.get("last_change") or {}).items():
            _value_key, time_key = ANALOG_RESULT_FIELDS[line]
            variables[str(output)] = float(
                times.get(line, times.get(time_key, times.get("last_change_time", 0.0)))
            )
    elif kind == "capture_frame":
        output = bindings.get("image_output")
        if output:
            variables[str(output)] = str(
                _result_value(
                    result, "image_ref", "image_path", default="python_vision_input.bmp"
                )
            )
        if bool(bindings.get("composite_capture")):
            settings = (
                result.get("settings")
                if isinstance(result.get("settings"), dict)
                else result
            )
            times = (
                result.get("last_change_times")
                if isinstance(result.get("last_change_times"), dict)
                else result
            )
            for line, outputs in dict(bindings.get("settings") or {}).items():
                value_key, time_key = ANALOG_RESULT_FIELDS[line]
                variables[str(outputs["value"])] = float(
                    settings.get(line, settings.get(value_key, 0.0))
                )
                variables[str(outputs["last_change"])] = float(
                    times.get(line, times.get(time_key, 0.0))
                )
            after_pose = (
                result.get("after_pose")
                if isinstance(result.get("after_pose"), dict)
                else result
            )
            after_messages = (
                result.get("after_pose_messages")
                if isinstance(result.get("after_pose_messages"), dict)
                else {}
            )
            for stage, variable in dict(bindings.get("after_positions") or {}).items():
                raw = after_pose.get(stage, after_pose.get(STAGE_RESULT_FIELDS[stage]))
                if raw is None:
                    raise BytecodeError(
                        f"composite capture result omitted after-pose stage {stage!r}"
                    )
                variables[str(variable)] = float(raw)
            for stage, variable in dict(bindings.get("after_messages") or {}).items():
                variables[str(variable)] = str(after_messages.get(stage, ""))
    elif kind == "choice":
        selected = int(_result_value(result, "selected_index", "choice", default=1))
        state["pc"] = int(awaiting["resume_pc"]) + (1 if selected == 2 else 0)
        state["awaiting"] = None
        return
    state["pc"] = int(awaiting["resume_pc"])
    state["awaiting"] = None


def _terminal(state: JsonDict) -> JsonDict:
    error_type = float(state.get("returns", {}).get("ErrorType") or 0.0)
    message = str(state.get("returns", {}).get("ErrorMessage") or "")
    status = (
        "done"
        if error_type == 0.0
        else "cancelled"
        if any(word in message.lower() for word in ("cancel", "abort"))
        else "error"
    )
    return {
        "status": status,
        "domain_state": state,
        "summary": {
            "program_id": state["program_id"],
            "source_compatible": True,
            "ErrorType": error_type,
            "ErrorMessage": message,
        },
        "error": message if status == "error" else "",
    }


def advance(
    program_id: str,
    domain_state: Mapping[str, Any] | None,
    entry_input: Mapping[str, Any],
    observation: Mapping[str, Any] | None,
    *,
    session_id: str | None = None,
) -> JsonDict:
    supplied_state = dict(domain_state or {})
    if supplied_state.get("adapter_schema_version") == 1:
        state = supplied_state
    else:
        state = initial_state(program_id, entry_input)
        shared = supplied_state.get("compatibility_json_projections")
        if isinstance(shared, Mapping):
            state["compatibility_json_projections"] = {
                key: value for key, value in shared.items() if key in run_storage.HANDOFF_KEYS
            }
    storage = run_storage.RunStorage(state, PYTHON_ROOT, session_id)
    with run_storage.activate(storage):
        try:
            decision = _advance_state(program_id, state, entry_input, observation)
        except Exception as exc:
            storage.checkpoint({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
            raise
        storage.checkpoint(decision)
        return decision


def _advance_state(
    program_id: str, state: JsonDict, entry_input: Mapping[str, Any],
    observation: Mapping[str, Any] | None,
) -> JsonDict:
    state["variables"] = dict(state.get("variables") or {})
    state["entry_input"] = dict(state.get("entry_input") or entry_input)
    program = load_program(program_id)
    expected_digest = program["source_sha256"]
    if state.get("program_digest") != expected_digest:
        raise BytecodeError("YASE source changed during an active session")
    if observation is not None:
        apply_observation(state, observation)
    elif state.get("awaiting") is not None:
        raise BytecodeError("adapter was resumed without the awaited observation")

    statements = list(program["statements"])
    labels = dict(program["labels"])
    variables = state["variables"]
    budget = 50_000
    while 0 <= int(state["pc"]) < len(statements):
        if budget <= 0:
            raise BytecodeError("internal statement budget exceeded")
        budget -= 1
        state["internal_steps"] = int(state.get("internal_steps") or 0) + 1
        pc = int(state["pc"])
        statement = statements[pc]
        name = str(statement["name"])
        library = str(statement["library"])
        params = _parameters(statement)

        if name == "****":
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name == "SetString":
            _set_output(
                params["String out"],
                variables,
                str(_value(params["String 1"], variables))
                + str(_value(params["String 2"], variables)),
            )
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name == "SetStrNum":
            prefix = str(_value(params["String"], variables))
            number = float(_value(params["Number"], variables))
            precision = int(_value(params["Precision"], variables))
            _set_output(
                params["String out"], variables, prefix + f"{number:.{precision}f}"
            )
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name == "set":
            _set_output(
                params["Number out"], variables, _value(params["Value"], variables)
            )
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name in {"ifnum", "ifstring"}:
            left_key, right_key = (
                ("Num1", "Num2") if name == "ifnum" else ("String1", "String2")
            )
            condition = _compare(
                _value(params[left_key], variables),
                str(_value(params["Comp"], variables)),
                _value(params[right_key], variables),
            )
            state["pc"] = pc + 1 if condition else pc + 2
            continue
        if library == "XSEQFlowControl" and name == "Goto":
            target = str(_value(params["Label"], variables))
            if target not in labels:
                raise BytecodeError(f"Goto target {target!r} is absent")
            state["pc"] = int(labels[target])
            continue
        if library == "Standard" and name == "DisplayStatus":
            state["ui_text"] = str(_value(params["Status text"], variables))
            state["pc"] = pc + 1
            continue
        if library == "Stage" and name == "StageCheckAllFiducialed":
            output = str(params["Fiducialed?"]["VariableName"])
            return _command(
                state,
                kind="snapshot_pose",
                payload={"profile": "fiducial_status"},
                resume_pc=pc + 1,
                bindings={"profile": "fiducial_status", "output": output},
            )
        if library == "Stage" and name == "StageCheckFiducialed":
            stage = str(_value(params["Stage name"], variables))
            if stage not in ALLOWED_STAGES:
                raise BytecodeError("compiled per-axis fiducial query escaped the allowlist")
            return _command(state, kind="snapshot_pose",
                payload={"profile": "axis_fiducial_status", "stage": stage},
                resume_pc=pc + 1,
                bindings={"profile": "axis_fiducial_status", "output": str(params["Fiducialed?"]["VariableName"])})
        if library == "VariableIO" and name == "GetNumVar":
            if (
                _value(params["from"], variables) != "System"
                or _value(params["Path"], variables) != ""
                or _value(params["Section"], variables) != "MainVelocity"
            ):
                raise BytecodeError("only retained System/MainVelocity references may resolve to kernel settings")
            variable_name = str(_value(params["Name"], variables))
            if variable_name not in SYSTEM_NUMERIC_NAMES:
                raise BytecodeError(
                    f"system numeric variable {variable_name!r} is not allowlisted"
                )
            output = str(params["VarValueOut"]["VariableName"])
            return _command(
                state,
                kind="snapshot_pose",
                payload={"profile": "kernel_numeric", "variable": variable_name},
                resume_pc=pc + 1,
                bindings={"profile": "kernel_numeric", "output": output},
            )
        if library == "Stage" and name == "QueryStage":
            if _value(params["Query"], variables) == "User offset":
                stage = str(_value(params["Stage"], variables))
                if stage not in ALLOWED_STAGES:
                    raise BytecodeError("compiled offset query escaped the allowlist")
                return _command(state, kind="snapshot_pose",
                    payload={"profile": "single_stage_offset", "stage": stage},
                    resume_pc=pc + 1, bindings={"profile": "single_stage_offset",
                        "positions": {stage: params["Position [um]"]["VariableName"]},
                        "messages": {stage: params["Message"]["VariableName"]}})

            if _value(params["Query"], variables) != "Absolute":
                raise BytecodeError("unsupported stage query mode")
            group = []
            cursor = pc
            while (
                cursor < len(statements)
                and statements[cursor]["library"] == "Stage"
                and statements[cursor]["name"] == "QueryStage"
                and _value(_parameters(statements[cursor])["Query"], variables) == "Absolute"
            ):
                group.append(statements[cursor])
                cursor += 1
            stages = [
                str(_value(_parameters(item)["Stage"], variables)) for item in group
            ]
            if any(stage not in ALLOWED_STAGES for stage in stages):
                raise BytecodeError("compiled stage query escaped the allowlist")
            optical_stages = ("Align_Z1", "Align_Y1", "Align_Z2", "Align_Y2")
            if (
                len(stages) not in {1, 4, 10}
                or (len(stages) == 10 and tuple(stages) != ALL_10_STAGES)
                or (len(stages) == 4 and tuple(stages) != optical_stages)
            ):
                group = group[:1]
                stages = stages[:1]
                cursor = pc + 1
            bindings = {
                "profile": "stage_list" if len(stages) in {4, 10} else "single_stage",
                "positions": {},
                "messages": {},
            }
            for stage, item in zip(stages, group):
                item_params = _parameters(item)
                bindings["positions"][stage] = item_params["Position [um]"][
                    "VariableName"
                ]
                bindings["messages"][stage] = item_params["Message"]["VariableName"]
            payload = {"profile": bindings["profile"]}
            if len(stages) == 1:
                payload["stage"] = stages[0]
            else:
                payload["stages"] = "all_10" if len(stages) == 10 else "optical_4"
            return _command(
                state,
                kind="snapshot_pose",
                payload=payload,
                resume_pc=cursor,
                bindings=bindings,
            )
        if library == "IO" and name == "GetAnalogOut":
            capture_bundle = _compiled_capture_bundle(statements, pc, variables)
            if capture_bundle is not None:
                return _command(
                    state,
                    kind="capture_frame",
                    payload=dict(capture_bundle["payload"]),
                    resume_pc=int(capture_bundle["resume_pc"]),
                    bindings=dict(capture_bundle["bindings"]),
                )
            group = []
            cursor = pc
            while (
                cursor < len(statements)
                and statements[cursor]["library"] == "IO"
                and statements[cursor]["name"] == "GetAnalogOut"
            ):
                group.append(statements[cursor])
                cursor += 1
            lines = [
                str(_value(_parameters(item)["Analog Line"], variables))
                for item in group
            ]
            if any(line not in ALLOWED_ANALOG_LINES for line in lines):
                raise BytecodeError("compiled analog query escaped the allowlist")
            bindings = {"lines": {}}
            for line, item in zip(lines, group):
                item_params = _parameters(item)
                bindings["lines"][line] = {
                    "value": item_params["Value"]["VariableName"],
                    "last_change": item_params["LastChangeTime"]["VariableName"],
                }
            payload = {"profile": "bundle" if len(lines) == 4 else "single"}
            if len(lines) == 1:
                # Protocol schema 1 deliberately carries the commissioned
                # TestMaster analogue identifier.  ``Exposure`` is only the
                # normalized set-optics value key and is not a valid readback
                # line identifier.
                payload["line"] = lines[0]
            return _command(
                state,
                kind="snapshot_settings",
                payload=payload,
                resume_pc=cursor,
                bindings=bindings,
            )
        if library == "IO" and name == "SetAnalogOut":
            group = []
            cursor = pc
            while (
                cursor < len(statements)
                and statements[cursor]["library"] == "IO"
                and statements[cursor]["name"] == "SetAnalogOut"
            ):
                group.append(statements[cursor])
                cursor += 1
            values = {line: 0.0 for line in ALLOWED_ANALOG_LINES}
            enabled = {line: False for line in ALLOWED_ANALOG_LINES}
            last_change = {}
            for item in group:
                item_params = _parameters(item)
                line = str(_value(item_params["Analog Line"], variables))
                if line not in ALLOWED_ANALOG_LINES:
                    raise BytecodeError(f"analog line {line!r} is not allowlisted")
                values[line] = float(_value(item_params["Value"], variables))
                enabled[line] = True
                last_change[line] = item_params["LastChangeTime"]["VariableName"]
            settle_ms = 0
            if (
                cursor < len(statements)
                and statements[cursor]["library"] == "XSEQFlowControl"
                and statements[cursor]["name"] == "Delay"
            ):
                delay_params = _parameters(statements[cursor])
                settle_ms = int(_value(delay_params["Wait time [ms]"], variables))
                cursor += 1
            payload = {
                "set_exposure": enabled["cam_12_ExpTime"],
                "set_illu_coax": enabled["Illu_Coax"],
                "set_illu_1": enabled["Illu_1"],
                "set_illu_2": enabled["Illu_2"],
                "exposure": values["cam_12_ExpTime"],
                "illu_coax": values["Illu_Coax"],
                "illu_1": values["Illu_1"],
                "illu_2": values["Illu_2"],
                "settle_ms": settle_ms,
                "readback": True,
            }
            return _command(
                state,
                kind="set_optics",
                payload=payload,
                resume_pc=cursor,
                bindings={"last_change": last_change},
            )
        if library == "Stage" and name == "MoveStage":
            stage = str(_value(params["Stage"], variables))
            if stage not in ALLOWED_STAGES:
                raise BytecodeError(f"move stage {stage!r} is not allowlisted")
            mode = str(_value(params["rel/abs"], variables))
            if mode not in {"Absolute", "Relative"}:
                raise BytecodeError(f"move mode {mode!r} is unsupported")
            if _value(params["Sync"], variables) != "No sync":
                raise BytecodeError("compiled adapter supports No sync followed by its matching axis wait")
            resume_pc = pc + 1
            if (
                resume_pc >= len(statements)
                or statements[resume_pc]["library"] != "system.."
                or statements[resume_pc]["name"] != "SEQ::SUB_SYS_AxisWaitFinishList"
            ):
                raise BytecodeError("MoveStage requires an immediately following matching axis wait")
            wait_params = _parameters(statements[resume_pc])
            if _value(wait_params["AxisList [CSV Format]"], variables) != stage:
                raise BytecodeError("axis wait does not match the preceding MoveStage stage")
            resume_pc += 1
            distance_um = float(_value(params["Distance [um]"], variables))
            velocity_um_s = float(_value(params["Velocity [um/s]"], variables))
            if mode == "Relative":
                start_key = f"__standard_relative_start_{pc}_{stage}"
                if start_key not in variables:
                    return _command(
                        state,
                        kind="snapshot_pose",
                        payload={"profile": "single_stage", "stage": stage},
                        resume_pc=pc,
                        bindings={
                            "profile": "single_stage",
                            "positions": {stage: start_key},
                            "messages": {},
                        },
                    )
                start_position_um = float(variables.pop(start_key))
            payload = {
                "stage": stage,
                "target_um": distance_um,
                "mode": mode,
                "velocity_um_s": velocity_um_s,
                "wait_timeout_ms": SYSTEM_AXIS_WAIT_TIMEOUT_UNEXPOSED_MS,
            }
            if mode == "Relative":
                payload["start_position_um"] = start_position_um
            return _command(
                state, kind="move_stage", payload=payload, resume_pc=resume_pc
            )
        if library == "system.." and name == "SEQ::SUB_SYS_AxisWaitFinishList":
            raise BytecodeError("axis wait appeared without a preceding MoveStage")
        if library == "XSEQFlowControl" and name == "Delay":
            milliseconds = int(_value(params["Wait time [ms]"], variables))
            return _command(
                state,
                kind="delay",
                payload={"milliseconds": milliseconds},
                resume_pc=pc + 1,
            )
        if library == "AdvancedIMAQ" and name == "Grab":
            camera = str(_value(params["Camera"], variables))
            if camera != "CAM_12":
                raise BytecodeError("only CAM_12 is allowed")
            return _command(
                state,
                kind="capture_frame",
                payload={},
                resume_pc=pc + 1,
                bindings={"image_output": params["Image Out"]["VariableName"]},
            )
        if library == "AdvancedIMAQ" and name == "IMAQWriteFile":
            filename = str(_value(params["FileName"], variables))
            if (
                Path(filename).name != "python_vision_input.bmp"
                or Path(filename).is_absolute()
            ):
                raise BytecodeError(
                    "compiled IMAQ output is not the fixed relative scratch BMP"
                )
            state["pc"] = pc + 1
            continue
        if name == "TMPython_ExecuteScript":
            _invoke_tmpython(statement, state)
            state["pc"] = pc + 1
            continue
        if library == "JSON" and name.startswith("JSON_GetFieldValue"):
            source = str(_value(params["JSONString in"], variables))
            path = str(_value(params["Path"], variables))
            extracted = _json_field(source, path)
            if name.endswith("Numeric"):
                extracted = float(extracted)
            elif name.endswith("Boolean"):
                extracted = bool(extracted)
            else:
                extracted = str(extracted)
            _set_output(params["Value"], variables, extracted)
            _set_output(params["JSONString out"], variables, source)
            state["pc"] = pc + 1
            continue
        if library == "FileIO" and name == "WriteToFile":
            path = _mapped_path(str(_value(params["File Path"], variables)), state)
            data = str(_value(params["Data"], variables))
            _atomic_write(path, data)
            _set_output(params["success"], variables, True)
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name == "DisplayExtdSelectionDialog":
            payload = {
                "title": str(_value(params["Window Title"], variables)),
                "text": str(_value(params["Dialog text"], variables)),
                "option_1": str(_value(params["Button 1 (OK) text"], variables)),
                "option_2": str(_value(params["Button 2 (Skip) text"], variables)),
            }
            return _command(state, kind="choice", payload=payload, resume_pc=pc + 1)
        if library == "XSEQDefinition" and name in {
            "DeclareNumParam",
            "DeclareStrParam",
        }:
            label = str(_value(params["Name"], variables))
            output = params["Value"]
            variable_name = str(output["VariableName"])
            default = _value(params["Default value"], variables)
            supplied = state["entry_input"].get(
                label, state["entry_input"].get(variable_name, default)
            )
            _set_output(output, variables, supplied)
            state["pc"] = pc + 1
            continue
        if library == "XSEQDefinition" and name in {"ReturnNumParam", "ReturnStrParam"}:
            label = str(_value(params["Name"], variables))
            state["returns"][label] = _value(params["Value"], variables)
            state["pc"] = pc + 1
            continue
        if library == "Standard" and name == "EndSeq":
            state["pc"] = len(statements)
            return _terminal(state)
        raise BytecodeError(
            f"unsupported compiled statement {library}::{name} at pc={pc}"
        )
    return _terminal(state)
