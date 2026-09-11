"""Real-host shared memory transactions and relocatable per-run artifacts."""

from __future__ import annotations

from pathlib import Path
import shutil
import sqlite3
import sys

import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

from program_api import Program, command
from program_memory import run_directory
from standard_cleanroom_host import EntryRegistry, StandardCleanroomHost


def request(entry_id, *, session_id=None, entry_input=None):
    value = {"schema_version": 1, "entry_id": entry_id, "entry_input": entry_input or {}}
    if session_id:
        value["session_id"] = session_id
    return value


def receipt(response):
    return {"schema_version": 1, "entry_id": response["entry_id"],
            "session_id": response["session_id"], "observation": {
                "session_id": response["session_id"], "turn": response["turn"],
                "action_id": response["action_id"], "attempt": response["attempt"],
                "outcome": "succeeded", "result": {}, "error": "",
            }}


def registry(**handlers):
    value = EntryRegistry()
    for entry_id, handler in handlers.items():
        value.register(entry_id, handler)
    return value


def events(database, name="memory_saved"):
    with sqlite3.connect(database) as db:
        return db.execute("SELECT COUNT(*) FROM events WHERE event_type=?", (name,)).fetchone()[0]


@pytest.mark.parametrize("value", [None, True, "operator reviewed", 17, 1.25,
                                    [1, "corner", None, {"accepted": False}],
                                    {"corners": [[1, 2], [3, 4]], "label": "plate", "notes": None}])
def test_named_json_value_survives_separate_invocation_and_host_reopen(tmp_path, value):
    database = tmp_path / "machine.sqlite3"

    def save(context):
        p = Program(context)
        p.publish("calibration.plate", context.entry_input["value"])
        return p.done(saved=True)

    def read(context):
        p = Program(context)
        return p.done(value=p.shared("calibration.plate", "missing"))

    entries = registry(Save=save, Read=read)
    with_host = StandardCleanroomHost(database, entries)
    saved = with_host.run(request("Save", entry_input={"value": value}))
    assert saved["status"] == "done", saved
    assert with_host._store.named_memory() == {"calibration.plate": {"revision": 1, "value": value}}
    with_host.close()
    host = StandardCleanroomHost(database, entries)
    try:
        loaded = host.run(request("Read"))
        assert loaded["status"] == "done", loaded
        assert loaded["session_id"] != saved["session_id"]
        assert loaded["summary"] == {"value": value}
        assert events(database) == 1
        assert host._store.verify_event_chain(saved["session_id"])
        assert host._store.verify_event_chain(loaded["session_id"])
    finally:
        host.close()


def test_writes_commit_with_decision_and_duplicate_receipt_does_not_repeat_them(tmp_path):
    database = tmp_path / "machine.sqlite3"
    observed_before_commit = []

    def step(context):
        p = Program(context)
        if p.phase == "_sequence":
            assert p.shared("calibration.plate") == {"stage": "draft"}
        continuing = p.continue_sequence()
        if continuing is not None:
            return continuing
        if p.phase == "start":
            p.publish("calibration.plate", {"stage": "draft"})
            with sqlite3.connect(database) as db:
                observed_before_commit.append(db.execute(
                    "SELECT value_json FROM shared_domain_state WHERE domain_key='named:calibration.plate'"
                ).fetchone())
            return p.sequence([command("message", text="First"), command("message", text="Second")], "finish")
        p.publish("calibration.plate", {"stage": "reviewed"})
        return p.done()

    host = StandardCleanroomHost(database, registry(Save=step))
    try:
        first = host.run(request("Save"))
        assert first["status"] == "command", first
        assert observed_before_commit == [None]
        assert host._store.named_memory()["calibration.plate"] == {"revision": 1, "value": {"stage": "draft"}}
        first_receipt = receipt(first)
        second = host.run(first_receipt)
        assert second["status"] == "command", second
        duplicate = host.run(first_receipt)
        assert duplicate["action_id"] == second["action_id"]
        assert duplicate["attempt"] == second["attempt"] + 1
        assert events(database) == 1
        host.close()
        host = StandardCleanroomHost(database, registry(Save=step))
        done = host.run(receipt(duplicate))
        assert done["status"] == "done", done
        assert host._store.named_memory()["calibration.plate"] == {"revision": 2, "value": {"stage": "reviewed"}}
        assert events(database) == 2
        duplicate_finish = host.run(receipt(duplicate))
        assert duplicate_finish == done
        assert events(database) == 2
        assert host._store.verify_event_chain(done["session_id"])
    finally:
        host.close()


def test_concurrent_stale_writer_errors_without_overwrite_or_partial_memory_commit(tmp_path):
    database = tmp_path / "machine.sqlite3"

    def step(context):
        p = Program(context)
        if p.phase == "start":
            assert p.shared("calibration.plate") is None
            return p.send(command("message", text="Review calibration"), "save")
        # A conflict on the second record must roll back the first too.
        p.publish("writer." + context.session_id, "should commit with plate only")
        p.publish("calibration.plate", {"writer": context.session_id})
        return p.done()

    entries = registry(Save=step)
    first_host, second_host = StandardCleanroomHost(database, entries), StandardCleanroomHost(database, entries)
    try:
        first = first_host.run(request("Save", session_id="writer-a"))
        second = second_host.run(request("Save", session_id="writer-b"))
        assert first["status"] == second["status"] == "command"
        for response in (first, second):
            state = first_host._store.get_session(response["session_id"]).domain_state
            assert state["_shared_reads"]["calibration.plate"]["revision"] == 0
        assert first_host.run(receipt(first))["status"] == "done"
        failed = second_host.run(receipt(second))
        assert failed["status"] == "error", failed
        assert "expected revision 0, found 1" in failed["error_message"]
        assert failed["command"] == {} and failed["action_id"] == ""
        memory = first_host._store.named_memory()
        assert memory["calibration.plate"] == {"revision": 1, "value": {"writer": "writer-a"}}
        assert "writer.writer-a" in memory and "writer.writer-b" not in memory
        assert events(database) == 2
        assert second_host._store.get_session("writer-b").status == "error"
        failed_reads = second_host._store.get_session("writer-b").domain_state["_shared_reads"]
        assert failed_reads["calibration.plate"] == {"revision": 0, "value": None}
        assert failed_reads["writer.writer-b"] == {"revision": 0, "value": None}
        assert second_host._store.pending_action("writer-b") is None
        assert second_host.run(receipt(second)) == failed
        assert first_host._store.verify_event_chain("writer-a")
        assert second_host._store.verify_event_chain("writer-b")
    finally:
        first_host.close()
        second_host.close()


def test_multiple_publishes_in_one_decision_commit_one_final_revision(tmp_path):
    database = tmp_path / "machine.sqlite3"

    def step(context):
        p = Program(context)
        p.publish("calibration.plate", {"draft": True})
        p.publish("calibration.plate", {"reviewed": True})
        decision = p.done()
        # Constructing the decision must not mutate the uncommitted read cache.
        assert p.memory["_shared_reads"]["calibration.plate"] == {"revision": 0, "value": None}
        return decision

    host = StandardCleanroomHost(database, registry(Save=step))
    try:
        result = host.run(request("Save"))
        assert result["status"] == "done", result
        expected = {"revision": 1, "value": {"reviewed": True}}
        assert host._store.named_memory()["calibration.plate"] == expected
        assert host._store.get_session(result["session_id"]).domain_state["_shared_reads"]["calibration.plate"] == expected
        assert events(database) == 1
    finally:
        host.close()


@pytest.mark.parametrize("exit_mode", ["cancel", "raise", "invalid_decision"])
def test_uncommitted_publish_does_not_leak_from_cancelled_or_failed_program(tmp_path, exit_mode):
    database = tmp_path / "machine.sqlite3"

    def step(context):
        p = Program(context)
        p.publish("calibration.plate", {"not_reviewed": True})
        if exit_mode == "cancel":
            return p.cancel()
        if exit_mode == "raise":
            raise ValueError("Review failed")
        return {"status": "invalid", "memory_writes": p._memory_writes}

    host = StandardCleanroomHost(database, registry(Save=step))
    try:
        result = host.run(request("Save"))
        assert result["status"] == ("cancelled" if exit_mode == "cancel" else "error"), result
        assert host._store.named_memory() == {}
        assert events(database) == 0
    finally:
        host.close()


def test_direct_program_has_no_legacy_memory_and_shared_reads_are_detached(tmp_path):
    database = tmp_path / "machine.sqlite3"
    compatibility = {"log/cleanroom_memory.json": {"legacy": True}}

    def seed(context):
        p = Program(context)
        p.memory["compatibility_json_projections"] = compatibility
        p.publish("calibration.plate", {"corners": [[1, 2]], "reviewed": True})
        return p.done()

    seed.uses_compatibility_memory = True

    def direct(context):
        p = Program(context)
        assert "compatibility_json_projections" not in p.memory
        value = p.shared("calibration.plate")
        value["corners"][0][0] = 999
        return p.done(value=p.shared("calibration.plate"))

    host = StandardCleanroomHost(database, registry(Seed=seed, Direct=direct))
    try:
        assert host.run(request("Seed"))["status"] == "done"
        assert host._store.shared_compatibility_projections() == compatibility
        result = host.run(request("Direct"))
        assert result["status"] == "done", result
        assert result["summary"]["value"]["corners"] == [[1, 2]]
        assert host._store.named_memory()["calibration.plate"]["value"]["corners"] == [[1, 2]]
        assert "compatibility_json_projections" not in host._store.get_session(result["session_id"]).domain_state
    finally:
        host.close()


@pytest.mark.parametrize("escape", ["../outside", "nested/../../outside", "absolute", "other_drive"])
def test_program_files_rejects_escape_before_creating_directories(tmp_path, escape):
    database = tmp_path / "machine.sqlite3"
    outside = tmp_path / "outside"
    part = str(outside.resolve()) if escape == "absolute" else "Z:/outside" if escape == "other_drive" else escape

    def step(context):
        Program(context).files(part)
        raise AssertionError("An escaping path must have been rejected")

    host = StandardCleanroomHost(database, registry(Files=step))
    try:
        result = host.run(request("Files"))
        assert result["status"] == "error", result
        assert "escapes its run directory" in result["error_message"]
        assert not outside.exists()
        assert not (database.parent / "runs" / "outside").exists()
    finally:
        host.close()


def test_run_files_are_bounded_isolated_and_follow_database_relocation(tmp_path):
    old_database = tmp_path / "old installation" / "state" / "machine.sqlite3"
    old_database.parent.mkdir(parents=True)
    entry_id = "SUB_" + "LongProgramName_" * 7
    sessions = ("one-" + "a" * 100, "two-" + "a" * 100)
    first_root = run_directory(old_database, entry_id, sessions[0])
    second_root = run_directory(old_database, entry_id, sessions[1])
    assert first_root.parent == old_database.parent / "runs"
    assert len(first_root.name) <= 45
    assert first_root != second_root

    def step(context):
        p = Program(context)
        folder = p.files("captures")
        (folder / "proof.txt").write_text(context.session_id)
        if p.phase == "start":
            return p.send(command("message", text="Pause before relocation"), "finish")
        return p.done(folder=str(folder))

    entries = registry(Files=step)
    host = StandardCleanroomHost(old_database, entries)
    pending = host.run(request("Files", session_id="relocated-run"))
    assert pending["status"] == "command", pending
    actual_old_root = run_directory(old_database, "Files", "relocated-run")
    assert (actual_old_root / "captures/proof.txt").read_text() == "relocated-run"
    host.close()

    new_state = tmp_path / "new installation" / "state"
    shutil.copytree(old_database.parent, new_state)
    new_database = new_state / old_database.name
    host = StandardCleanroomHost(new_database, entries)
    try:
        result = host.run(receipt(pending))
        assert result["status"] == "done", result
        new_root = run_directory(new_database, "Files", "relocated-run")
        assert Path(result["summary"]["folder"]) == new_root / "captures"
        assert new_root.relative_to(new_state) == actual_old_root.relative_to(old_database.parent)
        assert (new_root / "captures/proof.txt").read_text() == "relocated-run"
        assert host._store.verify_event_chain("relocated-run")
    finally:
        host.close()
