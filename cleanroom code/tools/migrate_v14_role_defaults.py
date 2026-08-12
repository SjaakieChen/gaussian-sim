"""Build active ROI defaults from the immutable returned V14 review run.

The August 7 V14 run used the legacy capture IDs.  Its ``review.json`` files
contain the exact ROIs and shapes accepted by the operator.  This tool maps
those records to the active capture contract, expands every ROI to 130% of its
original width and height about its center, and derives the three active side
line ROIs from the accepted legacy side rectangle edges.

Historical migration and returned-run files are read-only inputs.  Only the
active ``reference_data/vision_role_defaults.json`` is written by ``--write``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any


CLEANROOM_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CLEANROOM_ROOT.parent
PYTHON_ENV = CLEANROOM_ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_workflow import ROLE_SPECS, SCHEMA_VERSION  # noqa: E402


RETURNED_RUN_ID = "20260807T125925Z_3ed78ab4"
RETURNED_RUN_ROOT = REPO_ROOT / "migrations" / "move back" / RETURNED_RUN_ID
DEFAULT_OUTPUT = CLEANROOM_ROOT / "reference_data" / "vision_role_defaults.json"
ROI_SCALE = 1.30
LEGACY_SIDE_RECTANGLE_ROLE = "laser_rectangle_sideview"
SIDE_EDGE_ROLES = (
    "laser_side_top_edge",
    "laser_side_surface_edge",
    "laser_side_end_edge",
)

# Authoritative old-to-new naming table from the consolidated V14 requirements.
LEGACY_CAPTURE_BY_ACTIVE = {
    "2.1.1": "2.1.1",
    "2.2.1": "2.2.1",
    "3.1.1": "2.2.2",
    "3.1.2": "2.2.3",
    "4.1.1": "2.3.1",
    "4.1.2": "2.3.2",
    "4.1.3": "2.4.1",
    "4.1.4": "2.5.1",
    "6.1.1": "4.1.1",
    "6.2.1": "4.2.1",
    "7.1.1": "4.2.2",
    "7.1.2": "4.2.3",
    "8.1.1": "4.3.1",
    "8.1.2": "4.3.2",
    "8.1.3": "4.4.1",
    "8.1.4": "4.5.1",
}


JsonDict = dict[str, Any]
Point = tuple[float, float]


def read_json(path: Path) -> JsonDict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return payload


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def review_paths(legacy_capture_id: str) -> tuple[Path, Path]:
    folder = RETURNED_RUN_ROOT / "captures" / legacy_capture_id / "revision_001"
    return folder / "review.json", folder / "raw_image.bmp"


def load_verified_review(legacy_capture_id: str) -> tuple[JsonDict, Path]:
    review_path, image_path = review_paths(legacy_capture_id)
    review = read_json(review_path)
    if str(review.get("capture_id") or "") != legacy_capture_id:
        raise ValueError(f"review capture ID mismatch: {review_path}")
    expected_hash = str(review.get("source_image_sha256") or "")
    actual_hash = sha256_path(image_path)
    if not expected_hash or expected_hash != actual_hash:
        raise ValueError(f"returned V14 raw-image hash mismatch: {image_path}")
    return review, image_path


def role_entry(review: JsonDict, role: str) -> JsonDict:
    roles = review.get("roles_in_raw_image_pixels")
    if not isinstance(roles, dict):
        raise ValueError("review roles_in_raw_image_pixels must be an object")
    items = roles.get(role)
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ValueError(f"returned review must contain exactly one accepted {role}")
    return items[0]


def normalized_roi(roi: JsonDict) -> JsonDict:
    try:
        x1, y1, x2, y2 = (float(roi[key]) for key in ("x1", "y1", "x2", "y2"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid ROI coordinates: {roi}") from exc
    values = (x1, y1, x2, y2)
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"ROI coordinates must be finite: {roi}")
    return {
        "kind": str(roi.get("kind") or ""),
        "orientation": str(roi.get("orientation") or "right"),
        "x1": min(x1, x2),
        "y1": min(y1, y2),
        "x2": max(x1, x2),
        "y2": max(y1, y2),
    }


def expand_roi(roi: JsonDict, scale: float = ROI_SCALE) -> JsonDict:
    base = normalized_roi(roi)
    if not math.isfinite(scale) or scale <= 1.0:
        raise ValueError("ROI expansion scale must be finite and greater than one")
    center_x = 0.5 * (base["x1"] + base["x2"])
    center_y = 0.5 * (base["y1"] + base["y2"])
    half_width = 0.5 * (base["x2"] - base["x1"]) * scale
    half_height = 0.5 * (base["y2"] - base["y1"]) * scale
    if half_width < 1.5 or half_height < 1.5:
        raise ValueError(f"ROI is too small to expand: {base}")
    return {
        "kind": base["kind"],
        "orientation": base["orientation"],
        "x1": center_x - half_width,
        "y1": center_y - half_height,
        "x2": center_x + half_width,
        "y2": center_y + half_height,
    }


def rectangle_corners(entry: JsonDict) -> tuple[Point, Point, Point, Point]:
    shape = entry.get("shape")
    corners = shape.get("corners") if isinstance(shape, dict) else None
    if not isinstance(corners, list) or len(corners) != 4:
        raise ValueError("accepted legacy side rectangle must contain four ordered corners")
    parsed = []
    for point in corners:
        if not isinstance(point, dict):
            raise ValueError("rectangle corner must be an object")
        parsed.append((float(point["x"]), float(point["y"])))
    if not all(math.isfinite(value) for point in parsed for value in point):
        raise ValueError("rectangle corners must be finite")
    # The V14 hand-drawn rectangle stores TR, BR, BL, TL in that order.
    return parsed[0], parsed[1], parsed[2], parsed[3]


def line_box(start: Point, end: Point, margin_px: float) -> JsonDict:
    if not math.isfinite(margin_px) or margin_px <= 0.0:
        raise ValueError("line ROI margin must be positive")
    return {
        "kind": "edges",
        "orientation": "right",
        "x1": min(start[0], end[0]) - margin_px,
        "y1": min(start[1], end[1]) - margin_px,
        "x2": max(start[0], end[0]) + margin_px,
        "y2": max(start[1], end[1]) + margin_px,
    }


def rectangle_edge_segments(entry: JsonDict) -> dict[str, tuple[Point, Point]]:
    top_right, bottom_right, bottom_left, top_left = rectangle_corners(entry)
    return {
        "laser_side_top_edge": (top_right, top_left),
        "laser_side_surface_edge": (bottom_right, bottom_left),
        "laser_side_end_edge": (top_right, bottom_right),
    }


def trench_edge_seed(entry: JsonDict) -> tuple[Point, Point, Point]:
    """Place the new trench-left line at the documented default overhang.

    V14 did not contain this role.  The active default overhang is 50 um and
    the accepted side rectangle height is 150 um, so the expected trench
    intersection is one third of the accepted rectangle-height pixels beyond
    its surface endpoint, away from the rectangle.  A perpendicular seed line
    spanning 1.5 rectangle heights provides the line-recognizer ROI.
    """

    top_right, bottom_right, bottom_left, _top_left = rectangle_corners(entry)
    height_dx = bottom_right[0] - top_right[0]
    height_dy = bottom_right[1] - top_right[1]
    height_px = math.hypot(height_dx, height_dy)
    surface_dx = bottom_right[0] - bottom_left[0]
    surface_dy = bottom_right[1] - bottom_left[1]
    surface_length = math.hypot(surface_dx, surface_dy)
    if height_px < 3.0 or surface_length < 3.0:
        raise ValueError("accepted side rectangle is too small for trench-edge seeding")
    outward_x = surface_dx / surface_length
    outward_y = surface_dy / surface_length
    intersection = (
        bottom_right[0] + outward_x * height_px / 3.0,
        bottom_right[1] + outward_y * height_px / 3.0,
    )
    down_x = height_dx / height_px
    down_y = height_dy / height_px
    half_length = 0.75 * height_px
    start = (intersection[0] - down_x * half_length, intersection[1] - down_y * half_length)
    end = (intersection[0] + down_x * half_length, intersection[1] + down_y * half_length)
    return start, end, intersection


def expected_roi_kind(role: str) -> str:
    if "ball" in role:
        return "circle"
    if role == "laser_reference":
        return "rectangle"
    return "edges"


def provenance_base(active_capture_id: str, legacy_capture_id: str, review: JsonDict) -> JsonDict:
    return {
        "source_capture_id": active_capture_id,
        "source_legacy_capture_id": legacy_capture_id,
        "source_raw_image_sha256": str(review["source_image_sha256"]),
        "source_revision": int(review.get("revision") or 1),
        "source_run_id": RETURNED_RUN_ID,
    }


def transformed_entry(
    *,
    active_capture_id: str,
    legacy_capture_id: str,
    legacy_role: str,
    review: JsonDict,
    base_roi: JsonDict,
    source: str,
    extra: JsonDict | None = None,
) -> JsonDict:
    normalized_base = normalized_roi(base_roi)
    entry: JsonDict = {
        "roi": expand_roi(normalized_base),
        "source": source,
        "source_legacy_role": legacy_role,
        "roi_transform": {
            "operation": "scale_about_center",
            "scale": ROI_SCALE,
            "base_roi": normalized_base,
        },
        **provenance_base(active_capture_id, legacy_capture_id, review),
    }
    if extra:
        entry.update(extra)
    return entry


def build_defaults() -> tuple[JsonDict, JsonDict]:
    capture_defaults: JsonDict = {}
    audit_captures: JsonDict = {}
    for active_capture_id, required_roles in ROLE_SPECS.items():
        legacy_capture_id = LEGACY_CAPTURE_BY_ACTIVE[active_capture_id]
        review, image_path = load_verified_review(legacy_capture_id)
        legacy_rectangle = None
        if any(role in required_roles for role in (*SIDE_EDGE_ROLES, "trench_left_edge_sideview")):
            legacy_rectangle = role_entry(review, LEGACY_SIDE_RECTANGLE_ROLE)
        entries: JsonDict = {}
        audit_roles: JsonDict = {}
        for role in required_roles:
            if role in SIDE_EDGE_ROLES:
                if legacy_rectangle is None:
                    raise AssertionError("side rectangle was not loaded")
                start, end = rectangle_edge_segments(legacy_rectangle)[role]
                base_roi = line_box(start, end, margin_px=10.0)
                entry = transformed_entry(
                    active_capture_id=active_capture_id,
                    legacy_capture_id=legacy_capture_id,
                    legacy_role=LEGACY_SIDE_RECTANGLE_ROLE,
                    review=review,
                    base_roi=base_roi,
                    source="v14_operator_rectangle_edge_roi_expanded_30_percent",
                    extra={
                        "derived_rectangle_edge": role,
                        "edge_segment_px": {
                            "x1": start[0],
                            "y1": start[1],
                            "x2": end[0],
                            "y2": end[1],
                        },
                    },
                )
            elif role == "trench_left_edge_sideview":
                if legacy_rectangle is None:
                    raise AssertionError("side rectangle was not loaded")
                start, end, intersection = trench_edge_seed(legacy_rectangle)
                base_roi = line_box(start, end, margin_px=20.0)
                entry = transformed_entry(
                    active_capture_id=active_capture_id,
                    legacy_capture_id=legacy_capture_id,
                    legacy_role="new_in_active_contract",
                    review=review,
                    base_roi=base_roi,
                    source="geometry_seed_for_new_trench_edge_expanded_30_percent",
                    extra={
                        "seed_line_px": {
                            "x1": start[0],
                            "y1": start[1],
                            "x2": end[0],
                            "y2": end[1],
                        },
                        "expected_surface_intersection_px": {
                            "x": intersection[0],
                            "y": intersection[1],
                        },
                        "placement_rule": (
                            "50 um default overhang / 150 um accepted rectangle height, "
                            "away from the rectangle surface endpoint"
                        ),
                        "verification_status": (
                            "expected region checked on returned V14 image; the new trench edge "
                            "does not have enough contrast there for image-based confirmation"
                        ),
                    },
                )
            else:
                accepted = role_entry(review, role)
                source_roi = accepted.get("roi")
                if not isinstance(source_roi, dict):
                    raise ValueError(f"accepted {legacy_capture_id}/{role} has no ROI")
                entry = transformed_entry(
                    active_capture_id=active_capture_id,
                    legacy_capture_id=legacy_capture_id,
                    legacy_role=role,
                    review=review,
                    base_roi=source_roi,
                    source="v14_operator_confirmed_roi_expanded_30_percent",
                )
            if str(entry["roi"].get("kind") or "") != expected_roi_kind(role):
                raise ValueError(f"generated ROI kind mismatch for {active_capture_id}/{role}")
            entries[role] = entry
            audit_roles[role] = {
                "source": entry["source"],
                "source_legacy_role": entry["source_legacy_role"],
                "roi": entry["roi"],
            }
        capture_defaults[active_capture_id] = entries
        audit_captures[active_capture_id] = {
            "legacy_capture_id": legacy_capture_id,
            "source_image_path": str(image_path),
            "source_image_sha256": str(review["source_image_sha256"]),
            "roles": audit_roles,
        }

    defaults = {
        "schema_version": SCHEMA_VERSION,
        "capture_defaults": capture_defaults,
    }
    audit = {
        "schema_version": 1,
        "source_run_id": RETURNED_RUN_ID,
        "roi_scale": ROI_SCALE,
        "captures": audit_captures,
    }
    validate_defaults(defaults)
    return defaults, audit


def validate_defaults(defaults: JsonDict) -> None:
    captures = defaults.get("capture_defaults")
    if not isinstance(captures, dict) or set(captures) != set(ROLE_SPECS):
        raise ValueError("generated defaults do not cover the active capture contract")
    for capture_id, required_roles in ROLE_SPECS.items():
        entries = captures[capture_id]
        if not isinstance(entries, dict) or set(entries) != set(required_roles):
            raise ValueError(f"generated defaults do not exactly cover roles for {capture_id}")
        for role, entry in entries.items():
            roi = normalized_roi(entry["roi"])
            base = normalized_roi(entry["roi_transform"]["base_roi"])
            width_ratio = (roi["x2"] - roi["x1"]) / (base["x2"] - base["x1"])
            height_ratio = (roi["y2"] - roi["y1"]) / (base["y2"] - base["y1"])
            if not math.isclose(width_ratio, ROI_SCALE, rel_tol=0.0, abs_tol=1e-9):
                raise ValueError(f"ROI width expansion is not 30% for {capture_id}/{role}")
            if not math.isclose(height_ratio, ROI_SCALE, rel_tol=0.0, abs_tol=1e-9):
                raise ValueError(f"ROI height expansion is not 30% for {capture_id}/{role}")


def render_qa(defaults: JsonDict, audit: JsonDict, qa_dir: Path) -> None:
    import cv2

    qa_dir.mkdir(parents=True, exist_ok=True)
    colors = [
        (0, 255, 255),
        (0, 220, 0),
        (255, 180, 0),
        (255, 0, 255),
        (0, 128, 255),
        (255, 255, 0),
        (160, 80, 255),
        (80, 255, 160),
    ]
    for capture_id, roles in defaults["capture_defaults"].items():
        source = audit["captures"][capture_id]
        image = cv2.imread(str(source["source_image_path"]), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"could not load QA image for {capture_id}")
        cv2.rectangle(image, (0, 0), (image.shape[1] - 1, 55), (0, 0, 0), -1)
        cv2.putText(
            image,
            f"active {capture_id} <- V14 {source['legacy_capture_id']} | ROI width/height = 130%",
            (18, 38),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        for index, (role, entry) in enumerate(roles.items()):
            color = colors[index % len(colors)]
            roi = normalized_roi(entry["roi"])
            p1 = (round(roi["x1"]), round(roi["y1"]))
            p2 = (round(roi["x2"]), round(roi["y2"]))
            cv2.rectangle(image, p1, p2, color, 4)
            label_y = max(72, min(image.shape[0] - 8, p1[1] - 8))
            cv2.putText(
                image,
                role,
                (max(4, p1[0]), label_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.62,
                color,
                2,
                cv2.LINE_AA,
            )
            segment = entry.get("edge_segment_px") or entry.get("seed_line_px")
            if isinstance(segment, dict):
                cv2.line(
                    image,
                    (round(float(segment["x1"])), round(float(segment["y1"]))),
                    (round(float(segment["x2"])), round(float(segment["y2"]))),
                    color,
                    5,
                    cv2.LINE_AA,
                )
        cv2.imwrite(str(qa_dir / f"{capture_id}_roi_qa.png"), image)
    (qa_dir / "roi_audit.json").write_text(json.dumps(audit, indent=2, sort_keys=True), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write the active canonical defaults file")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--qa-dir", type=Path, help="render full-resolution ROI overlays for visual inspection")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    defaults, audit = build_defaults()
    if args.write:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(defaults, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {args.output}")
    if args.qa_dir:
        render_qa(defaults, audit, args.qa_dir)
        print(f"rendered QA overlays under {args.qa_dir}")
    if not args.write and not args.qa_dir:
        print(json.dumps(defaults, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
