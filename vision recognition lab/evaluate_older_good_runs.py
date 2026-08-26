"""Evaluate frozen R/B profile v3 on completed older cleanroom runs.

The source-run and case eligibility rules are resolved before detection.  This
script never tunes a profile and never writes inside run evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
from typing import Any

import cv2
import numpy as np


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUN_ROOT = ROOT / "cleanroom code" / "python_env" / "log" / "cleanroom_run_evidence"
DEFAULT_OUTPUT = (
    ROOT / "vision_lab_output" / "rb_older_good_runs_frozen_v3_2026-08-25_v1"
)
RUN_IDS = (
    "20260813T104310_local_p0200_86329307",
    "20260813T121348_local_p0200_bc591200",
    "20260818T112209_local_p0200_dac6577c",
)
EXPECTED_CAPTURE_IDS = frozenset(
    (
        "2.1.1", "2.1.2", "2.2.1", "3.1.1", "3.1.2",
        "4.1.1", "4.1.2", "4.1.3", "4.1.4",
        "6.1.1", "6.1.2", "6.2.1", "7.1.1", "7.1.2",
        "8.1.1", "8.1.2", "8.1.3", "8.1.4",
    )
)
COLS = 4
ROWS = 4
PAGE_SIZE = COLS * ROWS


def _load_lab():
    name = "_older_good_run_frozen_rb_lab"
    spec = importlib.util.spec_from_file_location(
        name,
        HERE / "vision_recognition_lab.py",
    )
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


def _role_entry(review: dict[str, Any], *roles: str):
    selected = review.get("roles_in_raw_image_pixels") or {}
    for role in roles:
        rows = selected.get(role) or ()
        if rows:
            return rows[0]
    return None


def _line_y(entry: dict[str, Any]) -> float:
    shape = entry["shape"]
    return 0.5 * (float(shape["y1"]) + float(shape["y2"]))


def _rectangle_reference(review: dict[str, Any], view: str):
    if view == "top":
        role_names = (
            "laser_top_long_edge_topview",
            "laser_bottom_long_edge_topview",
            "trench_side_left",
        )
    else:
        role_names = (
            "laser_lasing_edge_sideview",
            "laser_air_edge_sideview",
            "laser_short_edge_sideview",
        )
    first, second, endpoint = (
        _role_entry(review, role_name) for role_name in role_names
    )
    if first is None or second is None or endpoint is None:
        return None, "missing_reviewed_rectangle_role"
    top, bottom = sorted((_line_y(first), _line_y(second)))
    entries = (first, second, endpoint)
    xs = [
        float(entry["shape"][key])
        for entry in entries
        for key in ("x1", "x2")
    ]
    endpoint_x = 0.5 * (
        float(endpoint["shape"]["x1"]) + float(endpoint["shape"]["x2"])
    )
    return (
        {
            "kind": "rectangle",
            "left_px": min(xs),
            "top_px": top,
            "right_px": endpoint_x,
            "bottom_px": bottom,
        },
        "reviewed_roles",
    )


def _ball_reference(review: dict[str, Any], expected_radius: float):
    entry = _role_entry(
        review,
        "ball_1_gross_ball",
        "ball_1_top_ball",
        "ball_1_side_ball",
        "ball_2_gross_ball",
        "ball_2_top_ball",
        "ball_2_side_ball",
    )
    if entry is None:
        return None, "missing_reviewed_ball_role"
    shape = entry["shape"]
    radius = float(shape["radius"])
    reference = {
        "kind": "circle",
        "x_px": float(shape["x"]),
        "y_px": float(shape["y"]),
        "radius_px": radius,
    }
    if not 0.55 * expected_radius <= radius <= 1.45 * expected_radius:
        return reference, "unreliable_reviewed_ball_radius"
    return reference, "reviewed_role"


def _positive_area_overlap(rectangle, circle) -> bool:
    if rectangle is None or circle is None:
        return False
    nearest_x = max(
        rectangle["left_px"],
        min(circle["x_px"], rectangle["right_px"]),
    )
    nearest_y = max(
        rectangle["top_px"],
        min(circle["y_px"], rectangle["bottom_px"]),
    )
    distance_squared = (
        (circle["x_px"] - nearest_x) ** 2
        + (circle["y_px"] - nearest_y) ** 2
    )
    return distance_squared < max(circle["radius_px"] - 0.5, 0.0) ** 2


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


def _validate_run(lab, run_id: str):
    run = RUN_ROOT / run_id
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    latest = manifest.get("latest_by_capture") or {}
    if manifest.get("run_id") != run_id:
        raise ValueError(f"run ID mismatch: {run_id}")
    if set(latest) != EXPECTED_CAPTURE_IDS:
        raise ValueError(f"run {run_id} does not contain the exact 18 captures")
    if not manifest.get("completed_at_utc") or not manifest.get("final_placement"):
        raise ValueError(f"run {run_id} lacks completion/final-placement evidence")
    authority_hashes = set(lab.LAB_RB_DATASET["source_hashes"].values())
    records = {}
    for capture_id, latest_row in latest.items():
        revision = int(latest_row["revision"])
        folder = run / "captures" / capture_id / f"revision_{revision:03d}"
        image_path = folder / "raw_image.bmp"
        review_path = folder / "review.json"
        checkpoint_path = folder / "checkpoint.json"
        if not all(path.is_file() for path in (image_path, review_path, checkpoint_path)):
            raise ValueError(f"run {run_id}:{capture_id} lacks required evidence")
        review = json.loads(review_path.read_text(encoding="utf-8"))
        if review.get("operational_use") is not True:
            raise ValueError(f"run {run_id}:{capture_id} is not operational evidence")
        required_roles = (
            (review.get("capture_contract") or {}).get("required_roles") or ()
        )
        reviewed_roles = review.get("roles_in_raw_image_pixels") or {}
        missing_roles = [role for role in required_roles if not reviewed_roles.get(role)]
        if missing_roles:
            raise ValueError(
                f"run {run_id}:{capture_id} lacks reviewed roles {missing_roles}"
            )
        source_hash = _sha256(image_path)
        expected_hash = str(
            review.get("saved_raw_image_sha256")
            or review.get("raw_image_sha256")
            or ""
        ).lower()
        if expected_hash and source_hash != expected_hash:
            raise ValueError(f"run {run_id}:{capture_id} source hash mismatch")
        if source_hash in authority_hashes:
            raise ValueError(f"run {run_id}:{capture_id} duplicates authority training")
        image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if image is None or image.shape[::-1] != lab.STRUCTURAL_ANCHOR_IMAGE_SIZE_PX:
            raise ValueError(f"run {run_id}:{capture_id} has incompatible image")
        camera_settings = review.get("camera_settings") or {}
        readbacks = camera_settings.get("actual_readbacks") or {}
        records[capture_id] = {
            "run_id": run_id,
            "capture_id": capture_id,
            "revision": revision,
            "folder": folder,
            "image_path": image_path,
            "review": review,
            "sha256": source_hash,
            "intensity_mean": float(np.mean(image)),
            "intensity_stddev": float(np.std(image)),
            "lighting": {
                key: readbacks.get(key, camera_settings.get(key))
                for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
            },
        }
    return manifest, records


def _build_cases(lab, run_records):
    cases = []
    by_source: dict[tuple[str, str], dict[str, Any]] = {}
    for run_id, records in run_records.items():
        for task_id, capture_id, target_kind in lab.LAB_RB_REVIEW_TASKS:
            if target_kind is None:
                continue
            source = records[capture_id]
            profile = lab.LAB_STEP_PROFILES.get(task_id)
            if profile is None:
                reference = None
                reference_status = "missing_step_profile"
            elif target_kind == "rectangle":
                reference, reference_status = _rectangle_reference(
                    source["review"],
                    str(profile["view"]),
                )
            else:
                reference, reference_status = _ball_reference(
                    source["review"],
                    float(profile["expected_radius_px"]),
                )
            case = {
                "case_id": f"{run_id}:{task_id}",
                "run_id": run_id,
                "task_id": task_id,
                "capture_id": capture_id,
                "target_kind": target_kind,
                "source": source,
                "profile": profile,
                "reference": reference,
                "reference_status": reference_status,
                "eligibility": "included",
                "exclusion_reason": None,
            }
            if profile is None:
                case["eligibility"] = "diagnostic_only"
                case["exclusion_reason"] = "KNOWN_MISSING_STEP_PROFILE"
            cases.append(case)
            by_source.setdefault((run_id, capture_id), {})[target_kind] = case

    # Exclude both task variants only when reviewed geometry proves positive
    # area overlap.  Outside contact remains eligible.
    for paired in by_source.values():
        rectangle_case = paired.get("rectangle")
        ball_case = paired.get("ball")
        if (
            rectangle_case is not None
            and ball_case is not None
            and _positive_area_overlap(
                rectangle_case["reference"],
                ball_case["reference"],
            )
        ):
            for case in (rectangle_case, ball_case):
                case["eligibility"] = "diagnostic_only"
                case["exclusion_reason"] = "REVIEWED_POSITIVE_AREA_OVERLAP"
    return cases


def _geometry_evaluation(case, result):
    if result.status != "OK" or result.yellow is None:
        return "fail_status", None
    reference = case["reference"]
    if case["reference_status"] not in {"reviewed_roles", "reviewed_role"}:
        return "visual_review_required", None
    profile = case["profile"]
    if case["target_kind"] == "ball":
        center_error = math.hypot(
            result.yellow.center[0] - reference["x_px"],
            result.yellow.center[1] - reference["y_px"],
        )
        radius_error = abs(result.yellow.radius_px - reference["radius_px"])
        passed = (
            center_error <= max(32.0, 0.30 * reference["radius_px"])
            and radius_error <= max(16.0, 0.25 * reference["radius_px"])
        )
        return (
            "pass" if passed else "fail_geometry",
            {
                "center_error_px": center_error,
                "radius_error_px": radius_error,
            },
        )
    bounds = result.yellow.bounds
    top_error = abs(bounds[1] - reference["top_px"])
    bottom_error = abs(bounds[3] - reference["bottom_px"])
    endpoint_error = abs(bounds[2] - reference["right_px"])
    tolerance = max(
        16.0,
        2.0 * (float(profile["observed_height_spread_px"]) + 8.0),
    )
    endpoint_tolerance = max(32.0, tolerance)
    passed = (
        max(top_error, bottom_error) <= tolerance
        and endpoint_error <= endpoint_tolerance
    )
    return (
        "pass" if passed else "fail_geometry",
        {
            "top_error_px": top_error,
            "bottom_error_px": bottom_error,
            "endpoint_error_px": endpoint_error,
            "vertical_tolerance_px": tolerance,
            "endpoint_tolerance_px": endpoint_tolerance,
        },
    )


def _panel(image, case, result, evaluation):
    shown = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    for contour in result.cyan_contours:
        points = np.rint(np.asarray(contour, dtype=float)).astype(np.int32)
        if len(points) >= 2:
            cv2.polylines(shown, (points,), True, (255, 255, 0), 3, cv2.LINE_AA)
    if result.yellow is not None and result.yellow.kind == "rectangle":
        left, top, right, bottom = result.yellow.bounds
        cv2.rectangle(
            shown,
            (round(left), round(top)),
            (round(right), round(bottom)),
            (0, 230, 255),
            4,
            cv2.LINE_AA,
        )
    elif result.yellow is not None:
        cv2.circle(
            shown,
            tuple(round(value) for value in result.yellow.center),
            round(result.yellow.radius_px),
            (0, 230, 255),
            4,
            cv2.LINE_AA,
        )
    reference = case["reference"]
    if reference and reference["kind"] == "rectangle":
        cv2.rectangle(
            shown,
            (
                round(reference["left_px"]),
                round(reference["top_px"]),
            ),
            (
                round(reference["right_px"]),
                round(reference["bottom_px"]),
            ),
            (255, 80, 255),
            2,
            cv2.LINE_AA,
        )
    elif reference and reference["kind"] == "circle":
        cv2.circle(
            shown,
            (round(reference["x_px"]), round(reference["y_px"])),
            round(reference["radius_px"]),
            (255, 80, 255),
            2,
            cv2.LINE_AA,
        )
    shown = cv2.resize(shown, (360, 270), interpolation=cv2.INTER_AREA)
    panel = np.zeros((314, 360, 3), dtype=np.uint8)
    panel[44:] = shown
    color = (
        (80, 235, 80)
        if evaluation == "pass"
        else (
            (80, 190, 255)
            if evaluation in {"visual_review_required", "diagnostic_only"}
            else (80, 80, 255)
        )
    )
    run_number = RUN_IDS.index(case["run_id"]) + 1
    cv2.putText(
        panel,
        f"run{run_number} {case['task_id']} {result.status} c={result.confidence:.2f}",
        (5, 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        color,
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        panel,
        f"{evaluation} | ref={case['reference_status']}",
        (5, 35),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.40,
        color,
        1,
        cv2.LINE_AA,
    )
    return panel


def _write_pages(panels, directory: Path, prefix: str):
    directory.mkdir(parents=True, exist_ok=True)
    if not panels:
        blank = np.zeros((314, 360, 3), dtype=np.uint8)
        cv2.putText(
            blank,
            "No panels",
            (120, 160),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (80, 235, 80),
            1,
            cv2.LINE_AA,
        )
        panels = [blank]
    blank = np.zeros_like(panels[0])
    paths = []
    for page_number, start in enumerate(range(0, len(panels), PAGE_SIZE), 1):
        page = panels[start : start + PAGE_SIZE]
        page = [*page, *[blank] * (PAGE_SIZE - len(page))]
        sheet = np.vstack(
            [
                np.hstack(page[index : index + COLS])
                for index in range(0, PAGE_SIZE, COLS)
            ]
        )
        path = directory / f"{prefix}_{page_number:03d}.png"
        if not cv2.imwrite(str(path), sheet):
            raise OSError(f"cannot write {path}")
        paths.append(str(path.resolve()))
    return paths


def evaluate(output: Path):
    if output.exists():
        raise FileExistsError(f"refusing to overwrite {output}")
    output.mkdir(parents=True)
    manifests = {}
    run_records = {}
    for run_id in RUN_IDS:
        manifest, records = _validate_run(LAB, run_id)
        manifests[run_id] = manifest
        run_records[run_id] = records
    cases = _build_cases(LAB, run_records)
    source_hashes_before = {
        f"{run_id}:{capture_id}": row["sha256"]
        for run_id, records in run_records.items()
        for capture_id, row in records.items()
    }

    rows = []
    panels = []
    for case in cases:
        source = case["source"]
        image = cv2.imread(str(source["image_path"]), cv2.IMREAD_GRAYSCALE)
        result = LAB.detect_lab_target(image, case["task_id"])
        if case["eligibility"] != "included":
            evaluation = "diagnostic_only"
            error = None
        else:
            evaluation, error = _geometry_evaluation(case, result)
        panel = _panel(image, case, result, evaluation)
        panels.append((case, result, evaluation, panel))
        rows.append(
            {
                "case_id": case["case_id"],
                "run_id": case["run_id"],
                "task_id": case["task_id"],
                "capture_id": case["capture_id"],
                "target_kind": case["target_kind"],
                "source_revision": source["revision"],
                "source_sha256": source["sha256"],
                "source_image": str(source["image_path"].resolve()),
                "source_intensity_mean": source["intensity_mean"],
                "source_intensity_stddev": source["intensity_stddev"],
                "lighting": source["lighting"],
                "eligibility": case["eligibility"],
                "exclusion_reason": case["exclusion_reason"],
                "reference": case["reference"],
                "reference_status": case["reference_status"],
                "status": result.status,
                "evaluation": evaluation,
                "geometry_error": error,
                "confidence": result.confidence,
                "cyan_support": result.cyan_support,
                "selected_component_area_rank": result.selected_component_area_rank,
                "yellow": _yellow_dict(result.yellow),
                "elapsed_ms": result.elapsed_ms,
                "profile_version": result.profile_version,
            }
        )

    source_hashes_after = {
        f"{run_id}:{capture_id}": _sha256(row["image_path"])
        for run_id, records in run_records.items()
        for capture_id, row in records.items()
    }
    if source_hashes_before != source_hashes_after:
        raise ValueError("older run evidence changed during evaluation")

    page_index = {
        "all": _write_pages(
            [row[3] for row in panels],
            output / "all",
            "all",
        ),
        "failed": _write_pages(
            [
                row[3]
                for row in panels
                if row[2] in {"fail_status", "fail_geometry"}
            ],
            output / "failed",
            "failed",
        ),
        "lowest_confidence": _write_pages(
            [
                row[3]
                for row in sorted(
                    (
                        row
                        for row in panels
                        if row[0]["eligibility"] == "included"
                    ),
                    key=lambda row: (row[1].confidence, row[0]["case_id"]),
                )[:24]
            ],
            output / "lowest_confidence",
            "lowest_confidence",
        ),
        "visual_review_required": _write_pages(
            [row[3] for row in panels if row[2] == "visual_review_required"],
            output / "visual_review_required",
            "visual_review_required",
        ),
        "diagnostic_only": _write_pages(
            [row[3] for row in panels if row[2] == "diagnostic_only"],
            output / "diagnostic_only",
            "diagnostic_only",
        ),
        "non_largest_component": _write_pages(
            [
                row[3]
                for row in panels
                if row[1].selected_component_area_rank is not None
                and row[1].selected_component_area_rank > 1
            ],
            output / "non_largest_component",
            "non_largest_component",
        ),
    }
    included = [row for row in rows if row["eligibility"] == "included"]
    summary = {
        "evaluation_policy": "frozen_profile_v3_no_tuning",
        "selected_run_ids": list(RUN_IDS),
        "run_selection_evidence": {
            run_id: {
                "completed_at_utc": manifests[run_id]["completed_at_utc"],
                "has_final_placement": bool(manifests[run_id]["final_placement"]),
                "capture_count": len(run_records[run_id]),
                "all_operational": True,
                "all_required_roles_present": True,
                "all_checkpoints_present": True,
                "authority_image_duplicates": 0,
            }
            for run_id in RUN_IDS
        },
        "excluded_run": {
            "run_id": "20260804T091750Z_a044597ce26e4bc0af0a41a7f2a164b4",
            "reason": "incomplete older 12-capture scheme without checkpoints or completion evidence",
        },
        "total_task_cases": len(rows),
        "included_task_cases": len(included),
        "diagnostic_only_cases": sum(
            row["eligibility"] != "included" for row in rows
        ),
        "status_ok": sum(row["status"] == "OK" for row in included),
        "status_failures": [
            row["case_id"] for row in included if row["status"] != "OK"
        ],
        "automatic_geometry_pass": sum(
            row["evaluation"] == "pass" for row in included
        ),
        "automatic_geometry_failures": [
            row["case_id"]
            for row in included
            if row["evaluation"] in {"fail_status", "fail_geometry"}
        ],
        "visual_review_required": [
            row["case_id"]
            for row in included
            if row["evaluation"] == "visual_review_required"
        ],
        "source_hashes_unchanged": True,
        "pages": page_index,
    }
    (output / "selection_manifest.json").write_text(
        json.dumps(
            {
                "selected_run_ids": list(RUN_IDS),
                "selection_evidence": summary["run_selection_evidence"],
                "excluded_run": summary["excluded_run"],
                "case_eligibility_frozen_before_detection": True,
                "case_eligibility": [
                    {
                        "case_id": case["case_id"],
                        "eligibility": case["eligibility"],
                        "exclusion_reason": case["exclusion_reason"],
                        "reference_status": case["reference_status"],
                    }
                    for case in cases
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (output / "diagnostics.json").write_text(
        json.dumps(rows, indent=2) + "\n",
        encoding="utf-8",
    )
    (output / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    summary = evaluate(args.output.resolve())
    print(json.dumps(summary, indent=2))
    return 0


LAB = _load_lab()


if __name__ == "__main__":
    raise SystemExit(main())
