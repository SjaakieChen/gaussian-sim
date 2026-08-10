"""Open the cleanroom review UI on local standard-position images.

This is a local demo tool only.  It does not query stages, grab from CAM_12, or
write cleanroom sequence memory.  The YASE workflow remains responsible for
fresh machine coordinates during real captures and retakes.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


MIGRATION_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = MIGRATION_ROOT / "python_env"
DATA_PATH = PYTHON_ENV / "cleanroom_data.json"
IMAGE_DIR = MIGRATION_ROOT / "data" / "standard_images" / "newhead"
RESULT_PATH = MIGRATION_ROOT / "tools" / "demo_review_result.json"
REVIEW_UI = PYTHON_ENV / "cleanroom_review_ui.py"

sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_workflow import CAPTURE_ORDER_BY_TARGET, CAPTURE_SPECS, ROLE_SPECS, SCHEMA_VERSION  # noqa: E402


def ordered_demo_capture_ids() -> list[str]:
    ordered = [
        capture_id
        for target in ("ball_1", "ball_2")
        for capture_id in CAPTURE_ORDER_BY_TARGET[target]
        if (IMAGE_DIR / f"{capture_id}.PNG").is_file()
    ]
    return ordered


def main() -> int:
    parser = argparse.ArgumentParser(description="Open the cleanroom review UI with a local standard image.")
    parser.add_argument("--capture-id", default="2.1.1", choices=sorted(CAPTURE_SPECS), help="Capture image to review.")
    parser.add_argument("--list", action="store_true", help="List available local demo captures and exit.")
    parser.add_argument("--result-path", type=Path, default=RESULT_PATH, help="Where the UI result JSON is written.")
    args = parser.parse_args()

    if args.list:
        for capture_id in sorted(CAPTURE_SPECS):
            image_path = IMAGE_DIR / f"{capture_id}.PNG"
            marker = "ok" if image_path.is_file() else "missing"
            print(f"{capture_id}: {marker}, required roles {len(ROLE_SPECS[capture_id])}")
        return 0

    image_path = IMAGE_DIR / f"{args.capture_id}.PNG"
    if not image_path.is_file():
        raise SystemExit(f"Missing local demo image: {image_path}")
    if not DATA_PATH.is_file():
        raise SystemExit(f"Missing cleanroom data file: {DATA_PATH}")
    if not REVIEW_UI.is_file():
        raise SystemExit(f"Missing review UI: {REVIEW_UI}")

    args.result_path.parent.mkdir(parents=True, exist_ok=True)
    args.result_path.unlink(missing_ok=True)
    request_path = args.result_path.with_suffix(".request.json")
    request = {
        "schema_version": SCHEMA_VERSION,
        "command": "record_capture",
        "capture_id": args.capture_id,
        "image_path": str(image_path),
        "data_path": str(DATA_PATH),
        "memory_path": str(MIGRATION_ROOT / "tools" / "demo_memory_not_used.json"),
        "demo_mode": True,
        "demo_image_dir": str(IMAGE_DIR),
        "demo_capture_ids": ordered_demo_capture_ids(),
        "camera_settings": {
            "source": "local_demo_standard_image",
        },
    }
    request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
    subprocess.run([sys.executable, str(REVIEW_UI), str(request_path), str(args.result_path)], check=True)
    print(f"Review result written to {args.result_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
