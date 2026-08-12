"""Offline smoke checks for dark-rectangle strategies on migration-back samples.

Run from repo root:
  .venv/Scripts/python.exe migrations/migration_v13/tools/dark_rectangle_detection_smoke.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
LAB_DIR = ROOT / "vision recognition lab"
if str(LAB_DIR) not in sys.path:
    sys.path.insert(0, str(LAB_DIR))

import vision_recognition_lab as lab  # noqa: E402

SAMPLE_ROOT = (
    ROOT
    / "migrations"
    / "migration_v13"
    / "migration back"
    / "manual_saved_positions_2026-08-04"
    / "manual_saved_position_images"
)

SAMPLES = {
    "2.4.1": (
        SAMPLE_ROOT / "2.4.1" / "copy_001_2026-08-04T15_27_46Z" / "image.bmp",
        lab.VisionROI("rectangle", 40, 250, 1700, 950),
    ),
    "4.1.1": (
        SAMPLE_ROOT / "4.1.1" / "copy_001_2026-08-04T14_51_58Z" / "image.bmp",
        lab.VisionROI("rectangle", 850, 620, 1550, 980),
    ),
    "4.4.1": (
        SAMPLE_ROOT / "4.4.1" / "copy_001_2026-08-04T15_34_49Z" / "image.bmp",
        lab.VisionROI("rectangle", 40, 250, 1750, 920),
    ),
}

ALGORITHMS = (
    "dark_rectangle_extent",
    "dark_horizontal_bar",
    "dark_adaptive_rectangle",
    "skimage_hough",
)


def main() -> int:
    for name, (path, roi) in SAMPLES.items():
        if not path.is_file():
            print(f"MISSING {name}: {path}")
            continue
        image = np.array(Image.open(path).convert("L"), dtype=np.float64) / 255.0
        print(f"\n=== {name} ROI={roi.label} ===")
        for algorithm in ALGORITHMS:
            result = lab.recognize_shapes(
                image,
                algorithm,
                (roi,),
                bright_rectangle_sensitivity=0.65,
                geometry_sensitivity=0.65,
            )
            summary = [
                (
                    rectangle.label,
                    round(rectangle.score, 3),
                    (
                        round(rectangle.x1),
                        round(rectangle.y1),
                        round(rectangle.x2),
                        round(rectangle.y2),
                    ),
                )
                for rectangle in result.rectangles[:2]
            ]
            print(f"  {algorithm}: n={len(result.rectangles)} {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
