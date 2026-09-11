"""Validate the retained YASE source programs without generating other files."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python_env"))
from xseq_program_source import PROGRAM_SOURCES, SOURCE_ROOT, load_program


def check_all() -> list[str]:
    failures = []
    for program_id in PROGRAM_SOURCES:
        try:
            load_program(program_id)
        except (OSError, ValueError) as exc:
            failures.append(f"{program_id}: {exc}")
    return failures


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate source files (the default)")
    parser.parse_args(argv)
    failures = check_all()
    if failures:
        print("YASE source validation failed: " + "; ".join(failures))
        return 1
    print(f"Verified {len(PROGRAM_SOURCES)} authoritative YASE sources; no generated program files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
