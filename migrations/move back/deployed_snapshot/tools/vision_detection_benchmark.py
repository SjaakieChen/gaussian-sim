"""Benchmark vision recognition strategies on migration v13 manual-save images.

This is an offline experiment tool. It imports the migration v13 vision lab for
reference algorithms but does not modify cleanroom code or movement logic.

Example:
    python vision_detection_benchmark.py
    python vision_detection_benchmark.py --capture-id 4.5.1 --write-overlays
    python vision_detection_benchmark.py --roi-scale 1.0 1.25 1.5 2.0
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import cv2
import numpy as np

MIGRATION_V13 = Path(__file__).resolve().parents[1]
PYTHON_ENV = MIGRATION_V13 / "python_env"
ARCHIVE_ROOT = (
    MIGRATION_V13
    / "migration back"
    / "manual_saved_positions_2026-08-04"
    / "manual_saved_position_images"
)
ROLE_DEFAULTS_PATH = MIGRATION_V13 / "reference_data" / "vision_role_defaults.json"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "vision_benchmark_output"

sys.path.insert(0, str(PYTHON_ENV))

from cleanroom_workflow import CAPTURE_SPECS, ROLE_SPECS  # noqa: E402
from vision_detection_experiments import (  # noqa: E402
    ExperimentalDetection,
    blur_tolerant_hough_circle,
    bright_rectangle_extent,
    center_weighted_circle_pick,
    dark_blob_center,
    detection_to_dict,
    log_blob_circle,
)
from vision_recognition_lab import (  # noqa: E402
    COARSE_TOP_CAPTURE_IDS,
    GEOMETRY_RECOGNIZER_NAMES,
    VisionCircle,
    VisionRectangle,
    VisionROI,
    read_grayscale_image,
    recognize_coarse_top_ball,
    recognize_shapes,
)

EXTRA_GEOMETRY_ALGORITHMS = (
    "dark_multiscale",
    "dark_adaptive",
    "background_corrected_dark",
    "dark_rim_edges",
    "gradient_edges",
    "adaptive_contrast",
)
QUICK_CIRCLE_STRATEGIES = (
    "cleanroom_coarse_top_ball",
    "skimage_hough_sized",
    "skimage_hough",
    "center_weighted_skimage_hough_sized",
    "blur_tolerant_hough",
    "log_blob",
    "dark_blob_center",
)
QUICK_RECTANGLE_STRATEGIES = (
    "skimage_hough_sized",
    "bright_rectangle_extent",
    "adaptive_contrast",
)
QUICK_LINE_STRATEGIES = (
    "skimage_hough_sized",
    "skimage_hough",
    "gradient_edges",
)
CIRCLE_ROLES = frozenset(
    {
        "ball_1_gross_ball",
        "ball_1_top_ball",
        "ball_1_side_ball",
        "ball_2_gross_ball",
        "ball_2_top_ball",
        "ball_2_side_ball",
        "ball_candidate",
    }
)
RECTANGLE_ROLES = frozenset({"laser_reference"})
EDGE_ROLES = frozenset(
    {
        "chip_reference",
        "trench_top_surface",
        "trench_bottom_floor",
        "trench_side_left",
        "trench_side_right",
    }
)


@dataclass(frozen=True)
class ArchiveImage:
    save_label: str
    capture_id: str
    image_path: Path
    metadata_path: Path
    copy_folder: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class RoleCase:
    capture_id: str
    role: str
    roi: VisionROI
    reference_shape: dict[str, Any] | None


@dataclass(frozen=True)
class StrategyResult:
    strategy: str
    roi_scale: float
    detection: dict[str, Any] | None
    candidate_count: int
    reference_error_px: float | None
    inside_roi: bool | None
    message: str


def load_role_defaults() -> dict[str, Any]:
    return json.loads(ROLE_DEFAULTS_PATH.read_text(encoding="utf-8"))


def archive_images(archive_root: Path = ARCHIVE_ROOT) -> list[ArchiveImage]:
    images: list[ArchiveImage] = []
    if not archive_root.is_dir():
        raise FileNotFoundError(f"Missing archive root: {archive_root}")
    for metadata_path in sorted(archive_root.glob("*/*/metadata.json")):
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        save_label = str(metadata.get("save_label") or metadata_path.parents[1].name)
        capture_id = save_label if save_label in CAPTURE_SPECS else ""
        image_path = metadata_path.parent / "image.bmp"
        if not image_path.is_file():
            continue
        images.append(
            ArchiveImage(
                save_label=save_label,
                capture_id=capture_id,
                image_path=image_path,
                metadata_path=metadata_path,
                copy_folder=metadata_path.parent.name,
                metadata=metadata,
            )
        )
    return images


def vision_roi_from_payload(payload: dict[str, Any]) -> VisionROI:
    return VisionROI(
        kind=str(payload.get("kind") or "circle"),
        x1=float(payload["x1"]),
        y1=float(payload["y1"]),
        x2=float(payload["x2"]),
        y2=float(payload["y2"]),
        orientation=str(payload.get("orientation") or "right"),
    ).normalized


def scale_roi(roi: VisionROI, scale: float, image_shape: tuple[int, int]) -> VisionROI:
    if abs(scale - 1.0) < 1e-6:
        return roi
    height, width = image_shape
    cx = (roi.x1 + roi.x2) / 2.0
    cy = (roi.y1 + roi.y2) / 2.0
    half_w = roi.width * scale / 2.0
    half_h = roi.height * scale / 2.0
    return VisionROI(
        kind=roi.kind,
        x1=max(0.0, cx - half_w),
        y1=max(0.0, cy - half_h),
        x2=min(float(width), cx + half_w),
        y2=min(float(height), cy + half_h),
        orientation=roi.orientation,
    ).normalized


def role_cases_for_capture(capture_id: str, role_defaults: dict[str, Any]) -> list[RoleCase]:
    capture_defaults = role_defaults.get("capture_defaults", {}).get(capture_id, {})
    cases: list[RoleCase] = []
    for role in ROLE_SPECS.get(capture_id, []):
        role_entry = capture_defaults.get(role)
        if not isinstance(role_entry, dict) or "roi" not in role_entry:
            continue
        roi_payload = role_entry["roi"]
        if not isinstance(roi_payload, dict):
            continue
        reference_shape = role_entry.get("shape") if isinstance(role_entry.get("shape"), dict) else None
        cases.append(
            RoleCase(
                capture_id=capture_id,
                role=role,
                roi=vision_roi_from_payload(roi_payload),
                reference_shape=reference_shape,
            )
        )
    return cases


def expected_shape_kind(role: str) -> str:
    if role in CIRCLE_ROLES:
        return "circle"
    if role in RECTANGLE_ROLES:
        return "rectangle"
    if role in EDGE_ROLES:
        return "line"
    return "unknown"


def pick_best_circle(circles: Sequence[VisionCircle]) -> VisionCircle | None:
    if not circles:
        return None
    return max(circles, key=lambda circle: float(circle.score))


def pick_best_rectangle(rectangles: Sequence[VisionRectangle]) -> VisionRectangle | None:
    if not rectangles:
        return None
    return max(rectangles, key=lambda rectangle: float(rectangle.score))


def circle_dict(circle: VisionCircle) -> dict[str, Any]:
    return {
        "shape_kind": "circle",
        "x": float(circle.x),
        "y": float(circle.y),
        "radius": float(circle.radius),
        "score": float(circle.score),
        "label": str(circle.label),
    }


def rectangle_dict(rectangle: VisionRectangle) -> dict[str, Any]:
    return {
        "shape_kind": "rectangle",
        "x": float((rectangle.x1 + rectangle.x2) / 2.0),
        "y": float((rectangle.y1 + rectangle.y2) / 2.0),
        "x1": float(rectangle.x1),
        "y1": float(rectangle.y1),
        "x2": float(rectangle.x2),
        "y2": float(rectangle.y2),
        "score": float(rectangle.score),
        "label": str(rectangle.label),
    }


def line_dict(line: Any) -> dict[str, Any]:
    return {
        "shape_kind": "line",
        "x": float((line.x1 + line.x2) / 2.0),
        "y": float((line.y1 + line.y2) / 2.0),
        "x1": float(line.x1),
        "y1": float(line.y1),
        "x2": float(line.x2),
        "y2": float(line.y2),
        "score": float(line.score),
        "label": str(line.label),
    }


def detection_from_lab_result(result: Any, role: str) -> tuple[dict[str, Any] | None, int]:
    expected = expected_shape_kind(role)
    if expected == "circle":
        candidates = list(result.circles)
        best = pick_best_circle(candidates)
        return (circle_dict(best) if best is not None else None, len(candidates))
    if expected == "rectangle":
        candidates = list(result.rectangles)
        best = pick_best_rectangle(candidates)
        return (rectangle_dict(best) if best is not None else None, len(candidates))
    if expected == "line":
        candidates = list(result.lines)
        if not candidates:
            return None, 0
        best = max(candidates, key=lambda line: float(line.score))
        return line_dict(best), len(candidates)
    return None, 0


def point_in_roi(x: float, y: float, roi: VisionROI) -> bool:
    normalized = roi.normalized
    if normalized.kind == "circle":
        cx = (normalized.x1 + normalized.x2) / 2.0
        cy = (normalized.y1 + normalized.y2) / 2.0
        radius = min(normalized.width, normalized.height) / 2.0
        return math.hypot(x - cx, y - cy) <= radius
    return normalized.x1 <= x <= normalized.x2 and normalized.y1 <= y <= normalized.y2


def reference_error_px(detection: dict[str, Any] | None, reference: dict[str, Any] | None) -> float | None:
    if detection is None or reference is None:
        return None
    if "x" not in reference or "y" not in reference:
        return None
    return math.hypot(float(detection["x"]) - float(reference["x"]), float(detection["y"]) - float(reference["y"]))


def run_lab_strategy(
    gray: np.ndarray,
    role_case: RoleCase,
    roi: VisionROI,
    algorithm_name: str,
    *,
    sensitivity: float,
) -> StrategyResult:
    try:
        if algorithm_name == "cleanroom_coarse_top_ball":
            result = recognize_coarse_top_ball(gray, (roi,), role_case.capture_id)
        else:
            result = recognize_shapes(
                gray,
                algorithm_name=algorithm_name,
                rois=(roi,),
                geometry_sensitivity=sensitivity,
                bright_rectangle_sensitivity=sensitivity,
            )
    except Exception as exc:
        return StrategyResult(
            strategy=algorithm_name,
            roi_scale=1.0,
            detection=None,
            candidate_count=0,
            reference_error_px=None,
            inside_roi=None,
            message=f"failed: {exc}",
        )
    detection, candidate_count = detection_from_lab_result(result, role_case.role)
    return StrategyResult(
        strategy=algorithm_name,
        roi_scale=1.0,
        detection=detection,
        candidate_count=candidate_count,
        reference_error_px=reference_error_px(detection, role_case.reference_shape),
        inside_roi=(
            point_in_roi(float(detection["x"]), float(detection["y"]), roi) if detection is not None else None
        ),
        message=result.message,
    )


def run_experimental_strategy(
    gray: np.ndarray,
    role_case: RoleCase,
    roi: VisionROI,
    strategy_name: str,
    *,
    sensitivity: float,
    lab_circles: Sequence[VisionCircle] | None = None,
) -> StrategyResult:
    detection_obj: ExperimentalDetection | None = None
    candidate_count = 0
    try:
        if strategy_name == "center_weighted_skimage_hough_sized":
            if lab_circles is None:
                lab_result = recognize_shapes(
                    gray,
                    algorithm_name="skimage_hough_sized",
                    rois=(roi,),
                    geometry_sensitivity=sensitivity,
                )
                lab_circles = lab_result.circles
                candidate_count = len(lab_circles)
            detection_obj = center_weighted_circle_pick(lab_circles, roi)
        elif strategy_name == "blur_tolerant_hough":
            detection_obj = blur_tolerant_hough_circle(gray, roi, sensitivity=sensitivity)
            candidate_count = 1 if detection_obj is not None else 0
        elif strategy_name == "log_blob":
            detection_obj = log_blob_circle(gray, roi, sensitivity=sensitivity)
            candidate_count = 1 if detection_obj is not None else 0
        elif strategy_name == "dark_blob_center":
            detection_obj = dark_blob_center(gray, roi, sensitivity=sensitivity)
            candidate_count = 1 if detection_obj is not None else 0
        elif strategy_name == "bright_rectangle_extent":
            detection_obj = bright_rectangle_extent(gray, roi, sensitivity=sensitivity)
            candidate_count = 1 if detection_obj is not None else 0
        else:
            raise ValueError(f"unknown experimental strategy: {strategy_name}")
    except Exception as exc:
        return StrategyResult(
            strategy=strategy_name,
            roi_scale=1.0,
            detection=None,
            candidate_count=0,
            reference_error_px=None,
            inside_roi=None,
            message=f"failed: {exc}",
        )
    detection = detection_to_dict(detection_obj)
    return StrategyResult(
        strategy=strategy_name,
        roi_scale=1.0,
        detection=detection,
        candidate_count=candidate_count,
        reference_error_px=reference_error_px(detection, role_case.reference_shape),
        inside_roi=(
            point_in_roi(float(detection["x"]), float(detection["y"]), roi) if detection is not None else None
        ),
        message=strategy_name,
    )


def strategies_for_role(role: str, *, quick: bool = False) -> list[str]:
    expected = expected_shape_kind(role)
    if quick:
        if expected == "circle":
            return list(QUICK_CIRCLE_STRATEGIES)
        if expected == "rectangle":
            return list(QUICK_RECTANGLE_STRATEGIES)
        return list(QUICK_LINE_STRATEGIES)
    if expected == "circle":
        strategies = [
            "skimage_hough_sized",
            "skimage_hough",
            "opencv_hough_sized",
            "opencv_hough",
            "dark_multiscale",
            "dark_adaptive",
            "background_corrected_dark",
            "dark_rim_edges",
            "gradient_edges",
            "adaptive_contrast",
            "center_weighted_skimage_hough_sized",
            "blur_tolerant_hough",
            "log_blob",
            "dark_blob_center",
        ]
        if role in {"ball_1_gross_ball", "ball_2_gross_ball"}:
            strategies = ["cleanroom_coarse_top_ball", *strategies]
        return strategies
    if expected == "rectangle":
        return [
            "skimage_hough_sized",
            "skimage_hough",
            "opencv_hough_sized",
            "opencv_hough",
            "adaptive_contrast",
            "bright_rectangle_extent",
        ]
    return [
        "skimage_hough_sized",
        "skimage_hough",
        "opencv_hough_sized",
        "opencv_hough",
        "dark_multiscale",
        "gradient_edges",
    ]


def run_case_on_image(
    gray: np.ndarray,
    role_case: RoleCase,
    *,
    roi_scales: Sequence[float],
    sensitivity: float,
    quick: bool = False,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for roi_scale in roi_scales:
        roi = scale_roi(role_case.roi, roi_scale, gray.shape)
        for strategy in strategies_for_role(role_case.role, quick=quick):
            if strategy == "cleanroom_coarse_top_ball":
                if role_case.role not in {"ball_1_gross_ball", "ball_2_gross_ball"}:
                    continue
                if role_case.capture_id not in COARSE_TOP_CAPTURE_IDS:
                    continue
                result = run_lab_strategy(gray, role_case, roi, strategy, sensitivity=sensitivity)
            elif strategy in GEOMETRY_RECOGNIZER_NAMES or strategy in EXTRA_GEOMETRY_ALGORITHMS:
                result = run_lab_strategy(gray, role_case, roi, strategy, sensitivity=sensitivity)
            else:
                lab_circles = None
                if strategy == "center_weighted_skimage_hough_sized":
                    lab_result = recognize_shapes(
                        gray,
                        algorithm_name="skimage_hough_sized",
                        rois=(roi,),
                        geometry_sensitivity=sensitivity,
                    )
                    lab_circles = lab_result.circles
                result = run_experimental_strategy(
                    gray,
                    role_case,
                    roi,
                    strategy,
                    sensitivity=sensitivity,
                    lab_circles=lab_circles,
                )
            rows.append(
                {
                    "capture_id": role_case.capture_id,
                    "role": role_case.role,
                    "strategy": strategy,
                    "roi_scale": roi_scale,
                    "detection": result.detection,
                    "candidate_count": result.candidate_count,
                    "reference_error_px": result.reference_error_px,
                    "inside_roi": result.inside_roi,
                    "message": result.message,
                    "roi": {
                        "kind": roi.kind,
                        "x1": roi.x1,
                        "y1": roi.y1,
                        "x2": roi.x2,
                        "y2": roi.y2,
                    },
                }
            )
    return rows


def draw_overlay(
    gray: np.ndarray,
    roi: VisionROI,
    detection: dict[str, Any] | None,
    *,
    title: str,
) -> np.ndarray:
    display = np.clip(gray * 255.0, 0, 255).astype(np.uint8)
    color = cv2.cvtColor(display, cv2.COLOR_GRAY2BGR)
    x1, y1, x2, y2 = int(roi.x1), int(roi.y1), int(roi.x2), int(roi.y2)
    if roi.kind == "circle":
        cx = int((x1 + x2) / 2)
        cy = int((y1 + y2) / 2)
        radius = int(min(x2 - x1, y2 - y1) / 2)
        cv2.circle(color, (cx, cy), radius, (255, 210, 0), 2)
    else:
        cv2.rectangle(color, (x1, y1), (x2, y2), (255, 210, 0), 2)
    if detection is not None:
        if detection.get("shape_kind") == "circle" and "radius" in detection:
            cv2.circle(
                color,
                (int(detection["x"]), int(detection["y"])),
                int(detection["radius"]),
                (0, 255, 255),
                2,
            )
            cv2.drawMarker(
                color,
                (int(detection["x"]), int(detection["y"])),
                (0, 0, 255),
                cv2.MARKER_CROSS,
                20,
                2,
            )
        elif detection.get("shape_kind") == "rectangle":
            cv2.rectangle(
                color,
                (int(detection["x1"]), int(detection["y1"])),
                (int(detection["x2"]), int(detection["y2"])),
                (255, 80, 255),
                2,
            )
        elif detection.get("shape_kind") == "line":
            cv2.line(
                color,
                (int(detection["x1"]), int(detection["y1"])),
                (int(detection["x2"]), int(detection["y2"])),
                (80, 220, 80),
                2,
            )
    cv2.putText(color, title[:96], (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return color


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_key: dict[tuple[str, str, str, float], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_key[(row["capture_id"], row["role"], row["strategy"], row["roi_scale"])].append(row)

    strategy_scores: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    strategy_counts: dict[str, int] = defaultdict(int)

    for row in rows:
        strategy = row["strategy"]
        strategy_counts[strategy] += 1
        if row["detection"] is not None:
            strategy_scores[strategy]["detected"] += 1.0
        if row["inside_roi"] is True:
            strategy_scores[strategy]["inside_roi"] += 1.0
        if row["reference_error_px"] is not None:
            strategy_scores[strategy]["reference_error_sum"] += float(row["reference_error_px"])
            strategy_scores[strategy]["reference_error_count"] += 1.0

    leaderboard = []
    for strategy, counts in sorted(strategy_scores.items()):
        total = max(strategy_counts[strategy], 1)
        ref_count = counts.get("reference_error_count", 0.0)
        leaderboard.append(
            {
                "strategy": strategy,
                "cases": int(total),
                "detection_rate": counts.get("detected", 0.0) / total,
                "inside_roi_rate": counts.get("inside_roi", 0.0) / total,
                "mean_reference_error_px": (
                    counts.get("reference_error_sum", 0.0) / ref_count if ref_count else None
                ),
            }
        )
    leaderboard.sort(
        key=lambda item: (
            -item["detection_rate"],
            -(item["inside_roi_rate"] or 0.0),
            item["mean_reference_error_px"] if item["mean_reference_error_px"] is not None else 1e9,
        )
    )

    copy_consistency: dict[str, Any] = {}
    ball_rows = [
        row
        for row in rows
        if row["capture_id"] == "4.5.1"
        and row["role"] == "ball_2_top_ball"
        and row["detection"] is not None
        and row["roi_scale"] == 1.0
    ]
    by_strategy: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in ball_rows:
        by_strategy[row["strategy"]].append((float(row["detection"]["x"]), float(row["detection"]["y"])))
    for strategy, points in by_strategy.items():
        if len(points) < 2:
            continue
        cx = sum(point[0] for point in points) / len(points)
        cy = sum(point[1] for point in points) / len(points)
        spread = max(math.hypot(px - cx, py - cy) for px, py in points)
        copy_consistency[strategy] = {
            "copy_count": len(points),
            "center_spread_px": spread,
            "mean_x": cx,
            "mean_y": cy,
        }

    return {
        "leaderboard": leaderboard,
        "copy_consistency_4_5_1": copy_consistency,
        "case_count": len(rows),
    }


def print_summary(summary: dict[str, Any]) -> None:
    print("\n=== Strategy leaderboard ===")
    for item in summary["leaderboard"][:12]:
        ref = item["mean_reference_error_px"]
        ref_text = f"{ref:.1f}px" if ref is not None else "n/a"
        print(
            f"{item['strategy']:32s}  "
            f"detected={item['detection_rate']:.0%}  "
            f"inside_roi={item['inside_roi_rate']:.0%}  "
            f"ref_err={ref_text}"
        )
    consistency = summary.get("copy_consistency_4_5_1") or {}
    if consistency:
        print("\n=== 4.5.1 copy consistency (3 manual saves, roi_scale=1.0) ===")
        ranked = sorted(consistency.items(), key=lambda pair: pair[1]["center_spread_px"])
        for strategy, payload in ranked[:10]:
            print(
                f"{strategy:32s}  spread={payload['center_spread_px']:.1f}px  "
                f"mean=({payload['mean_x']:.0f}, {payload['mean_y']:.0f})"
            )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archive-root",
        type=Path,
        default=ARCHIVE_ROOT,
        help="Root folder containing manual_saved_position_images",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Where JSON results and optional overlays are written",
    )
    parser.add_argument(
        "--capture-id",
        action="append",
        dest="capture_ids",
        help="Limit benchmark to one or more capture ids (repeatable)",
    )
    parser.add_argument(
        "--roi-scale",
        type=float,
        nargs="+",
        default=[1.0, 1.25, 1.5, 2.0],
        help="ROI inflation factors relative to role defaults",
    )
    parser.add_argument(
        "--sensitivity",
        type=float,
        default=0.65,
        help="Geometry / bright-rectangle sensitivity passed to the vision lab",
    )
    parser.add_argument(
        "--write-overlays",
        action="store_true",
        help="Write PNG overlays for the best-scoring strategy per image/role",
    )
    parser.add_argument(
        "--list-images",
        action="store_true",
        help="List archived images and whether they map to a capture spec",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Run a smaller strategy set (faster; good first pass on full-res BMPs)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.quick and args.roi_scale == [1.0, 1.25, 1.5, 2.0]:
        args.roi_scale = [1.0, 1.5, 2.0]

    images = archive_images(args.archive_root)
    if args.list_images:
        for image in images:
            marker = "vision" if image.capture_id else "non-vision"
            print(f"{image.save_label}/{image.copy_folder}: {marker} -> {image.image_path.name}")
        return 0

    role_defaults = load_role_defaults()
    selected_capture_ids = set(args.capture_ids or [])
    rows: list[dict[str, Any]] = []
    image_records: list[dict[str, Any]] = []

    for image in images:
        if not image.capture_id:
            continue
        if selected_capture_ids and image.capture_id not in selected_capture_ids:
            continue
        role_cases = role_cases_for_capture(image.capture_id, role_defaults)
        if not role_cases:
            continue
        print(f"Processing {image.save_label}/{image.copy_folder} ({image.capture_id})...", flush=True)
        gray = read_grayscale_image(image.image_path)
        image_record = {
            "save_label": image.save_label,
            "capture_id": image.capture_id,
            "copy_folder": image.copy_folder,
            "image_path": str(image.image_path),
            "metadata_path": str(image.metadata_path),
            "roles": [],
        }
        for role_case in role_cases:
            print(f"  role {role_case.role} ({len(strategies_for_role(role_case.role, quick=args.quick))} strategies)", flush=True)
            case_rows = run_case_on_image(
                gray,
                role_case,
                roi_scales=args.roi_scale,
                sensitivity=args.sensitivity,
                quick=args.quick,
            )
            for row in case_rows:
                row["save_label"] = image.save_label
                row["copy_folder"] = image.copy_folder
                row["image_path"] = str(image.image_path)
            rows.extend(case_rows)
            image_record["roles"].append(
                {
                    "role": role_case.role,
                    "results": case_rows,
                }
            )
        image_records.append(image_record)

    summary = summarize_rows(rows)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    results_path = args.output_dir / "vision_detection_benchmark.json"
    payload = {
        "archive_root": str(args.archive_root),
        "roi_scales": args.roi_scale,
        "sensitivity": args.sensitivity,
        "images": image_records,
        "summary": summary,
    }
    results_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {results_path}")
    print_summary(summary)

    if args.write_overlays:
        overlay_dir = args.output_dir / "overlays"
        overlay_dir.mkdir(parents=True, exist_ok=True)
        for image_record in image_records:
            gray = read_grayscale_image(image_record["image_path"])
            for role_block in image_record["roles"]:
                role = role_block["role"]
                best = max(
                    role_block["results"],
                    key=lambda row: (
                        1 if row["detection"] is not None else 0,
                        1 if row["inside_roi"] else 0,
                        -(row["reference_error_px"] if row["reference_error_px"] is not None else 1e9),
                        float(row["detection"]["score"]) if row["detection"] is not None else -1.0,
                    ),
                )
                roi = vision_roi_from_payload(best["roi"])
                title = f"{image_record['capture_id']} {role} {best['strategy']} x{best['roi_scale']}"
                overlay = draw_overlay(gray, roi, best["detection"], title=title)
                out_name = (
                    f"{image_record['save_label']}_{image_record['copy_folder']}_{role}_{best['strategy']}.png"
                )
                cv2.imwrite(str(overlay_dir / out_name), overlay)
        print(f"Wrote overlays to {overlay_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
