"""Transactional SQLite state for the experimental standard cleanroom host."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
import zlib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from program_memory import MemoryConflict, validate_writes

from standard_cleanroom_protocol import (
    PROTOCOL_SCHEMA,
    ProtocolError,
    ReceiptConflict,
    SemanticCommand,
    action_id_for,
    canonical_json,
    json_copy,
    normalize_command,
    normalize_observation,
    recovery_policy,
    sha256_json,
    validate_entry_id,
    validate_session_id,
)


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _decode_object(text: str | None, name: str) -> dict[str, Any]:
    import json

    value = json.loads(text or "{}")
    if not isinstance(value, dict):
        raise ProtocolError(f"stored {name} is not an object")
    return value


@dataclass(frozen=True)
class SessionRecord:
    session_id: str
    entry_id: str
    status: str
    entry_input: dict[str, Any]
    domain_state: dict[str, Any]
    ui: dict[str, Any]
    next_turn: int
    summary: dict[str, Any]
    error: str


@dataclass(frozen=True)
class ActionRecord:
    action_id: str
    session_id: str
    turn: int
    kind: str
    payload: dict[str, Any]
    command_hash: str
    status: str
    dispatch_count: int
    recovery_policy: str
    handled: bool

    @property
    def command(self) -> SemanticCommand:
        return normalize_command({"kind": self.kind, "payload": self.payload})


@dataclass(frozen=True)
class ReceiptResult:
    disposition: str
    observation: dict[str, Any]
    completes_action: bool
    action: ActionRecord


class StandardCleanroomStore:
    """Small durable journal with one serial action per session.

    All mutations use ``BEGIN IMMEDIATE`` transactions.  An action is inserted
    and committed before the host may return it, and every event is linked to
    the previous event hash for that session.
    """

    SCHEMA_VERSION = 2
    REVISION_JSON_ENCODING = "json-v1"
    REVISION_ZLIB_ENCODING = "zlib-json-v1"
    REVISION_RETENTION_POLICY = "terminal_metadata"
    REVISION_METADATA_KEYS = frozenset({
        "program_id", "program_digest", "pc", "awaiting", "internal_steps",
        "workflow_step", "phase", "capture_id", "python_workflow_version",
        "adapter_schema_version", "run_id", "run_storage",
    })

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()
        self._restore_archive_catalog()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA synchronous = FULL")
        return connection

    def close(self) -> None:
        return

    def __del__(
        self,
    ) -> None:  # pragma: no cover - best-effort interpreter shutdown cleanup.
        with suppress(sqlite3.Error):
            self.close()

    @contextmanager
    def _connection_scope(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection_scope() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def _initialize(self) -> None:
        connection = self._connect()
        existing_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if existing_version == self.SCHEMA_VERSION:
            connection.close()
            return
        if existing_version not in {0, 1}:
            connection.close()
            raise ProtocolError(
                f"unsupported standard cleanroom database schema {existing_version}"
            )
        if existing_version == 1:
            with self._transaction() as connection:
                columns = {
                    str(row["name"])
                    for row in connection.execute("PRAGMA table_info(revisions)")
                }
                if "state_encoding" not in columns:
                    connection.execute(
                        "ALTER TABLE revisions ADD COLUMN state_encoding TEXT NOT NULL "
                        f"DEFAULT '{self.REVISION_JSON_ENCODING}'"
                    )
                connection.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
            connection.close()
            return
        # WAL mode is durable database metadata.  Set it only while creating
        # the database instead of taking the journal-mode lock on every turn.
        connection.execute("PRAGMA journal_mode = WAL")
        with self._transaction() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    entry_id TEXT NOT NULL,
                    protocol_schema INTEGER NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('running','done','cancelled','error')),
                    entry_input_json TEXT NOT NULL,
                    domain_state_json TEXT NOT NULL,
                    ui_json TEXT NOT NULL,
                    next_turn INTEGER NOT NULL,
                    summary_json TEXT NOT NULL,
                    error_text TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL,
                    terminal_at_utc TEXT
                );

                CREATE TABLE IF NOT EXISTS actions (
                    action_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    turn INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    command_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','completed')),
                    dispatch_count INTEGER NOT NULL DEFAULT 0,
                    recovery_policy TEXT NOT NULL,
                    handled INTEGER NOT NULL DEFAULT 0,
                    last_outcome TEXT NOT NULL DEFAULT '',
                    created_at_utc TEXT NOT NULL,
                    completed_at_utc TEXT,
                    handled_at_utc TEXT,
                    UNIQUE(session_id, turn)
                );

                CREATE TABLE IF NOT EXISTS observations (
                    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    action_id TEXT NOT NULL REFERENCES actions(action_id),
                    turn INTEGER NOT NULL,
                    attempt INTEGER NOT NULL,
                    outcome TEXT NOT NULL,
                    observation_json TEXT NOT NULL,
                    receipt_hash TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE(action_id, attempt)
                );

                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    action_id TEXT REFERENCES actions(action_id),
                    kind TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    UNIQUE(session_id, relative_path)
                );

                CREATE TABLE IF NOT EXISTS revisions (
                    revision_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    source_action_id TEXT REFERENCES actions(action_id),
                    turn INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    domain_state_json BLOB NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    state_encoding TEXT NOT NULL CHECK(
                        state_encoding IN ('json-v1','zlib-json-v1')
                    )
                );

                CREATE TABLE IF NOT EXISTS shared_domain_state (
                    domain_key TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    value_json TEXT NOT NULL,
                    source_session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    updated_at_utc TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS events (
                    session_id TEXT NOT NULL REFERENCES sessions(session_id),
                    event_index INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    previous_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    PRIMARY KEY(session_id, event_index),
                    UNIQUE(session_id, event_hash)
                );

                CREATE UNIQUE INDEX IF NOT EXISTS one_pending_action_per_session
                    ON actions(session_id) WHERE status = 'pending';
                CREATE UNIQUE INDEX IF NOT EXISTS one_unhandled_action_per_session
                    ON actions(session_id) WHERE status = 'completed' AND handled = 0;
                """
            )
            connection.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
        connection.close()

    @staticmethod
    def new_session_id(entry_id: str) -> str:
        return f"{validate_entry_id(entry_id)}-{uuid.uuid4().hex}"

    @staticmethod
    def _record_revision(
        connection: sqlite3.Connection,
        *,
        session_id: str,
        source_action_id: str | None,
        turn: int,
        state: Mapping[str, Any],
        created_at_utc: str,
    ) -> None:
        state_json = canonical_json(dict(state))
        state_bytes = state_json.encode("utf-8")
        compressed = sqlite3.Binary(zlib.compress(state_bytes))
        connection.execute(
            "INSERT INTO revisions(session_id,source_action_id,turn,state_hash,"
            "domain_state_json,created_at_utc,state_encoding) VALUES(?,?,?,?,?,?,?)",
            (
                session_id,
                source_action_id,
                int(turn),
                hashlib.sha256(state_bytes).hexdigest(),
                compressed,
                created_at_utc,
                StandardCleanroomStore.REVISION_ZLIB_ENCODING,
            ),
        )

    @classmethod
    def _decode_revision_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        encoding = str(row["state_encoding"] or cls.REVISION_JSON_ENCODING)
        payload = row["domain_state_json"]
        if encoding == cls.REVISION_JSON_ENCODING:
            state = _decode_object(payload, "revision domain_state")
        elif encoding == cls.REVISION_ZLIB_ENCODING:
            if not isinstance(payload, bytes):
                raise ProtocolError("compressed revision state is not a SQLite BLOB")
            try:
                text = zlib.decompress(payload).decode("utf-8")
            except (UnicodeDecodeError, zlib.error) as exc:
                raise ProtocolError("compressed revision state is corrupt") from exc
            state = _decode_object(text, "revision domain_state")
        else:
            raise ProtocolError(f"unsupported revision encoding {encoding!r}")
        if sha256_json(state) != str(row["state_hash"]):
            raise ProtocolError("revision state hash does not match its payload")
        return state

    @staticmethod
    def _handoff_projections(state: Mapping[str, Any]) -> dict[str, Any] | None:
        projections = state.get("compatibility_json_projections")
        if not isinstance(projections, Mapping):
            return None
        clean = json_copy(dict(projections))
        # This filtering belongs to the established cleanroom workflow, not
        # arbitrary programs that happen to use the generic projection store.
        if state.get("python_workflow_version") == 1 or state.get("adapter_schema_version"):
            from standard_cleanroom_run_storage import HANDOFF_KEYS
            clean = {key: value for key, value in clean.items() if key in HANDOFF_KEYS}
        return clean

    @staticmethod
    def _publish_shared_domain_state(
        connection: sqlite3.Connection,
        *,
        session_id: str,
        state: Mapping[str, Any],
        updated_at_utc: str,
        previous_state: Mapping[str, Any] | None = None,
        compatibility_base: Mapping[str, Any] | None = None,
    ) -> None:
        clean = StandardCleanroomStore._handoff_projections(state)
        if clean is None:
            return
        current = connection.execute(
            "SELECT revision,value_json FROM shared_domain_state WHERE domain_key = ?",
            ("compatibility_json_projections",),
        ).fetchone()
        current_value = {} if current is None else _decode_object(
            current["value_json"], "shared compatibility projections"
        )
        current_value = StandardCleanroomStore._handoff_projections({
            **state, "compatibility_json_projections": current_value,
        }) or {}
        if compatibility_base is None:
            # Existing direct store callers and persisted sessions have no new
            # token to migrate: their previous session document is the baseline.
            baseline = StandardCleanroomStore._handoff_projections(previous_state or {})
            if baseline is None:
                baseline = current_value
        else:
            baseline = StandardCleanroomStore._handoff_projections({
                **state, "compatibility_json_projections": compatibility_base,
            })
        # A passive turn owns its session history, not the latest shared run.
        # In particular, cancelling A after B starts must not republish A.
        clean_hash = sha256_json(clean)
        baseline_hash = sha256_json(baseline)
        current_hash = sha256_json(current_value)
        if clean_hash == baseline_hash or clean_hash == current_hash:
            return
        if current_hash != baseline_hash:
            raise MemoryConflict(
                "Shared compatibility memory changed in another run; "
                "the requested update was not published"
            )
        revision = 1 if current is None else int(current["revision"]) + 1
        connection.execute(
            "INSERT INTO shared_domain_state(domain_key,revision,state_hash,value_json,"
            "source_session_id,updated_at_utc) VALUES(?,?,?,?,?,?) "
            "ON CONFLICT(domain_key) DO UPDATE SET revision=excluded.revision,"
            "state_hash=excluded.state_hash,value_json=excluded.value_json,"
            "source_session_id=excluded.source_session_id,updated_at_utc=excluded.updated_at_utc",
            (
                "compatibility_json_projections",
                revision,
                clean_hash,
                canonical_json(clean),
                session_id,
                updated_at_utc,
            ),
        )

    @staticmethod
    def _session_from_row(row: sqlite3.Row) -> SessionRecord:
        return SessionRecord(
            session_id=str(row["session_id"]),
            entry_id=str(row["entry_id"]),
            status=str(row["status"]),
            entry_input=_decode_object(row["entry_input_json"], "entry_input"),
            domain_state=_decode_object(row["domain_state_json"], "domain_state"),
            ui=_decode_object(row["ui_json"], "ui"),
            next_turn=int(row["next_turn"]),
            summary=_decode_object(row["summary_json"], "summary"),
            error=str(row["error_text"] or ""),
        )

    @staticmethod
    def _action_from_row(row: sqlite3.Row) -> ActionRecord:
        return ActionRecord(
            action_id=str(row["action_id"]),
            session_id=str(row["session_id"]),
            turn=int(row["turn"]),
            kind=str(row["kind"]),
            payload=_decode_object(row["payload_json"], "action payload"),
            command_hash=str(row["command_hash"]),
            status=str(row["status"]),
            dispatch_count=int(row["dispatch_count"]),
            recovery_policy=str(row["recovery_policy"]),
            handled=bool(row["handled"]),
        )

    def _append_event(
        self,
        connection: sqlite3.Connection,
        session_id: str,
        event_type: str,
        payload: Mapping[str, Any],
    ) -> str:
        previous = connection.execute(
            "SELECT event_index, event_hash FROM events WHERE session_id = ? "
            "ORDER BY event_index DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        event_index = 0 if previous is None else int(previous["event_index"]) + 1
        previous_hash = "0" * 64 if previous is None else str(previous["event_hash"])
        created = utc_now()
        clean_payload = json_copy(dict(payload))
        material = {
            "session_id": session_id,
            "event_index": event_index,
            "event_type": event_type,
            "payload": clean_payload,
            "previous_hash": previous_hash,
            "created_at_utc": created,
        }
        event_hash = sha256_json(material)
        connection.execute(
            "INSERT INTO events(session_id,event_index,event_type,payload_json,previous_hash,event_hash,created_at_utc) "
            "VALUES(?,?,?,?,?,?,?)",
            (
                session_id,
                event_index,
                event_type,
                canonical_json(clean_payload),
                previous_hash,
                event_hash,
                created,
            ),
        )
        return event_hash

    def create_or_get_session(
        self,
        *,
        entry_id: str,
        session_id: str | None,
        entry_input: Mapping[str, Any] | None,
    ) -> tuple[SessionRecord, bool]:
        entry_id = validate_entry_id(entry_id)
        clean_input = None if entry_input is None else json_copy(dict(entry_input))
        session_id = validate_session_id(
            session_id, allow_empty=True
        ) or self.new_session_id(entry_id)
        self._recover_published_session(session_id)
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if existing is not None:
                session = self._session_from_row(existing)
                if "_durable_archive" in session.domain_state:
                    session = self._session_from_row(self._read_session_archive(session)["session"])
                if session.entry_id != entry_id:
                    raise ReceiptConflict(
                        f"session {session_id!r} belongs to entry {session.entry_id!r}, not {entry_id!r}"
                    )
                if clean_input is not None and canonical_json(
                    session.entry_input
                ) != canonical_json(clean_input):
                    raise ReceiptConflict(
                        "entry_input changed inside an existing session"
                    )
                return session, False
            clean_input = clean_input or {}
            now = utc_now()
            connection.execute(
                "INSERT INTO sessions(session_id,entry_id,protocol_schema,status,entry_input_json,"
                "domain_state_json,ui_json,next_turn,summary_json,error_text,created_at_utc,updated_at_utc) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    entry_id,
                    PROTOCOL_SCHEMA,
                    "running",
                    canonical_json(clean_input),
                    canonical_json({}),
                    canonical_json({}),
                    0,
                    canonical_json({}),
                    "",
                    now,
                    now,
                ),
            )
            self._append_event(
                connection,
                session_id,
                "session_created",
                {"entry_id": entry_id, "entry_input": clean_input},
            )
            self._record_revision(
                connection,
                session_id=session_id,
                source_action_id=None,
                turn=-1,
                state={},
                created_at_utc=now,
            )
            row = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            assert row is not None
            return self._session_from_row(row), True

    def get_session(self, session_id: str) -> SessionRecord:
        session_id = validate_session_id(session_id)
        self._recover_published_session(session_id)
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            raise ProtocolError(f"unknown session_id {session_id!r}")
        session = self._session_from_row(row)
        if "_durable_archive" in session.domain_state:
            return self._session_from_row(self._read_session_archive(session)["session"])
        return session

    def shared_compatibility_projections(self) -> dict[str, Any]:
        """Return the latest cross-entry JSON compatibility projection.

        Active writes are transactional in SQLite; completed publications are
        rebuilt from the verified evidence catalog when the cache is missing.
        """

        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT value_json FROM shared_domain_state WHERE domain_key = ?",
                ("compatibility_json_projections",),
            ).fetchone()
        if row is None:
            return {}
        return _decode_object(row["value_json"], "shared compatibility projections")

    def named_memory(self) -> dict[str, Any]:
        """Versioned project records. Reading never imports an application module."""
        with self._connection_scope() as connection:
            rows = connection.execute(
                "SELECT domain_key,revision,value_json FROM shared_domain_state WHERE domain_key LIKE 'named:%'"
            ).fetchall()
        import json
        return {str(row["domain_key"])[6:]: {"revision": int(row["revision"]),
                "value": json.loads(row["value_json"])} for row in rows}

    def _publish_named_memory(self, connection, writes, session_id, now):
        for name, record in validate_writes(writes).items():
            key = "named:" + name
            row = connection.execute("SELECT revision FROM shared_domain_state WHERE domain_key=?", (key,)).fetchone()
            current = 0 if row is None else int(row["revision"])
            if current != record["expected_revision"]:
                raise MemoryConflict(f"Saved memory {name!r} changed in another run; expected revision {record['expected_revision']}, found {current}")
            value = record["value"]
            connection.execute(
                "INSERT INTO shared_domain_state(domain_key,revision,state_hash,value_json,source_session_id,updated_at_utc) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(domain_key) DO UPDATE SET revision=excluded.revision,"
                "state_hash=excluded.state_hash,value_json=excluded.value_json,source_session_id=excluded.source_session_id,updated_at_utc=excluded.updated_at_utc",
                (key,current+1,sha256_json(value),canonical_json(value),session_id,now))
            self._append_event(connection,session_id,"memory_saved",{"name":name,"revision":current+1,"value":value})

    def revision_state(self, revision_id: int) -> dict[str, Any]:
        """Verify a saved revision, or its explicitly marked terminal metadata.

        Completed sessions retain their full final state in their evidence file.
        Their intermediate working snapshots no longer retain variable values.
        """

        if (
            isinstance(revision_id, bool)
            or not isinstance(revision_id, int)
            or revision_id <= 0
        ):
            raise ProtocolError("revision_id must be a positive integer")
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT state_hash,domain_state_json,state_encoding FROM revisions "
                "WHERE revision_id = ?",
                (revision_id,),
            ).fetchone()
        if row is None:
            row = self._find_archived_row("revisions", "revision_id", revision_id)
            if row is None:
                raise ProtocolError(f"unknown revision_id {revision_id}")
        return self._decode_revision_row(row)

    def pending_action(self, session_id: str) -> ActionRecord | None:
        session_id = validate_session_id(session_id)
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE session_id = ? AND status = 'pending'",
                (session_id,),
            ).fetchone()
        return None if row is None else self._action_from_row(row)

    def unhandled_action(
        self, session_id: str
    ) -> tuple[ActionRecord, dict[str, Any]] | None:
        session_id = validate_session_id(session_id)
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT a.*, o.observation_json FROM actions a "
                "JOIN observations o ON o.action_id = a.action_id "
                "WHERE a.session_id = ? AND a.status = 'completed' AND a.handled = 0 "
                "ORDER BY o.attempt DESC LIMIT 1",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return self._action_from_row(row), _decode_object(
            row["observation_json"], "observation"
        )

    def action_by_id(self, action_id: str) -> ActionRecord:
        action_id = validate_session_id(action_id)
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
        if row is None:
            row = self._find_archived_row("actions", "action_id", action_id)
            if row is None:
                raise ProtocolError(f"unknown action_id {action_id!r}")
        return self._action_from_row(row)

    def schedule_command(
        self,
        *,
        session_id: str,
        source_action_id: str | None,
        domain_state: Mapping[str, Any],
        ui: Mapping[str, Any] | None,
        command: SemanticCommand | Mapping[str, Any],
        dispatch_immediately: bool = False,
        memory_writes: Mapping[str, Any] | None = None,
        compatibility_base: Mapping[str, Any] | None = None,
    ) -> ActionRecord:
        session_id = validate_session_id(session_id)
        normalized = normalize_command(command)
        clean_state = json_copy(dict(domain_state))
        clean_ui = json_copy(dict(ui or {}))
        with self._transaction() as connection:
            session_row = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if session_row is None:
                raise ProtocolError(f"unknown session_id {session_id!r}")
            if str(session_row["status"]) != "running":
                raise ProtocolError("cannot schedule a command for a terminal session")
            pending = connection.execute(
                "SELECT * FROM actions WHERE session_id = ? AND status = 'pending'",
                (session_id,),
            ).fetchone()
            if pending is not None:
                return self._action_from_row(pending)
            if source_action_id is None:
                prior = connection.execute(
                    "SELECT COUNT(*) AS count FROM actions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
                if int(prior["count"]) != 0:
                    raise ProtocolError(
                        "initial decision cannot follow an existing action"
                    )
            else:
                source = connection.execute(
                    "SELECT * FROM actions WHERE action_id = ? AND session_id = ?",
                    (source_action_id, session_id),
                ).fetchone()
                if source is None or source["status"] != "completed":
                    raise ProtocolError("source action is not completed")
                if bool(source["handled"]):
                    next_row = connection.execute(
                        "SELECT * FROM actions WHERE session_id = ? AND turn > ? ORDER BY turn LIMIT 1",
                        (session_id, int(source["turn"])),
                    ).fetchone()
                    if next_row is not None:
                        return self._action_from_row(next_row)
                    raise ProtocolError("source action was already handled")
            turn = int(session_row["next_turn"])
            action_id = action_id_for(session_id, turn, normalized)
            now = utc_now()
            self._publish_named_memory(connection, memory_writes, session_id, now)
            command_value = normalized.as_dict()
            connection.execute(
                "INSERT INTO actions(action_id,session_id,turn,kind,payload_json,command_hash,status,"
                "dispatch_count,recovery_policy,handled,created_at_utc) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    action_id,
                    session_id,
                    turn,
                    normalized.kind,
                    canonical_json(normalized.payload),
                    sha256_json(command_value),
                    "pending",
                    1 if dispatch_immediately else 0,
                    recovery_policy(normalized),
                    0,
                    now,
                ),
            )
            if source_action_id is not None:
                connection.execute(
                    "UPDATE actions SET handled = 1, handled_at_utc = ? WHERE action_id = ?",
                    (now, source_action_id),
                )
            connection.execute(
                "UPDATE sessions SET domain_state_json = ?, ui_json = ?, next_turn = ?, updated_at_utc = ? "
                "WHERE session_id = ?",
                (
                    canonical_json(clean_state),
                    canonical_json(clean_ui),
                    turn + 1,
                    now,
                    session_id,
                ),
            )
            self._record_revision(
                connection,
                session_id=session_id,
                source_action_id=source_action_id,
                turn=turn,
                state=clean_state,
                created_at_utc=now,
            )
            self._register_state_artifacts(
                connection,
                session_id=session_id,
                action_id=source_action_id,
                state=clean_state,
                created_at_utc=now,
            )
            self._publish_shared_domain_state(
                connection,
                session_id=session_id,
                state=clean_state,
                updated_at_utc=now,
                previous_state=(self._session_from_row(session_row).domain_state
                                if source_action_id is not None else None),
                compatibility_base=compatibility_base,
            )
            self._append_event(
                connection,
                session_id,
                "command_scheduled",
                {
                    "action_id": action_id,
                    "turn": turn,
                    "command": command_value,
                    "recovery_policy": recovery_policy(normalized),
                },
            )
            if dispatch_immediately:
                self._append_event(
                    connection,
                    session_id,
                    "command_dispatched",
                    {
                        "action_id": action_id,
                        "turn": turn,
                        "attempt": 1,
                        "recovery": False,
                        "recovery_policy": recovery_policy(normalized),
                    },
                )
            row = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            assert row is not None
            return self._action_from_row(row)

    def mark_dispatched(self, action_id: str) -> ActionRecord:
        action_id = validate_session_id(action_id)
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if row is None or row["status"] != "pending":
                raise ProtocolError("only a pending action may be dispatched")
            attempt = int(row["dispatch_count"]) + 1
            connection.execute(
                "UPDATE actions SET dispatch_count = ? WHERE action_id = ?",
                (attempt, action_id),
            )
            self._append_event(
                connection,
                str(row["session_id"]),
                "command_dispatched",
                {
                    "action_id": action_id,
                    "turn": int(row["turn"]),
                    "attempt": attempt,
                    "recovery": attempt > 1,
                    "recovery_policy": str(row["recovery_policy"]),
                },
            )
            updated = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            assert updated is not None
            return self._action_from_row(updated)

    def accept_observation(
        self, *, session_id: str, observation: Mapping[str, Any]
    ) -> ReceiptResult:
        session_id = validate_session_id(session_id)
        raw = dict(observation)
        action_id = validate_session_id(raw.get("action_id"))
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if row is None:
                saved = connection.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                if saved is not None and "_durable_archive" in _decode_object(saved["domain_state_json"], "domain_state"):
                    document = self._read_session_archive(self._session_from_row(saved))
                    archived_action = next((item for item in document["tables"]["actions"] if item["action_id"] == action_id), None)
                    if archived_action is None:
                        raise ReceiptConflict("observation action does not belong to this archived session")
                    action = self._action_from_row(archived_action)
                    normalized = normalize_observation(raw, expected_attempt=action.dispatch_count, expected_command=action.command)
                    if (normalized["turn"] != action.turn or normalized["attempt"] > action.dispatch_count
                            or normalized.get("kind") not in {None, action.kind}):
                        raise ReceiptConflict("observation does not match its archived action")
                    receipt = next((item for item in document["tables"]["observations"]
                                    if item["action_id"] == action_id and item["attempt"] == normalized["attempt"]), None)
                    same = receipt is not None and receipt["receipt_hash"] == sha256_json(normalized)
                    return ReceiptResult("duplicate" if same else "conflict", normalized, same, action)
            if row is None or str(row["session_id"]) != session_id:
                raise ReceiptConflict(
                    "observation action does not belong to this session"
                )
            action = self._action_from_row(row)
            normalized = normalize_observation(
                raw,
                expected_attempt=action.dispatch_count,
                expected_command=action.command,
            )
            if normalized["turn"] != action.turn:
                raise ReceiptConflict("observation turn does not match its action")
            if normalized.get("kind") not in {None, action.kind}:
                raise ReceiptConflict("observation kind does not match its action")
            if normalized["attempt"] > action.dispatch_count:
                raise ReceiptConflict("observation attempt was never dispatched")
            receipt_hash = sha256_json(normalized)
            existing = connection.execute(
                "SELECT * FROM observations WHERE action_id = ? AND attempt = ?",
                (action_id, normalized["attempt"]),
            ).fetchone()
            if existing is not None:
                if str(existing["receipt_hash"]) != receipt_hash:
                    self._append_event(
                        connection,
                        session_id,
                        "observation_conflict",
                        {
                            "action_id": action_id,
                            "attempt": normalized["attempt"],
                            "received_hash": receipt_hash,
                            "stored_hash": str(existing["receipt_hash"]),
                        },
                    )
                    return ReceiptResult("conflict", normalized, False, action)
                self._append_event(
                    connection,
                    session_id,
                    "observation_duplicate",
                    {"action_id": action_id, "attempt": normalized["attempt"]},
                )
                refreshed = connection.execute(
                    "SELECT * FROM actions WHERE action_id = ?", (action_id,)
                ).fetchone()
                assert refreshed is not None
                refreshed_action = self._action_from_row(refreshed)
                return ReceiptResult(
                    "duplicate",
                    normalized,
                    refreshed_action.status == "completed",
                    refreshed_action,
                )
            if action.status == "completed":
                self._append_event(
                    connection,
                    session_id,
                    "observation_conflict",
                    {
                        "action_id": action_id,
                        "attempt": normalized["attempt"],
                        "reason": "action already completed by another attempt",
                    },
                )
                return ReceiptResult("conflict", normalized, False, action)
            now = utc_now()
            connection.execute(
                "INSERT INTO observations(session_id,action_id,turn,attempt,outcome,observation_json,"
                "receipt_hash,created_at_utc) VALUES(?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    action_id,
                    normalized["turn"],
                    normalized["attempt"],
                    normalized["outcome"],
                    canonical_json(normalized),
                    receipt_hash,
                    now,
                ),
            )
            if action.kind == "capture_frame" and normalized["outcome"] == "succeeded":
                self._record_artifact_row(
                    connection,
                    session_id=session_id,
                    action_id=action.action_id,
                    kind="capture_receipt",
                    relative_path=(
                        f"receipts/{action.action_id}/"
                        f"capture-attempt-{normalized['attempt']}.json"
                    ),
                    sha256=receipt_hash,
                    metadata={
                        "storage": "observations.observation_json",
                        "attempt": normalized["attempt"],
                        "camera": action.payload["camera"],
                        "filename": action.payload["filename"],
                        "capture_id": action.payload["capture_id"],
                        "image_ref": normalized["result"].get(
                            "image_ref", normalized["result"].get("image_path", "")
                        ),
                    },
                    created_at_utc=now,
                )
            recoverable = normalized["outcome"] != "succeeded" and bool(
                normalized["result"].get("recoverable", True)
            )
            completes = normalized["outcome"] == "succeeded" or not recoverable
            connection.execute(
                "UPDATE actions SET status = ?, last_outcome = ?, completed_at_utc = ? WHERE action_id = ?",
                (
                    "completed" if completes else "pending",
                    normalized["outcome"],
                    now if completes else None,
                    action_id,
                ),
            )
            self._append_event(
                connection,
                session_id,
                "observation_recorded",
                {
                    "action_id": action_id,
                    "attempt": normalized["attempt"],
                    "outcome": normalized["outcome"],
                    "receipt_hash": receipt_hash,
                    "completes_action": completes,
                },
            )
            refreshed = connection.execute(
                "SELECT * FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            assert refreshed is not None
            return ReceiptResult(
                "accepted", normalized, completes, self._action_from_row(refreshed)
            )

    def finish_session(
        self,
        *,
        session_id: str,
        source_action_id: str | None,
        status: str,
        domain_state: Mapping[str, Any],
        ui: Mapping[str, Any] | None,
        summary: Mapping[str, Any] | None,
        error: str,
        memory_writes: Mapping[str, Any] | None = None,
        compatibility_base: Mapping[str, Any] | None = None,
        publish_compatibility: bool = True,
    ) -> SessionRecord:
        if status not in {"done", "cancelled", "error"}:
            raise ProtocolError(f"unsupported terminal status {status!r}")
        session_id = validate_session_id(session_id)
        clean_state = json_copy(dict(domain_state))
        clean_ui = json_copy(dict(ui or {}))
        clean_summary = json_copy(dict(summary or {}))
        error = str(error or "")
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if row is None:
                raise ProtocolError(f"unknown session_id {session_id!r}")
            existing = self._session_from_row(row)
            if existing.status != "running":
                return (self._session_from_row(self._read_session_archive(existing)["session"])
                        if "_durable_archive" in existing.domain_state else existing)
            pending = connection.execute(
                "SELECT action_id FROM actions WHERE session_id = ? AND status = 'pending'",
                (session_id,),
            ).fetchone()
            if pending is not None:
                raise ProtocolError("cannot finish while an action is pending")
            now = utc_now()
            self._publish_named_memory(connection, memory_writes, session_id, now)
            if source_action_id is not None:
                source = connection.execute(
                    "SELECT * FROM actions WHERE action_id = ? AND session_id = ?",
                    (source_action_id, session_id),
                ).fetchone()
                if source is None or source["status"] != "completed":
                    raise ProtocolError("terminal source action is not completed")
                connection.execute(
                    "UPDATE actions SET handled = 1, handled_at_utc = ? WHERE action_id = ?",
                    (now, source_action_id),
                )
            connection.execute(
                "UPDATE sessions SET status = ?, domain_state_json = ?, ui_json = ?, summary_json = ?, "
                "error_text = ?, updated_at_utc = ?, terminal_at_utc = ? WHERE session_id = ?",
                (
                    status,
                    canonical_json(clean_state),
                    canonical_json(clean_ui),
                    canonical_json(clean_summary),
                    error,
                    now,
                    now,
                    session_id,
                ),
            )
            self._record_revision(
                connection,
                session_id=session_id,
                source_action_id=source_action_id,
                turn=existing.next_turn,
                state=clean_state,
                created_at_utc=now,
            )
            self._register_state_artifacts(
                connection,
                session_id=session_id,
                action_id=source_action_id,
                state=clean_state,
                created_at_utc=now,
            )
            if publish_compatibility:
                self._publish_shared_domain_state(
                    connection,
                    session_id=session_id,
                    state=clean_state,
                    updated_at_utc=now,
                    previous_state=existing.domain_state if source_action_id is not None else None,
                    compatibility_base=compatibility_base,
                )
            self._append_event(
                connection,
                session_id,
                "session_terminal",
                {"status": status, "summary": clean_summary, "error": error},
            )
            self._archive_session(connection, session_id)
            updated = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            assert updated is not None
            # The caller receives the final result, although SQL now contains
            # only a small receipt-safe terminal index into durable evidence.
            return SessionRecord(session_id, existing.entry_id, status, existing.entry_input,
                                 clean_state, clean_ui, existing.next_turn, clean_summary, error)

    def _read_session_archive(self, session: SessionRecord) -> dict[str, Any]:
        from standard_cleanroom_archive import read_archive
        document = read_archive(self.database_path, session.domain_state["_durable_archive"])
        if document["session"]["session_id"] != session.session_id:
            raise ProtocolError("archive session identity does not match its SQL index")
        return document

    def _recover_published_session(self, session_id):
        """Recover a failed post-publication SQL commit in this same process."""
        with self._connection_scope() as connection:
            row = connection.execute("SELECT domain_state_json FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        if row is not None and "_durable_archive" in _decode_object(row[0], "domain_state"):
            return
        from standard_cleanroom_archive import read_catalog
        if session_id in read_catalog(self.database_path)["sessions"]:
            self._restore_archive_catalog()

    def archived_session(self, session_id: str) -> dict[str, Any] | None:
        with self._connection_scope() as connection:
            row = connection.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        if row is None:
            return None
        session = self._session_from_row(row)
        return self._read_session_archive(session) if "_durable_archive" in session.domain_state else None

    def _find_archived_row(self, table, field, value):
        from standard_cleanroom_archive import read_archive, read_catalog
        for descriptor in read_catalog(self.database_path)["sessions"].values():
            document = read_archive(self.database_path, descriptor)
            for row in document["tables"].get(table, []):
                if row[field] == value:
                    return row
        return None

    @classmethod
    def _compact_revision_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        state = cls._decode_revision_row(row)
        if not state.get("state_history_pruned"):
            raw = row["domain_state_json"]
            compact = {key: state[key] for key in cls.REVISION_METADATA_KEYS if key in state}
            compact.update(state_history_pruned=True, _state_history_retention={
                "schema_version": 1, "policy": cls.REVISION_RETENTION_POLICY,
                "original_state_hash": str(row["state_hash"]),
                "original_stored_bytes": len(raw.encode("utf-8") if isinstance(raw, str) else raw),
            })
            state = compact
        value = dict(row)
        value.update(domain_state_json=canonical_json(state), state_hash=sha256_json(state),
                     state_encoding=cls.REVISION_JSON_ENCODING)
        return value

    def _install_archive_index(self, connection, descriptor, document):
        archived = document["session"]
        indexed = dict(archived)
        indexed.update(entry_input_json="{}", domain_state_json=canonical_json({"_durable_archive": descriptor}),
                       ui_json="{}", summary_json="{}", error_text="")
        columns = [row["name"] for row in connection.execute("PRAGMA table_info(sessions)")]
        exists = connection.execute("SELECT 1 FROM sessions WHERE session_id=?", (archived["session_id"],)).fetchone()
        number = archived.get("run_number")
        if exists is None and isinstance(number, int) and number > 0 and connection.execute(
                "SELECT 1 FROM sessions WHERE rowid=?", (number,)).fetchone() is None:
            columns.insert(0, "rowid")
            indexed["rowid"] = number
        updates = ",".join(name + "=excluded." + name for name in columns if name != "session_id")
        connection.execute(
            "INSERT INTO sessions(" + ",".join(columns) + ") VALUES(" + ",".join("?" for _ in columns) + ") "
            "ON CONFLICT(session_id) DO UPDATE SET " + updates,
            tuple(indexed[name] for name in columns),
        )

    @staticmethod
    def _delete_archived_rows(connection, session_id):
        # Delete referring rows before their parent actions. Shared memory
        # points at the retained tiny sessions row and remains reconstructable.
        for table in ("artifacts", "revisions", "observations", "actions", "events"):
            connection.execute(f"DELETE FROM {table} WHERE session_id=?", (session_id,))

    def _restore_archive_catalog(self):
        from standard_cleanroom_archive import read_archive, read_catalog
        catalog = read_catalog(self.database_path)
        if not catalog["sessions"]:
            return
        with self._transaction() as connection:
            for session_id, descriptor in catalog["sessions"].items():
                existing = connection.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                if existing is not None:
                    state = _decode_object(existing["domain_state_json"], "domain_state")
                    if state.get("_durable_archive") == descriptor:
                        continue
                # A verified terminal publication is the commit point. This
                # also completes a crash between archive/catalog and SQL purge.
                document = read_archive(self.database_path, descriptor)
                if existing is not None:
                    archived = document["session"]
                    if (existing["entry_id"] != archived["entry_id"]
                            or existing["created_at_utc"] != archived["created_at_utc"]
                            or state.get("_durable_archive")
                            or existing["entry_input_json"] != archived["entry_input_json"]):
                        raise ProtocolError("SQL session identity conflicts with durable terminal evidence")
                self._install_archive_index(connection, descriptor, document)
                self._delete_archived_rows(connection, session_id)
                # Preserve global inspection IDs when rebuilding an empty
                # cache, so later live rows cannot reuse archived row IDs.
                for table, identity in (("revisions", "revision_id"), ("observations", "observation_id")):
                    last = max((int(item[identity]) for item in document["tables"].get(table, [])), default=0)
                    sequence = connection.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone()
                    if sequence is None:
                        connection.execute("INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)", (table, last))
                    elif int(sequence["seq"]) < last:
                        connection.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (last, table))
            for key, saved in catalog["shared_domain_state"].items():
                current = connection.execute("SELECT * FROM shared_domain_state WHERE domain_key=?", (key,)).fetchone()
                if current is not None and int(current["revision"]) >= int(saved["revision"]):
                    if int(current["revision"]) == int(saved["revision"]) and current["state_hash"] != saved["state_hash"]:
                        raise MemoryConflict("SQL and durable shared evidence disagree at one revision")
                    continue
                import json
                if sha256_json(json.loads(saved["value_json"])) != saved["state_hash"]:
                    raise ProtocolError("durable shared evidence hash is invalid")
                source = read_archive(self.database_path, catalog["sessions"][saved["source_session_id"]])
                if saved not in source.get("shared_domain_state", []):
                    raise ProtocolError("durable shared catalog value differs from its source evidence")
                columns = ("domain_key", "revision", "state_hash", "value_json", "source_session_id", "updated_at_utc")
                connection.execute(
                    "INSERT INTO shared_domain_state(" + ",".join(columns) + ") VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(domain_key) DO UPDATE SET revision=excluded.revision,state_hash=excluded.state_hash,"
                    "value_json=excluded.value_json,source_session_id=excluded.source_session_id,updated_at_utc=excluded.updated_at_utc",
                    tuple(saved[name] for name in columns),
                )

    def _archive_session(self, connection, session_id):
        from standard_cleanroom_archive import ArchiveError, read_archive, write_archive
        row = connection.execute("SELECT rowid AS run_number,* FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        if row is None or row["status"] == "running":
            return {"archived": False}
        state = _decode_object(row["domain_state_json"], "domain_state")
        if "_durable_archive" in state:
            return {"archived": False}
        tables = {}
        for table in ("actions", "observations", "artifacts", "events", "revisions"):
            rows = connection.execute(f"SELECT * FROM {table} WHERE session_id=? ORDER BY rowid", (session_id,))
            tables[table] = [self._compact_revision_row(item) if table == "revisions" else dict(item) for item in rows]
        shared = [dict(item) for item in connection.execute(
            "SELECT * FROM shared_domain_state WHERE source_session_id=?", (session_id,))]
        for record in shared:
            if record["domain_key"] == "compatibility_json_projections":
                original = _decode_object(record["value_json"], "shared projections")
                projected = self._handoff_projections({**state, "compatibility_json_projections": original})
                if projected != original:
                    record.update(value_json=canonical_json(projected), state_hash=sha256_json(projected),
                                  revision=int(record["revision"]) + 1)
        document = {"schema_version": 1, "session": dict(row), "tables": tables, "shared_domain_state": shared}
        try:
            descriptor = write_archive(self.database_path, document)
            verified = read_archive(self.database_path, descriptor)
        except (OSError, ValueError, ArchiveError) as exc:
            # A storage maintenance problem must not turn a successful program
            # into a retry of machine actions. Keep every SQL result for retry.
            warning = f"{type(exc).__name__}: {exc}"[:2000]
            import logging
            logging.getLogger(__name__).warning("Terminal SQL retained for archive retry: %s", warning)
            return {"archived": False, "error": warning, "session_id": session_id}
        self._install_archive_index(connection, descriptor, verified)
        for record in verified.get("shared_domain_state", []):
            connection.execute(
                "UPDATE shared_domain_state SET revision=?,state_hash=?,value_json=? "
                "WHERE domain_key=? AND source_session_id=? AND revision<?",
                (record["revision"], record["state_hash"], record["value_json"], record["domain_key"],
                 session_id, record["revision"]),
            )
        self._delete_archived_rows(connection, session_id)
        return {"archived": True, "session_id": session_id, "descriptor": descriptor,
                "counts": descriptor["counts"]}

    def prune_terminal_working_state(self) -> dict[str, Any]:
        """Archive completed operations then remove their SQL working records.

        Active/paused operations are unchanged. Publication failures retain
        SQL evidence and appear in ``archive_failures`` for a later retry.
        """
        counts = {"sessions_archived": 0, "archive_bytes": 0, "archive_failures": []}
        for table in ("actions", "observations", "artifacts", "revisions", "events"):
            counts[table + "_archived"] = 0
        with self._transaction() as connection:
            session_ids = [row["session_id"] for row in connection.execute(
                "SELECT session_id FROM sessions WHERE status IN ('done','cancelled','error')"
            )]
            for session_id in session_ids:
                result = self._archive_session(connection, str(session_id))
                if result.get("error"):
                    counts["archive_failures"].append({"session_id": session_id, "error": result["error"]})
                if result["archived"]:
                    counts["sessions_archived"] += 1
                    counts["archive_bytes"] += result["descriptor"]["bytes"]
                    for table, amount in result["counts"].items():
                        counts[table + "_archived"] += amount
        with suppress(sqlite3.Error), self._connection_scope() as connection:
            connection.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return counts

    archive_terminal_sessions = prune_terminal_working_state

    @staticmethod
    def _normalize_artifact_fields(
        *,
        kind: str,
        relative_path: str,
        sha256: str,
        metadata: Mapping[str, Any] | None,
    ) -> tuple[str, str, str, dict[str, Any]]:
        kind = str(kind or "").strip()
        relative_path = str(relative_path or "").strip().replace("\\", "/")
        sha256 = str(sha256 or "").strip().lower()
        if (
            not kind
            or not relative_path
            or relative_path.startswith("/")
            or ":" in relative_path
        ):
            raise ProtocolError("artifact kind and relative path are required")
        if ".." in Path(relative_path).parts:
            raise ProtocolError("artifact path must stay relative to the session")
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ProtocolError(
                "artifact sha256 must contain 64 hexadecimal characters"
            )
        clean_metadata = json_copy(dict(metadata or {}))
        return kind, relative_path, sha256, clean_metadata

    def _record_artifact_row(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        action_id: str | None,
        kind: str,
        relative_path: str,
        sha256: str,
        metadata: Mapping[str, Any] | None,
        created_at_utc: str,
    ) -> str:
        session_id = validate_session_id(session_id)
        kind, relative_path, sha256, clean_metadata = self._normalize_artifact_fields(
            kind=kind,
            relative_path=relative_path,
            sha256=sha256,
            metadata=metadata,
        )
        artifact_id = (
            f"artifact-{sha256_json([session_id, relative_path, sha256])[:24]}"
        )
        if action_id is not None:
            action_row = connection.execute(
                "SELECT session_id FROM actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if action_row is None or str(action_row["session_id"]) != session_id:
                raise ProtocolError("artifact action does not belong to its session")
        existing = connection.execute(
            "SELECT * FROM artifacts WHERE session_id = ? AND relative_path = ?",
            (session_id, relative_path),
        ).fetchone()
        if existing is not None:
            expected = (
                str(existing["kind"]),
                str(existing["sha256"]),
                str(existing["metadata_json"]),
            )
            actual = (kind, sha256, canonical_json(clean_metadata))
            if expected != actual:
                raise ReceiptConflict(
                    "artifact path was already recorded with different content"
                )
            return str(existing["artifact_id"])
        connection.execute(
            "INSERT INTO artifacts(artifact_id,session_id,action_id,kind,relative_path,"
            "sha256,metadata_json,created_at_utc) VALUES(?,?,?,?,?,?,?,?)",
            (
                artifact_id,
                session_id,
                action_id,
                kind,
                relative_path,
                sha256,
                canonical_json(clean_metadata),
                created_at_utc,
            ),
        )
        self._append_event(
            connection,
            session_id,
            "artifact_recorded",
            {
                "artifact_id": artifact_id,
                "action_id": action_id,
                "kind": kind,
                "relative_path": relative_path,
                "sha256": sha256,
            },
        )
        return artifact_id

    def _register_state_artifacts(
        self,
        connection: sqlite3.Connection,
        *,
        session_id: str,
        action_id: str | None,
        state: Mapping[str, Any],
        created_at_utc: str,
    ) -> None:
        raw_artifacts = state.get("artifacts")
        if raw_artifacts is None:
            return
        if not isinstance(raw_artifacts, list):
            raise ProtocolError("domain_state.artifacts must be an array")
        for index, raw in enumerate(raw_artifacts):
            if not isinstance(raw, Mapping):
                raise ProtocolError(
                    f"domain_state.artifacts[{index}] must be an object"
                )
            unexpected = sorted(
                set(raw) - {"kind", "relative_path", "sha256", "metadata"}
            )
            if unexpected:
                raise ProtocolError(
                    f"domain_state.artifacts[{index}] has unsupported fields: {unexpected}"
                )
            metadata = raw.get("metadata")
            if metadata is not None and not isinstance(metadata, Mapping):
                raise ProtocolError(
                    f"domain_state.artifacts[{index}].metadata must be an object"
                )
            self._record_artifact_row(
                connection,
                session_id=session_id,
                action_id=action_id,
                kind=str(raw.get("kind") or ""),
                relative_path=str(raw.get("relative_path") or ""),
                sha256=str(raw.get("sha256") or ""),
                metadata=metadata,
                created_at_utc=created_at_utc,
            )

    def record_artifact(
        self,
        *,
        session_id: str,
        action_id: str | None,
        kind: str,
        relative_path: str,
        sha256: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> str:
        session_id = validate_session_id(session_id)
        with self._transaction() as connection:
            session = connection.execute("SELECT domain_state_json FROM sessions WHERE session_id=?", (session_id,)).fetchone()
            if session is not None and "_durable_archive" in _decode_object(session[0], "domain_state"):
                raise ProtocolError("cannot add artifacts to an archived terminal session")
            return self._record_artifact_row(
                connection,
                session_id=session_id,
                action_id=action_id,
                kind=kind,
                relative_path=relative_path,
                sha256=sha256,
                metadata=metadata,
                created_at_utc=utc_now(),
            )

    def verify_event_chain(self, session_id: str) -> bool:
        session_id = validate_session_id(session_id)
        with self._connection_scope() as connection:
            rows = connection.execute(
                "SELECT * FROM events WHERE session_id = ? ORDER BY event_index",
                (session_id,),
            ).fetchall()
        if not rows:
            document = self.archived_session(session_id)
            if document is not None:
                rows = document["tables"]["events"]
        previous_hash = "0" * 64
        for expected_index, row in enumerate(rows):
            if int(row["event_index"]) != expected_index:
                return False
            if str(row["previous_hash"]) != previous_hash:
                return False
            payload = _decode_object(row["payload_json"], "event payload")
            material = {
                "session_id": session_id,
                "event_index": expected_index,
                "event_type": str(row["event_type"]),
                "payload": payload,
                "previous_hash": previous_hash,
                "created_at_utc": str(row["created_at_utc"]),
            }
            if sha256_json(material) != str(row["event_hash"]):
                return False
            previous_hash = str(row["event_hash"])
        return bool(rows)

    def table_counts(self, session_id: str) -> dict[str, int]:
        """Logical audit counts, including records moved to durable evidence."""
        session_id = validate_session_id(session_id)
        document = self.archived_session(session_id)
        if document is not None:
            return {"sessions": 1, **{table: len(rows) for table, rows in document["tables"].items()}}
        with self._connection_scope() as connection:
            return {
                table: int(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE session_id = ?",
                        (session_id,),
                    ).fetchone()[0]
                )
                for table in (
                    "sessions",
                    "actions",
                    "observations",
                    "artifacts",
                    "events",
                    "revisions",
                )
            }


__all__ = [
    "ActionRecord",
    "ReceiptResult",
    "SessionRecord",
    "StandardCleanroomStore",
    "utc_now",
]
