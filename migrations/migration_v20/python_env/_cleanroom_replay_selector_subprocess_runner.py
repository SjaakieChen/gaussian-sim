"""Launch the cleanroom replay selector on a true GUI main thread."""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cleanroom_run_replay import run_replay_selector_ui


def main() -> int:
    request_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    try:
        result = run_replay_selector_ui(request)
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
