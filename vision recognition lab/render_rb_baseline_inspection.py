"""Build baseline-only contact sheets from a completed R/B gallery run."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUN = ROOT / "vision_lab_output" / "rb_cyan_yellow_2026-08-25_v1"
COLS = 5
ROWS = 5
PAGE_SIZE = COLS * ROWS


def _panel_path(run: Path, row: dict) -> Path:
    name = row["case_id"].replace(":", "_").replace(".", "_") + ".png"
    return run / row["task_id"][-1] / "unshifted" / name


def _write_pages(rows: list[dict], run: Path, destination: Path, prefix: str) -> list[str]:
    destination.mkdir(parents=True, exist_ok=True)
    panels = []
    for row in rows:
        panel = cv2.imread(str(_panel_path(run, row)), cv2.IMREAD_COLOR)
        if panel is None:
            raise OSError(f"cannot read baseline panel for {row['case_id']}")
        panels.append(panel)
    if not panels:
        panels = [np.zeros((240, 288, 3), dtype=np.uint8)]
        cv2.putText(
            panels[0],
            "No baseline failures",
            (24, 120),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (80, 235, 80),
            1,
            cv2.LINE_AA,
        )
    paths = []
    blank = np.zeros_like(panels[0])
    for page_index, start in enumerate(range(0, len(panels), PAGE_SIZE), 1):
        page = panels[start : start + PAGE_SIZE]
        padded = [*page, *[blank] * (PAGE_SIZE - len(page))]
        image = np.vstack(
            [np.hstack(padded[index : index + COLS]) for index in range(0, PAGE_SIZE, COLS)]
        )
        path = destination / f"{prefix}_{page_index:03d}.png"
        if not cv2.imwrite(str(path), image):
            raise OSError(f"cannot write {path}")
        paths.append(str(path.resolve()))
    return paths


def build(run: Path) -> dict:
    diagnostics = json.loads((run / "baseline_diagnostics.json").read_text(encoding="utf-8"))
    output = run / "baseline_inspection"
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    pages = {}
    for letter in ("R", "B"):
        rows = [row for row in diagnostics if row["task_id"].endswith(letter)]
        failures = [row for row in rows if row["status"] != "OK" or row["evaluation"] != "pass"]
        fragile = sorted(rows, key=lambda row: (row["confidence"], row["case_id"]))[:25]
        non_largest = [
            row
            for row in rows
            if row["selected_component_area_rank"] is not None
            and row["selected_component_area_rank"] > 1
        ]
        pages[f"{letter}_all"] = _write_pages(rows, run, output / letter / "all", "all")
        pages[f"{letter}_failed"] = _write_pages(
            failures, run, output / letter / "failed", "failed"
        )
        pages[f"{letter}_fragile"] = _write_pages(
            fragile, run, output / letter / "lowest_confidence", "lowest_confidence"
        )
        pages[f"{letter}_non_largest"] = _write_pages(
            non_largest, run, output / letter / "non_largest_component", "non_largest"
        )
    index = {
        "baseline_case_count": len(diagnostics),
        "baseline_failure_count": sum(
            row["status"] != "OK" or row["evaluation"] != "pass"
            for row in diagnostics
        ),
        "pages": pages,
    }
    (output / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    return index


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    args = parser.parse_args()
    print(json.dumps(build(args.run.resolve()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
