"""Render and score the frozen standalone Vision Lab R/B dataset."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import heapq
import importlib.util
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import cv2
import numpy as np

# The runner parallelizes complete cases.  Disable OpenCV's nested worker pool
# to avoid severe oversubscription when several Hough/gradient jobs run at once.
cv2.setNumThreads(1)


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_OUTPUT = (
    ROOT
    / "vision_lab_output"
    / "rb_cyan_yellow_2026-08-25_v12_edge_fixed_dataset_v3_3x3"
)
# Deliberately exercise only the center and the two configured translation
# extremes.  Intermediate 20 px samples added cost without testing a distinct
# visibility condition.
OFFSETS = (-80, 0, 80)
TILE_WIDTH = 288
TILE_HEIGHT = 216
HEADER_HEIGHT = 24
CONTACT_COLUMNS = 5
CONTACT_ROWS = 5
CONTACT_PAGE_SIZE = CONTACT_COLUMNS * CONTACT_ROWS
LOWEST_CONFIDENCE_COUNT = 100


def load_lab():
    name = "_rb_cyan_yellow_gallery_lab"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, HERE / "vision_recognition_lab.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load standalone Vision Lab")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def translated_image(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    return cv2.warpAffine(
        image,
        np.float32(((1, 0, dx), (0, 1, dy))),
        (image.shape[1], image.shape[0]),
        flags=cv2.INTER_NEAREST,
        # A constant fill creates an artificial high-contrast seam that can
        # look more circle/rectangle-like than anything in the camera frame.
        borderMode=cv2.BORDER_REFLECT_101,
    )


def _draw_result(image: np.ndarray, result: Any) -> np.ndarray:
    panel = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    for contour in result.cyan_contours:
        points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
        if len(points) >= 2:
            cv2.polylines(panel, (points,), False, (255, 255, 0), 3, cv2.LINE_AA)
    yellow = result.yellow
    if yellow is not None and yellow.kind == "rectangle":
        left, top, right, bottom = yellow.bounds
        cv2.rectangle(
            panel,
            (round(left), round(top)),
            (round(right), round(bottom)),
            (0, 230, 255),
            3,
            cv2.LINE_AA,
        )
    elif yellow is not None and yellow.kind == "circle":
        cv2.circle(
            panel,
            tuple(round(value) for value in yellow.center),
            round(yellow.radius_px),
            (0, 230, 255),
            3,
            cv2.LINE_AA,
        )
    return panel


def render_panel(
    image: np.ndarray,
    result: Any,
    *,
    label: str,
    dx: int,
    dy: int,
    evaluation: str,
) -> np.ndarray:
    panel = cv2.resize(
        _draw_result(image, result),
        (TILE_WIDTH, TILE_HEIGHT),
        interpolation=cv2.INTER_AREA,
    )
    framed = np.zeros((TILE_HEIGHT + HEADER_HEIGHT, TILE_WIDTH, 3), dtype=np.uint8)
    framed[HEADER_HEIGHT:] = panel
    color = (80, 235, 80) if evaluation == "pass" else (40, 180, 255)
    if evaluation == "fail":
        color = (80, 80, 255)
    cv2.putText(
        framed,
        f"{label} {dx:+d},{dy:+d} {result.status} {result.confidence:.2f} {result.elapsed_ms:.0f}ms",
        (4, 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.36,
        color,
        1,
        cv2.LINE_AA,
    )
    return framed


def _write_contact_page(panels: list[np.ndarray], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not panels:
        blank = np.zeros((TILE_HEIGHT + HEADER_HEIGHT, TILE_WIDTH, 3), dtype=np.uint8)
        cv2.putText(
            blank,
            "No cases in this gallery",
            (12, 100),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (80, 235, 80),
            1,
            cv2.LINE_AA,
        )
        panels = [blank]
    blank = np.zeros_like(panels[0])
    padded = [*panels, *[blank] * (CONTACT_PAGE_SIZE - len(panels))]
    rows = [
        np.hstack(padded[index : index + CONTACT_COLUMNS])
        for index in range(0, CONTACT_PAGE_SIZE, CONTACT_COLUMNS)
    ]
    if not cv2.imwrite(str(destination), np.vstack(rows)):
        raise OSError(f"could not write {destination}")


def _write_contact_pages(panels: list[np.ndarray], directory: Path, prefix: str) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    pages = []
    if not panels:
        destination = directory / f"{prefix}_none.png"
        _write_contact_page([], destination)
        return [destination]
    for page, start in enumerate(range(0, len(panels), CONTACT_PAGE_SIZE), 1):
        destination = directory / f"{prefix}_{page:03d}.png"
        _write_contact_page(panels[start : start + CONTACT_PAGE_SIZE], destination)
        pages.append(destination)
    return pages


def _fully_visible(case: dict[str, Any], baseline: Any, dx: int, dy: int, width: int, height: int) -> bool:
    if case["target_kind"] == "ball":
        geometry = case["reference_geometry"]
        x = geometry["x_px"] + dx
        y = geometry["y_px"] + dy
        radius = geometry["radius_px"]
        return radius <= x <= width - 1 - radius and radius <= y <= height - 1 - radius
    if baseline.yellow is None:
        return False
    left, top, right, bottom = baseline.yellow.bounds
    # A synthetic translation cannot reveal rectangle pixels that were
    # already outside the authority frame. Keep the reviewed unshifted case,
    # but classify every shifted derivative of an edge-clipped baseline as
    # clipped rather than pretending reflected padding is new evidence.
    if (dx, dy) != (0, 0) and (
        left <= 0
        or top <= 0
        or right >= width - 1
        or bottom >= height - 1
    ):
        return False
    return 0 <= left + dx and right + dx < width and 0 <= top + dy and bottom + dy < height


def _translation_geometry_ok(case: dict[str, Any], baseline: Any, result: Any, dx: int, dy: int) -> bool:
    if result.status != "OK" or result.yellow is None or baseline.yellow is None:
        return False
    profile = LAB.LAB_STEP_PROFILES[case["task_id"]]
    if case["target_kind"] == "ball":
        expected_center = (baseline.yellow.center[0] + dx, baseline.yellow.center[1] + dy)
        center_error = math.hypot(
            result.yellow.center[0] - expected_center[0],
            result.yellow.center[1] - expected_center[1],
        )
        radius_error = abs(result.yellow.radius_px - baseline.yellow.radius_px)
        tolerance = max(16.0, 0.22 * float(profile["expected_radius_px"]))
        return center_error <= tolerance and radius_error <= tolerance
    expected = (
        baseline.yellow.bounds[0] + dx,
        baseline.yellow.bounds[1] + dy,
        baseline.yellow.bounds[2] + dx,
        baseline.yellow.bounds[3] + dy,
    )
    tolerance = max(8.0, float(profile["observed_height_spread_px"]) + 8.0)
    left, top, right, bottom = result.yellow.bounds
    expected_left, expected_top, expected_right, expected_bottom = expected
    if case["view"] == "top":
        # The right edge is the image-derived grating onset.  It must translate
        # with the rectangle; an internal band interruption is not an endpoint.
        return (
            abs(top - expected_top) <= tolerance
            and abs(bottom - expected_bottom) <= tolerance
            and abs(right - expected_right) <= max(32.0, tolerance)
        )
    endpoint_tolerance = max(tolerance, 0.15 * (expected_right - expected_left))
    return (
        abs(top - expected_top) <= tolerance
        and abs(bottom - expected_bottom) <= tolerance
        and abs(left - expected_left) <= endpoint_tolerance
        and abs(right - expected_right) <= endpoint_tolerance
    )


def _diagnostic(case: dict[str, Any], result: Any, dx: int, dy: int, evaluation: str) -> dict[str, Any]:
    yellow = None
    if result.yellow is not None and result.yellow.kind == "rectangle":
        yellow = {"kind": "rectangle", "bounds": list(result.yellow.bounds)}
    elif result.yellow is not None:
        yellow = {
            "kind": "circle",
            "center": list(result.yellow.center),
            "radius_px": result.yellow.radius_px,
            "residual_px": result.yellow.residual_px,
            "visible_arc_fraction": result.yellow.visible_arc_fraction,
        }
    return {
        "case_id": case["case_id"],
        "chip": case["chip"],
        "task_id": case["task_id"],
        "source_capture_id": case["source_capture_id"],
        "target_kind": case["target_kind"],
        "view": case["view"],
        "dx": dx,
        "dy": dy,
        "evaluation": evaluation,
        "status": result.status,
        "confidence": result.confidence,
        "geometry_error_px": result.geometry_error_px,
        "cyan_support": result.cyan_support,
        "cyan_area_fraction": result.cyan_area_fraction,
        "cyan_contour_count": len(result.cyan_contours),
        "selected_component_area_rank": result.selected_component_area_rank,
        "yellow": yellow,
        "profile_version": result.profile_version,
        "profile_provenance": list(result.profile_provenance),
        "elapsed_ms": result.elapsed_ms,
    }


def _render_included_case(case: dict[str, Any], output: Path) -> dict[str, Any]:
    authority_root = ROOT / LAB.LAB_RB_DATASET["authority_root_relative"]
    source = authority_root / case["raw_image_relative_path"]
    image = cv2.imread(str(source), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise OSError(f"cannot read {source}")
    baseline_pre = LAB.preprocess_lab_image(image)
    baseline = LAB.detect_lab_target(image, case["task_id"], preprocessed=baseline_pre)
    target_letter = case["task_id"][-1]
    label = case["case_id"]
    unshifted = render_panel(image, baseline, label=label, dx=0, dy=0, evaluation="pass" if baseline.status == "OK" else "fail")
    unshifted_path = output / target_letter / "unshifted" / f"{case['case_id'].replace(':', '_').replace('.', '_')}.png"
    unshifted_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(unshifted_path), unshifted)

    grid_rows = []
    diagnostics = []
    failure_panels = []
    fragile_rows = []
    for dy in OFFSETS:
        row_panels = []
        for dx in OFFSETS:
            moved = image if (dx, dy) == (0, 0) else translated_image(image, dx, dy)
            preprocessed = baseline_pre if (dx, dy) == (0, 0) else LAB.preprocess_lab_image(moved)
            result = baseline if (dx, dy) == (0, 0) else LAB.detect_lab_target(
                moved, case["task_id"], preprocessed=preprocessed
            )
            visible = _fully_visible(case, baseline, dx, dy, image.shape[1], image.shape[0])
            passed = _translation_geometry_ok(case, baseline, result, dx, dy)
            evaluation = "pass" if visible and passed else "fail" if visible else "clipped"
            panel = render_panel(moved, result, label=label, dx=dx, dy=dy, evaluation=evaluation)
            row_panels.append(panel)
            diagnostic = _diagnostic(case, result, dx, dy, evaluation)
            diagnostics.append(diagnostic)
            if evaluation == "fail":
                failure_panels.append(panel)
            if evaluation == "pass":
                fragile_rows.append((result.confidence, panel))
        grid_rows.append(np.hstack(row_panels))
    grid_path = output / target_letter / "offset_grids" / f"{case['case_id'].replace(':', '_').replace('.', '_')}.png"
    grid_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(grid_path), np.vstack(grid_rows))
    return {
        "case": case,
        "baseline": baseline,
        "unshifted_panel": unshifted,
        "diagnostics": diagnostics,
        "failure_panels": failure_panels,
        "fragile_rows": fragile_rows,
    }


def paired_rectangle_timing(
    included: list[dict[str, Any]],
    authority_root: Path,
    *,
    repeats: int = 2,
) -> dict[str, Any]:
    """Compare both R routes on cached images in alternating order."""

    rows = []
    for case in included:
        if case["target_kind"] != "rectangle":
            continue
        image = cv2.imread(
            str(authority_root / case["raw_image_relative_path"]),
            cv2.IMREAD_GRAYSCALE,
        )
        if image is None:
            raise OSError(f"cannot read timing image for {case['case_id']}")
        rows.append((case, image, LAB.preprocess_lab_image(image)))

    for case, image, preprocessed in rows:
        LAB.detect_lab_target(
            image,
            case["task_id"],
            preprocessed=preprocessed,
        )
        LAB.detect_structural_anchor(image, case["source_capture_id"])

    new_samples: list[float] = []
    comparison_samples: list[float] = []
    for repeat in range(max(1, int(repeats))):
        for index, (case, image, preprocessed) in enumerate(rows):
            calls = [
                (
                    "new",
                    lambda: LAB.detect_lab_target(
                        image,
                        case["task_id"],
                        preprocessed=preprocessed,
                    ),
                ),
                (
                    "comparison",
                    lambda: LAB.detect_structural_anchor(
                        image,
                        case["source_capture_id"],
                    ),
                ),
            ]
            if (repeat + index) % 2:
                calls.reverse()
            for name, call in calls:
                started = time.perf_counter()
                call()
                elapsed = (time.perf_counter() - started) * 1000.0
                (new_samples if name == "new" else comparison_samples).append(
                    elapsed
                )

    new_p95 = float(np.percentile(new_samples, 95))
    comparison_p95 = float(np.percentile(comparison_samples, 95))
    return {
        "method": "paired_alternating_warm_cached_images_v1",
        "rectangle_case_count": len(rows),
        "repeats": max(1, int(repeats)),
        "sample_count_per_route": len(new_samples),
        "new_p95_ms": new_p95,
        "current_detector_p95_ms": comparison_p95,
        "new_median_ms": float(np.median(new_samples)),
        "current_detector_median_ms": float(np.median(comparison_samples)),
        "p95_ratio": new_p95 / max(1e-9, comparison_p95),
        "p95_regression": new_p95 > comparison_p95,
    }


def render(output: Path, workers: int) -> dict[str, Any]:
    if output.exists():
        raise FileExistsError(
            f"refusing to overwrite existing gallery directory: {output}"
        )
    output.mkdir(parents=True)
    included = [case for case in LAB.LAB_RB_DATASET["cases"] if case["eligibility"] == "included"]
    excluded = [case for case in LAB.LAB_RB_DATASET["cases"] if case["eligibility"] == "excluded"]
    results = []
    with ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        future_rows = {executor.submit(_render_included_case, case, output): case for case in included}
        for future in as_completed(future_rows):
            case = future_rows[future]
            results.append(future.result())
            print(f"rendered {case['case_id']}", flush=True)

    diagnostics = [row for result in results for row in result["diagnostics"]]
    baseline_rows = [next(row for row in result["diagnostics"] if row["dx"] == 0 and row["dy"] == 0) for result in results]
    authority_root = ROOT / LAB.LAB_RB_DATASET["authority_root_relative"]
    timing = paired_rectangle_timing(included, authority_root)

    gallery_pages: dict[str, list[str]] = {}
    for letter in ("R", "B"):
        selected = [result for result in results if result["case"]["task_id"].endswith(letter)]
        failures = [panel for result in selected for panel in result["failure_panels"]]
        fragile = sorted(
            [row for result in selected for row in result["fragile_rows"]],
            key=lambda row: row[0],
        )[:LOWEST_CONFIDENCE_COUNT]
        non_largest = [
            result["unshifted_panel"]
            for result in selected
            if result["baseline"].selected_component_area_rank is not None
            and result["baseline"].selected_component_area_rank > 1
        ]
        representative = [result["unshifted_panel"] for result in sorted(selected, key=lambda row: row["case"]["case_id"])[:25]]
        gallery_pages[f"{letter}_failed"] = [str(path) for path in _write_contact_pages(failures, output / letter / "failed", "failed")]
        gallery_pages[f"{letter}_lowest_confidence"] = [str(path) for path in _write_contact_pages([row[1] for row in fragile], output / letter / "lowest_confidence", "lowest_confidence")]
        gallery_pages[f"{letter}_non_largest"] = [str(path) for path in _write_contact_pages(non_largest, output / letter / "non_largest_component", "non_largest")]
        gallery_pages[f"{letter}_representative"] = [str(path) for path in _write_contact_pages(representative, output / letter / "representative_success", "representative")]

    excluded_panels = []
    for case in excluded:
        image = cv2.imread(str(authority_root / case["raw_image_relative_path"]), cv2.IMREAD_GRAYSCALE)
        result = LAB.detect_lab_target(image, case["task_id"])
        excluded_panels.append(render_panel(image, result, label=case["case_id"], dx=0, dy=0, evaluation="clipped"))
    gallery_pages["excluded_overlap"] = [str(path) for path in _write_contact_pages(excluded_panels, output / "excluded_overlap", "excluded_overlap")]

    status_counts: dict[str, int] = {}
    evaluation_counts: dict[str, int] = {}
    for row in diagnostics:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        evaluation_counts[row["evaluation"]] = evaluation_counts.get(row["evaluation"], 0) + 1
    held_out = {
        chip: {
            "evaluated": sum(row["chip"] == chip and row["evaluation"] == "pass" for row in baseline_rows),
            "failed": sum(row["chip"] == chip and row["evaluation"] == "fail" for row in baseline_rows),
            "profile_uses_chip_identity": False,
        }
        for chip in ("chip_1", "chip_2", "chip_3")
    }
    summary = {
        "dataset_version": LAB.LAB_RB_DATASET["dataset_version"],
        "profile_version": next(iter(LAB.LAB_STEP_PROFILES.values()))["profile_version"],
        "included_cases": len(included),
        "excluded_cases": len(excluded),
        "offsets_per_case": len(OFFSETS) ** 2,
        "panel_count": len(diagnostics),
        "expected_panel_count": len(included) * len(OFFSETS) ** 2,
        "status_counts": status_counts,
        "evaluation_counts": evaluation_counts,
        "held_out_chip_evaluation": held_out,
        "rectangle_timing": timing,
        "gallery_pages": gallery_pages,
    }
    (output / "diagnostics.json").write_text(json.dumps(diagnostics, indent=2) + "\n", encoding="utf-8")
    (output / "baseline_diagnostics.json").write_text(json.dumps(baseline_rows, indent=2) + "\n", encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timing-only", action="store_true")
    args = parser.parse_args()
    if args.timing_only:
        output = args.output.resolve()
        output.mkdir(parents=True, exist_ok=True)
        included = [
            case
            for case in LAB.LAB_RB_DATASET["cases"]
            if case["eligibility"] == "included"
        ]
        authority_root = ROOT / LAB.LAB_RB_DATASET["authority_root_relative"]
        timing = paired_rectangle_timing(included, authority_root)
        (output / "paired_rectangle_timing.json").write_text(
            json.dumps(timing, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(timing, indent=2), flush=True)
        return 1 if timing["p95_regression"] else 0
    summary = render(args.output.resolve(), args.workers)
    print(json.dumps(summary, indent=2), flush=True)
    return 0 if summary["evaluation_counts"].get("fail", 0) == 0 else 1


LAB = load_lab()


if __name__ == "__main__":
    raise SystemExit(main())
