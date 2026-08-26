"""Render fresh baseline-only R/B galleries and diagnostics."""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_OUTPUT = (
    ROOT
    / "vision_lab_output"
    / "rb_verified_baselines_2026-08-25_v6_edge_fixed_dataset_v3"
)
COLS = 5
ROWS = 5
PAGE_SIZE = COLS * ROWS


def _load_lab():
    name = "_verified_rb_baseline_lab"
    spec = importlib.util.spec_from_file_location(name, HERE / "vision_recognition_lab.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load standalone Vision Lab")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _yellow_dict(yellow):
    if yellow is None:
        return None
    if yellow.kind == "rectangle":
        return {"kind": "rectangle", "bounds": list(yellow.bounds)}
    return {
        "kind": "circle",
        "center": list(yellow.center),
        "radius_px": yellow.radius_px,
        "residual_px": yellow.residual_px,
        "visible_arc_fraction": yellow.visible_arc_fraction,
    }


def _geometry_ok(case, result) -> tuple[bool, float | None]:
    if result.status != "OK" or result.yellow is None:
        return False, None
    geometry = case["reference_geometry"]
    profile = LAB.LAB_STEP_PROFILES[case["task_id"]]
    if case["target_kind"] == "ball":
        error = math.hypot(
            result.yellow.center[0] - geometry["x_px"],
            result.yellow.center[1] - geometry["y_px"],
        )
        return error <= max(32.0, 0.30 * geometry["radius_px"]), error
    top_error = abs(result.yellow.bounds[1] - geometry["top_y_px"])
    bottom_error = abs(result.yellow.bounds[3] - geometry["bottom_y_px"])
    tolerance = max(
        16.0,
        2.0 * (float(profile["observed_height_spread_px"]) + 8.0),
    )
    endpoint_error = abs(
        result.yellow.bounds[2] - geometry["reviewed_endpoint_x_px"]
    )
    endpoint_tolerance = max(32.0, tolerance)
    error = max(top_error, bottom_error, endpoint_error)
    return (
        max(top_error, bottom_error) <= tolerance
        and endpoint_error <= endpoint_tolerance
    ), error


def _panel(image, result, case, geometry_ok):
    shown = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    for contour in result.cyan_contours:
        points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
        if len(points) >= 2:
            cv2.polylines(shown, (points,), False, (255, 255, 0), 3, cv2.LINE_AA)
    if result.yellow is not None and result.yellow.kind == "rectangle":
        left, top, right, bottom = result.yellow.bounds
        cv2.rectangle(shown, (round(left), round(top)), (round(right), round(bottom)), (0, 230, 255), 3, cv2.LINE_AA)
    elif result.yellow is not None:
        cv2.circle(shown, tuple(round(v) for v in result.yellow.center), round(result.yellow.radius_px), (0, 230, 255), 3, cv2.LINE_AA)
    shown = cv2.resize(shown, (288, 216), interpolation=cv2.INTER_AREA)
    panel = np.zeros((240, 288, 3), dtype=np.uint8)
    panel[24:] = shown
    color = (80, 235, 80) if geometry_ok else (80, 80, 255)
    cv2.putText(panel, f"{case['case_id']} {result.status} c={result.confidence:.2f} {result.elapsed_ms:.0f}ms", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.38, color, 1, cv2.LINE_AA)
    return panel


def _write_pages(panels, directory, prefix):
    directory.mkdir(parents=True, exist_ok=True)
    if not panels:
        panel = np.zeros((240, 288, 3), dtype=np.uint8)
        cv2.putText(panel, "No baseline failures", (24, 120), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (80, 235, 80), 1, cv2.LINE_AA)
        panels = [panel]
    blank = np.zeros_like(panels[0])
    paths = []
    for page_index, start in enumerate(range(0, len(panels), PAGE_SIZE), 1):
        page = panels[start : start + PAGE_SIZE]
        padded = [*page, *[blank] * (PAGE_SIZE - len(page))]
        image = np.vstack([np.hstack(padded[index : index + COLS]) for index in range(0, PAGE_SIZE, COLS)])
        path = directory / f"{prefix}_{page_index:03d}.png"
        if not cv2.imwrite(str(path), image):
            raise OSError(f"cannot write {path}")
        paths.append(str(path.resolve()))
    return paths


def render(output: Path):
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    output.mkdir(parents=True)
    authority_root = ROOT / LAB.LAB_RB_DATASET["authority_root_relative"]
    before = {
        relative: _sha256(authority_root / relative)
        for relative in LAB.LAB_RB_DATASET["source_hashes"]
    }
    rows = []
    panels_by_letter = {"R": [], "B": []}
    excluded_panels = []
    for case in LAB.LAB_RB_DATASET["cases"]:
        image = cv2.imread(str(authority_root / case["raw_image_relative_path"]), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise OSError(f"cannot read {case['case_id']}")
        result = LAB.detect_lab_target(image, case["task_id"])
        geometry_ok, reference_error = _geometry_ok(case, result)
        panel = _panel(image, result, case, geometry_ok)
        if case["eligibility"] == "included":
            panels_by_letter[case["task_id"][-1]].append((case, result, panel, geometry_ok))
            rows.append(
                {
                    "case_id": case["case_id"],
                    "task_id": case["task_id"],
                    "chip": case["chip"],
                    "status": result.status,
                    "geometry_ok": geometry_ok,
                    "reference_error_px": reference_error,
                    "confidence": result.confidence,
                    "selected_component_area_rank": result.selected_component_area_rank,
                    "cyan_support": result.cyan_support,
                    "yellow": _yellow_dict(result.yellow),
                    "elapsed_ms": result.elapsed_ms,
                    "profile_version": result.profile_version,
                }
            )
        else:
            excluded_panels.append(panel)
    after = {
        relative: _sha256(authority_root / relative)
        for relative in LAB.LAB_RB_DATASET["source_hashes"]
    }
    if before != after or before != LAB.LAB_RB_DATASET["source_hashes"]:
        raise ValueError("authority sources changed while rendering baselines")

    pages = {}
    for letter, values in panels_by_letter.items():
        all_panels = [value[2] for value in values]
        failed = [value[2] for value in values if not value[3]]
        fragile = [value[2] for value in sorted(values, key=lambda value: value[1].confidence)[:25]]
        non_largest = [
            value[2]
            for value in values
            if value[1].selected_component_area_rank is not None
            and value[1].selected_component_area_rank > 1
        ]
        pages[f"{letter}_all"] = _write_pages(all_panels, output / letter / "all", "all")
        pages[f"{letter}_failed"] = _write_pages(failed, output / letter / "failed", "failed")
        pages[f"{letter}_fragile"] = _write_pages(fragile, output / letter / "lowest_confidence", "lowest_confidence")
        pages[f"{letter}_non_largest"] = _write_pages(non_largest, output / letter / "non_largest_component", "non_largest")
    pages["excluded_overlap"] = _write_pages(excluded_panels, output / "excluded_overlap", "excluded_overlap")
    summary = {
        "included_cases": len(rows),
        "geometry_verified_ok": sum(row["status"] == "OK" and row["geometry_ok"] for row in rows),
        "failed_cases": [row["case_id"] for row in rows if row["status"] != "OK" or not row["geometry_ok"]],
        "authority_hashes_unchanged": True,
        "pages": pages,
    }
    (output / "diagnostics.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    summary = render(args.output.resolve())
    print(json.dumps(summary, indent=2))
    return 0 if not summary["failed_cases"] else 1


LAB = _load_lab()


if __name__ == "__main__":
    raise SystemExit(main())
