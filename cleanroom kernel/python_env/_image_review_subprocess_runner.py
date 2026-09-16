"""Native image review process; buttons report intent, never move hardware."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from image_review import run_image_review_ui, write_json


def main():
    request_path, result_path = map(Path, sys.argv[1:3])
    payload = json.loads(request_path.read_text(encoding="utf-8"))
    try:
        result = run_image_review_ui(payload)
        write_json(result_path, {"ok": True, "request_sha256": payload["request_sha256"], "result": result})
        return 0
    except Exception as exc:
        write_json(result_path, {"ok": False, "request_sha256": payload.get("request_sha256"),
                                 "error": str(exc), "traceback": traceback.format_exc()})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
