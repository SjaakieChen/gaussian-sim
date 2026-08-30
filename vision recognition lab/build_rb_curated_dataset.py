"""Build the frozen, lab-only R/B authority manifest and shared profiles.

This script reads the immutable Vision Lab authority corpus.  It never writes
inside that corpus: its only outputs are the two JSON files beside this file.
The curation decisions below are deliberately explicit so detector tuning
cannot change which cases are eligible.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
AUTHORITY_ROOT = ROOT / "cleanroom code" / "reference_data" / "vision_lab_authority"
DATASET_PATH = HERE / "rb_curated_dataset_v3.json"
PROFILES_PATH = HERE / "rb_step_profiles_v3.json"
DATASET_VERSION = "authority-rb-2026-08-25-v3"
PROFILE_VERSION = "rb-authority-2026-08-25-v3"

CHIPS = ("chip_1", "chip_2", "chip_3")

# (task id, source capture, target kind, view)
TASKS = (
    ("2.1.1R", "2.1.1", "rectangle", "top"),
    ("2.1.1B", "2.1.1", "ball", "top"),
    ("2.1.2R", "2.1.2", "rectangle", "side"),
    ("2.1.2B", "2.1.2", "ball", "side"),
    ("3.1.1R", "3.1.1", "rectangle", "side"),
    ("3.1.1B", "3.1.1", "ball", "side"),
    ("3.1.2R", "3.1.2", "rectangle", "side"),
    ("3.1.2B", "3.1.2", "ball", "side"),
    ("4.1.1R", "4.1.1", "rectangle", "top"),
    ("4.1.1B", "4.1.1", "ball", "top"),
    ("4.1.2R", "4.1.2", "rectangle", "top"),
    ("4.1.2B", "4.1.2", "ball", "top"),
    ("4.1.3R", "4.1.3", "rectangle", "top"),
    ("4.1.4B", "4.1.4", "ball", "top"),
    ("6.1.1R", "6.1.1", "rectangle", "top"),
    ("6.1.1B", "6.1.1", "ball", "top"),
    ("6.1.2R", "6.1.2", "rectangle", "side"),
    ("6.1.2B", "6.1.2", "ball", "side"),
    ("7.1.1R", "7.1.1", "rectangle", "side"),
    ("7.1.1B", "7.1.1", "ball", "side"),
    ("7.1.2R", "7.1.2", "rectangle", "side"),
    ("7.1.2B", "7.1.2", "ball", "side"),
    ("8.1.1R", "8.1.1", "rectangle", "top"),
    ("8.1.1B", "8.1.1", "ball", "top"),
    ("8.1.2R", "8.1.2", "rectangle", "top"),
    ("8.1.2B", "8.1.2", "ball", "top"),
    ("8.1.3R", "8.1.3", "rectangle", "top"),
    ("8.1.4B", "8.1.4", "ball", "top"),
)

# Positive-area overlap is frozen independently of detector success.  Both
# variants of a split capture are excluded.  Fine-R captures only have R tasks.
OVERLAP_CAPTURES = {
    # The reviewed circle crosses the reviewed rectangle band by about three
    # pixels and reaches its reviewed top-edge span.  It is a curation
    # correction requested after visual review, not a detector-driven removal.
    ("chip_2", "2.1.1"),
    ("chip_1", "4.1.3"),
    ("chip_2", "4.1.3"),
    ("chip_3", "4.1.3"),
    ("chip_2", "8.1.1"),
    ("chip_2", "8.1.2"),
}

# Bad historical circles retain their reviewed center but replace a tiny
# highlight radius with the visible ball radius.  These are lab annotations,
# never edits to the source review.
CORRECTED_RADII = {
    ("chip_2", "3.1.1"): 96.0,
    ("chip_1", "7.1.1"): 100.0,
    ("chip_2", "7.1.1"): 100.0,
    ("chip_1", "7.1.2"): 300.0,
    ("chip_3", "7.1.2"): 300.0,
}

# The old workflow omitted Ball-1 roles in these top captures.  Centers and
# radii were established from the visible full silhouette (distance-transform
# peak followed by boundary review) and live only in this curation overlay.
MISSING_BALL_GEOMETRY = {
    ("chip_1", "4.1.1"): (1344.0, 552.0, 60.0),
    ("chip_2", "4.1.1"): (1304.0, 72.0, 61.0),
    ("chip_3", "4.1.1"): (1372.0, 508.0, 60.0),
    ("chip_1", "4.1.2"): (1284.0, 868.0, 108.0),
    ("chip_2", "4.1.2"): (1266.0, 918.0, 108.0),
    ("chip_3", "4.1.2"): (1270.0, 900.0, 108.0),
}

RECTANGLE_THRESHOLD_SIGMA = {
    # Shared across all chips.  These two views have consistently different
    # contrast regimes; the value is relative to that image's own intensity
    # standard deviation, not an absolute threshold.
    "8.1.1R": 0.40,
    "8.1.3R": -0.75,
}

BALL_RADIUS_TOLERANCE_FRACTION = {
    # Coarse side balls are partly clipped by the view and show a strong inner
    # rim; allow that calibrated visible-boundary ambiguity explicitly.
    "2.1.2B": 0.35,
    "6.1.2B": 0.35,
}

BALL_HOUGH_STEPS = {"6.1.1B", "8.1.1B"}

# The refined Ball 2 side image has a low-contrast outer boundary.  This is a
# Hough sensitivity setting only: it changes neither the full-frame search nor
# the location-free appearance ranking used after candidate generation.
BALL_HOUGH_ACCUMULATOR_THRESHOLDS = {"7.1.2B": [20.0, 16.0]}

BALL_PROFILE_VERSIONS = {
    "7.1.2B": "rb-side-ball-sensitive-candidates-2026-08-28-v1",
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_lab():
    name = "_rb_dataset_build_lab"
    spec = importlib.util.spec_from_file_location(name, HERE / "vision_recognition_lab.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load standalone Vision Lab")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _role_entry(review: dict[str, Any], *roles: str) -> dict[str, Any] | None:
    selected = review.get("roles_in_raw_image_pixels") or {}
    for role in roles:
        rows = selected.get(role) or ()
        if rows:
            return rows[0]
    return None


def _line_y(entry: dict[str, Any]) -> float:
    shape = entry["shape"]
    return (float(shape["y1"]) + float(shape["y2"])) / 2.0


def _rectangle_geometry(review: dict[str, Any], view: str) -> dict[str, Any] | None:
    if view == "top":
        first = _role_entry(review, "laser_top_long_edge_topview")
        second = _role_entry(review, "laser_bottom_long_edge_topview")
        short = _role_entry(review, "trench_side_left")
        first_role = "laser_top_long_edge_topview"
        second_role = "laser_bottom_long_edge_topview"
        short_role = "trench_side_left"
    else:
        first = _role_entry(review, "laser_lasing_edge_sideview")
        second = _role_entry(review, "laser_air_edge_sideview")
        short = _role_entry(review, "laser_short_edge_sideview")
        first_role = "laser_lasing_edge_sideview"
        second_role = "laser_air_edge_sideview"
        short_role = "laser_short_edge_sideview"
    if first is None or second is None:
        return None
    top, bottom = sorted((_line_y(first), _line_y(second)))
    geometry: dict[str, Any] = {
        "kind": "reviewed_rectangle_band",
        "top_y_px": top,
        "bottom_y_px": bottom,
        "height_px": bottom - top,
        "boundary_roles": [first_role, second_role],
        "horizontal_extent_policy": "complete_connected_cyan_edge_continuum",
    }
    if short is not None:
        shape = short["shape"]
        geometry["reviewed_endpoint_x_px"] = (
            float(shape["x1"]) + float(shape["x2"])
        ) / 2.0
        geometry["endpoint_role"] = short_role
    return geometry


def _ball_geometry(
    chip: str,
    capture_id: str,
    review: dict[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    missing = MISSING_BALL_GEOMETRY.get((chip, capture_id))
    if missing is not None:
        x, y, radius = missing
        return (
            {"kind": "circle", "x_px": x, "y_px": y, "radius_px": radius},
            "lab_overlay_visible_boundary_distance_transform",
        )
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
        return None, "missing"
    shape = entry["shape"]
    radius = CORRECTED_RADII.get((chip, capture_id), float(shape["radius"]))
    source = (
        "lab_overlay_visible_boundary_corrected_radius"
        if (chip, capture_id) in CORRECTED_RADII
        else "authority_confirmed_role"
    )
    return (
        {
            "kind": "circle",
            "x_px": float(shape["x"]),
            "y_px": float(shape["y"]),
            "radius_px": float(radius),
            "authority_radius_px": float(shape["radius"]),
            "role": entry.get("role"),
        },
        source,
    )


def _capture_record(lab: Any, chip: str, capture_id: str):
    capture_path = lab._authority_capture_path(chip, capture_id)
    if capture_path is None:
        raise FileNotFoundError(f"missing authority capture {chip}:{capture_id}")
    review_path = capture_path / "review.json"
    image_path = capture_path / "raw_image.bmp"
    review = json.loads(review_path.read_text(encoding="utf-8"))
    expected_hash = str(review["saved_raw_image_sha256"]).lower()
    actual_hash = _sha256(image_path)
    if actual_hash != expected_hash:
        raise ValueError(f"authority SHA mismatch for {chip}:{capture_id}")
    return capture_path, review, image_path, actual_hash


def _median_and_spread(values: list[float]) -> tuple[float, float]:
    median = float(statistics.median(values))
    return median, max((abs(value - median) for value in values), default=0.0)


def _circle_appearance(image_path: Path, geometry: dict[str, Any]) -> dict[str, float]:
    image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise OSError(f"cannot read {image_path}")
    x = float(geometry["x_px"])
    y = float(geometry["y_px"])
    radius = float(geometry["radius_px"])
    yy, xx = np.ogrid[: image.shape[0], : image.shape[1]]
    distance = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
    interior = image[distance <= 0.62 * radius]
    annulus = image[(distance >= 1.02 * radius) & (distance <= 1.28 * radius)]
    contrast = (
        0.0
        if not len(interior) or not len(annulus)
        else (float(np.mean(annulus)) - float(np.mean(interior))) / 255.0
    )
    visible_angles = 0
    for angle in np.linspace(0.0, 2.0 * np.pi, 180, endpoint=False):
        px = x + radius * math.cos(float(angle))
        py = y + radius * math.sin(float(angle))
        if 0.0 <= px < image.shape[1] and 0.0 <= py < image.shape[0]:
            visible_angles += 1
    return {
        "radial_contrast": contrast,
        "geometric_visible_arc_fraction": visible_angles / 180.0,
    }


def _included_rectangle_expectation(
    logic: Any,
    lab: Any,
    task_cases: list[dict[str, Any]],
    view: str,
) -> dict[str, Any]:
    """Calibrate rectangle geometry only from eligible, non-overlap cases."""

    included = [row for row in task_cases if row["eligibility"] == "included"]
    if not included:
        raise ValueError("rectangle expectation requires an included case")
    heights = [float(row["reference_geometry"]["height_px"]) for row in included]
    expected_height, height_spread = _median_and_spread(heights)
    bridge_gaps: list[float] = []
    widths: list[float] = []
    geometry_provenance: list[str] = []
    if view == "top":
        first_role = "laser_top_long_edge_topview"
        second_role = "laser_bottom_long_edge_topview"
        polarity = "dark"
    else:
        first_role = "laser_lasing_edge_sideview"
        second_role = "laser_air_edge_sideview"
        polarity = "bright"

    for row in included:
        _capture_path, review, image_path, _actual_hash = _capture_record(
            lab,
            str(row["chip"]),
            str(row["source_capture_id"]),
        )
        first = _role_entry(review, first_role)
        second = _role_entry(review, second_role)
        if first is None or second is None:
            continue
        image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise OSError(f"cannot read {image_path}")
        bridge_gaps.append(
            float(
                logic._authority_bridge_gap(
                    image,
                    first["shape"],
                    second["shape"],
                    polarity,
                )
            )
        )
        if view == "side":
            short = _role_entry(review, "laser_short_edge_sideview")
            if short is not None:
                width = logic._authority_side_width(
                    image,
                    first["shape"],
                    second["shape"],
                    short["shape"],
                )
                if width is not None:
                    widths.append(float(width))
        geometry_provenance.append(str(row["case_id"]))

    expected_width = None
    width_spread = 0.0
    if widths:
        expected_width, width_spread = _median_and_spread(widths)
    return {
        "expected_height_px": expected_height,
        "observed_height_spread_px": height_spread,
        "expected_width_px": expected_width,
        "observed_width_spread_px": width_spread,
        "interruption_scale_px": max(bridge_gaps, default=0.0),
        "geometry_provenance": geometry_provenance,
    }


def _ball_context_template(
    logic: Any,
    task_cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """Average normalized, location-free descriptors from eligible images."""

    included = [
        row
        for row in task_cases
        if row["eligibility"] == "included"
        and row["reference_geometry"] is not None
    ]
    descriptors: list[np.ndarray] = []
    provenance: list[str] = []
    for row in included:
        image_path = AUTHORITY_ROOT / str(row["raw_image_relative_path"])
        image = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise OSError(f"cannot read {image_path}")
        geometry = row["reference_geometry"]
        descriptor = np.asarray(
            logic.ball_context_descriptor(
                image,
                (float(geometry["x_px"]), float(geometry["y_px"])),
                float(geometry["radius_px"]),
            ),
            dtype=np.float32,
        )
        descriptors.append(descriptor)
        provenance.append(str(row["case_id"]))
    if not descriptors:
        raise ValueError("ball context requires an included case")
    template = np.mean(np.vstack(descriptors), axis=0)
    template /= float(np.linalg.norm(template)) + 1e-6
    return {
        "kind": "normalized_hog_radial_v1",
        "feature_length": int(template.size),
        "patch_radius_fraction": 1.6,
        "aggregation": "normalized_mean_across_included_authority_cases",
        "vector": [float(value) for value in template],
        "provenance": provenance,
    }


def build() -> tuple[dict[str, Any], dict[str, Any]]:
    lab = _load_lab()
    # The adapter intentionally wildcard-exports only public runtime names.
    # Calibration also needs the core's private authority measurement helpers,
    # so use the active deployable core directly rather than the thin adapter.
    logic = importlib.import_module("cleanroom_rb_vision")
    chip_index = json.loads((AUTHORITY_ROOT / "CHIPS.json").read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    case_by_task: dict[str, list[dict[str, Any]]] = {}
    source_hashes: dict[str, str] = {}

    for task_id, capture_id, target_kind, view in TASKS:
        for chip in CHIPS:
            capture_path, review, image_path, actual_hash = _capture_record(
                lab, chip, capture_id
            )
            rectangle_geometry = _rectangle_geometry(review, view)
            ball_geometry, ball_source = _ball_geometry(chip, capture_id, review)
            overlap = (chip, capture_id) in OVERLAP_CAPTURES
            target_geometry = (
                rectangle_geometry if target_kind == "rectangle" else ball_geometry
            )
            reference_appearance = (
                None
                if ball_geometry is None
                else _circle_appearance(image_path, ball_geometry)
            )
            reviewable = target_geometry is not None
            if overlap:
                eligibility = "excluded"
                reason = "BALL_RECTANGLE_POSITIVE_AREA_OVERLAP"
            elif not reviewable:
                eligibility = "excluded"
                reason = "TARGET_NOT_REVIEWABLE"
            else:
                eligibility = "included"
                reason = None
            relative_image = image_path.relative_to(AUTHORITY_ROOT).as_posix()
            source_hashes[relative_image] = actual_hash
            row = {
                "case_id": f"{chip}:{task_id}",
                "chip": chip,
                "task_id": task_id,
                "source_capture_id": capture_id,
                "target_kind": target_kind,
                "view": view,
                "run_id": review["run_id"],
                "revision": int(review["revision"]),
                "raw_image_relative_path": relative_image,
                "raw_image_sha256": actual_hash,
                "frame_size_px": [
                    int(review["image_dimensions_px"]["image_width_px"]),
                    int(review["image_dimensions_px"]["image_height_px"]),
                ],
                "zoom_um": float(review["camera_settings"]["zoom_um"]),
                "reviewable_target": reviewable,
                "overlap": {
                    "confirmed": True,
                    "positive_area": overlap,
                    "rule": "exclude_both_variants_only_for_positive_area_overlap; outside_contact_allowed",
                    "source": "frozen_lab_visual_curation_2026-08-25",
                    "future_workflow_resolution": (
                        "separate_R_B_autofocus_and_100_um_viewing_clearance"
                        if overlap
                        else None
                    ),
                    "ball_geometry": ball_geometry,
                    "rectangle_geometry": rectangle_geometry,
                },
                "reference_geometry": target_geometry,
                "reference_appearance": (
                    reference_appearance if target_kind == "ball" else None
                ),
                "reference_geometry_source": (
                    "authority_reviewed_roles"
                    if target_kind == "rectangle"
                    else ball_source
                ),
                "eligibility": eligibility,
                "inclusion_exclusion_reason": reason or "FROZEN_REVIEWABLE_NONOVERLAP",
                "profile_version": PROFILE_VERSION,
            }
            cases.append(row)
            case_by_task.setdefault(task_id, []).append(row)

    profiles: dict[str, Any] = {}
    for task_id, capture_id, target_kind, view in TASKS:
        task_cases = case_by_task[task_id]
        included_task_cases = [
            row for row in task_cases if row["eligibility"] == "included"
        ]
        # A task containing only overlap-defective captures is kept in the
        # frozen diagnostic dataset but cannot calibrate a deployable profile.
        if not included_task_cases:
            continue
        widths = {row["frame_size_px"][0] for row in task_cases}
        heights = {row["frame_size_px"][1] for row in task_cases}
        zooms = {row["zoom_um"] for row in task_cases}
        if len(widths) != 1 or len(heights) != 1 or len(zooms) != 1:
            raise ValueError(f"profile mismatch across chips for {task_id}")
        profile: dict[str, Any] = {
            "task_id": task_id,
            "source_capture_id": capture_id,
            "target_kind": target_kind,
            "view": view,
            "polarity": (
                "bright" if target_kind == "rectangle" and view == "side" else "dark"
            ),
            "frame_size_px": [next(iter(widths)), next(iter(heights))],
            "zoom_um": next(iter(zooms)),
            "search_prior": {
                "kind": "none",
                "hard_crop": False,
                "rationale": (
                    "No coordinate, quadrant, rightmost, lowest, or chip-specific "
                    "candidate preference. Candidates are ranked by local image "
                    "evidence and configured target geometry only."
                ),
            },
            "provenance": [row["case_id"] for row in included_task_cases],
            "profile_version": BALL_PROFILE_VERSIONS.get(task_id, PROFILE_VERSION),
        }
        if target_kind == "rectangle":
            expectation = _included_rectangle_expectation(
                logic,
                lab,
                task_cases,
                view,
            )
            profile.update(
                {
                    "expected_height_px": expectation["expected_height_px"],
                    "observed_height_spread_px": expectation[
                        "observed_height_spread_px"
                    ],
                    "expected_width_px": expectation["expected_width_px"],
                    "observed_width_spread_px": expectation[
                        "observed_width_spread_px"
                    ],
                    "interruption_scale_px": expectation[
                        "interruption_scale_px"
                    ],
                    "detector_method": "cyan_consecutive_crossing_pairs",
                    "adaptive_threshold_sigma": RECTANGLE_THRESHOLD_SIGMA.get(
                        task_id, 0.0
                    ),
                    "geometry_provenance": expectation["geometry_provenance"],
                }
            )
        else:
            radius_rows = [
                row
                for row in included_task_cases
                if row["reference_geometry"] is not None
            ]
            radii = [float(row["reference_geometry"]["radius_px"]) for row in radius_rows]
            expected_radius, radius_spread = _median_and_spread(radii)
            contrasts = [
                float(row["reference_appearance"]["radial_contrast"])
                for row in radius_rows
            ]
            visible_arcs = [
                float(
                    row["reference_appearance"][
                        "geometric_visible_arc_fraction"
                    ]
                )
                for row in radius_rows
            ]
            expected_contrast, contrast_spread = _median_and_spread(contrasts)
            expected_visible_arc, visible_arc_spread = _median_and_spread(
                visible_arcs
            )
            profile.update(
                {
                    "polarity": "dark" if expected_contrast >= 0.0 else "bright",
                    "expected_radius_px": expected_radius,
                    "observed_radius_spread_px": radius_spread,
                    "interruption_scale_px": max(2.0, expected_radius * 0.08),
                    "detector_method": (
                        "radial_gradient_large"
                        if expected_radius >= 150.0
                        else "adaptive_component_radial_gradient"
                    ),
                    "expected_radial_contrast": expected_contrast,
                    "observed_radial_contrast_spread": contrast_spread,
                    "expected_visible_arc_fraction": expected_visible_arc,
                    "observed_visible_arc_spread": visible_arc_spread,
                    "candidate_order_tiebreak": "appearance_context",
                    "context_descriptor": _ball_context_template(
                        logic,
                        radius_rows,
                    ),
                    "radius_tolerance_fraction": BALL_RADIUS_TOLERANCE_FRACTION.get(
                        task_id, 0.20
                    ),
                    "use_hough_candidates": task_id in BALL_HOUGH_STEPS,
                    "geometry_provenance": [row["case_id"] for row in radius_rows],
                }
            )
            if task_id in BALL_HOUGH_ACCUMULATOR_THRESHOLDS:
                profile["hough_accumulator_thresholds"] = list(
                    BALL_HOUGH_ACCUMULATOR_THRESHOLDS[task_id]
                )
                profile["detector_method"] = "radial_gradient_large_sensitive_v2"
        profiles[task_id] = profile

    dataset = {
        "record_type": "vision_lab_frozen_rb_dataset",
        "schema_version": 1,
        "dataset_version": DATASET_VERSION,
        "supersedes_dataset_version": "authority-rb-2026-08-25-v2",
        "frozen_before_algorithm_tuning": True,
        "curation_revision_reason": (
            "Eligibility is unchanged from v2. Overlap-defective captures remain "
            "excluded before tuning; v3 removes spatial candidate preferences "
            "and calibrates local appearance only from included cases."
        ),
        "authority_root_relative": "cleanroom code/reference_data/vision_lab_authority",
        "authority_index_sha256": _sha256(AUTHORITY_ROOT / "CHIPS.json"),
        "authority_runs": {
            chip: chip_index["chips"][chip]["immutable_run_id"] for chip in CHIPS
        },
        "source_capture_count": len(source_hashes),
        "potential_case_count": len(cases),
        "included_case_count": sum(row["eligibility"] == "included" for row in cases),
        "excluded_case_count": sum(row["eligibility"] == "excluded" for row in cases),
        "source_hashes": source_hashes,
        "curation_overlay": {
            "bad_radius_replacements": len(CORRECTED_RADII),
            "missing_ball_annotations": len(MISSING_BALL_GEOMETRY),
            "overlap_capture_count": len(OVERLAP_CAPTURES),
            "authority_files_modified": False,
        },
        "cases": cases,
    }
    profile_document = {
        "record_type": "vision_lab_rb_step_profiles",
        "schema_version": 1,
        "profile_version": PROFILE_VERSION,
        "chip_specific_overrides_allowed": False,
        "spatial_candidate_priors_allowed": False,
        "calibration_warning": (
            "A changed process, zoom, camera resolution, or chip geometry requires "
            "a newly calibrated profile. Never silently reuse or invent dimensions."
        ),
        "profiles": profiles,
    }
    return dataset, profile_document


def main() -> int:
    dataset, profiles = build()
    DATASET_PATH.write_text(json.dumps(dataset, indent=2) + "\n", encoding="utf-8")
    PROFILES_PATH.write_text(json.dumps(profiles, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {DATASET_PATH.name}: {dataset['included_case_count']} included, "
        f"{dataset['excluded_case_count']} excluded"
    )
    print(f"wrote {PROFILES_PATH.name}: {len(profiles['profiles'])} profiles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
