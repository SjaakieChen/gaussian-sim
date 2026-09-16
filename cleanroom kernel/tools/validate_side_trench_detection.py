"""Replay the active trench-relative detector against old and current side images."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_rb_vision as rb_vision


TASK_BY_LEGACY_CAPTURE = {
    "2.1.2": "2.1.2R",
    "3.1.1": "3.1.1R",
    "6.1.2": "6.1.2R",
    "7.1.1": "7.1.1R",
}
AFFECTED_TASKS = tuple(TASK_BY_LEGACY_CAPTURE.values())
INTERMEDIATE_TASKS = ("3.1.1R", "7.1.1R")
OFFSETS = (-80, 0, 80)
CURRENT_RUN = (
    PYTHON_ENV
    / "log/cleanroom_run_evidence/20260827T140900_laser_working/captures"
)
AUTHORITY_ROOT = ROOT / "reference_data/vision_lab_authority"
INVALID_REVIEW_GEOMETRY = {("current", "3.1.1R")}


def reviewed_side_bounds(review_path: Path) -> tuple[float, float, float]:
    review = json.loads(review_path.read_text(encoding="utf-8"))
    roles = review["roles_in_raw_image_pixels"]
    lasing = roles["laser_lasing_edge_sideview"][0]["shape"]
    air = roles["laser_air_edge_sideview"][0]["shape"]
    short = roles["laser_short_edge_sideview"][0]["shape"]
    ys = sorted(
        (
            0.5 * (float(lasing["y1"]) + float(lasing["y2"])),
            0.5 * (float(air["y1"]) + float(air["y2"])),
        )
    )
    right = 0.5 * (float(short["x1"]) + float(short["x2"]))
    return ys[0], ys[1], right


def assert_intermediate_semantics(
    label: str,
    task_id: str,
    result,
    image: np.ndarray,
) -> None:
    """Reject stable-but-wrong rectangles before any offset comparison."""

    assert result.status == "OK", (label, task_id, result.status)
    assert result.yellow is not None, (label, task_id, "missing yellow")
    assert result.cyan_support >= rb_vision.CYAN_RECTANGLE_MIN_SUPPORT_FRACTION, (
        label,
        task_id,
        "yellow is not contained in cyan",
        result.cyan_support,
    )
    _left, yellow_top, _right, yellow_bottom = result.yellow.bounds
    expected_height = float(
        rb_vision.load_lab_step_profiles()[task_id]["expected_height_px"]
    )
    assert abs((yellow_bottom - yellow_top) - expected_height) <= max(
        8.0,
        float(rb_vision.load_lab_step_profiles()[task_id]["observed_height_spread_px"])
        + 8.0,
    ), (label, task_id, "wrong yellow height", result.yellow.bounds)
    horizon_points = [
        point
        for contour in result.cyan_contours
        for point in contour
        if yellow_top - 3.25 * expected_height
        <= point[1]
        <= yellow_top - 0.45 * expected_height
    ]
    assert horizon_points, (label, task_id, "cyan has no chip horizon above yellow")
    bins: dict[int, list[float]] = {}
    for x, y in horizon_points:
        bins.setdefault(int(round(y / 8.0)), []).append(float(x))
    horizon_span = max(max(xs) - min(xs) for xs in bins.values() if xs)
    assert horizon_span >= 0.20 * image.shape[1], (
        label,
        task_id,
        "cyan horizon is not horizontally structural",
        horizon_span,
    )
    cyan_ys = [point[1] for contour in result.cyan_contours for point in contour]
    assert max(cyan_ys) >= yellow_bottom - 8.0, (
        label,
        task_id,
        "cyan does not contain the laser",
    )


def validate_case(
    label: str,
    revision: Path,
    task_id: str,
    *,
    use_review_geometry: bool = True,
) -> str:
    image = cv2.imread(str(revision / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise AssertionError(f"unreadable replay image: {revision}")
    result = rb_vision.detect_lab_target(image, task_id)
    assert result.status in {"OK", "OK_AMBIGUOUS"}, (label, task_id, result.status)
    assert result.yellow is not None, (label, task_id, "missing yellow")
    left, top, right, bottom = result.yellow.bounds
    if use_review_geometry:
        expected_top, expected_bottom, expected_right = reviewed_side_bounds(
            revision / "review.json"
        )
        assert abs(top - expected_top) <= 16.0, (
            label,
            task_id,
            "top",
            top,
            expected_top,
        )
        assert abs(bottom - expected_bottom) <= 16.0, (
            label,
            task_id,
            "bottom",
            bottom,
            expected_bottom,
        )
        assert abs(right - expected_right) <= 20.0, (
            label,
            task_id,
            "right",
            right,
            expected_right,
        )
    else:
        expected_top, expected_bottom, expected_right = top, bottom, right
    cyan_ys = [point[1] for contour in result.cyan_contours for point in contour]
    assert cyan_ys, (label, task_id, "missing cyan")
    expected_height = float(
        rb_vision.load_lab_step_profiles()[task_id]["expected_height_px"]
    )
    assert min(cyan_ys) < top - expected_height, (label, task_id, "cyan lost chip")
    assert max(cyan_ys) >= bottom - 8.0, (label, task_id, "cyan lost laser")
    if task_id in INTERMEDIATE_TASKS:
        assert_intermediate_semantics(label, task_id, result, image)
    return (
        f"{label:8} {task_id} {result.status:13} "
        f"yellow=({left:.0f},{top:.0f})-({right:.0f},{bottom:.0f}) "
        f"delta=({top - expected_top:+.1f},{bottom - expected_bottom:+.1f},"
        f"{right - expected_right:+.1f})"
    )


def intermediate_cases() -> tuple[tuple[str, str, Path], ...]:
    cases: list[tuple[str, str, Path]] = []
    for chip_dir in sorted(AUTHORITY_ROOT.glob("chip_*")):
        run_dirs = tuple((chip_dir / "cleanroom_run_evidence").iterdir())
        assert len(run_dirs) == 1, (chip_dir, run_dirs)
        captures = run_dirs[0] / "captures"
        cases.extend(
            (
                chip_dir.name,
                task_id,
                captures / task_id[:-1] / "revision_001",
            )
            for task_id in INTERMEDIATE_TASKS
        )
    cases.extend(
        (
            "current",
            task_id,
            CURRENT_RUN / task_id / "revision_001",
        )
        for task_id in INTERMEDIATE_TASKS
    )
    assert len(cases) == 8, cases
    return tuple(cases)


def translated_image(image: np.ndarray, dx: int, dy: int) -> np.ndarray:
    return cv2.warpAffine(
        image,
        np.float32(((1, 0, dx), (0, 1, dy))),
        (image.shape[1], image.shape[0]),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_REFLECT_101,
    )


def assert_translation(
    label: str,
    task_id: str,
    baseline,
    result,
    dx: int,
    dy: int,
) -> None:
    assert result.status == "OK" and result.yellow is not None, (
        label,
        task_id,
        dx,
        dy,
        result.status,
    )
    profile = rb_vision.load_lab_step_profiles()[task_id]
    tolerance = max(8.0, float(profile["observed_height_spread_px"]) + 8.0)
    baseline_bounds = baseline.yellow.bounds
    actual = result.yellow.bounds
    expected = (
        baseline_bounds[0] + dx,
        baseline_bounds[1] + dy,
        baseline_bounds[2] + dx,
        baseline_bounds[3] + dy,
    )
    endpoint_tolerance = max(
        tolerance,
        0.15 * (baseline_bounds[2] - baseline_bounds[0]),
    )
    assert abs(actual[1] - expected[1]) <= tolerance, (
        label,
        task_id,
        dx,
        dy,
        "top",
        actual,
        expected,
    )
    assert abs(actual[3] - expected[3]) <= tolerance, (
        label,
        task_id,
        dx,
        dy,
        "bottom",
        actual,
        expected,
    )
    assert abs(actual[2] - expected[2]) <= endpoint_tolerance, (
        label,
        task_id,
        dx,
        dy,
        "right",
        actual,
        expected,
    )
    if baseline_bounds[0] > 0.0 and expected[0] >= 0.0:
        assert abs(actual[0] - expected[0]) <= endpoint_tolerance, (
            label,
            task_id,
            dx,
            dy,
            "left",
            actual,
            expected,
        )


def render_panel(
    image: np.ndarray,
    result,
    *,
    label: str,
    dx: int,
    dy: int,
) -> np.ndarray:
    panel = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    for contour in result.cyan_contours:
        points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
        if len(points) >= 2:
            cv2.polylines(panel, (points,), False, (255, 255, 0), 5, cv2.LINE_AA)
    if result.yellow is not None:
        left, top, right, bottom = result.yellow.bounds
        cv2.rectangle(
            panel,
            (round(left), round(top)),
            (round(right), round(bottom)),
            (0, 230, 255),
            5,
            cv2.LINE_AA,
        )
    panel = cv2.resize(panel, (320, 240), interpolation=cv2.INTER_AREA)
    framed = np.zeros((268, 320, 3), dtype=np.uint8)
    framed[28:] = panel
    cv2.putText(
        framed,
        f"{label}:{result.task_id} {dx:+d},{dy:+d} {result.status}",
        (5, 18),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (90, 235, 90),
        1,
        cv2.LINE_AA,
    )
    return framed


def validate_intermediate_offset_grid(output: Path | None = None) -> None:
    grids: list[np.ndarray] = []
    diagnostics: list[dict[str, object]] = []
    for label, task_id, revision in intermediate_cases():
        image = cv2.imread(str(revision / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
        assert image is not None, revision
        baseline = rb_vision.detect_lab_target(image, task_id)
        assert_intermediate_semantics(label, task_id, baseline, image)
        panel_rows: list[np.ndarray] = []
        for dy in OFFSETS:
            panels: list[np.ndarray] = []
            for dx in OFFSETS:
                moved = image if (dx, dy) == (0, 0) else translated_image(image, dx, dy)
                result = (
                    baseline
                    if (dx, dy) == (0, 0)
                    else rb_vision.detect_lab_target(moved, task_id)
                )
                assert_intermediate_semantics(label, task_id, result, moved)
                assert_translation(label, task_id, baseline, result, dx, dy)
                diagnostics.append(
                    {
                        "label": label,
                        "task_id": task_id,
                        "dx": dx,
                        "dy": dy,
                        "status": result.status,
                        "confidence": result.confidence,
                        "cyan_support": result.cyan_support,
                        "yellow_bounds": list(result.yellow.bounds),
                    }
                )
                if output is not None:
                    panels.append(
                        render_panel(
                            moved,
                            result,
                            label=label,
                            dx=dx,
                            dy=dy,
                        )
                    )
            if output is not None:
                panel_rows.append(np.hstack(panels))
        if output is not None:
            grids.append(np.vstack(panel_rows))
    assert len(diagnostics) == 72, len(diagnostics)
    assert all(row["status"] == "OK" for row in diagnostics)
    if output is not None:
        output.mkdir(parents=True, exist_ok=False)
        blank = np.zeros_like(grids[0])
        padded = [*grids, *[blank] * (8 - len(grids))]
        sheet = np.vstack(
            [
                np.hstack(padded[index : index + 2])
                for index in range(0, len(padded), 2)
            ]
        )
        assert cv2.imwrite(str(output / "intermediate_side_3x3_contact_sheet.png"), sheet)
        (output / "diagnostics.json").write_text(
            json.dumps(
                {
                    "case_count": 8,
                    "offsets_per_case": 9,
                    "panel_count": 72,
                    "status_counts": {"OK": 72},
                    "invalid_review_geometry_excluded": [
                        "20260827T140900_laser_working:3.1.1R"
                    ],
                    "cases": diagnostics,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def main(output: Path | None = None) -> int:
    rb_vision.LAB_STEP_PROFILES.clear()
    rows: list[str] = []
    old_case_count = 0
    for revision in AUTHORITY_ROOT.glob(
        "chip_*/cleanroom_run_evidence/*/captures/*/revision_001"
    ):
        legacy_capture = revision.parent.name
        task_id = TASK_BY_LEGACY_CAPTURE.get(legacy_capture)
        if task_id is None:
            continue
        match = re.search(r"(chip_[123])", str(revision))
        label = "authority" if match is None else match.group(1)
        rows.append(validate_case(label, revision, task_id))
        old_case_count += 1
    assert old_case_count == 12, f"expected 12 authority cases, found {old_case_count}"

    for task_id in AFFECTED_TASKS:
        rows.append(
            validate_case(
                "current",
                CURRENT_RUN / task_id / "revision_001",
                task_id,
                use_review_geometry=("current", task_id)
                not in INVALID_REVIEW_GEOMETRY,
            )
        )

    # The current coarse frames visibly contain the white chip and U-shaped
    # trench horizon.  A mirror-edge-only cyan band must not satisfy this test.
    reviewed_surface_y = {"2.1.2R": 880.0, "6.1.2R": 895.0}
    for task_id, surface_y in reviewed_surface_y.items():
        image = cv2.imread(
            str(CURRENT_RUN / task_id / "revision_001/raw_image.bmp"),
            cv2.IMREAD_GRAYSCALE,
        )
        result = rb_vision.detect_lab_target(image, task_id)
        expected_height = float(
            rb_vision.load_lab_step_profiles()[task_id]["expected_height_px"]
        )
        bounds = []
        for contour in result.cyan_contours:
            xs = [point[0] for point in contour]
            ys = [point[1] for point in contour]
            bounds.append((min(xs), min(ys), max(xs), max(ys)))
        chip_regions = [
            bound
            for bound in bounds
            if bound[1] <= surface_y + 28.0
            and bound[3] >= surface_y - 28.0
        ]
        assert chip_regions and (
            max(bound[2] for bound in chip_regions)
            - min(bound[0] for bound in chip_regions)
            >= 0.50 * image.shape[1]
        ), (task_id, "cyan lost the trench-bearing chip trace", chip_regions)
        assert all(
            bound[3] - bound[1] <= 4.5 * expected_height for bound in chip_regions
        ), (task_id, "cyan incorrectly filled the floor between chip and mirror", chip_regions)
        surface_xs = [
            point[0]
            for contour in result.cyan_contours
            for point in contour
            if abs(point[1] - surface_y) <= 28.0
        ]
        assert surface_xs and max(surface_xs) - min(surface_xs) >= 0.50 * image.shape[1], (
            task_id,
            "cyan did not follow the reviewed U-shaped trench horizon",
            chip_regions,
        )

    fine_case_count = 0
    for chip_dir in sorted(AUTHORITY_ROOT.glob("chip_*")):
        run_dirs = tuple((chip_dir / "cleanroom_run_evidence").iterdir())
        assert len(run_dirs) == 1, (chip_dir, run_dirs)
        captures = run_dirs[0] / "captures"
        for task_id in ("3.1.2R", "7.1.2R"):
            revision = captures / task_id[:-1] / "revision_001"
            image = cv2.imread(str(revision / "raw_image.bmp"), cv2.IMREAD_GRAYSCALE)
            assert image is not None, (chip_dir.name, task_id, revision)
            result = rb_vision.detect_lab_target(image, task_id)
            assert result.status == "OK" and result.yellow is not None, (
                chip_dir.name,
                task_id,
                result.status,
            )
            expected_top, expected_bottom, expected_right = reviewed_side_bounds(
                revision / "review.json"
            )
            _left, top, right, bottom = result.yellow.bounds
            assert abs(top - expected_top) <= 24.0, (
                chip_dir.name,
                task_id,
                "top",
                top,
                expected_top,
            )
            assert abs(bottom - expected_bottom) <= 24.0, (
                chip_dir.name,
                task_id,
                "bottom",
                bottom,
                expected_bottom,
            )
            assert abs(right - expected_right) <= 24.0, (
                chip_dir.name,
                task_id,
                "right",
                right,
                expected_right,
            )
            fine_case_count += 1
    assert fine_case_count == 6, fine_case_count

    # These were the two incorrect trench-level strips in the current run.
    current_coarse = {
        row.split()[1]: row for row in rows if row.startswith("current")
    }
    assert "2.1.2R" in current_coarse and "6.1.2R" in current_coarse
    validate_intermediate_offset_grid(output)
    for row in rows:
        print(row)
    print(
        "Side trench replay passed: 12 authority + 4 current cases, "
        "72 intermediate offset panels, and 6 authority fine-side cases."
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    raise SystemExit(main(args.output))
