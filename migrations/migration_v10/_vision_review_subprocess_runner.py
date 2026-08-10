"""Runs one vision review session in a fresh, correctly-interpreted subprocess.

TestMaster's TMPython bridge calls statement code on a background worker
thread, not the process main thread. Tkinter's mainloop() is unreliable off
the main thread on Windows: the review window can appear blank and go
"Not Responding" even though nothing in the review code is deadlocked. This
runner gives the review GUI a real, dedicated process (launched with
sys.executable, so the interpreter is never in question) with its own true
main thread, and relays the result back to the caller through a JSON file.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from vision_role_setter import run_v10_vision_review_session  # noqa: E402


def main() -> int:
    args_path = Path(sys.argv[1])
    out_path = Path(sys.argv[2])
    args = json.loads(args_path.read_text(encoding="utf-8"))

    try:
        result = run_v10_vision_review_session(
            args["image_path"],
            roi_output_path=args.get("roi_output_path"),
            result_output_path=args.get("result_output_path"),
            initial_session=args.get("initial_session"),
            capture_id=args.get("capture_id"),
        )
        out_path.write_text(json.dumps({"ok": True, "result": result}), encoding="utf-8")
        return 0
    except Exception as exc:  # pragma: no cover - subprocess boundary
        out_path.write_text(
            json.dumps(
                {"ok": False, "error": str(exc), "traceback": traceback.format_exc()}
            ),
            encoding="utf-8",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
