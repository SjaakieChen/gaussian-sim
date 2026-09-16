"""Verified durable operation evidence; SQLite is its active execution cache."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from standard_cleanroom_protocol import canonical_json


class ArchiveError(RuntimeError):
    pass


def _root(database_path):
    return Path(database_path).resolve().parent


def catalog_path(database_path):
    return _root(database_path) / "cleanroom_run_evidence" / "kernel_archive" / "catalog.json"


def read_catalog(database_path):
    path = catalog_path(database_path)
    if not path.exists():
        return {"schema_version": 1, "sessions": {}, "shared_domain_state": {}}
    value = json.loads(path.read_text(encoding="utf-8"))
    if (value.get("schema_version") != 1 or not isinstance(value.get("sessions"), dict)
            or not isinstance(value.get("shared_domain_state"), dict)):
        raise ArchiveError("unsupported kernel evidence catalog")
    return value


def _confined(database_path, relative):
    root = _root(database_path)
    path = (root / relative).resolve()
    if path == root or root not in path.parents:
        raise ArchiveError("kernel archive path escapes the evidence root")
    return path


def read_archive(database_path, descriptor):
    path = _confined(database_path, descriptor["path"])
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != descriptor["sha256"]:
        raise ArchiveError("kernel archive checksum does not match")
    value = json.loads(gzip.decompress(raw).decode("utf-8"))
    if value.get("schema_version") != 1 or not isinstance(value.get("tables"), dict):
        raise ArchiveError("unsupported kernel operation archive")
    if value.get("session", {}).get("status") not in {"done", "cancelled", "error"}:
        raise ArchiveError("an active operation cannot be a terminal archive")
    for key in ("session_id", "entry_id", "status"):
        if key in descriptor and value["session"].get(key) != descriptor[key]:
            raise ArchiveError("kernel archive identity does not match its descriptor")
    return value


def _atomic_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, staging = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                os.replace(staging, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(staging):
            os.unlink(staging)


@contextmanager
def _catalog_lock(database_path):
    path = catalog_path(database_path).with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + 10
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ArchiveError("kernel evidence catalog is busy")
                time.sleep(0.05)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def write_archive(database_path, document):
    """Publish verified immutable evidence, then its recoverable shared index.

    A crash after the evidence file write is retryable: an existing terminal
    archive wins, and its catalog publication is completed without rewriting it.
    """
    from standard_cleanroom_run_storage import component
    session = document["session"]
    session_id = component(session["session_id"])
    if session["status"] not in {"done", "cancelled", "error"}:
        raise ArchiveError("refusing to archive active execution state")
    state = json.loads(session["domain_state_json"])
    owner = state.get("run_storage") or {}
    if owner.get("owner_kind") == "run":
        relative = Path("cleanroom_run_evidence") / component(owner["owner_id"]) / "kernel_sessions" / (session_id + ".json.gz")
    else:
        relative = Path("cleanroom_run_evidence") / "operations" / session_id / "kernel_session.json.gz"
    path = _confined(database_path, relative)
    with _catalog_lock(database_path):
        catalog = read_catalog(database_path)
        previous = catalog["sessions"].get(session_id)
        if path.exists():
            raw = path.read_bytes()
            existing = (read_archive(database_path, previous) if previous else
                        json.loads(gzip.decompress(raw).decode("utf-8")))
            same_operation = {key: value for key, value in existing.items() if key != "shared_domain_state"}
            proposed_operation = {key: value for key, value in document.items() if key != "shared_domain_state"}
            if (canonical_json(same_operation) != canonical_json(proposed_operation)
                    or any(record not in existing.get("shared_domain_state", [])
                           for record in document.get("shared_domain_state", []))):
                raise ArchiveError("an existing operation archive differs from the retained SQL evidence")
            # Another session may since have superseded a shared row. The
            # original published value remains this operation's evidence.
            document = existing
        else:
            raw = gzip.compress(canonical_json(document).encode("utf-8"), mtime=0)
            _atomic_bytes(path, raw)
        descriptor = {
            "schema_version": 1, "path": relative.as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "session_id": session_id, "entry_id": session["entry_id"], "status": session["status"],
            "run_number": session.get("run_number"),
            "created_at_utc": session["created_at_utc"], "terminal_at_utc": session["terminal_at_utc"],
            "original_domain_state_hash": hashlib.sha256(session["domain_state_json"].encode("utf-8")).hexdigest(),
            "counts": {name: len(rows) for name, rows in document["tables"].items()},
        }
        verified = read_archive(database_path, descriptor)
        if previous is not None and previous["sha256"] != descriptor["sha256"]:
            raise ArchiveError("kernel archive catalog already has different session evidence")
        catalog["sessions"][session_id] = descriptor
        for record in verified.get("shared_domain_state", []):
            key = record["domain_key"]
            current = catalog["shared_domain_state"].get(key)
            if current is not None and int(current["revision"]) == int(record["revision"]) and current["state_hash"] != record["state_hash"]:
                raise ArchiveError("shared evidence has conflicting values at one revision")
            if current is None or int(record["revision"]) > int(current["revision"]):
                catalog["shared_domain_state"][key] = record
        _atomic_bytes(catalog_path(database_path), (canonical_json(catalog) + "\n").encode("utf-8"))
        if read_catalog(database_path)["sessions"].get(session_id) != descriptor:
            raise ArchiveError("kernel catalog verification failed")
        return descriptor
