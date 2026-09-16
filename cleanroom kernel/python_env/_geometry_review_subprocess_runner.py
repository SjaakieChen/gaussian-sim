"""Main-thread native geometry review subprocess; no machine commands."""
import json
from pathlib import Path
import sys
import traceback

from geometry_review import run_geometry_review_ui
from image_review import write_json


def main():
    request, response = map(Path, sys.argv[1:3])
    payload = json.loads(request.read_text(encoding="utf-8"))
    try:
        result = run_geometry_review_ui(payload)
        write_json(response, {"ok": True, "request_sha256": payload["request_sha256"], "result": result})
        return 0
    except Exception as exc:
        write_json(response, {"ok": False, "request_sha256": payload.get("request_sha256"),
                              "error": str(exc), "traceback": traceback.format_exc()})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
