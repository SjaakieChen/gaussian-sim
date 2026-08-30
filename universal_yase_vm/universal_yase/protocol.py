"""Backend-independent workflow API used by both YASE and the virtual machine.

The public :class:`Machine` methods are deliberately synchronous.  A workflow
looks like ordinary Python, but every external operation is journalled.  A
fresh TMPython invocation re-runs the workflow from its entry point; completed
operations return their recorded result and the first unresolved operation
suspends execution so the fixed XSEQ kernel can perform it.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

PROTOCOL_VERSION = "universal-yase/1.0"

MACHINE_ACTIONS = frozenset(
    {
        "read_stage",
        "move_stage",
        "read_analog",
        "write_analog",
        "wait",
        "grab",
        "display",
        "review",
        "done",
        "abort",
    }
)


class ProtocolError(RuntimeError):
    """The workflow changed incompatibly or the backend returned bad data."""


class CommandFailed(RuntimeError):
    """A machine primitive completed unsuccessfully."""


@dataclass
class SuspendExecution(BaseException):
    """Internal control flow: the backend must execute ``command`` next."""

    command: dict[str, Any]


@dataclass
class WorkflowDone(BaseException):
    """Internal control flow raised after a journalled ``done`` completes."""

    summary: dict[str, Any]


@dataclass
class WorkflowAbort(BaseException):
    """Internal control flow raised after a journalled ``abort`` completes."""

    reason: str


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _finite(value: Any, name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number")
    return result


def _text(value: Any, name: str) -> str:
    result = str(value or "").strip()
    if not result:
        raise ValueError(f"{name} is required")
    return result


def _operation_id(index: int, kind: str, args: dict[str, Any], key: str | None) -> str:
    payload = {"index": index, "kind": kind, "args": args, "key": key}
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:16]
    return f"op-{index:05d}-{digest}"


class Machine:
    """The only object a universal workflow needs.

    Do normal calculations and branching in Python.  Route every external
    effect through this object so replay remains deterministic.
    """

    def __init__(self, state: dict[str, Any]):
        self._state = state
        self._journal: list[dict[str, Any]] = state.setdefault("journal", [])
        self._cursor = 0

    @property
    def memory(self) -> dict[str, Any]:
        """Durable workflow values shown by the VM UI."""

        return self._state.setdefault("memory", {})

    def remember(self, key: str, value: Any) -> Any:
        """Publish deterministic workflow state without creating a machine action."""

        key = _text(key, "memory key")
        # Round-trip validates that the UI/journal can persist the value.
        stored = json.loads(canonical_json(value))
        self.memory[key] = stored
        return stored

    def require_capabilities(self, *names: str) -> None:
        """Fail before motion when the selected backend lacks a used primitive."""

        available = set(self._state.get("capabilities", MACHINE_ACTIONS))
        missing = {_text(name, "capability") for name in names} - available
        if missing:
            raise ProtocolError(f"backend lacks required capabilities: {sorted(missing)}")

    def publish(self, *, phase: str, title: str, detail: str = "", **fields: Any) -> None:
        """Update the operator-facing state shown by both backends."""

        model = {"phase": _text(phase, "phase"), "title": _text(title, "title"), "detail": str(detail)}
        model.update(json.loads(canonical_json(fields)))
        self._state["ui"] = model

    def _call(self, kind: str, args: dict[str, Any], *, key: str | None = None) -> dict[str, Any]:
        if kind not in MACHINE_ACTIONS:
            raise ProtocolError(f"unsupported universal action {kind!r}")
        clean_args = json.loads(canonical_json(args))
        index = self._cursor
        self._cursor += 1
        operation_id = _operation_id(index, kind, clean_args, key)

        if index < len(self._journal):
            entry = self._journal[index]
            expected = (entry.get("operation_id"), entry.get("kind"), entry.get("args"))
            actual = (operation_id, kind, clean_args)
            if expected != actual:
                raise ProtocolError(
                    "workflow replay diverged at operation "
                    f"{index}: recorded={expected!r}, current={actual!r}"
                )
            if entry.get("status") == "pending":
                raise SuspendExecution(self._command(entry))
            if entry.get("status") != "completed":
                raise ProtocolError(f"invalid journal status at operation {index}")
            result = entry.get("result")
            if not isinstance(result, dict):
                raise ProtocolError(f"operation {operation_id} has no result object")
            if not bool(result.get("ok")):
                raise CommandFailed(str(result.get("error") or f"{kind} failed"))
            payload = result.get("value", {})
            return payload if isinstance(payload, dict) else {"value": payload}

        entry = {
            "index": index,
            "operation_id": operation_id,
            "kind": kind,
            "args": clean_args,
            "key": key,
            "status": "pending",
        }
        self._journal.append(entry)
        raise SuspendExecution(self._command(entry))

    def _command(self, entry: dict[str, Any]) -> dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "command_id": entry["operation_id"],
            "kind": entry["kind"],
            "args": entry["args"],
            "ui": self._state.get("ui", {}),
        }

    def read_stage(self, stage: str, *, key: str | None = None) -> float:
        result = self._call("read_stage", {"stage": _text(stage, "stage")}, key=key)
        return _finite(result.get("position_um"), "position_um")

    def move_stage(
        self,
        stage: str,
        distance_um: float,
        *,
        velocity_um_s: float,
        mode: str = "absolute",
        key: str | None = None,
        intent: str = "",
    ) -> float:
        mode = str(mode).lower().strip()
        if mode not in {"absolute", "relative"}:
            raise ValueError("mode must be 'absolute' or 'relative'")
        velocity = _finite(velocity_um_s, "velocity_um_s")
        if velocity <= 0:
            raise ValueError("velocity_um_s must be positive")
        result = self._call(
            "move_stage",
            {
                "stage": _text(stage, "stage"),
                "distance_um": _finite(distance_um, "distance_um"),
                "velocity_um_s": velocity,
                "mode": mode.capitalize(),
                "intent": str(intent),
            },
            key=key,
        )
        return _finite(result.get("position_um"), "position_um")

    def read_analog(self, line: str, *, key: str | None = None) -> float:
        result = self._call("read_analog", {"line": _text(line, "line")}, key=key)
        return _finite(result.get("value"), "analog value")

    def write_analog(self, line: str, value: float, *, key: str | None = None) -> float:
        result = self._call(
            "write_analog",
            {"line": _text(line, "line"), "value": _finite(value, "analog value")},
            key=key,
        )
        return _finite(result.get("value"), "analog value")

    def wait(self, milliseconds: int, *, key: str | None = None) -> None:
        value = int(milliseconds)
        if value < 0:
            raise ValueError("milliseconds must not be negative")
        self._call("wait", {"milliseconds": value}, key=key)

    def grab(
        self,
        *,
        camera: str = "CAM_12",
        filename: str,
        scene: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> dict[str, Any]:
        filename_text = _text(filename, "filename")
        if Path(filename_text).suffix.lower() != ".bmp":
            raise ValueError("grab filename must end in .bmp for the commissioned IMAQ bridge")
        result = self._call(
            "grab",
            {
                "camera": _text(camera, "camera"),
                "filename": filename_text,
                "scene": scene or {},
            },
            key=key,
        )
        # The real XSEQ writes exactly the requested path.  It need not splice
        # that potentially escaped string back into completion JSON.
        result.setdefault("image_path", filename_text)
        return result

    def display(self, text: str, *, level: str = "info", key: str | None = None) -> None:
        self._call("display", {"text": _text(text, "text"), "level": str(level)}, key=key)

    def review(
        self,
        *,
        image_path: str,
        title: str,
        target_kind: str,
        capture_id: str,
        phase: str,
        key: str | None = None,
    ) -> dict[str, Any]:
        return self._call(
            "review",
            {
                "image_path": _text(image_path, "image_path"),
                "title": _text(title, "title"),
                "target_kind": _text(target_kind, "target_kind"),
                "capture_id": _text(capture_id, "capture_id"),
                "phase": _text(phase, "phase"),
            },
            key=key,
        )

    def done(self, summary: dict[str, Any] | None = None, *, key: str = "workflow-done") -> NoReturn:
        result = self._call("done", {"summary": summary or {}}, key=key)
        raise WorkflowDone(result.get("summary", summary or {}))

    def abort(self, reason: str, *, key: str = "workflow-abort") -> NoReturn:
        self._call("abort", {"reason": _text(reason, "abort reason")}, key=key)
        raise WorkflowAbort(reason)


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ProtocolError(f"{path} must contain a JSON object")
    return value
