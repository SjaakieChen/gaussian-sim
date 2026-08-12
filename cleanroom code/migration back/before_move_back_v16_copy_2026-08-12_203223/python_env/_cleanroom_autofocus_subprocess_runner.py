"""Launch the cleanroom autofocus dialog on a true GUI main thread."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from cleanroom_autofocus import run_autofocus_dialog_ui  # noqa: E402


def main() -> int:
    args_path = Path(sys.argv[1])
    result_path = Path(sys.argv[2])
    args = json.loads(args_path.read_text(encoding="utf-8"))
    try:
        result = run_autofocus_dialog_ui(
            args["image_path"],
            roi=args.get("roi"),
            score=args.get("score"),
            verdict=args.get("verdict"),
            peak_found=args.get("peak_found"),
            annulus_half_width_px=args.get("annulus_half_width_px", 45.0),
            samples=args.get("samples") or [],
            peak_state=args.get("peak_state"),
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
