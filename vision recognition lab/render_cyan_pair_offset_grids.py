"""Render root Vision Lab cyan/yellow offset grids for operator inspection."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_OUTPUT = ROOT / ".pytest" / "root-vision-cyan-pairs-2026-08-24"
OFFSETS = tuple(range(-80, 81, 20))
TILE_WIDTH = 288
TILE_HEIGHT = 216
HEADER_HEIGHT = 20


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


def anchor_status(lab, image: np.ndarray, anchor) -> str:
    if anchor is None or anchor.appendage_bounds is None:
        return "FAIL"
    validator = getattr(lab, "cyan_rectangle_is_supported", None)
    if validator is not None and not validator(anchor, image.shape[0]):
        return "INVALID"
    return "OK"


def render_panel(
    image: np.ndarray,
    anchor,
    dx: int,
    dy: int,
    elapsed_ms: float,
    status: str,
):
    panel = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if anchor is not None:
        for contour in anchor.silhouette_contours:
            points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
            cv2.polylines(panel, (points,), False, (255, 240, 0), 3, cv2.LINE_AA)
        if anchor.appendage_bounds is not None:
            left, top, right, bottom = anchor.appendage_bounds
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
    color = (80, 235, 80) if status == "OK" else (80, 80, 255)
    cv2.putText(
        framed,
        f"dx={dx:+d} dy={dy:+d} | {status} | {elapsed_ms:.0f} ms",
        (4, 15),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        color,
        1,
        cv2.LINE_AA,
    )
    return framed


def render_gallery(output_directory: Path) -> list[dict]:
    lab = load_lab()
    output_directory.mkdir(parents=True, exist_ok=True)
    diagnostics = []
    top_capture_ids = tuple(
        capture_id
        for capture_id, profile in lab.STRUCTURAL_ANCHOR_PROFILES.items()
        if profile.view == "top"
    )
    for chip_name in lab.STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        for capture_id in top_capture_ids:
            capture_path = lab._authority_capture_path(chip_name, capture_id)
            if capture_path is None:
                continue
            image = cv2.imread(str(capture_path / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
            if image is None:
                continue
            lab._AUTHORITY_ANCHOR_CACHE.pop((chip_name, capture_id), None)
            lab.detect_structural_anchor(image, capture_id)
            rows = []
            for dy in OFFSETS:
                panels = []
                for dx in OFFSETS:
                    moved = image if (dx, dy) == (0, 0) else translated_image(image, dx, dy)
                    start = time.perf_counter()
                    anchor = lab.detect_structural_anchor(moved, capture_id)
                    elapsed_ms = (time.perf_counter() - start) * 1000.0
                    status = anchor_status(lab, moved, anchor)
                    panels.append(
                        render_panel(moved, anchor, dx, dy, elapsed_ms, status)
                    )
                    yellow_bounds = (
                        None if anchor is None else anchor.appendage_bounds
                    )
                    yellow_width = (
                        None
                        if yellow_bounds is None
                        else yellow_bounds[2] - yellow_bounds[0]
                    )
                    yellow_height = (
                        None
                        if yellow_bounds is None
                        else yellow_bounds[3] - yellow_bounds[1]
                    )
                    diagnostics.append(
                        {
                            "chip": chip_name,
                            "capture_id": capture_id,
                            "dx": dx,
                            "dy": dy,
                            "elapsed_ms": elapsed_ms,
                            "status": status,
                            "anchor": None if anchor is None else [anchor.x, anchor.y],
                            "yellow_bounds": yellow_bounds,
                            "yellow_width": yellow_width,
                            "yellow_height": yellow_height,
                            "cyan_support_fraction": (
                                None
                                if yellow_bounds is None
                                else lab.cyan_rectangle_support_fraction(
                                    anchor.silhouette_contours,
                                    yellow_bounds,
                                    moved.shape[0],
                                )
                            ),
                        }
                    )
                rows.append(np.hstack(panels))
            destination = output_directory / f"{chip_name}_{capture_id.replace('.', '_')}.png"
            if not cv2.imwrite(str(destination), np.vstack(rows)):
                raise OSError(f"could not write {destination}")
            print(destination)
    (output_directory / "diagnostics.json").write_text(
        json.dumps(diagnostics, indent=2),
        encoding="utf-8",
    )
    return diagnostics


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    diagnostics = render_gallery(args.output.resolve())
    failures = [row for row in diagnostics if row["status"] != "OK"]
    print(f"rendered {len(diagnostics)} panels; failures={len(failures)}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
