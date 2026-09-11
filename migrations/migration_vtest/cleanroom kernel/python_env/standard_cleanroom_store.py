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

    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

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
    def _publish_shared_domain_state(
        connection: sqlite3.Connection,
        *,
        session_id: str,
        state: Mapping[str, Any],
        updated_at_utc: str,
    ) -> None:
        projections = state.get("compatibility_json_projections")
        if not isinstance(projections, Mapping):
            return
        clean = json_copy(dict(projections))
        current = connection.execute(
            "SELECT revision FROM shared_domain_state WHERE domain_key = ?",
            ("compatibility_json_projections",),
        ).fetchone()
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
                sha256_json(clean),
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
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            if existing is not None:
                session = self._session_from_row(existing)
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
        with self._connection_scope() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            raise ProtocolError(f"unknown session_id {session_id!r}")
        return self._session_from_row(row)

    def shared_compatibility_projections(self) -> dict[str, Any]:
        """Return the latest cross-entry JSON compatibility projection.

        SQLite is authoritative.  Files below ``python_env/log`` are hydrated
        from this value before a copied domain adapter is invoked.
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
        """Return and hash-verify one losslessly stored domain-state revision."""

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
                return existing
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
            self._publish_shared_domain_state(
                connection,
                session_id=session_id,
                state=clean_state,
                updated_at_utc=now,
            )
            self._append_event(
                connection,
                session_id,
                "session_terminal",
                {"status": status, "summary": clean_summary, "error": error},
            )
            updated = connection.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            assert updated is not None
            return self._session_from_row(updated)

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
        session_id = validate_session_id(session_id)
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
