"""Durable workflow host called repeatedly by the fixed YASE sequence."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .protocol import (
    PROTOCOL_VERSION,
    Machine,
    ProtocolError,
    SuspendExecution,
    WorkflowAbort,
    WorkflowDone,
)

try:  # pragma: no cover - only available inside TMPython.
    from tmpython.statement import TMPythonStatementJ
except Exception:  # noqa: BLE001  # pragma: no cover - TMPython import boundary.
    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


PROGRAM_API_VERSION = 1
DEFAULT_JOB_PATH = Path(
    os.environ.get(
        "UNIVERSAL_YASE_JOB",
        "D:/TestMasterData/Process/Python_Automation/python_env/universal_job.json",
    )
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    ) as handle:
        handle.write(text)
        temp_path = Path(handle.name)
    for attempt in range(6):
        try:
            os.replace(temp_path, path)
            return
        except PermissionError:
            if attempt == 5:
                # OneDrive can briefly lock the destination between rapid VM
                # turns.  The journal remains valid JSON; fall back to a
                # direct rewrite only after bounded atomic-replace retries.
                path.write_text(text, encoding="utf-8")
                temp_path.unlink(missing_ok=True)
                return
            time.sleep(0.02 * (attempt + 1))


def load_program(reference: str) -> Callable[[Machine, dict[str, Any]], None]:
    module_name, separator, attribute = reference.partition(":")
    if not separator:
        raise ProtocolError("program must use 'module:function' syntax")
    module = importlib.import_module(module_name)
    program = getattr(module, attribute, None)
    if not callable(program):
        raise ProtocolError(f"program entry point {reference!r} is not callable")
    return program


class UniversalHost:
    """Owns a session journal and emits exactly one primitive per turn."""

    def __init__(self, job_path: str | Path):
        self.job_path = Path(job_path)
        self.job = json.loads(self.job_path.read_text(encoding="utf-8"))
        if int(self.job.get("program_api_version", 0)) != PROGRAM_API_VERSION:
            raise ProtocolError("unsupported program_api_version")
        self.session_id = str(self.job.get("session_id") or "").strip()
        if not self.session_id:
            raise ProtocolError("job.session_id is required")
        session_root = Path(str(self.job.get("session_root") or self.job_path.parent / "sessions"))
        self.session_dir = session_root / self.session_id
        self.state_path = self.session_dir / "workflow_state.json"

    def _new_state(self) -> dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "program_api_version": PROGRAM_API_VERSION,
            "session_id": self.session_id,
            "program": self.job["program"],
            "program_input": self.job.get("program_input", {}),
            "status": "running",
            "created_at_utc": utc_now(),
            "updated_at_utc": utc_now(),
            "journal": [],
            "memory": {},
            "capabilities": sorted({
                "read_stage", "move_stage", "read_analog", "write_analog",
                "wait", "grab", "display", "review", "done", "abort",
            }),
            "ui": {"phase": "starting", "title": "Starting workflow", "detail": ""},
        }

    def load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return self._new_state()
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        if state.get("protocol_version") != PROTOCOL_VERSION:
            raise ProtocolError("session protocol version does not match host")
        if state.get("program") != self.job.get("program"):
            raise ProtocolError("job program changed inside an existing session")
        return state

    def save_state(self, state: dict[str, Any]) -> None:
        state["updated_at_utc"] = utc_now()
        atomic_write_json(self.state_path, state)

    @staticmethod
    def _pending(state: dict[str, Any]) -> dict[str, Any] | None:
        pending = [entry for entry in state.get("journal", []) if entry.get("status") == "pending"]
        if len(pending) > 1:
            raise ProtocolError("journal contains more than one pending operation")
        return pending[0] if pending else None

    def _record_completion(self, state: dict[str, Any], completion: dict[str, Any]) -> None:
        pending = self._pending(state)
        if pending is None:
            raise ProtocolError("backend supplied a completion but no operation is pending")
        command_id = str(completion.get("command_id") or "")
        if command_id != pending.get("operation_id"):
            raise ProtocolError(
                f"completion command_id {command_id!r} does not match pending "
                f"{pending.get('operation_id')!r}"
            )
        value = completion.get("result", {})
        if not isinstance(value, dict):
            raise ProtocolError("completion.result must be an object")
        pending["status"] = "completed"
        pending["completed_at_utc"] = utc_now()
        pending["result"] = {
            "ok": bool(completion.get("ok")),
            "value": value,
            "error": str(completion.get("error") or ""),
        }

    def turn(self, completion: dict[str, Any] | None = None) -> dict[str, Any]:
        state = self.load_state()
        if state.get("status") in {"done", "aborted", "failed"}:
            return self._terminal_envelope(state)
        if completion is None and self._pending(state) is not None:
            pending = self._pending(state) or {}
            return {
                "protocol_version": PROTOCOL_VERSION,
                "status": "recovery_required",
                "session_id": self.session_id,
                "summary": {},
                "error": (
                    "session has an unacknowledged machine command; do not replay it blindly. "
                    "Reconcile physical state and complete or abandon the session explicitly"
                ),
                "pending_command": {
                    "command_id": pending.get("operation_id"),
                    "kind": pending.get("kind"),
                    "args": pending.get("args", {}),
                },
                "memory": state.get("memory", {}),
                "ui": state.get("ui", {}),
                "journal_length": len(state.get("journal", [])),
            }
        if completion is not None:
            self._record_completion(state, completion)
            self.save_state(state)

        machine = Machine(state)
        program = load_program(str(state["program"]))
        try:
            program(machine, dict(state.get("program_input") or {}))
        except SuspendExecution as suspended:
            self.save_state(state)
            return {
                "protocol_version": PROTOCOL_VERSION,
                "status": "command",
                "session_id": self.session_id,
                "command": suspended.command,
                "memory": state.get("memory", {}),
                "ui": state.get("ui", {}),
                "journal_length": len(state.get("journal", [])),
            }
        except WorkflowDone as finished:
            state["status"] = "done"
            state["summary"] = finished.summary
            state["finished_at_utc"] = utc_now()
            self.save_state(state)
            return self._terminal_envelope(state)
        except WorkflowAbort as aborted:
            state["status"] = "aborted"
            state["error"] = aborted.reason
            state["finished_at_utc"] = utc_now()
            self.save_state(state)
            return self._terminal_envelope(state)
        except Exception as exc:  # noqa: BLE001 - convert arbitrary user-program failure to durable state.
            state["status"] = "failed"
            state["error"] = f"{type(exc).__name__}: {exc}"
            state["finished_at_utc"] = utc_now()
            self.save_state(state)
            return self._terminal_envelope(state)
        state["status"] = "failed"
        state["error"] = "workflow returned without calling machine.done() or machine.abort()"
        self.save_state(state)
        return self._terminal_envelope(state)

    def _terminal_envelope(self, state: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "status": str(state.get("status")),
            "session_id": self.session_id,
            "summary": state.get("summary", {}),
            "error": str(state.get("error") or ""),
            "memory": state.get("memory", {}),
            "ui": state.get("ui", {}),
            "journal_length": len(state.get("journal", [])),
        }


class UniversalYaseHost(TMPythonStatementJ):
    """TMPython entry point used by the unedited universal XSEQ."""

    def run(self, params_in: dict[str, Any]) -> dict[str, Any]:
        try:
            if str(params_in.get("protocol_version")) != PROTOCOL_VERSION:
                raise ProtocolError("protocol_version mismatch")
            job_path = Path(str(params_in.get("job_path") or DEFAULT_JOB_PATH))
            completion = params_in.get("completion")
            if completion is not None and not isinstance(completion, dict):
                raise ProtocolError("completion must be an object or null")
            return UniversalHost(job_path).turn(completion)
        except Exception as exc:  # noqa: BLE001 - never let errors escape the TMPython JSON boundary.
            return {
                "protocol_version": PROTOCOL_VERSION,
                "status": "failed",
                "session_id": "",
                "summary": {},
                "error": f"{type(exc).__name__}: {exc}",
                "memory": {},
                "ui": {},
                "journal_length": 0,
            }


class UniversalYasePythonAction(TMPythonStatementJ):
    """Execute a Python-owned UI action while YASE retains machine ownership.

    The fixed XSEQ uses this only for ``review``.  It receives no stage or IO
    handle, so review code cannot bypass the primitive dispatcher.
    """

    def run(self, params_in: dict[str, Any]) -> dict[str, Any]:
        try:
            command = params_in.get("command")
            if not isinstance(command, dict) or command.get("kind") != "review":
                raise ProtocolError("UniversalYasePythonAction only accepts review commands")
            command_id = str(command.get("command_id") or "")
            args = command.get("args", {})
            if not isinstance(args, dict):
                raise ProtocolError("review command args must be an object")
            runner = Path(__file__).with_name("review_ui.py")
            with tempfile.TemporaryDirectory(prefix="universal_yase_review_") as temp_dir:
                request_path = Path(temp_dir) / "request.json"
                result_path = Path(temp_dir) / "result.json"
                request_path.write_text(json.dumps(args), encoding="utf-8")
                subprocess.run(
                    [sys.executable, str(runner), str(request_path), str(result_path)],
                    check=True,
                )
                if not result_path.is_file():
                    raise ProtocolError("review UI exited without a result")
                result = json.loads(result_path.read_text(encoding="utf-8"))
            accepted = bool(result.get("accepted"))
            return make_completion(
                command_id,
                ok=accepted,
                result=result,
                error="" if accepted else str(result.get("error") or "operator cancelled review"),
            )
        except Exception as exc:  # noqa: BLE001 - review subprocess errors must return a completion.
            return make_completion("", ok=False, error=f"{type(exc).__name__}: {exc}")


def make_completion(command_id: str, *, ok: bool, result: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    """Shared helper used by the VM and protocol tests."""

    return {
        "command_id": str(command_id),
        "ok": bool(ok),
        "result": result or {},
        "error": str(error),
    }
