"""Run existing measurement services with the established saved-record ownership.

This service has no workflow interpreter, YASE reader or emulator import.
Programs call their Python measurement classes directly through invoke().
"""
from __future__ import annotations
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from collections.abc import Mapping
from typing import Any
import standard_cleanroom_run_storage as run_storage
from cleanroom.services.paths import python_root
JsonDict = dict[str, Any]
PYTHON_ROOT = python_root()
LOCAL_IMAGE_PATH = PYTHON_ROOT / "log" / "python_vision_input.bmp"
MACHINE_PYTHON_ROOTS = ("D:/TestMasterData/Process/Python_Automation/python_env", "D:\\TestMasterData\\Process\\Python_Automation\\python_env")
MACHINE_IMAGE_PATHS = ("D:/TestMasterData/data/Python_Automation/python_vision_input.bmp", "D:\\TestMasterData\\data\\Python_Automation\\python_vision_input.bmp")
ATOMIC_REPLACE_ATTEMPTS = 20
ATOMIC_REPLACE_RETRY_SECONDS = 0.05
class WorkflowError(ValueError):
    """A program received an invalid result or lost its run identity."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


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
        raise WorkflowError("TMPython ParamIn must decode to an object")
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


def invoke(target, arguments: Mapping[str, Any], state: JsonDict) -> JsonDict:
    """Call a production Python class, preserving its existing record handoff."""
    params = _runtime_params(_canonical(arguments), state)
    module = sys.modules[target.__module__]
    module_name, class_name = module.__name__, target.__name__
    storage = run_storage.current()
    prestart = storage is not None and storage.is_prestart
    if prestart:
        if params.get("command") not in getattr(module, "STANDARD_PRESTART_MEMORY_COMMANDS", ()):
            raise WorkflowError("a named run must be started before this measurement service")
        # The host has already loaded the SQLite handoff. Before Start Run,
        # consume a detached copy without creating a disk projection or reading
        # an old file that happens to remain at a legacy path.
        params["_standard_cleanroom_memory_bridge"] = True
        document = (state.get("compatibility_json_projections") or {}).get(run_storage.MEMORY_KEY)
        params["_standard_cleanroom_memory_document"] = json.loads(_canonical(document))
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
    if not prestart:
        _restore_compatibility_projections(params, state, skip_paths=skipped_paths)
    try:
        result = target().run(params)
    finally:
        passed_memory = params.get("_standard_cleanroom_memory_document")
        if prestart and isinstance(passed_memory, dict):
            documents = dict(state.get("compatibility_json_projections") or {})
            documents[run_storage.MEMORY_KEY] = passed_memory
            state["compatibility_json_projections"] = documents
        passed_state = params.get("_standard_cleanroom_state_document")
        if passed_state_key and isinstance(passed_state, dict):
            documents = dict(state.get("compatibility_json_projections") or {})
            documents[passed_state_key] = passed_state
            state["compatibility_json_projections"] = documents
    if not isinstance(result, dict):
        raise WorkflowError(f"{module_name}.{class_name} returned a non-object")
    # begin_run binds storage before persisting its first memory projection.
    # Cancellation leaves storage unbound and has no projection to capture.
    if storage is None or not storage.is_prestart:
        _capture_compatibility_projections(params, state, skip_paths=skipped_paths)
    return result
