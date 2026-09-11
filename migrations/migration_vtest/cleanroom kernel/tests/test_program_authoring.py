"""New local programs, durable SDK queues and receipt recovery; no devices."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import sys
import uuid

import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import standard_cleanroom_host as host_module
from program_registry import populate_registry
from standard_cleanroom_host import EntryRegistry, StandardCleanroomHost


ENTRY_ID = "NewlyAuthoredProgram"
PROGRAM_SOURCE = '''
from program_api import Program, capture, choice, command, move

def step(context):
    program = Program(context)
    if context.observation is not None:
        program.memory.setdefault("results", []).append(program.result)
    continuing = program.continue_sequence()
    if continuing is not None:
        return continuing
    if program.phase == "start":
        program.memory["input_copy"] = context.entry_input
        return program.sequence([
            move("Align_X1", 12, speed=20),
            capture("after_move"),
            command("message", text="Queue finished"),
        ], "choose", "New local program")
    if program.phase == "choose":
        return program.send(choice("Keep this result?", "Keep", "Cancel"), "finish")
    if program.phase == "finish":
        return program.done(selected=program.result["selected_index"],
                            result_count=len(program.memory["results"]))
    raise ValueError("Unknown test phase")

def other(context):
    return Program(context).done(other=True)

def register_entries(registry):
    registry.register("HookRegisteredProgram", other)
'''


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "copied project with spaces" / "python_env"
    root.mkdir(parents=True)
    module_name = "new_program_" + uuid.uuid4().hex
    (root / f"{module_name}.py").write_text(PROGRAM_SOURCE, encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "registration_modules": [],
        "entries": [{"entry_id": ENTRY_ID, "module": module_name, "function": "step"}],
    }
    (root / "program_entries.json").write_text(json.dumps(manifest), encoding="utf-8")
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setattr(host_module, "DEFAULT_DATABASE_PATH", tmp_path / "log" / "default.sqlite3")
    yield root, module_name, manifest
    sys.modules.pop(module_name, None)


def _request(response=None, *, result=None, outcome="succeeded"):
    request = {"schema_version": 1, "entry_id": ENTRY_ID}
    if response is None:
        request.update(entry_input={"label": "durable", "numbers": [1, 2]}, observation=None)
    else:
        request["session_id"] = response["session_id"]
        request["observation"] = {
            "session_id": response["session_id"],
            "turn": response["turn"],
            "action_id": response["action_id"],
            "attempt": response["attempt"],
            "outcome": outcome,
            "result": {} if result is None else result,
            "error": "" if outcome == "succeeded" else "Synthetic device failure",
        }
    return request


def _host(root, database):
    return StandardCleanroomHost(database, populate_registry(EntryRegistry(), root))


def test_default_host_discovers_new_manifest_program_without_host_edits(
    deployment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root, module_name, manifest = deployment
    manifest["registration_modules"] = [module_name]
    (root / "program_entries.json").write_text(json.dumps(manifest), encoding="utf-8")
    # Emulate the host's deployment location, with the real loader unchanged.
    monkeypatch.setattr(host_module, "__file__", str(root / "standard_cleanroom_host.py"))
    monkeypatch.setattr(host_module, "DEFAULT_ENTRY_REGISTRY", EntryRegistry())
    monkeypatch.setattr(host_module, "_DEFAULT_ENTRIES_LOADED", False)
    host = StandardCleanroomHost(tmp_path / "state.sqlite3")
    try:
        first = host.run(_request())
        assert first["status"] == "command", first
        assert first["command"]["kind"] == "move_stage"
        assert first["command"]["payload"]["target_um"] == 12
        assert host_module.DEFAULT_ENTRY_REGISTRY.ids() == ("HookRegisteredProgram", ENTRY_ID)
    finally:
        host.close()


def test_registry_rejects_duplicate_entry_id(deployment):
    root, module_name, manifest = deployment
    manifest["entries"].append({"entry_id": ENTRY_ID, "module": module_name, "function": "other"})
    (root / "program_entries.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="already registered"):
        populate_registry(EntryRegistry(), root)


@pytest.mark.parametrize("missing", ["manifest", "module", "function"])
def test_registry_reports_missing_deployment_parts(deployment, missing):
    root, module_name, manifest = deployment
    if missing == "manifest":
        (root / "program_entries.json").unlink()
        expected, pattern = ValueError, "Missing program registry"
    elif missing == "module":
        (root / f"{module_name}.py").unlink()
        expected, pattern = ModuleNotFoundError, module_name
    else:
        manifest["entries"][0]["function"] = "absent_step"
        (root / "program_entries.json").write_text(json.dumps(manifest), encoding="utf-8")
        expected, pattern = AttributeError, "absent_step"
    with pytest.raises(expected, match=pattern):
        registry = populate_registry(EntryRegistry(), root)
        if missing == "function":
            registry.get(ENTRY_ID).resolve()


def test_registry_rejects_module_from_another_deployment(deployment, tmp_path: Path):
    root, module_name, manifest = deployment
    importlib.import_module(module_name)
    other_root = tmp_path / "other deployment"
    other_root.mkdir()
    (other_root / "program_entries.json").write_text(json.dumps(manifest), encoding="utf-8")
    (other_root / f"{module_name}.py").write_text(PROGRAM_SOURCE, encoding="utf-8")
    with pytest.raises(ValueError, match="outside its deployment"):
        populate_registry(EntryRegistry(), other_root).get(ENTRY_ID).resolve()


def test_sdk_queue_survives_reopen_and_duplicate_receipt(deployment, tmp_path: Path):
    root, module_name, _ = deployment
    database = tmp_path / "program.sqlite3"
    host = _host(root, database)
    first = host.run(_request())
    assert first["status"] == "command", first
    state = host._store.get_session(first["session_id"]).domain_state
    assert state["input_copy"] == {"label": "durable", "numbers": [1, 2]}
    assert len(state["_sequence"]["remaining"]) == 2
    assert json.loads(json.dumps(state)) == state
    host.close()
    sys.modules.pop(module_name, None)  # Re-import code; no Python stack survives.

    host = _host(root, database)
    try:
        receipt = _request(first, result={"position_um": 12})
        second = host.run(receipt)
        assert second["command"]["kind"] == "capture_frame", second
        before_duplicate = host._store.get_session(first["session_id"]).domain_state
        duplicate = host.run(receipt)
        assert duplicate["action_id"] == second["action_id"]
        assert duplicate["attempt"] == second["attempt"] + 1
        assert host._store.get_session(first["session_id"]).domain_state == before_duplicate

        third = host.run(_request(duplicate, result={"image_ref": "captures/frame.bmp"}))
        assert third["command"] == {"kind": "message", "payload": {"text": "Queue finished"}}
        popup = host.run(_request(third))
        assert popup["command"]["kind"] == "choice"
        done = host.run(_request(popup, result={"selected_index": 2}))
        assert done["status"] == "done", done
        assert done["summary"] == {"selected": 2, "result_count": 4}
        final = host._store.get_session(first["session_id"]).domain_state
        assert "_sequence" not in final
        assert final["results"] == [
            {"position_um": 12}, {"image_ref": "captures/frame.bmp"}, {}, {"selected_index": 2}
        ]
        assert host._store.verify_event_chain(first["session_id"])
    finally:
        host.close()


def test_sdk_failed_receipt_stops_queue_without_advancing(deployment, tmp_path: Path):
    root, _, _ = deployment
    host = _host(root, tmp_path / "failure.sqlite3")
    try:
        first = host.run(_request())
        before = host._store.get_session(first["session_id"]).domain_state
        failure = host.run(_request(first, outcome="failed_after_effect", result={"recoverable": False}))
        assert failure["status"] == "error", failure
        assert "Action did not succeed" in failure["error_message"]
        assert failure["command"] == {}
        saved = host._store.get_session(first["session_id"])
        assert saved.status == "error"
        assert saved.domain_state == before
        assert host._store.pending_action(first["session_id"]) is None
        assert host._store.table_counts(first["session_id"])["actions"] == 1
    finally:
        host.close()
