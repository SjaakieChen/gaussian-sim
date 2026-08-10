"""Runs the V10 entry save-position image selection UI in a fresh subprocess.

TMPython invokes statement code on a background worker thread. Tkinter must run
on a true GUI main thread, so this runner mirrors the reviewed-capture UI
subprocess pattern and returns the operator's selection through a JSON file.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from python_vision_geometry.v10_offset_workflow import run_v10_save_position_image_selection_ui  # noqa: E402


def main() -> int:
    args_path = Path(sys.argv[1])
    out_path = Path(sys.argv[2])
    args = json.loads(args_path.read_text(encoding="utf-8"))

    try:
        result = run_v10_save_position_image_selection_ui(
            args["image_path"],
            choices=args["choices"],
            machine_positions=args["machine_positions"],
            camera_settings=args["camera_settings"],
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
