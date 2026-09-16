"""Project memory and artifact paths, independent of any application adapter."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from standard_cleanroom_protocol import ProtocolError, json_copy


class MemoryConflict(ProtocolError):
    """Another run changed a named record since this program read it."""


def memory_name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,95}", value):
        raise ValueError("Memory names need a letter followed by letters, digits, dots, underscores or hyphens")
    return value


def validate_writes(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("Memory writes must be an object")
    result = {}
    for name, record in value.items():
        memory_name(name)
        if not isinstance(record, dict) or set(record) != {"expected_revision", "value"}:
            raise ValueError("A memory write requires expected_revision and value")
        revision = record["expected_revision"]
        if type(revision) is not int or revision < 0:
            raise ValueError("Expected memory revision must be a nonnegative integer")
        result[name] = json_copy(record)
    return result


def run_directory(database_path, entry_id, session_id):
    """Short relocatable ownership: the authoritative database owns its run files."""
    label = re.sub(r"[^A-Za-z0-9_-]", "_", entry_id.removeprefix("SUB_"))[:24] or "program"
    token = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:20]
    return Path(database_path).resolve().parent / "runs" / f"{label}_{token}"
