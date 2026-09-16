"""Launch the cleanroom manual-save selector on a true GUI main thread."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cleanroom_manual_save import run_manual_save_selection_ui  # noqa: E402


def main() -> int:
    args_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])
    args = json.loads(args_path.read_text(encoding="utf-8"))
    try:
        result = run_manual_save_selection_ui(
            args["image_path"],
            choices=args["choices"],
            machine_positions=args["machine_positions"],
            camera_settings=args["camera_settings"],
            capture_pose_pair=args["capture_pose_pair"],
            pose_delta=args["pose_delta"],
        )
        result_path.write_text(json.dumps({"ok": True, "result": result}), encoding="utf-8")
        return 0
    except Exception as exc:  # pragma: no cover - subprocess boundary
        result_path.write_text(
            json.dumps({"ok": False, "error": str(exc), "traceback": traceback.format_exc()}),
            encoding="utf-8",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
