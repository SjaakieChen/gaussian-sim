"""Render all standalone Vision Lab cyan/yellow offset grids."""

from __future__ import annotations

import argparse
import heapq
import importlib.util
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_OUTPUT = ROOT / "vision_lab_output" / "segmentation_rectangle_rebuild_2026-08-25"
OFFSETS = (-80, 0, 80)
TILE_WIDTH = 288
TILE_HEIGHT = 216
HEADER_HEIGHT = 20
CONTACT_COLUMNS = 5
CONTACT_ROWS = 5
CONTACT_PAGE_SIZE = CONTACT_COLUMNS * CONTACT_ROWS
LOWEST_CONFIDENCE_COUNT = 100


def load_lab():
    module_name = "_root_vision_pair_gallery"
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(
        module_name,
        HERE / "vision_recognition_lab.py",
    )
    if spec is None or spec.loader is None:
        raise ImportError("could not load the root Vision Recognition Lab")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def translated_image(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    edge = np.concatenate(
        (
            image[:16].ravel(),
            image[-16:].ravel(),
            image[:, :16].ravel(),
            image[:, -16:].ravel(),
        )
    )
    fill = int(np.median(edge))
    return cv2.warpAffine(
        image,
        np.float32(((1, 0, dx), (0, 1, dy))),
        (image.shape[1], image.shape[0]),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=fill,
    )


def yellow_bounds(anchor):
    if anchor is None:
        return None
    return (
        anchor.appendage_bounds
        if anchor.view == "top"
        else anchor.side_overhang_bounds
    )


def confidence(lab, anchor) -> float:
    bounds = yellow_bounds(anchor)
    if anchor is None or bounds is None:
        return 0.0
    expectation = lab.AUTHORITY_RECTANGLE_EXPECTATIONS.get(anchor.capture_id)
    if expectation is None:
        return 0.0
    width = bounds[2] - bounds[0]
    height = bounds[3] - bounds[1]
    height_uncertainty = max(
        float(lab.SEGMENTATION_DOWNSAMPLE),
        expectation.observed_spread_px + lab.SEGMENTATION_DOWNSAMPLE,
    )
    height_confidence = max(
        0.0,
        1.0 - abs(height - expectation.expected_height_px) / height_uncertainty,
    )
    width_confidence = 1.0
    if expectation.expected_width_px is not None:
        width_uncertainty = max(
            float(lab.SEGMENTATION_DOWNSAMPLE),
            expectation.observed_width_spread_px
            + expectation.bridge_gap_px
            + lab.SEGMENTATION_DOWNSAMPLE,
        )
        width_confidence = max(
            0.0,
            1.0 - abs(width - expectation.expected_width_px) / width_uncertainty,
        )
    return float(
        max(0.0, min(1.0, anchor.endpoint_score))
        * height_confidence
        * width_confidence
    )


def render_panel(
    image: np.ndarray,
    anchor,
    dx: int,
    dy: int,
    elapsed_ms: float,
    status: str,
    score: float,
):
    panel = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if anchor is not None:
        for contour in anchor.silhouette_contours:
            points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
            cv2.polylines(panel, (points,), False, (255, 240, 0), 3, cv2.LINE_AA)
        bounds = yellow_bounds(anchor)
        if bounds is not None:
            left, top, right, bottom = bounds
            cv2.rectangle(
                panel,
                (round(left), round(top)),
                (round(right), round(bottom)),
                (92, 228, 255),
                3,
                cv2.LINE_AA,
            )
    panel = cv2.resize(panel, (TILE_WIDTH, TILE_HEIGHT), interpolation=cv2.INTER_AREA)
    framed = np.zeros((TILE_HEIGHT + HEADER_HEIGHT, TILE_WIDTH, 3), dtype=np.uint8)
    framed[HEADER_HEIGHT:] = panel
    colors = {
        "OK": (80, 235, 80),
        "NO_YELLOW": (40, 180, 255),
        "MISSING_EXPECTED_GEOMETRY": (255, 80, 255),
        "YELLOW_UNSUPPORTED": (80, 80, 255),
        "NO_CYAN": (80, 80, 255),
    }
    cv2.putText(
        framed,
        f"dx={dx:+d} dy={dy:+d} | {status} | c={score:.2f} | {elapsed_ms:.0f} ms",
        (4, 15),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        colors.get(status, (80, 80, 255)),
        1,
        cv2.LINE_AA,
    )
    return framed


def labelled_contact_panel(panel, chip_name: str, capture_id: str):
    labelled = panel.copy()
    cv2.rectangle(
        labelled,
        (0, HEADER_HEIGHT),
        (132, HEADER_HEIGHT + 18),
        (0, 0, 0),
        -1,
    )
    cv2.putText(
        labelled,
        f"{chip_name} {capture_id}",
        (4, HEADER_HEIGHT + 14),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    return labelled


def write_contact_page(panels: list[np.ndarray], destination: Path) -> None:
    if not panels:
        return
    blank = np.zeros_like(panels[0])
    padded = [*panels, *[blank] * (CONTACT_PAGE_SIZE - len(panels))]
    rows = [
        np.hstack(padded[index : index + CONTACT_COLUMNS])
        for index in range(0, CONTACT_PAGE_SIZE, CONTACT_COLUMNS)
    ]
    if not cv2.imwrite(str(destination), np.vstack(rows)):
        raise OSError(f"could not write {destination}")


def render_gallery(output_directory: Path) -> list[dict]:
    lab = load_lab()
    output_directory.mkdir(parents=True, exist_ok=True)
    failures_directory = output_directory / "failed"
    fragile_directory = output_directory / "lowest_confidence"
    failures_directory.mkdir(exist_ok=True)
    fragile_directory.mkdir(exist_ok=True)
    for stale_page in (
        *failures_directory.glob("failed_*.png"),
        *fragile_directory.glob("lowest_confidence_*.png"),
    ):
        stale_page.unlink()
    diagnostics: list[dict] = []
    failure_panels: list[np.ndarray] = []
    failure_page = 1
    lowest_heap: list[tuple[float, int, np.ndarray]] = []
    panel_index = 0

    for chip_name in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        for capture_id, profile in lab.STRUCTURAL_ANCHOR_PROFILES.items():
            capture_path = lab._authority_capture_path(chip_name, capture_id)
            if capture_path is None:
                continue
            image = cv2.imread(str(capture_path / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
            if image is None:
                continue
            rows = []
            for dy in OFFSETS:
                panels = []
                for dx in OFFSETS:
                    moved = image if (dx, dy) == (0, 0) else translated_image(image, dx, dy)
                    start = time.perf_counter()
                    anchor = lab.detect_structural_anchor(moved, capture_id)
                    elapsed_ms = (time.perf_counter() - start) * 1000.0
                    status = lab.structural_anchor_status(anchor, moved.shape[0])
                    score = confidence(lab, anchor)
                    panel = render_panel(
                        moved,
                        anchor,
                        dx,
                        dy,
                        elapsed_ms,
                        status,
                        score,
                    )
                    panels.append(panel)
                    contact_panel = labelled_contact_panel(panel, chip_name, capture_id)
                    if status != "OK":
                        failure_panels.append(contact_panel)
                        if len(failure_panels) == CONTACT_PAGE_SIZE:
                            write_contact_page(
                                failure_panels,
                                failures_directory / f"failed_{failure_page:03d}.png",
                            )
                            failure_page += 1
                            failure_panels = []
                    else:
                        heap_row = (-score, panel_index, contact_panel)
                        if len(lowest_heap) < LOWEST_CONFIDENCE_COUNT:
                            heapq.heappush(lowest_heap, heap_row)
                        elif score < -lowest_heap[0][0]:
                            heapq.heapreplace(lowest_heap, heap_row)

                    bounds = yellow_bounds(anchor)
                    expectation = lab.AUTHORITY_RECTANGLE_EXPECTATIONS.get(capture_id)
                    diagnostics.append(
                        {
                            "chip": chip_name,
                            "capture_id": capture_id,
                            "view": profile.view,
                            "dx": dx,
                            "dy": dy,
                            "elapsed_ms": elapsed_ms,
                            "status": status,
                            "confidence": score,
                            "anchor": None if anchor is None else [anchor.x, anchor.y],
                            "yellow_bounds": bounds,
                            "cyan_contour_count": 0 if anchor is None else len(anchor.silhouette_contours),
                            "cyan_area_fraction": None if anchor is None else anchor.area_score,
                            "cyan_support_fraction": None if anchor is None else anchor.endpoint_score,
                            "expected_height_px": None if expectation is None else expectation.expected_height_px,
                            "expected_width_px": None if expectation is None else expectation.expected_width_px,
                            "provenance": [] if expectation is None else list(expectation.provenance),
                        }
                    )
                    panel_index += 1
                rows.append(np.hstack(panels))
            destination = output_directory / f"{chip_name}_{capture_id.replace('.', '_')}.png"
            if not cv2.imwrite(str(destination), np.vstack(rows)):
                raise OSError(f"could not write {destination}")
            print(destination, flush=True)

    if failure_panels:
        write_contact_page(
            failure_panels,
            failures_directory / f"failed_{failure_page:03d}.png",
        )

    lowest = sorted(
        ((-negative_score, index, panel) for negative_score, index, panel in lowest_heap),
        key=lambda row: (row[0], row[1]),
    )
    for page_index, start in enumerate(range(0, len(lowest), CONTACT_PAGE_SIZE), 1):
        write_contact_page(
            [row[2] for row in lowest[start : start + CONTACT_PAGE_SIZE]],
            fragile_directory / f"lowest_confidence_{page_index:03d}.png",
        )

    (output_directory / "diagnostics.json").write_text(
        json.dumps(diagnostics, indent=2),
        encoding="utf-8",
    )
    status_counts: dict[str, int] = {}
    for row in diagnostics:
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
    summary = {
        "panel_count": len(diagnostics),
        "expected_panel_count": (
            len(lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER)
            * len(lab.STRUCTURAL_ANCHOR_PROFILES)
            * len(OFFSETS)
            * len(OFFSETS)
        ),
        "status_counts": status_counts,
        "mean_elapsed_ms": float(np.mean([row["elapsed_ms"] for row in diagnostics])),
        "median_elapsed_ms": float(np.median([row["elapsed_ms"] for row in diagnostics])),
    }
    (output_directory / "summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    return diagnostics


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    diagnostics = render_gallery(args.output.resolve())
    failures = [row for row in diagnostics if row["status"] != "OK"]
    print(f"rendered {len(diagnostics)} panels; failures={len(failures)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
