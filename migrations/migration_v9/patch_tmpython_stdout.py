"""Patch the installed TestMaster TMPython worker to prevent stdout deadlocks."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from typing import Sequence


UNSAFE_EXPRESSION = "print(pformat(self.input_params))"
PATCH_COMMENT = (
    "# TMPython stdout safety: input is recorded by log.debug below; "
    "do not write it to the launcher handshake pipe."
)


def statement_source_path() -> Path:
    spec = importlib.util.find_spec("tmpython.statement")
    if spec is None or not spec.origin:
        raise RuntimeError("tmpython.statement is not installed in this interpreter")
    return Path(spec.origin).resolve()


def patch_statement_source(path: Path, *, check_only: bool) -> str:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    unsafe_indexes = [
        index
        for index, line in enumerate(lines)
        if line.strip() == UNSAFE_EXPRESSION
    ]
    if not unsafe_indexes:
        if UNSAFE_EXPRESSION in source:
            raise RuntimeError(
                f"unsafe TMPython stdout expression has an unsupported layout in {path}"
            )
        return "safe"
    if len(unsafe_indexes) != 1:
        raise RuntimeError(
            f"expected one unsafe TMPython stdout print in {path}, found {len(unsafe_indexes)}"
        )
    if check_only:
        return "unsafe"
    index = unsafe_indexes[0]
    line = lines[index]
    indentation = line[: len(line) - len(line.lstrip())]
    newline = "\r\n" if line.endswith("\r\n") else "\n"
    lines[index] = f"{indentation}{PATCH_COMMENT}{newline}"
    path.write_text("".join(lines), encoding="utf-8")
    return "patched"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prevent testmaster-pyexec from printing every ParamIn value to stdout."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Report safety without changing the installed package.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    path = statement_source_path()
    status = patch_statement_source(path, check_only=args.check)
    print(f"TMPython stdout safety: {status} ({path})")
    return 1 if status == "unsafe" else 0


if __name__ == "__main__":
    raise SystemExit(main())
