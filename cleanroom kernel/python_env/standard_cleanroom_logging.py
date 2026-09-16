"""Bound the existing TMPython file sinks without patching vendor packages.

Logging before/after a kernel invocation has no trustworthy run owner and goes
to _service. During adapter execution the active storage context owns the log.
SQLite, captures and procedure responses remain the full evidence; verbose
vendor debug records are truncated and rotated, never copied into SQLite.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from standard_cleanroom_run_storage import current

MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3
MAX_RECORD_BYTES = 64 * 1024


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """One lock per destination, including between separate TMPython workers."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:  # Offline tests can also run on Linux.
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class BoundedTMPythonHandler(logging.Handler):
    def __init__(self, log_root: Path):
        super().__init__()
        self.log_root = log_root.resolve()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            storage = current()
            directory = (
                storage.runtime / "logs"
                if storage is not None and not storage.is_prestart
                else self.log_root / "_service"
            )
            target = directory / "tmpython.log"
            encoded = (self.format(record) + "\n").encode("utf-8", errors="replace")
            if len(encoded) > MAX_RECORD_BYTES:
                encoded = (
                    encoded[: MAX_RECORD_BYTES - 64]
                    .decode("utf-8", errors="ignore")
                    .encode("utf-8")
                    + b"\n[debug record truncated; canonical state is in SQLite]\n"
                )
            with locked(directory / "tmpython.lock"):
                if target.exists() and target.stat().st_size + len(encoded) > MAX_BYTES:
                    oldest = directory / f"tmpython.log.{BACKUP_COUNT}"
                    if oldest.exists():
                        oldest.unlink()
                    for index in range(BACKUP_COUNT - 1, 0, -1):
                        source = directory / f"tmpython.log.{index}"
                        if source.exists():
                            source.replace(directory / f"tmpython.log.{index + 1}")
                    target.replace(directory / "tmpython.log.1")
                with target.open("ab") as stream:
                    stream.write(encoded)
        except Exception:  # noqa: BLE001 - logging must not interrupt receipt persistence.
            # Logging cannot interrupt a pending motion receipt/SQL commit.
            self.handleError(record)


def install_tmpython_log_bounds(log_root: Path) -> int:
    """Replace only vendor-style file handlers; leave console/application logs alone."""
    replacements: dict[int, BoundedTMPythonHandler] = {}
    loggers = [
        logging.getLogger(),
        *(
            item
            for item in list(logging.Logger.manager.loggerDict.values())
            if isinstance(item, logging.Logger)
        ),
    ]
    for logger in loggers:
        for old in list(logger.handlers):
            if not isinstance(old, logging.FileHandler):
                continue
            path = Path(old.baseFilename).resolve()
            if (
                path.parent != log_root.resolve()
                or not path.name.startswith("tmpython_")
                or path.suffix != ".log"
            ):
                continue
            replacement = replacements.get(id(old))
            if replacement is None:
                replacement = BoundedTMPythonHandler(log_root)
                replacement.setLevel(old.level)
                replacement.setFormatter(old.formatter)
                for log_filter in old.filters:
                    replacement.addFilter(log_filter)
                replacements[id(old)] = replacement
                old.close()
            logger.removeHandler(old)
            logger.addHandler(replacement)
    return len(replacements)
