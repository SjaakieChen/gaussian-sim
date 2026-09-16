"""TMPython entry point and pure-Python runtime for standard cleanroom schema 1.

Python decides what should happen next and durably records that intent.  It
does not execute stage, camera, TestMaster, or analogue-output operations.  A
fixed YASE kernel executes the returned semantic command and sends an
observation on the next call.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from standard_cleanroom_protocol import (
    PROTOCOL_SCHEMA,
    ProtocolError,
    ReceiptConflict,
    SemanticCommand,
    canonical_json,
    json_copy,
    normalize_command,
    render_command,
    validate_entry_id,
    validate_protocol_schema,
    validate_session_id,
)
from standard_cleanroom_store import ActionRecord, SessionRecord, StandardCleanroomStore
from program_memory import MemoryConflict, run_directory, validate_writes

try:  # pragma: no cover - available only in the commissioned TMPython environment.
    from tmpython.statement import TMPythonStatementJ
except Exception:  # noqa: BLE001 - import boundary must remain usable offline.

    class TMPythonStatementJ:  # type: ignore[no-redef]
        """Offline stand-in with the same subclass surface used by tests."""


DEFAULT_DATABASE_PATH = (
    Path(__file__).resolve().parent / "log" / "standard_cleanroom_state.sqlite3"
)
TERMINAL_STATUSES = frozenset({"done", "cancelled", "error"})


@dataclass
class EntryContext:
    """Input to one pure adapter step.

    ``domain_state`` and ``entry_input`` are detached JSON copies.  A handler
    may mutate ``domain_state`` and omit it from the returned decision, or may
    return a replacement object explicitly.
    """

    session_id: str
    entry_id: str
    turn: int
    domain_state: dict[str, Any]
    entry_input: dict[str, Any]
    observation: dict[str, Any] | None
    shared_memory: dict[str, Any] = field(default_factory=dict)
    run_directory: str = ""


@dataclass(frozen=True)
class EntryDecision:
    status: str
    domain_state: dict[str, Any] | None = None
    command: SemanticCommand | Mapping[str, Any] | None = None
    ui: Mapping[str, Any] | None = None
    summary: Mapping[str, Any] | None = None
    error: str = ""
    memory_writes: Mapping[str, Any] | None = None

    @classmethod
    def command_next(
        cls,
        kind: str,
        payload: Mapping[str, Any],
        *,
        domain_state: Mapping[str, Any] | None = None,
        ui: Mapping[str, Any] | None = None,
        memory_writes: Mapping[str, Any] | None = None,
    ) -> EntryDecision:
        return cls(
            "command",
            None if domain_state is None else dict(domain_state),
            {"kind": kind, "payload": dict(payload)},
            ui,
            memory_writes=memory_writes,
        )

    @classmethod
    def done(
        cls,
        summary: Mapping[str, Any] | None = None,
        *,
        domain_state: Mapping[str, Any] | None = None,
        ui: Mapping[str, Any] | None = None,
        memory_writes: Mapping[str, Any] | None = None,
    ) -> EntryDecision:
        return cls(
            "done",
            None if domain_state is None else dict(domain_state),
            None,
            ui,
            summary,
            memory_writes=memory_writes,
        )

    @classmethod
    def cancelled(
        cls,
        summary: Mapping[str, Any] | None = None,
        *,
        domain_state: Mapping[str, Any] | None = None,
        ui: Mapping[str, Any] | None = None,
    ) -> EntryDecision:
        return cls(
            "cancelled",
            None if domain_state is None else dict(domain_state),
            None,
            ui,
            summary,
        )

    @classmethod
    def failed(
        cls,
        error: str,
        *,
        domain_state: Mapping[str, Any] | None = None,
        ui: Mapping[str, Any] | None = None,
        summary: Mapping[str, Any] | None = None,
    ) -> EntryDecision:
        return cls(
            "error",
            None if domain_state is None else dict(domain_state),
            None,
            ui,
            summary,
            str(error),
        )


StepCallable = Callable[[EntryContext], EntryDecision | Mapping[str, Any]]


class EntryRegistry:
    """Explicit registry of entry IDs to pure step callables."""

    def __init__(self) -> None:
        self._handlers: dict[str, StepCallable] = {}

    def register(self, entry_id: str, step_callable: StepCallable) -> StepCallable:
        entry_id = validate_entry_id(entry_id)
        if not callable(step_callable):
            raise TypeError("step_callable must be callable")
        existing = self._handlers.get(entry_id)
        if existing is not None and existing is not step_callable:
            raise ValueError(f"entry {entry_id!r} is already registered")
        self._handlers[entry_id] = step_callable
        return step_callable

    def get(self, entry_id: str) -> StepCallable:
        entry_id = validate_entry_id(entry_id)
        try:
            return self._handlers[entry_id]
        except KeyError as exc:
            raise ProtocolError(
                f"no standard cleanroom adapter is registered for {entry_id!r}"
            ) from exc

    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))


DEFAULT_ENTRY_REGISTRY = EntryRegistry()
_DEFAULT_ENTRIES_LOADED = False


def register_entry(entry_id: str, step_callable: StepCallable | None = None):
    """Register a default adapter, directly or as a decorator."""

    if step_callable is not None:
        return DEFAULT_ENTRY_REGISTRY.register(entry_id, step_callable)

    def decorator(callable_value: StepCallable) -> StepCallable:
        return DEFAULT_ENTRY_REGISTRY.register(entry_id, callable_value)

    return decorator


def _load_default_entries() -> EntryRegistry:
    """Load the deployed project registry once for this TMPython process."""

    global _DEFAULT_ENTRIES_LOADED
    if _DEFAULT_ENTRIES_LOADED:
        return DEFAULT_ENTRY_REGISTRY
    populate_entry_registry(DEFAULT_ENTRY_REGISTRY)
    _DEFAULT_ENTRIES_LOADED = True
    return DEFAULT_ENTRY_REGISTRY


def populate_entry_registry(registry: EntryRegistry) -> EntryRegistry:
    """Use the same local program manifest on TestMaster and in the emulator."""
    from program_registry import populate_registry

    return populate_registry(registry, Path(__file__).resolve().parent)


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ProtocolError(f"{name} must be an object")
    return json_copy(dict(value))


def _normalize_decision(
    raw: EntryDecision | Mapping[str, Any], context: EntryContext
) -> EntryDecision:
    if isinstance(raw, EntryDecision):
        decision = raw
    else:
        value = _object(raw, "entry decision")
        decision = EntryDecision(
            status=str(value.get("status") or ""),
            domain_state=value.get("domain_state", value.get("state")),
            command=value.get("command"),
            ui=value.get("ui"),
            summary=value.get("summary"),
            error=str(value.get("error") or value.get("error_message") or ""),
            memory_writes=value.get("memory_writes"),
        )
    if decision.status not in {"command", "done", "cancelled", "error"}:
        raise ProtocolError(f"adapter returned unsupported status {decision.status!r}")
    if decision.domain_state is None:
        state = context.domain_state
    elif isinstance(decision.domain_state, Mapping):
        state = dict(decision.domain_state)
    else:
        raise ProtocolError("decision.domain_state must be an object")
    ui = {} if decision.ui is None else _object(decision.ui, "decision.ui")
    summary = (
        {}
        if decision.summary is None
        else _object(decision.summary, "decision.summary")
    )
    if decision.status == "command":
        if decision.command is None:
            raise ProtocolError("command decision has no command")
        command = normalize_command(decision.command)
        return EntryDecision("command", state, command, ui, {}, "", validate_writes(decision.memory_writes))
    if decision.command is not None:
        raise ProtocolError("terminal decision must not contain a command")
    error = str(decision.error or "")
    if decision.status == "error" and not error:
        raise ProtocolError("error decision requires an error message")
    return EntryDecision(decision.status, state, None, ui, summary, error, validate_writes(decision.memory_writes))


class StandardCleanroomRuntime:
    """Durable coordinator used by TMPython and focused offline tests."""

    def __init__(self, store: StandardCleanroomStore, registry: EntryRegistry):
        self.store = store
        self.registry = registry

    def turn(self, params_in: Mapping[str, Any]) -> dict[str, Any]:
        request = _object(params_in, "ParamIn")
        schema = request.get("schema_version", request.get("protocol_schema"))
        validate_protocol_schema(schema)
        entry_id = validate_entry_id(request.get("entry_id"))
        observation_wrapper = request.get("observation")
        if observation_wrapper is not None:
            observation_wrapper = _object(observation_wrapper, "observation")
        request_session_id = request.get("session_id")
        if observation_wrapper is not None and "session_id" in observation_wrapper:
            observed_session_id = validate_session_id(observation_wrapper["session_id"])
            if (
                request_session_id not in {None, ""}
                and validate_session_id(request_session_id) != observed_session_id
            ):
                raise ReceiptConflict("request and observation session IDs disagree")
            request_session_id = observed_session_id
        session_id = validate_session_id(request_session_id, allow_empty=True)

        entry_input = (
            _object(request["entry_input"], "entry_input")
            if "entry_input" in request
            else None
        )
        if observation_wrapper is not None and not session_id:
            raise ProtocolError("an observation requires a session_id")

        session, _created = self.store.create_or_get_session(
            entry_id=entry_id,
            session_id=session_id,
            entry_input=entry_input,
        )
        if session.status in TERMINAL_STATUSES:
            return self._terminal_envelope(session)

        if observation_wrapper is not None:
            observation_value = dict(observation_wrapper)
            observation_value.pop("session_id", None)
            receipt = self.store.accept_observation(
                session_id=session.session_id,
                observation=observation_value,
            )
            if receipt.disposition == "conflict":
                return self._error_envelope(
                    entry_id=entry_id,
                    session_id=session.session_id,
                    message="conflicting observation for an already recorded action attempt",
                    turn=receipt.action.turn,
                )
            if not receipt.completes_action:
                pending = self.store.pending_action(session.session_id)
                if (
                    pending is None
                ):  # pragma: no cover - protected by store transaction invariants.
                    raise ProtocolError(
                        "recoverable observation lost its pending action"
                    )
                return self._dispatch(session, pending)

        # A response can be lost after its next command was committed.  In
        # that case a duplicate receipt must return the already-pending action,
        # never invoke the adapter twice.
        if session.status in TERMINAL_STATUSES:
            return self._terminal_envelope(session)
        pending = self.store.pending_action(session.session_id)
        if pending is not None:
            return self._dispatch(session, pending)

        unhandled = self.store.unhandled_action(session.session_id)
        source_action: ActionRecord | None
        observation: dict[str, Any] | None
        if unhandled is None:
            source_action = None
            observation = None
        else:
            source_action, observation = unhandled

        handler = self.registry.get(entry_id)
        context_state = json_copy(session.domain_state)
        if getattr(handler, "uses_compatibility_memory", False) and not context_state.get("compatibility_json_projections"):
            shared_projections = self.store.shared_compatibility_projections()
            if shared_projections:
                context_state["compatibility_json_projections"] = shared_projections
        compatibility_base = self.store._handoff_projections(context_state)
        if compatibility_base is None and getattr(handler, "uses_compatibility_memory", False):
            compatibility_base = {}
        context = EntryContext(
            session_id=session.session_id,
            entry_id=entry_id,
            turn=session.next_turn,
            domain_state=context_state,
            entry_input=json_copy(session.entry_input),
            observation=None if observation is None else json_copy(observation),
            shared_memory=self.store.named_memory(),
            run_directory=str(run_directory(self.store.database_path, entry_id, session.session_id)),
        )
        try:
            decision = _normalize_decision(handler(context), context)
        except Exception as exc:  # noqa: BLE001 - adapter failures become durable terminal evidence.
            terminal = self.store.finish_session(
                session_id=session.session_id,
                source_action_id=None
                if source_action is None
                else source_action.action_id,
                status="error",
                domain_state=context.domain_state,
                ui={"text": "Program failed"},
                summary={},
                error=f"{type(exc).__name__}: {exc}",
                publish_compatibility=False,
            )
            return self._terminal_envelope(terminal)

        source_id = None if source_action is None else source_action.action_id
        try:
            return self._commit_decision(session, source_id, decision, compatibility_base)
        except MemoryConflict as exc:
            terminal = self.store.finish_session(
                session_id=session.session_id, source_action_id=source_id, status="error",
                domain_state=context.domain_state, ui={"text": "Saved memory changed in another run"},
                summary={}, error=str(exc), publish_compatibility=False)
            return self._terminal_envelope(terminal)

    def _commit_decision(self, session, source_id, decision, compatibility_base):
        if decision.status == "command":
            assert decision.command is not None
            action = self.store.schedule_command(
                session_id=session.session_id,
                source_action_id=source_id,
                domain_state=decision.domain_state or {},
                ui=decision.ui,
                command=decision.command,
                dispatch_immediately=True,
                memory_writes=decision.memory_writes,
                compatibility_base=compatibility_base,
            )
            return self._dispatch(
                session,
                action,
                already_dispatched=action.dispatch_count > 0,
                ui_override=decision.ui,
            )
        terminal = self.store.finish_session(
            session_id=session.session_id,
            source_action_id=source_id,
            status=decision.status,
            domain_state=decision.domain_state or {},
            ui=decision.ui,
            summary=decision.summary,
            error=decision.error,
            memory_writes=decision.memory_writes,
            compatibility_base=compatibility_base,
        )
        return self._terminal_envelope(terminal)

    def _dispatch(
        self,
        session: SessionRecord,
        action: ActionRecord,
        *,
        already_dispatched: bool = False,
        ui_override: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        dispatched = (
            action
            if already_dispatched
            else self.store.mark_dispatched(action.action_id)
        )
        rendered = render_command(
            session_id=session.session_id,
            entry_id=session.entry_id,
            turn=dispatched.turn,
            action_id=dispatched.action_id,
            command=dispatched.command,
            attempt=dispatched.dispatch_count,
        )
        return {
            "schema_version": PROTOCOL_SCHEMA,
            "status": "command",
            "entry_id": session.entry_id,
            "session_id": session.session_id,
            "turn": dispatched.turn,
            "action_id": dispatched.action_id,
            "attempt": dispatched.dispatch_count,
            "recovery": rendered["recovery"],
            "ui": self._wire_ui(
                session.ui if ui_override is None else dict(ui_override)
            ),
            "command": {"kind": rendered["kind"], "payload": rendered["payload"]},
            "summary": {},
            "summary_text": "",
            "error_type": 0,
            "error_message": "",
        }

    @staticmethod
    def _wire_ui(ui: Mapping[str, Any]) -> dict[str, Any]:
        result = json_copy(dict(ui))
        result.setdefault("text", "")
        return result

    def _terminal_envelope(self, session: SessionRecord) -> dict[str, Any]:
        summary_text = ""
        if session.summary:
            if isinstance(session.summary.get("message"), str):
                summary_text = str(session.summary["message"])
            elif isinstance(session.summary.get("ErrorMessage"), str):
                summary_text = str(session.summary["ErrorMessage"])
            else:
                summary_text = canonical_json(session.summary)
        return {
            "schema_version": PROTOCOL_SCHEMA,
            "status": session.status,
            "entry_id": session.entry_id,
            "session_id": session.session_id,
            "turn": session.next_turn,
            "action_id": "",
            "attempt": 0,
            "recovery": {"is_recovery": False, "policy": "terminal", "attempt": 0},
            "ui": self._wire_ui(session.ui),
            "command": {},
            "summary": json_copy(session.summary),
            "summary_text": summary_text,
            "error_type": 1 if session.status == "error" else 0,
            "error_message": session.error,
        }

    @staticmethod
    def _error_envelope(
        *, entry_id: str, session_id: str, message: str, turn: int = 0
    ) -> dict[str, Any]:
        return {
            "schema_version": PROTOCOL_SCHEMA,
            "status": "error",
            "entry_id": entry_id,
            "session_id": session_id,
            "turn": turn,
            "action_id": "",
            "attempt": 0,
            "recovery": {"is_recovery": False, "policy": "none", "attempt": 0},
            "ui": {"text": "Experimental protocol error"},
            "command": {},
            "summary": {},
            "summary_text": "",
            "error_type": 1,
            "error_message": str(message),
        }


class StandardCleanroomHost(TMPythonStatementJ):
    """Bare TMPython class used by every experimental universal wrapper."""

    def __init__(
        self,
        database_path: str | Path | None = None,
        registry: EntryRegistry | None = None,
    ) -> None:
        self.database_path = (
            Path(database_path) if database_path is not None else DEFAULT_DATABASE_PATH
        )
        self.registry = registry
        self._store = StandardCleanroomStore(self.database_path)
        self._runtime: StandardCleanroomRuntime | None = None

    def run(self, params_in: Mapping[str, Any]) -> dict[str, Any]:
        try:
            from standard_cleanroom_logging import install_tmpython_log_bounds
            install_tmpython_log_bounds(DEFAULT_DATABASE_PATH.parent)
            registry = (
                self.registry if self.registry is not None else _load_default_entries()
            )
            if self._runtime is None or self._runtime.registry is not registry:
                self._runtime = StandardCleanroomRuntime(self._store, registry)
            return self._runtime.turn(params_in)
        except Exception as exc:  # noqa: BLE001 - never escape the TMPython JSON boundary.
            entry_id = ""
            session_id = ""
            if isinstance(params_in, Mapping):
                entry_id = str(params_in.get("entry_id") or "")
                observation = params_in.get("observation")
                if isinstance(observation, Mapping):
                    session_id = str(observation.get("session_id") or "")
                session_id = str(params_in.get("session_id") or session_id)
            return StandardCleanroomRuntime._error_envelope(
                entry_id=entry_id,
                session_id=session_id,
                message=f"{type(exc).__name__}: {exc}",
            )

    def close(self) -> None:
        store = getattr(self, "_store", None)
        if store is not None:
            store.close()
        self._runtime = None

    def __del__(
        self,
    ) -> None:  # pragma: no cover - best-effort interpreter shutdown cleanup.
        with suppress(sqlite3.Error):
            self.close()


__all__ = [
    "DEFAULT_DATABASE_PATH",
    "DEFAULT_ENTRY_REGISTRY",
    "EntryContext",
    "EntryDecision",
    "EntryRegistry",
    "StandardCleanroomHost",
    "StandardCleanroomRuntime",
    "register_entry",
]
