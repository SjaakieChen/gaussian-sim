"""Author root-cleanroom ROI defaults with the production review UI.

This tool is offline only: it opens saved images, never queries TestMaster,
never moves a stage, and never writes operational cleanroom run memory.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any, Sequence


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
REVIEW_UI = PYTHON_ENV / "cleanroom_review_ui.py"
DATA_PATH = PYTHON_ENV / "cleanroom_data.json"
DEFAULTS_PATH = CLEANROOM_ROOT / "reference_data" / "vision_role_defaults.json"
IMAGE_ROOT = CLEANROOM_ROOT / "data" / "standard_images" / "newhead"
RESULT_PATH = CLEANROOM_ROOT / "tools" / "role_setter_result.json"

sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_workflow import CAPTURE_SPECS, ROLE_SPECS, SCHEMA_VERSION  # noqa: E402


JsonDict = dict[str, Any]


def read_json_object(path: Path) -> JsonDict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return payload


def atomic_write_json(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=str(path.parent),
        delete=False,
    ) as stream:
        stream.write(json.dumps(payload, indent=2, sort_keys=True))
        temporary = Path(stream.name)
    try:
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                return
            except PermissionError:
                if attempt >= 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def defaults_from_review_result(capture_id: str, result: JsonDict) -> JsonDict:
    if str(result.get("action") or "") != "submitted":
        raise ValueError(f"role setter did not submit {capture_id}: {result.get('action') or '<missing>'}")
    role_rois = result.get("role_rois")
    if not isinstance(role_rois, dict):
        raise ValueError("role-setter result has no role_rois object")

    capture_defaults: JsonDict = {}
    for role in ROLE_SPECS[capture_id]:
        roi = role_rois.get(role)
        if not isinstance(roi, dict):
            raise ValueError(f"role-setter result is missing ROI for {role}")
        expected_kind = "circle" if "ball" in role else "rectangle" if role == "laser_reference" else "edges"
        if str(roi.get("kind") or "") != expected_kind:
            raise ValueError(f"ROI for {role} must have kind {expected_kind}")
        try:
            x1, y1, x2, y2 = (float(roi[name]) for name in ("x1", "y1", "x2", "y2"))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"ROI for {role} has invalid coordinates") from exc
        if not all(math.isfinite(value) for value in (x1, y1, x2, y2)):
            raise ValueError(f"ROI for {role} has non-finite coordinates")
        if abs(x2 - x1) < 3.0 or abs(y2 - y1) < 3.0:
            raise ValueError(f"ROI for {role} is too small")
        capture_defaults[role] = {
            "roi": dict(roi),
            "source": "cleanroom_role_setter_roi",
        }
    return capture_defaults


def save_capture_defaults(
    capture_id: str,
    result: JsonDict,
    *,
    defaults_path: Path = DEFAULTS_PATH,
    data_path: Path = DATA_PATH,
) -> JsonDict:
    data = read_json_object(data_path)
    if int(data.get("schema_version") or 0) != SCHEMA_VERSION:
        raise ValueError(f"cleanroom data schema_version must be {SCHEMA_VERSION}")

    defaults = read_json_object(defaults_path) if defaults_path.is_file() else {"schema_version": 1}
    capture_defaults = defaults.setdefault("capture_defaults", {})
    if not isinstance(capture_defaults, dict):
        raise ValueError("vision role defaults capture_defaults must be an object")
    capture_defaults[capture_id] = defaults_from_review_result(capture_id, result)
    defaults.setdefault("schema_version", 1)
    data["role_defaults"] = defaults
    data["role_default_source"] = "reference_data/vision_role_defaults.json"

    # The canonical reference file is the source used by regeneration. Write
    # it first, then synchronize the currently generated runtime data.
    atomic_write_json(defaults_path, defaults)
    atomic_write_json(data_path, data)
    return defaults


def image_path_for_capture(capture_id: str, image_root: Path) -> Path:
    for suffix in (".PNG", ".png", ".BMP", ".bmp"):
        candidate = image_root / f"{capture_id}{suffix}"
        if candidate.is_file():
            return candidate
    return image_root / f"{capture_id}.PNG"


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Draw and save reusable root-cleanroom ROIs using the production review UI."
    )
    parser.add_argument("--capture-id", default="2.1.1", choices=sorted(CAPTURE_SPECS))
    parser.add_argument("--image-root", type=Path, default=IMAGE_ROOT)
    parser.add_argument("--image-path", type=Path, default=None)
    parser.add_argument("--defaults-path", type=Path, default=DEFAULTS_PATH)
    parser.add_argument("--data-path", type=Path, default=DATA_PATH)
    parser.add_argument("--result-path", type=Path, default=RESULT_PATH)
    parser.add_argument("--list", action="store_true", help="List captures and saved-image availability.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list:
        for capture_id in sorted(CAPTURE_SPECS):
            image_path = image_path_for_capture(capture_id, args.image_root)
            print(
                f"{capture_id}: {'ok' if image_path.is_file() else 'missing'}, "
                f"required roles {len(ROLE_SPECS[capture_id])}"
            )
        return 0

    capture_id = str(args.capture_id)
    image_path = args.image_path or image_path_for_capture(capture_id, args.image_root)
    if not image_path.is_file():
        raise SystemExit(f"Missing role-setter image: {image_path}")
    if not REVIEW_UI.is_file():
        raise SystemExit(f"Missing production cleanroom review UI: {REVIEW_UI}")
    if not args.data_path.is_file():
        raise SystemExit(f"Missing cleanroom data: {args.data_path}")

    args.result_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cleanroom_role_setter_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request = {
            "schema_version": SCHEMA_VERSION,
            "command": "role_setter",
            "capture_id": capture_id,
            "image_path": str(image_path),
            "data_path": str(args.data_path),
            "role_setter_mode": True,
            "demo_mode": False,
        }
        request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
        subprocess.run([sys.executable, str(REVIEW_UI), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise SystemExit("Role setter closed without returning a result")
        result = read_json_object(result_path)

    if str(result.get("action") or "") == "cancelled":
        print("Role setter cancelled; no defaults were changed.")
        return 1
    save_capture_defaults(
        capture_id,
        result,
        defaults_path=args.defaults_path,
        data_path=args.data_path,
    )
    atomic_write_json(args.result_path, result)
    print(f"Saved {len(ROLE_SPECS[capture_id])} role ROIs for {capture_id}; detections were not saved.")
    print(f"Canonical defaults: {args.defaults_path}")
    print(f"Runtime cleanroom data synchronized: {args.data_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
