"""Prepare or launch a read-only optimizer review from retained session data.

This tool never dispatches a machine operation.  It translates a retained
``session.json`` (or imported ``legacy_session.json``) into the same review
request consumed by the active Tk optimizer UI.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
DEFAULT_OUTPUT = (
    CLEANROOM_ROOT.parent
    / "vision_lab_output"
    / "optical_optimizer_replay_2026-09-01"
)
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402


JsonDict = dict[str, Any]


def read_state(path: Path) -> JsonDict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TypeError("optimizer session must be a JSON object")
    return value


def replay_request(state: JsonDict) -> JsonDict:
    return {
        "mode": "review",
        "kind": "final_history",
        "state_summary": optical.review_state_summary(state),
        "visualization": optical.visualization_data(state),
        "replay_provenance": {
            "read_only": True,
            "machine_motion": False,
            "source_schema_version": state.get("schema_version"),
            "source_session_id": state.get("session_id"),
        },
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("session", type=Path, help="retained session.json or legacy_session.json")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--launch",
        action="store_true",
        help="open the active Tk review UI and wait until it is closed",
    )
    args = parser.parse_args()

    state = read_state(args.session.resolve())
    request = replay_request(state)
    output_dir = args.output_dir.resolve()
    request_path = output_dir / "request.json"
    result_path = output_dir / "result.json"
    write_json(request_path, request)
    write_json(
        output_dir / "replay_manifest.json",
        {
            "record_type": "cleanroom_optical_optimizer_read_only_ui_replay",
            "source_session": str(args.session.resolve()),
            "source_session_id": state.get("session_id"),
            "source_schema_version": state.get("schema_version"),
            "algorithm_id": (state.get("selection") or {}).get("algorithm_id"),
            "sample_count": len(state.get("samples") or []),
            "request_path": str(request_path),
            "result_path": str(result_path),
            "machine_motion": False,
        },
    )
    print(request_path)
    if args.launch:
        subprocess.run(
            [
                sys.executable,
                str(PYTHON_ENV / "cleanroom_optical_alignment.py"),
                "--ui",
                str(request_path),
                str(result_path),
            ],
            check=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
