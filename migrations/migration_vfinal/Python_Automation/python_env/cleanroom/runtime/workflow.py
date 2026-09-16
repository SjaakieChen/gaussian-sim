"""Durable turns for Python workflows using the existing host and storage.

The program selects every phase and command. This helper owns run identity,
receipt validation and the established shared-record checkpoint only.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path

import standard_cleanroom_run_storage as run_storage
from cleanroom.services import workflow_calls as services


class ProgramRejected(Exception):
    """An established program guard, retaining its operator message and code."""
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Workflow:
    def __init__(self, context, program_id, *, sources):
        self.context = context
        self.state = context.domain_state
        digest = hashlib.sha256()
        for source in sources:
            digest.update(Path(source).read_bytes())
        identity = digest.hexdigest()
        if self.state.get("python_workflow_version") == 1:
            if self.state.get("program_id") != program_id or self.state.get("program_digest") != identity:
                raise services.WorkflowError("Python workflow changed during an active session")
        elif self.state.get("adapter_schema_version"):
            raise services.WorkflowError("Resume this older session with its retained source installation")
        else:
            shared = self.state.get("compatibility_json_projections", {})
            self.state.clear()
            self.state.update(python_workflow_version=1, program_id=program_id,
                              program_digest=identity, phase="start",
                              entry_input=dict(context.entry_input), awaiting=None)
            if isinstance(shared, Mapping):
                self.state["compatibility_json_projections"] = {
                    key: value for key, value in shared.items() if key in run_storage.HANDOFF_KEYS}
        self.phase = self.state["phase"]
        self.result = {}
        if context.observation is not None:
            if not self.state.get("awaiting"):
                raise services.WorkflowError("Receipt received without a pending command")
            if context.observation.get("outcome") != "succeeded":
                raise services.WorkflowError(context.observation.get("error") or "Machine action did not succeed")
            result = context.observation.get("result") or {}
            if not isinstance(result, dict):
                raise services.WorkflowError("Receipt result must be an object")
            self.result = result
            self.state["awaiting"] = None
        elif self.state.get("awaiting"):
            raise services.WorkflowError("Workflow resumed without the awaited receipt")
        self.storage = run_storage.RunStorage(self.state, services.PYTHON_ROOT, context.session_id)

    def __enter__(self):
        self.activation = run_storage.activate(self.storage)
        self.activation.__enter__()
        return self

    def __exit__(self, kind, exception, traceback):
        try:
            if exception:
                self.storage.checkpoint({"status": "error", "error": f"{kind.__name__}: {exception}"})
        finally:
            self.activation.__exit__(kind, exception, traceback)

    def send(self, kind, payload, next_phase, text=None):
        self.state["phase"] = next_phase
        self.state["awaiting"] = kind
        if text is not None:
            self.state["ui_text"] = text
        decision = {"status": "command", "command": {"kind": kind, "payload": payload},
                    "domain_state": self.state, "ui": {"text": self.state.get("ui_text", "")}}
        self.storage.checkpoint(decision)
        return decision

    def finish(self, error_type, message):
        status = "done" if error_type == 0 else "cancelled" if any(
            word in message.lower() for word in ("cancel", "abort")) else "error"
        self.state["phase"] = "finished"
        decision = {"status": status, "domain_state": self.state,
                    "summary": {"program_id": self.state["program_id"], "source_compatible": True,
                                "ErrorType": float(error_type), "ErrorMessage": message},
                    "error": message if status == "error" else ""}
        self.storage.checkpoint(decision)
        return decision

    def call(self, target, arguments):
        return services.invoke(target, arguments, self.state)

    def write_record(self, name, text):
        if self.storage.is_prestart:
            import json
            self.state.setdefault("compatibility_json_projections", {})["log/" + name] = json.loads(text)
            return
        path = self.storage.route(services.PYTHON_ROOT / "log" / name)
        services._atomic_write(path, text)


def measurement_arguments(command):
    root = services.PYTHON_ROOT.as_posix()
    memory = root + "/log/cleanroom_vision_memory.json"
    return {"schema_version": 4, "command": command, "memory_path": memory,
            "memory_output_path": memory, "output_path": memory,
            "data_path": root + "/cleanroom_data.json"}


def pose_fields(result):
    """Preserve the six-decimal measurement inputs of the existing workflows."""
    from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS
    positions = result.get("positions", result)
    return {field: float(f"{float(positions.get(stage, positions.get(field))):.6f}")
            for stage, field in STAGE_RESULT_FIELDS.items() if stage in {
                "Camera_X", "Camera_Y", "Camera_Z", "Align_X1", "Align_Y1", "Align_Z1",
                "Align_X2", "Align_Y2", "Align_Z2", "Zoom"}}
