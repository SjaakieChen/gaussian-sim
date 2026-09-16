"""Launch one native anchor editor; return JSON intent without machine work."""
import json
from pathlib import Path
import sys
import traceback

from anchor_review import run_anchor_review_ui, validate_result, write_json


def main():
    request, output = map(Path, sys.argv[1:3])
    payload = json.loads(request.read_text(encoding="utf-8"))
    try:
        result = validate_result(run_anchor_review_ui(payload), payload)
        write_json(output, {"ok": True, "request_sha256": payload["request_sha256"], "result": result})
        return 0
    except Exception as error:
        write_json(output, {"ok": False, "request_sha256": payload.get("request_sha256"),
                           "error": str(error), "traceback": traceback.format_exc()})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
