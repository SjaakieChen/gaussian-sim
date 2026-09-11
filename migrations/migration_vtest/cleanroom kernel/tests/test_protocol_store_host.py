from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

from standard_cleanroom_host import (
    EntryContext,
    EntryDecision,
    EntryRegistry,
    StandardCleanroomHost,
    StandardCleanroomRuntime,
)
from standard_cleanroom_protocol import (
    ANALOG_ALLOWLIST,
    PROTOCOL_SCHEMA,
    STAGE_ALLOWLIST,
    ALL_10_STAGES,
    ProtocolError,
    canonical_json,
    normalize_command,
    normalize_observation,
    render_command,
)
from standard_cleanroom_store import StandardCleanroomStore
from standard_cleanroom_virtual_machine import OfflineVirtualMachine

ENTRY_ID = "SUB_CleanroomMoveBothBallsToSafePosition_Guarded"


def _request(
    *,
    session_id: str = "",
    observation: dict | None = None,
    entry_input: dict | None = None,
) -> dict:
    request = {
        "schema_version": PROTOCOL_SCHEMA,
        "entry_id": ENTRY_ID,
        "entry_input": entry_input or {"run": "offline-test"},
        "observation": observation,
    }
    if session_id:
        request["session_id"] = session_id
    return request


def _success(response: dict, result: dict | None = None) -> dict:
    return {
        "session_id": response["session_id"],
        "turn": response["turn"],
        "action_id": response["action_id"],
        "attempt": response["attempt"],
        "outcome": "succeeded",
        "result": result or {},
        "error": "",
    }


def _two_step_handler(context: EntryContext) -> EntryDecision:
    phase = context.domain_state.get("phase", "move")
    if phase == "move":
        context.domain_state["phase"] = "message"
        return EntryDecision.command_next(
            "move_stage",
            {
                "stage": "Align_Y1",
                "mode": "Relative",
                "start_position_um": 10.0,
                "target_um": 5.0,
                "velocity_um_s": 250.0,
                "wait_timeout_ms": 3000,
                "intent": "offline relative recovery test",
            },
            domain_state=context.domain_state,
            ui={"text": "Move once"},
        )
    if phase == "message":
        assert context.observation is not None
        assert context.observation["result"]["observed_position_um"] == 15.0
        context.domain_state["phase"] = "done"
        return EntryDecision.command_next(
            "message",
            {"text": "Move recorded"},
            domain_state=context.domain_state,
            ui={"text": "Record result"},
        )
    assert context.observation is not None
    return EntryDecision.done(
        {"final_position_um": 15.0},
        domain_state=context.domain_state,
        ui={"text": "Complete"},
    )


def _runtime(tmp_path: Path, handler=_two_step_handler):
    store = StandardCleanroomStore(tmp_path / "standard.sqlite3")
    registry = EntryRegistry()
    registry.register(ENTRY_ID, handler)
    return StandardCleanroomRuntime(store, registry), store


def test_protocol_commands_are_closed_typed_and_kernel_shaped() -> None:
    with pytest.raises(ProtocolError, match="unsupported command kind"):
        normalize_command({"kind": "raw_xml", "payload": {"xml": "anything"}})

    pose = normalize_command(
        {
            "kind": "snapshot_pose",
            "payload": {"profile": "stage_list", "stages": "all_10"},
        }
    )
    assert pose.payload["stages"] == "all_10"
    assert tuple(ALL_10_STAGES) == (
        "Camera_X",
        "Camera_Y",
        "Camera_Z",
        "Align_X1",
        "Align_Y1",
        "Align_Z1",
        "Align_X2",
        "Align_Y2",
        "Align_Z2",
        "Zoom",
    )

    settings = normalize_command({"kind": "snapshot_settings", "payload": {}})
    assert settings.payload["lines"] == list(ANALOG_ALLOWLIST)
    rendered = render_command(
        session_id="session-1",
        entry_id=ENTRY_ID,
        turn=0,
        action_id="action-1",
        command=settings,
        attempt=1,
    )
    assert rendered["payload"] == {}

    optics = normalize_command(
        {
            "kind": "set_optics",
            "payload": {
                "settings": {"Exposure": 500, "Illu_Coax": 0, "Illu_1": 0, "Illu_2": 0},
                "settle_ms": 50,
            },
        }
    )
    wire = render_command(
        session_id="session-1",
        entry_id=ENTRY_ID,
        turn=1,
        action_id="action-2",
        command=optics,
        attempt=1,
    )["payload"]
    assert wire == {
        "set_exposure": True,
        "exposure": 500.0,
        "set_illu_coax": True,
        "illu_coax": 0.0,
        "set_illu_1": True,
        "illu_1": 0.0,
        "set_illu_2": True,
        "illu_2": 0.0,
        "settle_ms": 50,
    }


def test_pending_before_return_and_relative_move_recovers_to_absolute_endpoint(
    tmp_path: Path,
) -> None:
    runtime, store = _runtime(tmp_path)
    first = runtime.turn(_request())
    assert first["status"] == "command", first["error_message"]
    assert first["command"]["kind"] == "move_stage"
    assert first["command"]["payload"] == {
        "stage": "Align_Y1",
        "target_um": 5.0,
        "mode": "Relative",
        "velocity_um_s": 250.0,
        "wait_timeout_ms": 3000,
    }
    assert first["recovery"] == {
        "is_recovery": False,
        "policy": "absolute_endpoint",
        "attempt": 1,
    }
    pending = store.pending_action(first["session_id"])
    assert pending is not None
    assert pending.payload["start_position_um"] == 10.0
    assert pending.payload["target_position_um"] == 15.0
    assert pending.dispatch_count == 1

    # Simulate loss after YASE may have executed the first command but before
    # Python receives an observation.
    recovery = runtime.turn(_request(session_id=first["session_id"]))
    assert recovery["action_id"] == first["action_id"]
    assert recovery["attempt"] == 2
    assert recovery["command"]["payload"]["mode"] == "Absolute"
    assert recovery["command"]["payload"]["target_um"] == 15.0
    assert recovery["recovery"]["policy"] == "absolute_endpoint"
    assert store.verify_event_chain(first["session_id"])


def test_identical_receipt_is_idempotent_conflict_emits_no_action_and_terminal_is_cached(
    tmp_path: Path,
) -> None:
    runtime, store = _runtime(tmp_path)
    first = runtime.turn(_request())
    recovery = runtime.turn(_request(session_id=first["session_id"]))
    move_receipt = _success(recovery, {"observed_position_um": 15.0})

    message = runtime.turn(
        _request(session_id=first["session_id"], observation=move_receipt)
    )
    assert message["command"] == {
        "kind": "message",
        "payload": {"text": "Move recorded"},
    }
    assert message["attempt"] == 1

    duplicate = runtime.turn(
        _request(session_id=first["session_id"], observation=move_receipt)
    )
    assert duplicate["action_id"] == message["action_id"]
    assert duplicate["attempt"] == 2
    assert duplicate["recovery"]["is_recovery"] is True

    before_conflict = store.pending_action(first["session_id"])
    assert before_conflict is not None
    conflicting_receipt = dict(move_receipt)
    conflicting_receipt["result"] = {"observed_position_um": 14.0}
    conflict = runtime.turn(
        _request(session_id=first["session_id"], observation=conflicting_receipt)
    )
    assert conflict["status"] == "error"
    assert conflict["command"] == {}
    after_conflict = store.pending_action(first["session_id"])
    assert after_conflict is not None
    assert after_conflict.action_id == before_conflict.action_id
    assert after_conflict.dispatch_count == before_conflict.dispatch_count

    done = runtime.turn(
        _request(
            session_id=first["session_id"],
            observation=_success(duplicate),
        )
    )
    assert done["status"] == "done"
    assert done["summary"] == {"final_position_um": 15.0}
    cached = runtime.turn(_request(session_id=first["session_id"]))
    assert cached == done
    counts = store.table_counts(first["session_id"])
    assert counts["actions"] == 2
    assert counts["observations"] == 2
    assert store.verify_event_chain(first["session_id"])


def test_recoverable_failed_observation_keeps_same_action_pending(
    tmp_path: Path,
) -> None:
    def handler(context: EntryContext) -> EntryDecision:
        if not context.domain_state:
            context.domain_state["issued"] = True
            return EntryDecision.command_next(
                "delay", {"milliseconds": 50}, domain_state=context.domain_state
            )
        return EntryDecision.cancelled(
            {"reason": "test"}, domain_state=context.domain_state
        )

    runtime, store = _runtime(tmp_path, handler)
    first = runtime.turn(_request())
    indeterminate = {
        "session_id": first["session_id"],
        "turn": first["turn"],
        "action_id": first["action_id"],
        "outcome": "indeterminate",
        "result": {},
        "error": "connection interrupted",
    }
    retry = runtime.turn(
        _request(session_id=first["session_id"], observation=indeterminate)
    )
    assert retry["status"] == "command"
    assert retry["action_id"] == first["action_id"]
    assert retry["attempt"] == 2
    assert retry["recovery"]["policy"] == "repeat"

    terminal = runtime.turn(
        _request(
            session_id=first["session_id"],
            observation=_success(retry, {"milliseconds": 50}),
        )
    )
    assert terminal["status"] == "cancelled"
    assert store.table_counts(first["session_id"])["observations"] == 2


def test_sqlite_schema_artifact_identity_and_hash_chain(tmp_path: Path) -> None:
    runtime, store = _runtime(tmp_path)
    first = runtime.turn(_request())
    artifact_id = store.record_artifact(
        session_id=first["session_id"],
        action_id=first["action_id"],
        kind="capture",
        relative_path="captures/frame.bmp",
        sha256="a" * 64,
        metadata={"attempt": 1},
    )
    assert (
        store.record_artifact(
            session_id=first["session_id"],
            action_id=first["action_id"],
            kind="capture",
            relative_path="captures/frame.bmp",
            sha256="a" * 64,
            metadata={"attempt": 1},
        )
        == artifact_id
    )
    with pytest.raises(Exception, match="different content"):
        store.record_artifact(
            session_id=first["session_id"],
            action_id=first["action_id"],
            kind="capture",
            relative_path="captures/frame.bmp",
            sha256="b" * 64,
            metadata={"attempt": 1},
        )
    assert store.verify_event_chain(first["session_id"])

    connection = sqlite3.connect(store.database_path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        revision_row = connection.execute(
            "SELECT revision_id,state_encoding,typeof(domain_state_json) "
            "FROM revisions ORDER BY revision_id DESC LIMIT 1"
        ).fetchone()
    finally:
        connection.close()
    assert {"sessions", "actions", "observations", "artifacts", "events"} <= tables
    assert revision_row is not None
    assert revision_row[1:] == (store.REVISION_ZLIB_ENCODING, "blob")
    assert (
        store.revision_state(revision_row[0])
        == store.get_session(first["session_id"]).domain_state
    )


def test_database_schema_one_json_revisions_migrate_losslessly(tmp_path: Path) -> None:
    runtime, store = _runtime(tmp_path)
    first = runtime.turn(_request())
    connection = sqlite3.connect(store.database_path)
    revision_rows = connection.execute(
        "SELECT revision_id,session_id,source_action_id,turn,state_hash,created_at_utc "
        "FROM revisions ORDER BY revision_id"
    ).fetchall()
    expected_states = {row[0]: store.revision_state(row[0]) for row in revision_rows}
    store.close()
    connection.executescript(
        """
        ALTER TABLE revisions RENAME TO revisions_schema_two;
        CREATE TABLE revisions (
            revision_id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            source_action_id TEXT REFERENCES actions(action_id),
            turn INTEGER NOT NULL,
            state_hash TEXT NOT NULL,
            domain_state_json TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );
        """
    )
    connection.executemany(
        "INSERT INTO revisions(revision_id,session_id,source_action_id,turn,state_hash,"
        "domain_state_json,created_at_utc) VALUES(?,?,?,?,?,?,?)",
        [
            (*row[:5], canonical_json(expected_states[row[0]]), row[5])
            for row in revision_rows
        ],
    )
    connection.executescript(
        "DROP TABLE revisions_schema_two; PRAGMA user_version = 1;"
    )
    connection.close()

    migrated = StandardCleanroomStore(tmp_path / "standard.sqlite3")
    with sqlite3.connect(migrated.database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert {
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT state_encoding FROM revisions"
            )
        } == {migrated.REVISION_JSON_ENCODING}
    for revision_id, state in expected_states.items():
        assert migrated.revision_state(revision_id) == state
    assert (
        migrated.get_session(first["session_id"]).domain_state
        == expected_states[revision_rows[-1][0]]
    )
    migrated.close()


def test_tmpython_boundary_has_offline_fallback_and_returns_error_envelope(
    tmp_path: Path,
) -> None:
    registry = EntryRegistry()
    registry.register(ENTRY_ID, _two_step_handler)
    host = StandardCleanroomHost(tmp_path / "host.sqlite3", registry)
    invalid = host.run(
        {
            "schema_version": "1",
            "entry_id": ENTRY_ID,
            "entry_input": {},
            "observation": None,
        }
    )
    assert invalid["status"] == "error"
    assert invalid["command"] == {}
    assert invalid["error_type"] == 1
    assert "integer 1" in invalid["error_message"]


def test_direct_observation_validation_accepts_nested_session_id() -> None:
    value = normalize_observation(
        {
            "session_id": "session-1",
            "turn": 0,
            "action_id": "action-1",
            "attempt": 1,
            "outcome": "succeeded",
            "result": {"camera_machine_x_um": 1.0},
            "error": "",
        }
    )
    assert value["session_id"] == "session-1"


FAULT_COMMANDS = (
    ("snapshot_pose", {"profile": "fiducial_status"}),
    ("snapshot_settings", {}),
    (
        "move_stage",
        {
            "stage": "Align_Y1",
            "mode": "relative",
            "start_position_um": 10.0,
            "delta_um": 5.0,
            "velocity_um_s": 250.0,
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
        },
    ),
    ("capture_frame", {}),
    ("delay", {"milliseconds": 50}),
    ("message", {"text": "offline fault test"}),
    (
        "choice",
        {
            "prompt": "Continue?",
            "title": "Offline fault test",
            "options": ["Continue", "Cancel"],
        },
    ),
)


def _single_command_handler(kind: str, payload: dict):
    def step(context: EntryContext) -> EntryDecision:
        state = dict(context.domain_state)
        if not state.get("issued"):
            state.update(
                {
                    "issued": True,
                    "compatibility_json_projections": {
                        "log/fault_evidence.json": {
                            "schema_version": 1,
                            "records": [{"evidence_id": f"{kind}-once"}],
                        }
                    },
                }
            )
            return EntryDecision.command_next(kind, payload, domain_state=state)
        assert context.observation is not None
        state["observed_action_id"] = context.observation["action_id"]
        state["artifacts"] = [
            {
                "kind": "fault_evidence",
                "relative_path": f"evidence/{kind}.json",
                "sha256": "c" * 64,
                "metadata": {"source": "fault-test", "command_kind": kind},
            }
        ]
        return EntryDecision.done({"message": f"{kind} complete"}, domain_state=state)

    return step


def _entry_request(
    entry_id: str,
    *,
    session_id: str = "",
    observation: dict | None = None,
) -> dict:
    request = {
        "schema_version": 1,
        "entry_id": entry_id,
        "observation": observation,
    }
    if session_id:
        request["session_id"] = session_id
    else:
        request["entry_input"] = {"fault_injection": True}
    return request


@pytest.mark.parametrize(
    ("kind", "payload"), FAULT_COMMANDS, ids=[item[0] for item in FAULT_COMMANDS]
)
def test_every_command_survives_restart_before_effect_and_after_receipt(
    kind: str, payload: dict, tmp_path: Path
) -> None:
    entry_id = f"fault_{kind}"
    registry = EntryRegistry()
    registry.register(entry_id, _single_command_handler(kind, payload))
    database = tmp_path / f"{kind}.sqlite3"

    first_host = StandardCleanroomHost(database, registry)
    first = first_host.run(_entry_request(entry_id))
    first_host.close()
    assert first["status"] == "command"
    assert first["attempt"] == 1

    # Process reconstruction after the command was committed/returned but
    # before the backend effect.  The same durable action is recovered.
    restarted_host = StandardCleanroomHost(database, registry)
    recovered = restarted_host.run(
        _entry_request(entry_id, session_id=first["session_id"])
    )
    restarted_host.close()
    assert recovered["action_id"] == first["action_id"]
    assert recovered["attempt"] == 2
    assert recovered["recovery"]["is_recovery"] is True

    machine = OfflineVirtualMachine(positions_um={"Align_Y1": 10.0})
    receipt_request = machine.execute(recovered)
    if kind == "move_stage":
        assert recovered["command"]["payload"]["mode"] == "Absolute"
        assert recovered["command"]["payload"]["target_um"] == 15.0
        assert machine.positions_um["Align_Y1"] == 15.0

    # Commit the receipt directly, then reconstruct the host before the
    # adapter consumes it.  It must consume the one unhandled observation and
    # finish without issuing the command again.
    store = StandardCleanroomStore(database)
    observation = dict(receipt_request["observation"])
    observation.pop("session_id")
    accepted = store.accept_observation(
        session_id=first["session_id"], observation=observation
    )
    assert accepted.disposition == "accepted"
    assert accepted.completes_action is True
    store.close()

    after_receipt_host = StandardCleanroomHost(database, registry)
    terminal = after_receipt_host.run(
        _entry_request(entry_id, session_id=first["session_id"])
    )
    after_receipt_host.close()
    assert terminal["status"] == "done"
    assert machine.effect_count_by_action.get(first["action_id"], 0) <= 1

    # Lost terminal response and a stale identical receipt both return the
    # cached terminal and create no new action, observation, or evidence item.
    cache_host = StandardCleanroomHost(database, registry)
    assert cache_host.run(receipt_request) == terminal
    assert (
        cache_host.run(_entry_request(entry_id, session_id=first["session_id"]))
        == terminal
    )
    cache_host.close()

    connection = sqlite3.connect(database)
    try:
        assert connection.execute("SELECT COUNT(*) FROM actions").fetchone()[0] == 1
        assert (
            connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
        )
        assert connection.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 3
        shared = connection.execute(
            "SELECT revision,value_json FROM shared_domain_state "
            "WHERE domain_key='compatibility_json_projections'"
        ).fetchone()
    finally:
        connection.close()
    assert shared is not None
    assert shared[0] == 2
    projections = json.loads(shared[1])
    assert projections["log/fault_evidence.json"]["records"] == [
        {"evidence_id": f"{kind}-once"}
    ]
    connection = sqlite3.connect(database)
    try:
        artifact_count = connection.execute(
            "SELECT COUNT(*) FROM artifacts"
        ).fetchone()[0]
    finally:
        connection.close()
    assert artifact_count == (2 if kind == "capture_frame" else 1)


@pytest.mark.parametrize(
    ("kind", "payload"), FAULT_COMMANDS, ids=[item[0] for item in FAULT_COMMANDS]
)
def test_every_command_recovers_after_effect_when_receipt_is_lost(
    kind: str, payload: dict, tmp_path: Path
) -> None:
    entry_id = f"lost_receipt_{kind}"
    registry = EntryRegistry()
    registry.register(entry_id, _single_command_handler(kind, payload))
    database = tmp_path / f"lost_receipt_{kind}.sqlite3"
    machine = OfflineVirtualMachine(positions_um={"Align_Y1": 10.0})

    first_host = StandardCleanroomHost(database, registry)
    first = first_host.run(_entry_request(entry_id))
    dropped_receipt = machine.execute(first)
    first_host.close()
    assert dropped_receipt["observation"]["attempt"] == 1

    # The first machine effect happened, but its receipt never reached Python.
    # Recovery repeats inherently repeatable operations, reapplies absolute
    # settings, reopens the choice, repeats the unacknowledged grab, and turns
    # the one relative move into its committed absolute endpoint.
    restarted_host = StandardCleanroomHost(database, registry)
    recovered = restarted_host.run(
        _entry_request(entry_id, session_id=first["session_id"])
    )
    assert recovered["action_id"] == first["action_id"]
    assert recovered["attempt"] == 2
    assert recovered["recovery"]["is_recovery"] is True
    if kind == "move_stage":
        assert recovered["command"]["payload"]["mode"] == "Absolute"
        assert recovered["command"]["payload"]["target_um"] == 15.0
    elif kind == "set_optics":
        # Deliberate external drift after the lost receipt is reconciled by
        # replaying the absolute bundle; the success receipt is its fresh
        # post-apply readback rather than a cached first-attempt result.
        machine.settings["Exposure"] = 125.0
        machine.settings["Illu_1"] = 7.0

    accepted_receipt = machine.execute(recovered)
    if kind == "set_optics":
        assert accepted_receipt["observation"]["result"] == {
            "camera_exposure": 500.0,
            "camera_exposure_last_change_time": 2.0,
            "illu_coax": 0.0,
            "illu_coax_last_change_time": 2.0,
            "illu_1": 0.0,
            "illu_1_last_change_time": 2.0,
            "illu_2": 0.0,
            "illu_2_last_change_time": 2.0,
        }
    terminal = restarted_host.run(accepted_receipt)
    assert terminal["status"] == "done"
    restarted_host.close()

    assert [item["attempt"] for item in machine.trace] == [1, 2]
    assert {item["action_id"] for item in machine.trace} == {first["action_id"]}
    if kind == "move_stage":
        assert machine.positions_um["Align_Y1"] == 15.0
    elif kind == "set_optics":
        assert machine.settings == {
            "Exposure": 500.0,
            "Illu_Coax": 0.0,
            "Illu_1": 0.0,
            "Illu_2": 0.0,
        }
    elif kind == "capture_frame":
        assert machine.capture_count == 2

    check = StandardCleanroomStore(database)
    assert check.table_counts(first["session_id"])["actions"] == 1
    assert check.table_counts(first["session_id"])["observations"] == 1
    projections = check.shared_compatibility_projections()
    counts = check.table_counts(first["session_id"])
    check.close()
    assert projections["log/fault_evidence.json"]["records"] == [
        {"evidence_id": f"{kind}-once"}
    ]
    assert counts["artifacts"] == (2 if kind == "capture_frame" else 1)


def test_restart_after_schedule_before_dispatch_is_first_attempt(
    tmp_path: Path,
) -> None:
    entry_id = "scheduled_before_dispatch"
    registry = EntryRegistry()
    registry.register(entry_id, _single_command_handler("message", {"text": "once"}))
    database = tmp_path / "scheduled.sqlite3"
    store = StandardCleanroomStore(database)
    session, _ = store.create_or_get_session(
        entry_id=entry_id,
        session_id="scheduled-session",
        entry_input={"fault_injection": True},
    )
    action = store.schedule_command(
        session_id=session.session_id,
        source_action_id=None,
        domain_state={"issued": True},
        ui={},
        command={"kind": "message", "payload": {"text": "once"}},
    )
    assert action.dispatch_count == 0
    store.close()

    host = StandardCleanroomHost(database, registry)
    response = host.run(_entry_request(entry_id, session_id=session.session_id))
    host.close()
    assert response["action_id"] == action.action_id
    assert response["attempt"] == 1
    assert response["recovery"]["is_recovery"] is False


MALFORMED_RECEIPT_CASES = (
    "wrong_action",
    "wrong_turn",
    "future_attempt",
    "unknown_outcome",
    "non_object_result",
    "typed_result_mismatch",
    "mismatched_session",
)


@pytest.mark.parametrize("case", MALFORMED_RECEIPT_CASES)
def test_malformed_receipt_returns_no_command_and_preserves_pending_action(
    case: str, tmp_path: Path
) -> None:
    entry_id = f"malformed_{case}"
    registry = EntryRegistry()
    registry.register(entry_id, _single_command_handler("message", {"text": "pending"}))
    database = tmp_path / f"{case}.sqlite3"
    host = StandardCleanroomHost(database, registry)
    first = host.run(_entry_request(entry_id))
    before = host._store.pending_action(first["session_id"])
    assert before is not None
    observation = _success(first)
    if case == "wrong_action":
        observation["action_id"] = "action-other"
    elif case == "wrong_turn":
        observation["turn"] += 1
    elif case == "future_attempt":
        observation["attempt"] += 1
    elif case == "unknown_outcome":
        observation["outcome"] = "maybe"
    elif case == "non_object_result":
        observation["result"] = []
    elif case == "typed_result_mismatch":
        observation["result"] = {"displayed": True}
    elif case == "mismatched_session":
        observation["session_id"] = "different-session"

    response = host.run(
        {
            "schema_version": 1,
            "entry_id": entry_id,
            "session_id": first["session_id"],
            "observation": observation,
        }
    )
    assert response["status"] == "error"
    assert response["command"] == {}
    after = host._store.pending_action(first["session_id"])
    assert after is not None
    assert after.action_id == before.action_id
    assert after.dispatch_count == before.dispatch_count
    assert host._store.table_counts(first["session_id"])["observations"] == 0
    host.close()


def test_composite_capture_protocol_keeps_fixed_recipe_and_renders_closed_tokens() -> (
    None
):
    command = normalize_command(
        {
            "kind": "capture_frame",
            "payload": {
                "camera": "CAM_12",
                "filename": "python_vision_input.bmp",
                "capture_id": "optical_sample",
                "bracket_pose": True,
                "pose_stages": list(ALL_10_STAGES),
                "setting_lines": list(ANALOG_ALLOWLIST),
            },
        }
    )
    wire = render_command(
        session_id="session-1",
        entry_id=ENTRY_ID,
        turn=0,
        action_id="action-1",
        command=command,
        attempt=1,
    )["payload"]
    assert wire == {
        "camera": "CAM_12",
        "filename": "python_vision_input.bmp",
        "capture_id": "optical_sample",
        "bracket_pose": True,
        "pose_stages": "all_10",
        "setting_lines": "fixed_4",
    }
    with pytest.raises(ProtocolError, match="ordered all_10 or optical_4"):
        normalize_command(
            {
                "kind": "capture_frame",
                "payload": {
                    "bracket_pose": True,
                    "pose_stages": list(reversed(ALL_10_STAGES)),
                    "setting_lines": list(ANALOG_ALLOWLIST),
                },
            }
        )


def test_composite_capture_restart_repeats_only_the_unacknowledged_grab(
    tmp_path: Path,
) -> None:
    entry_id = "lost_receipt_composite_capture"
    payload = {
        "camera": "CAM_12",
        "filename": "python_vision_input.bmp",
        "capture_id": "optical_sample",
        "bracket_pose": True,
        "pose_stages": list(ALL_10_STAGES),
        "setting_lines": list(ANALOG_ALLOWLIST),
    }
    registry = EntryRegistry()
    registry.register(entry_id, _single_command_handler("capture_frame", payload))
    database = tmp_path / "composite.sqlite3"
    machine = OfflineVirtualMachine(
        positions_um={
            stage: float(index) for index, stage in enumerate(ALL_10_STAGES)
        },
        settings={"Exposure": 500.0, "Illu_Coax": 0.0, "Illu_1": 0.0, "Illu_2": 0.0},
    )

    first_host = StandardCleanroomHost(database, registry)
    first = first_host.run(_entry_request(entry_id))
    machine.execute(first)
    first_host.close()

    restarted = StandardCleanroomHost(database, registry)
    recovered = restarted.run(_entry_request(entry_id, session_id=first["session_id"]))
    assert recovered["attempt"] == 2
    assert recovered["command"]["payload"]["pose_stages"] == "all_10"
    assert recovered["command"]["payload"]["setting_lines"] == "fixed_4"
    receipt = machine.execute(recovered)
    result = receipt["observation"]["result"]
    assert tuple(result["settings"]) == ANALOG_ALLOWLIST
    assert tuple(result["after_pose"]) == ALL_10_STAGES
    terminal = restarted.run(receipt)
    restarted.close()

    assert terminal["status"] == "done"
    assert machine.capture_count == 2
    check = StandardCleanroomStore(database)
    assert check.table_counts(first["session_id"])["observations"] == 1
    assert check.table_counts(first["session_id"])["artifacts"] == 2
    check.close()


@pytest.mark.parametrize(
    ("command", "result", "message"),
    (
        (
            {"kind": "snapshot_pose", "payload": {"profile": "fiducial_status"}},
            {"fiducialed": 1},
            "fiducialed must be a boolean",
        ),
        (
            {"kind": "snapshot_settings", "payload": {}},
            {},
            "value for cam_12_ExpTime is required",
        ),
        (
            {
                "kind": "move_stage",
                "payload": {
                    "stage": "Align_Y1",
                    "mode": "absolute",
                    "target_position_um": 15.0,
                    "velocity_um_s": 250.0,
                    "wait_timeout_ms": 0,
                },
            },
            {},
            "stage readback is required",
        ),
        (
            {
                "kind": "set_optics",
                "payload": {"settings": {"Exposure": 500.0}, "settle_ms": 50},
            },
            {},
            "value for cam_12_ExpTime is required",
        ),
        (
            {"kind": "capture_frame", "payload": {}},
            {},
            "image reference must be a string",
        ),
        (
            {"kind": "delay", "payload": {"milliseconds": 50}},
            {"milliseconds": 49},
            "does not match delay command",
        ),
        (
            {"kind": "message", "payload": {"text": "hello"}},
            {"displayed": True},
            "for message must be empty",
        ),
        (
            {
                "kind": "choice",
                "payload": {"prompt": "Continue?", "options": ["Yes", "No"]},
            },
            {"selected_index": 3},
            "outside the choice",
        ),
    ),
    ids=(
        "snapshot_pose",
        "snapshot_settings",
        "move_stage",
        "set_optics",
        "capture_frame",
        "delay",
        "message",
        "choice",
    ),
)
def test_success_observation_result_is_typed_for_persisted_command(
    command: dict, result: dict, message: str
) -> None:
    with pytest.raises(ProtocolError, match=message):
        normalize_observation(
            {
                "turn": 0,
                "action_id": "action-1",
                "attempt": 1,
                "outcome": "succeeded",
                "result": result,
                "error": "",
            },
            expected_command=command,
        )
