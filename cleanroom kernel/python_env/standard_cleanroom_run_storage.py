"""Run ownership for the compiled kernel's disposable JSON projections.

Logical ``log/foo.json`` keys in SQLite stay stable; physical files belong to
one invocation of one run. This module never imports old flat log files into
canonical state, and never changes acquisition or motion policy.
"""

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

MEMORY_KEY = "log/cleanroom_vision_memory.json"
COMPLETION_KEY = "log/cleanroom_complete_run.json"
HANDOFF_KEYS = frozenset({MEMORY_KEY, COMPLETION_KEY})
INDEPENDENT_PROGRAMS = frozenset(
    {
        "combined_workflow",
        "calibrate_ball_1",
        "calibrate_ball_2",
        "manual_save",
    }
)
_CURRENT: ContextVar[RunStorage | None] = ContextVar(
    "cleanroom_run_storage", default=None
)


def component(value: Any) -> str:
    text = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,179}", text) or text.endswith(
        "."
    ):
        raise ValueError(f"invalid run storage component: {text!r}")
    if text.split(".")[0].upper() in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        raise ValueError("reserved run storage component")
    return text


def new_directory_id(program: str, session_id: str) -> str:
    """Bind a short readable physical directory to one durable invocation.

    A timestamp plus an exists() check races when two sessions are constructed
    before either creates files. The session-derived suffix is available before
    any I/O and remains stable when the same invocation is reconstructed.
    """
    program = component(program)
    session_id = component(session_id)
    suffix = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:20]
    return component(f"{program[:32]}_{suffix}")


def atomic_json(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        # Use the kernel's existing Windows/OneDrive retry contract.
        import time

        from cleanroom.services.workflow_calls import (
            ATOMIC_REPLACE_ATTEMPTS,
            ATOMIC_REPLACE_RETRY_SECONDS,
        )

        for attempt in range(ATOMIC_REPLACE_ATTEMPTS):
            try:
                os.replace(name, path)
                break
            except PermissionError:
                if attempt + 1 == ATOMIC_REPLACE_ATTEMPTS:
                    raise
                time.sleep(ATOMIC_REPLACE_RETRY_SECONDS)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def replace_prefix(value: Any, old: str, new: str) -> Any:
    if isinstance(value, dict):
        return {key: replace_prefix(item, old, new) for key, item in value.items()}
    if isinstance(value, list):
        return [replace_prefix(item, old, new) for item in value]
    if isinstance(value, str):
        return value.replace(
            old.replace("\\", "/") + "/", new.replace("\\", "/") + "/"
        ).replace(old.replace("/", "\\") + "\\", new.replace("/", "\\") + "\\")
    return value


class RunStorage:
    def __init__(
        self, state: dict[str, Any], python_root: Path, session_id: str | None = None
    ):
        self.state = state
        self.python_root = python_root.resolve()
        self.log_root = self.python_root / "log"
        self.evidence_root = self.log_root / "cleanroom_run_evidence"
        saved = state.get("run_storage")
        if not isinstance(saved, dict):
            sid = component(session_id or uuid.uuid4().hex)
            program = str(state["program_id"])
            memory = (state.get("compatibility_json_projections") or {}).get(
                MEMORY_KEY
            ) or {}
            run_id = str((memory.get("active_run") or {}).get("run_id") or "")
            attached = bool(run_id and program not in INDEPENDENT_PROGRAMS)
            owner_kind = (
                "manual"
                if program == "manual_save"
                else "run"
                if attached
                else "operation"
            )
            directory_id = new_directory_id(program, sid)
            saved = {
                "schema_version": 1,
                # An operation owner already identifies exactly one kernel
                # session. Layout 2 uses a bounded program/session physical
                # ID and does not expose or repeat the protocol's random UUID.
                # The distinction is retained so an invocation already running
                # on layout 1 keeps resolving existing files to one location.
                "layout_version": 3 if program == "combined_workflow" else 2,
                "session_id": sid,
                "directory_id": directory_id,
                "program_id": program,
                "owner_kind": owner_kind,
                "owner_id": component(run_id)
                if attached
                else component("operation_" + directory_id),
            }
            state["run_storage"] = saved
        if saved.get("schema_version") != 1 or saved.get("owner_kind") not in {
            "run",
            "operation",
            "manual",
        }:
            raise ValueError("unsupported run storage ownership record")
        if saved.get("layout_version", 1) not in {1, 2, 3}:
            raise ValueError("unsupported run storage layout")
        component(saved["session_id"])
        component(saved["owner_id"])
        if saved.get("layout_version", 1) >= 2:
            component(saved["directory_id"])
        self.record = saved

    @property
    def is_prestart(self) -> bool:
        """New Combined sessions have SQL state, but no file owner until Start."""
        return (
            self.record.get("layout_version") == 3
            and self.record["program_id"] == "combined_workflow"
            and self.record["owner_kind"] == "operation"
        )

    @property
    def owner_root(self) -> Path:
        if self.record["owner_kind"] == "manual":
            return self.log_root / "manual_save_runtime"
        return self.evidence_root / self.record["owner_id"]

    @property
    def runtime(self) -> Path:
        directory_id = self.record.get("directory_id", self.record["session_id"])
        if self.record["owner_kind"] == "manual":
            return self.owner_root / directory_id
        if (
            self.record["owner_kind"] == "operation"
            and self.record.get("layout_version", 1) >= 2
        ):
            return self.owner_root / "runtime"
        return self.owner_root / "runtime" / directory_id

    def prepare(self) -> None:
        if self.is_prestart:
            return
        self.runtime.mkdir(parents=True, exist_ok=True)
        marker = self.runtime / "storage.json"
        if marker.exists():
            owner = json.loads(marker.read_text(encoding="utf-8"))
            if owner.get("session_id") != self.record["session_id"]:
                raise ValueError("runtime directory belongs to another invocation")
        else:
            atomic_json(
                marker,
                {
                    **self.record,
                    "record_type": "cleanroom_runtime_storage",
                    "projection_authority": "standard_cleanroom_state.sqlite3",
                    "logical_projection_prefix": "log/",
                },
            )

    def route(self, path: Path) -> Path:
        """Only reroute legacy files directly under log; archives are read-only inputs."""
        resolved = path.resolve()
        if resolved.parent == self.log_root:
            # These are durable directory roots, not legacy flat projection
            # files.  In particular, routing cleanroom_run_evidence into the
            # invocation runtime makes run_evidence_dir stale as soon as Start
            # Run binds that invocation to its named run.
            if resolved.name in {
                "_service",
                "cleanroom_run_evidence",
                "manual_save_runtime",
                "manual_saved_position_images",
            }:
                return path
            if resolved.name.startswith("standard_cleanroom_state.sqlite3"):
                return path
            if resolved.name == "python_vision_input.bmp":
                return self.runtime / "scratch" / resolved.name
            return self.runtime / resolved.name
        return path

    def logical_key(self, path: Path) -> str:
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(self.runtime.resolve())
        except ValueError:
            relative = resolved.relative_to(self.python_root)
            return relative.as_posix()
        return "log/" + relative.as_posix()

    def bind_new_run(self, params: dict[str, Any], run_id: str) -> None:
        """Create file storage directly under the named run after Start Run."""
        if (
            self.record["program_id"] != "combined_workflow"
            or self.record["owner_kind"] != "operation"
        ):
            raise ValueError(
                "only an unbound Combined invocation may create a named run"
            )
        if not self.is_prestart:
            raise ValueError("Restart this older unbound Combined session before Start Run")
        run_id = component(run_id)
        old_runtime = self.runtime.resolve()
        new_root = (self.evidence_root / run_id).resolve()
        new_root.relative_to(self.evidence_root.resolve())
        destination = new_root / "runtime" / self.record.get(
            "directory_id", self.record["session_id"]
        )
        # No file storage is materialized before naming. Never adopt or remove
        # an unexpected existing pre-start directory.
        if old_runtime.exists():
            raise ValueError("unexpected files in SQL-only pre-start storage")
        if destination.exists():
            raise ValueError("run runtime destination already exists")
        destination.mkdir(parents=True, exist_ok=False)
        self.record.update(owner_kind="run", owner_id=run_id)
        for key in ("variables", "compatibility_json_projections"):
            original = self.state.setdefault(key, {})
            updated = replace_prefix(
                original, old_runtime.as_posix(), destination.as_posix()
            )
            original.clear()
            original.update(updated)
        routed = replace_prefix(params, old_runtime.as_posix(), destination.as_posix())
        params.clear()
        params.update(routed)
        self.prepare()
        atomic_json(
            self.runtime / "storage.json",
            {
                **self.record,
                "record_type": "cleanroom_runtime_storage",
                "projection_authority": "standard_cleanroom_state.sqlite3",
            },
        )

    def copy_camera_scratch(self, source: Path) -> Path:
        destination = self.runtime / "scratch" / "python_vision_input.bmp"
        if not source.is_file():
            raise FileNotFoundError(f"camera transfer image is missing: {source}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Last transfer only. Existing durable captures / AF retention remain unchanged.
        staging = destination.with_suffix(".bmp.tmp")
        shutil.copyfile(source, staging)
        os.replace(staging, destination)
        return destination

    def checkpoint(self, decision: dict[str, Any]) -> None:
        if self.is_prestart:
            return
        atomic_json(
            self.runtime / "kernel_status.json",
            {
                **self.record,
                "status": decision.get("status"),
                "pc": self.state.get("pc"),
                "command": decision.get("command"),
                "summary": decision.get("summary"),
                "error": decision.get("error", ""),
            },
        )


@contextmanager
def activate(storage: RunStorage) -> Iterator[RunStorage]:
    storage.prepare()
    token = _CURRENT.set(storage)
    try:
        yield storage
    finally:
        _CURRENT.reset(token)


def current() -> RunStorage | None:
    return _CURRENT.get()


def temporary_directory(
    *, prefix: str, dir: str | None = None
) -> tempfile.TemporaryDirectory:
    """Keep disposable UI exchanges with their owner; retain ordinary cleanup."""
    storage = current()
    if dir is None and storage is not None and not storage.is_prestart:
        scratch = storage.runtime / "scratch"
        scratch.mkdir(parents=True, exist_ok=True)
        dir = str(scratch)
    return tempfile.TemporaryDirectory(prefix=prefix, dir=dir)


def bind_new_run(params: dict[str, Any], run_id: str) -> None:
    storage = current()
    if storage is not None:
        storage.bind_new_run(params, run_id)
