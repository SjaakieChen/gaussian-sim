"""Cleanroom image lab for current captures, saved ROIs, and recognition tests."""

from __future__ import annotations

from cleanroom.services.paths import python_root

import argparse
from copy import deepcopy
import json
import math
import re
import sys
import tkinter as tk
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Sequence

import cv2
import numpy as np
from skimage.feature import canny
from skimage.transform import hough_circle, hough_circle_peaks, probabilistic_hough_line


try:
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - developer machines do not have TMPython

    class TMPythonStatementJ:  # type: ignore[no-redef]
        """Local fallback so the vision launcher can be tested outside TestMaster."""


CLEANROOM_ROOT = python_root().parent
DEFAULT_STANDARD_POSITION_IMAGE_ROOT = CLEANROOM_ROOT / "reference_data" / "newhead"
DEFAULT_RUN_EVIDENCE_ROOT = python_root() / "log" / "cleanroom_run_evidence"
DEFAULT_ROLE_DEFAULTS_PATH = CLEANROOM_ROOT / "reference_data" / "vision_role_defaults.json"
DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_ROOT = (
    CLEANROOM_ROOT / "reference_data" / "vision_lab_authority"
)
RUN_EVIDENCE_BATCH_PREFIX = "run:"
STRUCTURAL_ANCHOR_AUTHORITY_BATCH_PREFIX = "chip:"
CLEANROOM_REFERENCE_BATCH = "reference"
DEFAULT_STANDARD_BATCH_NAMES = None
IMAGE_EXTENSIONS = frozenset({".bmp", ".gif", ".jpeg", ".jpg", ".png", ".tif", ".tiff"})
LEGACY_POSITION_ID_RE = re.compile(r"^\d{3}$")
SEMANTIC_POSITION_ID_RE = re.compile(r"^\d+\.\d+\.\d+[RB]?$")
IMAGE_POSITION_STEM_RE = re.compile(r"^(?P<id>\d{3}|\d+\.\d+\.\d+[RB]?)(?:[_-].*)?$")
MAX_OVERLAY_ITEMS = 80
DETECTION_HIT_WIDTH_PX = 12.0
ROI_DETECTION_COLORS = (
    "#00d9ff",
    "#ff4fd8",
    "#5be35b",
    "#ffd34d",
    "#ff704d",
    "#4f7cff",
)
DEFAULT_START_POSITION_ID = "2.1.1"
DEFAULT_GEOMETRY_SENSITIVITY = 0.65
MIN_GEOMETRY_SENSITIVITY = 0.05
MAX_GEOMETRY_SENSITIVITY = 1.00
MIN_VACUUM_GAP_ARC_FRACTION = 0.0
MAX_VACUUM_GAP_ARC_FRACTION = 0.40
DEFAULT_VACUUM_GAP_ARC_FRACTION = 0.20
MAX_VIEW_SCALE = 2.0
RECOGNITION_RERUN_DELAY_MS = 250
ROI_REQUIRED_MESSAGE = "Draw at least one ROI before running recognition"
VISION_RECOGNITION_LAB_VERSION = "v4"
VISION_RECOGNITION_LAB_TITLE = f"Cleanroom Vision Recognition Lab {VISION_RECOGNITION_LAB_VERSION}"
FIRST_EDGE_MEDIAN_KERNEL = 5
FIRST_EDGE_RAKE_STEP_PX = 3
FIRST_EDGE_MIN_POINT_FRACTION = 0.60
FIRST_EDGE_MAX_AXIS_DEVIATION_DEG = 5.0
FIRST_EDGE_SPOKE_STEP_DEG = 2
FIRST_EDGE_RADIUS_MIN_FACTOR = 0.90
FIRST_EDGE_RADIUS_MAX_FACTOR = 1.10
FIRST_EDGE_MAX_ROUNDNESS_FRACTION = 0.05
COARSE_TOP_CAPTURE_IDS = frozenset({"2.1.1", "6.1.1"})
SIDE_VIEW_CAPTURE_IDS = frozenset(
    {"2.1.2", "2.2.1", "3.1.1", "3.1.2", "6.1.2", "6.2.1", "7.1.1", "7.1.2"}
)
DIRECT_TOP_VIEW_MAX_Y_FRACTION = 0.65
COARSE_SKIP_ACTION = "vision_lab_skip_coarse_assume_aligned"
CAPTURE_REVIEW_CONTEXT_LABELS = {
    "2.1.1": "BALL 1 - COARSE TOP VIEW",
    "2.1.2": "BALL 1 - COARSE SIDE VIEW AT SAME POSE",
    "2.2.1": "BALL 1 - WIDE SIDE VISUAL CONFIRMATION",
    "3.1.1": "BALL 1 - SIDE VIEW (INTERMEDIATE ZOOM)",
    "3.1.2": "BALL 1 - SIDE VIEW (REFINED GEOMETRY)",
    "4.1.1": "BALL 1 - WIDE TOP FRAMING",
    "4.1.2": "BALL 1 - TOP VIEW (HALF ZOOM)",
    "4.1.3": "BALL 1 - FINE TOP LASER EDGES",
    "4.1.4": "BALL 1 - FINE TOP BALL",
    "6.1.1": "BALL 2 - COARSE TOP VIEW",
    "6.1.2": "BALL 2 - COARSE SIDE VIEW AT SAME POSE",
    "6.2.1": "BALL 2 - WIDE SIDE VISUAL CONFIRMATION",
    "7.1.1": "BALL 2 - SIDE VIEW (INTERMEDIATE ZOOM)",
    "7.1.2": "BALL 2 - SIDE VIEW (REFINED GEOMETRY)",
    "8.1.1": "BALL 2 - WIDE TOP FRAMING",
    "8.1.2": "BALL 2 - TOP VIEW (HALF ZOOM)",
    "8.1.3": "BALL 2 - FINE TOP LASER EDGES",
    "8.1.4": "BALL 2 - FINE TOP BALL",
}
CURRENT_CLEANROOM_CAPTURE_IDS = frozenset(CAPTURE_REVIEW_CONTEXT_LABELS)

SIDE_LINE_OPTIONS = (
    ("laser_lasing_edge_sideview", "Laser lasing edge (SIDE view)"),
    ("laser_air_edge_sideview", "Laser air edge (SIDE view)"),
    ("laser_short_edge_sideview", "Laser short edge (SIDE view)"),
)

TOP_LONG_LINE_OPTIONS = (
    ("laser_top_long_edge_topview", "Laser top long edge (TOP view)"),
    ("laser_bottom_long_edge_topview", "Laser bottom long edge (TOP view)"),
)
COARSE_TOP_LINE_OPTIONS = (
    *TOP_LONG_LINE_OPTIONS,
    ("trench_left_laser_topview", "Trench left (laser) (non-zoomed TOP view)"),
)
FINE_TOP_LINE_OPTIONS = (
    *TOP_LONG_LINE_OPTIONS,
    ("laser_short_edge_topview", "Laser short edge (zoomed TOP view, Machine X zero)"),
)

CAPTURE_FEATURE_ROLE_OPTIONS = {
    "2.1.1": (
        ("ball_1_gross_ball", "Ball 1 circle (COARSE TOP view)"),
        *COARSE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "2.1.2": (
        ("ball_1_side_ball", "Ball 1 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "2.2.1": (("ignore", "Ignore this detection"),),
    "3.1.1": (
        ("ball_1_side_ball", "Ball 1 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "3.1.2": (
        ("ball_1_side_ball", "Ball 1 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "4.1.1": (
        ("ball_1_top_ball", "Ball 1 circle (TOP view)"),
        *COARSE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "4.1.2": (
        ("ball_1_top_ball", "Ball 1 circle (TOP view)"),
        *FINE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "4.1.3": (
        *FINE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "4.1.4": (
        ("ball_1_top_ball", "Ball 1 circle (FINE TOP view)"),
        ("ignore", "Ignore this detection"),
    ),
    "6.1.1": (
        ("ball_2_gross_ball", "Ball 2 circle (COARSE TOP view)"),
        *COARSE_TOP_LINE_OPTIONS,
        ("trench_side_right", "Trench right side (COARSE TOP view)"),
        ("ignore", "Ignore this detection"),
    ),
    "6.1.2": (
        ("ball_2_side_ball", "Ball 2 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "6.2.1": (("ignore", "Ignore this detection"),),
    "7.1.1": (
        ("ball_2_side_ball", "Ball 2 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "7.1.2": (
        ("ball_2_side_ball", "Ball 2 circle (SIDE MIRROR view)"),
        *SIDE_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "8.1.1": (
        ("ball_2_top_ball", "Ball 2 circle (TOP view)"),
        *COARSE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "8.1.2": (
        ("ball_2_top_ball", "Ball 2 circle (TOP view)"),
        *FINE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "8.1.3": (
        *FINE_TOP_LINE_OPTIONS,
        ("ignore", "Ignore this detection"),
    ),
    "8.1.4": (
        ("ball_2_top_ball", "Ball 2 circle (FINE TOP view)"),
        ("ignore", "Ignore this detection"),
    ),
}
# Compatibility inventory used by cleanroom validation. It is derived only
# from the current capture contract and is not used as a generic UI fallback.
FEATURE_ROLE_CHOICES = tuple(
    dict.fromkeys(
        role
        for options in CAPTURE_FEATURE_ROLE_OPTIONS.values()
        for role, _label in options
    )
)


def feature_role_options_for_capture(capture_id: str | None) -> tuple[tuple[str, str], ...]:
    """Return canonical role keys and operator-facing labels for one review capture."""

    capture_key = str(capture_id or "").strip()
    return CAPTURE_FEATURE_ROLE_OPTIONS.get(capture_key, ())


def feature_role_display_label(role: str, capture_id: str | None = None) -> str:
    role_key = str(role or "").strip()
    for option_role, display_label in feature_role_options_for_capture(capture_id):
        if option_role == role_key:
            return display_label
    return role_key


def feature_role_from_display_label(label: str, capture_id: str | None = None) -> str | None:
    value = str(label or "").strip()
    for role, display_label in feature_role_options_for_capture(capture_id):
        if value in {role, display_label}:
            return role
    return None


@dataclass(frozen=True)
class VisionLine:
    x1: float
    y1: float
    x2: float
    y2: float
    score: float
    label: str


@dataclass(frozen=True)
class VisionCircle:
    x: float
    y: float
    radius: float
    score: float
    label: str


@dataclass(frozen=True)
class VisionRecognitionResult:
    algorithm_name: str
    display_name: str
    lines: tuple[VisionLine, ...]
    circles: tuple[VisionCircle, ...]
    message: str


@dataclass(frozen=True)
class VisionRecognitionTreeItem:
    item_id: str
    roi_index: int
    shape_kind: str
    shape: Any
    source: str


@dataclass(frozen=True)
class VisionRecognizer:
    name: str
    display_name: str
    mode: str
    quantile: float


@dataclass(frozen=True)
class VisionROI:
    kind: str
    x1: float
    y1: float
    x2: float
    y2: float
    orientation: str = "right"
    expected_radius_px: float | None = None

    @property
    def normalized(self) -> "VisionROI":
        return VisionROI(
            kind=self.kind,
            x1=min(self.x1, self.x2),
            y1=min(self.y1, self.y2),
            x2=max(self.x1, self.x2),
            y2=max(self.y1, self.y2),
            orientation=self.orientation,
            expected_radius_px=self.expected_radius_px,
        )

    @property
    def width(self) -> float:
        roi = self.normalized
        return roi.x2 - roi.x1

    @property
    def height(self) -> float:
        roi = self.normalized
        return roi.y2 - roi.y1

    @property
    def label(self) -> str:
        roi = self.normalized
        return f"{self.kind} ({roi.x1:.0f},{roi.y1:.0f})-({roi.x2:.0f},{roi.y2:.0f})"


@dataclass(frozen=True)
class StructuralAnchorProfile:
    view: str
    reference_x_px: int
    expected_span_px: int
    y_search_range_px: tuple[int, int] | None
    x_search_radius_px: int
    min_edge_pair_score: float
    min_endpoint_score: float
    expected_width_px: int | None = None


@dataclass(frozen=True)
class StructuralAnchor:
    capture_id: str
    view: str
    x: float
    y: float
    span: float
    edge_pair_score: float
    endpoint_score: float
    area_score: float | None = None
    dark_threshold: float | None = None
    bright_threshold: float | None = None
    silhouette_contours: tuple[tuple[tuple[float, float], ...], ...] = ()
    appendage_bounds: tuple[float, float, float, float] | None = None
    side_overhang_bounds: tuple[float, float, float, float] | None = None

    @property
    def confidence(self) -> float:
        if self.area_score is not None:
            return max(0.0, min(1.0, self.area_score / 0.90))
        profile = STRUCTURAL_ANCHOR_PROFILES[self.capture_id]
        return max(
            0.0,
            min(
                1.0,
                self.edge_pair_score / max(2.0 * profile.min_edge_pair_score, 1e-9),
                self.endpoint_score / max(2.0 * profile.min_endpoint_score, 1e-9),
            ),
        )


@dataclass(frozen=True)
class _TopAppendageMatch:
    bounds: tuple[float, float, float, float]
    score: float


@dataclass(frozen=True)
class AnchoredROIResult:
    anchor: StructuralAnchor
    role_rois: tuple[tuple[str, VisionROI], ...]


@dataclass(frozen=True)
class PredictedROIGuide:
    """Anchor-projected ROI prediction, inactive until the operator runs it."""

    role: str
    label: str
    roi: VisionROI
    label_corner: str


# These are the only image runs used to choose detector bounds, score gates,
# and anchor-relative ROI envelopes. Older reference/default images are not
# part of the v4 anchor contract.
STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS = (
    "20260819T132016_local_p0200_e06aae4c",
    "20260819T145001_local_p0200_ed3e4cb7",
    "20260819T141025_local_p0200_1a6a2ed1",
)
STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS = {
    "chip_1": STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS[0],
    "chip_2": STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS[1],
    "chip_3": STRUCTURAL_ANCHOR_AUTHORITY_RUN_IDS[2],
}
# Newest first by the timestamp embedded in each exact run ID.
STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER = ("chip_2", "chip_3", "chip_1")
DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_CHIP = STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER[0]
STRUCTURAL_ANCHOR_IMAGE_SIZE_PX = (2592, 1944)
TOP_DARK_DOWNSAMPLE = 4
TOP_DARK_ROW_FRACTION = 0.45
TOP_DARK_MIN_CONTRAST = 0.20
TOP_DARK_MIN_SCORE = 0.65
TOP_APPENDAGE_EDGE_THRESHOLD = 0.28
TOP_APPENDAGE_EDGE_FALLBACK_THRESHOLD = 0.18
SIDE_BRIGHT_MIN_SCORE = 0.75


def _structural_anchor_profile(
    view: str,
    reference_x_px: int,
    expected_span_px: int,
    y_search_range_px: tuple[int, int] | None,
    x_search_radius_px: int,
    min_edge_pair_score: float,
    min_endpoint_score: float,
    expected_width_px: int | None = None,
) -> StructuralAnchorProfile:
    return StructuralAnchorProfile(
        view=view,
        reference_x_px=reference_x_px,
        expected_span_px=expected_span_px,
        y_search_range_px=y_search_range_px,
        x_search_radius_px=x_search_radius_px,
        min_edge_pair_score=min_edge_pair_score,
        min_endpoint_score=min_endpoint_score,
        expected_width_px=expected_width_px,
    )


STRUCTURAL_ANCHOR_PROFILES = {
    "2.1.1": _structural_anchor_profile("top", 1418, 122, (80, 900), 150, 7.608, 36.769),
    "4.1.1": _structural_anchor_profile("top", 1418, 123, (80, 900), 150, 8.425, 34.197),
    "4.1.2": _structural_anchor_profile("top", 1416, 227, (850, 1400), 150, 8.561, 34.386),
    "4.1.3": _structural_anchor_profile("top", 1564, 525, (1100, 1750), 150, 7.540, 32.532),
    "4.1.4": _structural_anchor_profile("top", 1564, 525, (1050, 1800), 150, 2.518, 6.278),
    "6.1.1": _structural_anchor_profile("top", 1418, 123, (80, 900), 150, 9.099, 40.169),
    "8.1.1": _structural_anchor_profile("top", 1421, 126, (80, 900), 150, 8.443, 38.654),
    "8.1.2": _structural_anchor_profile("top", 1335, 227, (450, 1050), 150, 7.837, 41.741),
    "8.1.3": _structural_anchor_profile("top", 1402, 525, (250, 900), 150, 7.293, 28.305),
    "8.1.4": _structural_anchor_profile("top", 1402, 525, (250, 950), 150, 2.161, 6.895),
    "2.1.2": _structural_anchor_profile("side", 1428, 36, (1200, 1750), 150, 13.312, 32.730, 485),
    "3.1.1": _structural_anchor_profile("side", 1096, 66, (650, 1050), 150, 15.191, 28.912, 896),
    "3.1.2": _structural_anchor_profile("side", 1016, 182, (450, 850), 150, 8.666, 25.299, 1018),
    "6.1.2": _structural_anchor_profile("side", 1430, 36, (1200, 1750), 150, 13.368, 23.965, 485),
    "7.1.1": _structural_anchor_profile("side", 870, 64, (550, 1100), 150, 13.702, 34.647, 870),
    "7.1.2": _structural_anchor_profile("side", 671, 182, (400, 950), 150, 5.319, 18.476, 674),
}


_AUTHORITY_FEATURE_CACHE: dict[tuple[str, str], np.ndarray] = {}
_AUTHORITY_CAPTURE_PATH_CACHE: dict[tuple[str, str], Path] = {}
_AUTHORITY_REVIEWED_ANCHOR_CACHE: dict[
    tuple[str, str],
    tuple[float, float] | None,
] = {}
_AUTHORITY_ANCHOR_CACHE: dict[
    tuple[str, str],
    tuple[StructuralAnchor, float, float],
] = {}


def _authority_capture_path(chip_name: str, capture_id: str) -> Path | None:
    cache_key = (chip_name, capture_id)
    if cache_key in _AUTHORITY_CAPTURE_PATH_CACHE:
        return _AUTHORITY_CAPTURE_PATH_CACHE[cache_key]
    run_id = STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS.get(chip_name)
    if run_id is None:
        return None
    evidence_root = (
        DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_ROOT
        / chip_name
        / "cleanroom_run_evidence"
    )
    run_directory = next(
        (
            candidate
            for candidate in (
                evidence_root / run_id,
                evidence_root / f"{chip_name}_{run_id}",
            )
            if (candidate / "manifest.json").is_file()
        ),
        None,
    )
    if run_directory is None:
        return None
    manifest_path = run_directory / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("run_id") != run_id:
            return None
        revision = int(manifest["latest_by_capture"][capture_id]["revision"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    capture_path = (
        run_directory
        / "captures"
        / capture_id
        / f"revision_{revision:03d}"
    )
    if not (capture_path / "raw_image.bmp").is_file():
        return None
    _AUTHORITY_CAPTURE_PATH_CACHE[cache_key] = capture_path
    return capture_path


def _authority_registration_feature(image: np.ndarray) -> np.ndarray:
    small = cv2.resize(
        image,
        (
            STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[0] // 8,
            STRUCTURAL_ANCHOR_IMAGE_SIZE_PX[1] // 8,
        ),
        interpolation=cv2.INTER_AREA,
    ).astype(np.float32)
    return small - cv2.GaussianBlur(small, (0, 0), 3.0)


def _authority_translation_prior(
    image: np.ndarray,
    capture_id: str,
    profile: StructuralAnchorProfile,
) -> tuple[str, float, float, float] | None:
    """Register a frame to one exact reviewed authority configuration.

    This is used only when phase correlation is unambiguous. Registration
    moves the calibrated local search window with the image. Once a near-zero
    authority result is cached, pure translations can reuse that reviewed
    geometry through a clipped rigid translation.
    """

    current_feature = _authority_registration_feature(image)
    window = cv2.createHanningWindow(
        (current_feature.shape[1], current_feature.shape[0]),
        cv2.CV_32F,
    )
    matches: list[tuple[float, str, float, float]] = []
    for chip_name in STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER:
        cache_key = (chip_name, capture_id)
        reference_feature = _AUTHORITY_FEATURE_CACHE.get(cache_key)
        if reference_feature is None:
            capture_path = _authority_capture_path(chip_name, capture_id)
            if capture_path is None:
                continue
            reference = cv2.imread(
                str(capture_path / "raw_image.bmp"),
                cv2.IMREAD_GRAYSCALE,
            )
            if reference is None:
                continue
            reference_feature = _authority_registration_feature(reference)
            _AUTHORITY_FEATURE_CACHE[cache_key] = reference_feature
        # phaseCorrelate may reuse its buffers internally, so cached arrays are
        # copied to keep later registrations independent.
        shift, response = cv2.phaseCorrelate(
            reference_feature.copy(),
            current_feature.copy(),
            window.copy(),
        )
        matches.append((float(response), chip_name, shift[0] * 8.0, shift[1] * 8.0))
    if not matches:
        return None
    response, chip_name, dx, dy = max(matches)
    if (
        response < 0.90
        or abs(dx) > profile.x_search_radius_px
        or abs(dy) > profile.x_search_radius_px
    ):
        return None
    return chip_name, dx, dy, response


def _authority_reviewed_anchor(
    chip_name: str,
    capture_id: str,
    view: str,
) -> tuple[float, float] | None:
    source_capture_id = {
        "4.1.4": "4.1.3",
        "8.1.4": "8.1.3",
    }.get(capture_id, capture_id)
    cache_key = (chip_name, source_capture_id)
    if cache_key in _AUTHORITY_REVIEWED_ANCHOR_CACHE:
        return _AUTHORITY_REVIEWED_ANCHOR_CACHE[cache_key]
    capture_path = _authority_capture_path(chip_name, source_capture_id)
    if capture_path is None:
        _AUTHORITY_REVIEWED_ANCHOR_CACHE[cache_key] = None
        return None
    try:
        review = json.loads((capture_path / "review.json").read_text(encoding="utf-8"))
        selected = review["review_session"]["selected_recognition"]
    except (OSError, KeyError, TypeError, json.JSONDecodeError):
        _AUTHORITY_REVIEWED_ANCHOR_CACHE[cache_key] = None
        return None

    if view == "top":
        short_role = (
            "trench_left_laser_topview"
            if source_capture_id in {"2.1.1", "4.1.1", "6.1.1", "8.1.1"}
            else "laser_short_edge_topview"
        )
        roles = (
            "laser_top_long_edge_topview",
            "laser_bottom_long_edge_topview",
            short_role,
        )
    else:
        short_role = ""
        roles = (
            "laser_lasing_edge_sideview",
            "laser_air_edge_sideview",
            "laser_short_edge_sideview",
        )

    def selected_line(role: str) -> tuple[float, float, float, float] | None:
        value = selected.get(role)
        if isinstance(value, list):
            value = value[0] if value else None
        if not isinstance(value, dict) or not isinstance(value.get("shape"), dict):
            return None
        shape = value["shape"]
        try:
            return tuple(float(shape[key]) for key in ("x1", "y1", "x2", "y2"))
        except (KeyError, TypeError, ValueError):
            return None

    lines = tuple(selected_line(role) for role in roles)
    # Authority captures predate the semantic-only coarse role rename. Their
    # reviewed pixels remain valid and may seed the same unchanged ROI geometry.
    if view == "top" and short_role == "trench_left_laser_topview" and lines[2] is None:
        lines = (*lines[:2], selected_line("laser_short_edge_topview"))
    if any(line is None for line in lines):
        _AUTHORITY_REVIEWED_ANCHOR_CACHE[cache_key] = None
        return None

    def intersection(first, second) -> tuple[float, float] | None:
        x1, y1, x2, y2 = first
        x3, y3, x4, y4 = second
        denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(denominator) <= 1e-9:
            return None
        return (
            ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4))
            / denominator,
            ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4))
            / denominator,
        )

    first = intersection(lines[0], lines[2])
    second = intersection(lines[1], lines[2])
    anchor = (
        None
        if first is None or second is None
        else ((first[0] + second[0]) / 2.0, (first[1] + second[1]) / 2.0)
    )
    _AUTHORITY_REVIEWED_ANCHOR_CACHE[cache_key] = anchor
    return anchor


def _translate_structural_anchor(
    anchor: StructuralAnchor,
    dx: float,
    dy: float,
) -> StructuralAnchor:
    width, height = STRUCTURAL_ANCHOR_IMAGE_SIZE_PX

    def translated_bounds(bounds):
        if bounds is None:
            return None
        return (
            max(0.0, min(width - 1.0, bounds[0] + dx)),
            max(0.0, min(height - 1.0, bounds[1] + dy)),
            max(0.0, min(width - 1.0, bounds[2] + dx)),
            max(0.0, min(height - 1.0, bounds[3] + dy)),
        )

    contours = tuple(
        tuple(
            (
                max(0.0, min(width - 1.0, x + dx)),
                max(0.0, min(height - 1.0, y + dy)),
            )
            for x, y in contour
        )
        for contour in anchor.silhouette_contours
    )
    return replace(
        anchor,
        x=anchor.x + dx,
        y=anchor.y + dy,
        silhouette_contours=contours,
        appendage_bounds=translated_bounds(anchor.appendage_bounds),
        side_overhang_bounds=translated_bounds(anchor.side_overhang_bounds),
    )


# Each tuple is (role, kind, x1 offset, y1 offset, x2 offset, y2 offset,
# orientation). Envelopes are unions of the operator-used ROI positions after
# translating each one to its detected structural anchor. No older defaults
# contribute to these values.
STRUCTURAL_ANCHOR_ROI_TEMPLATES = {
    "2.1.1": (
        ("ball_1_gross_ball", "circle", -479, -400, -93, 239, "right"),
        ("laser_top_long_edge_topview", "edges", -523, -99, 106, -10, "down"),
        ("laser_bottom_long_edge_topview", "edges", -524, 17, 80, 90, "up"),
        ("trench_left_laser_topview", "edges", -80, -370, 94, 86, "right"),
    ),
    "4.1.1": (
        ("laser_top_long_edge_topview", "edges", -561, -104, 55, -24, "down"),
        ("laser_bottom_long_edge_topview", "edges", -532, 24, 60, 94, "up"),
        ("trench_left_laser_topview", "edges", -58, -333, 82, 584, "right"),
    ),
    "4.1.2": (
        ("laser_top_long_edge_topview", "edges", -970, -188, 55, -10, "down"),
        ("laser_bottom_long_edge_topview", "edges", -946, 24, 52, 180, "up"),
        ("laser_short_edge_topview", "edges", -94, -616, 26, 256, "right"),
    ),
    "4.1.3": (
        ("laser_top_long_edge_topview", "edges", -1558, -394, 286, -108, "down"),
        ("laser_bottom_long_edge_topview", "edges", -1554, 131, 58, 301, "up"),
        ("laser_short_edge_topview", "edges", -122, -1144, 192, 528, "right"),
    ),
    "4.1.4": (
        ("ball_1_top_ball", "circle", -626, -937, 123, -207, "right"),
    ),
    "6.1.1": (
        ("ball_2_gross_ball", "circle", 256, -142, 575, 590, "right"),
        ("laser_top_long_edge_topview", "edges", -568, -102, 79, -5, "down"),
        ("laser_bottom_long_edge_topview", "edges", -535, 22, 49, 90, "up"),
        ("trench_left_laser_topview", "edges", -84, -437, 80, 293, "right"),
    ),
    "8.1.1": (
        ("ball_2_top_ball", "circle", -223, -46, 83, 245, "right"),
        ("laser_top_long_edge_topview", "edges", -554, -116, 70, -14, "down"),
        ("laser_bottom_long_edge_topview", "edges", -521, 10, 73, 100, "up"),
        ("trench_left_laser_topview", "edges", -54, -390, 70, -34, "right"),
    ),
    "8.1.2": (
        ("ball_2_top_ball", "circle", -357, 5, 118, 429, "right"),
        ("laser_top_long_edge_topview", "edges", -951, -162, 136, -48, "down"),
        ("laser_bottom_long_edge_topview", "edges", -694, 60, 100, 148, "up"),
        ("laser_short_edge_topview", "edges", -81, -736, 81, -58, "right"),
    ),
    "8.1.3": (
        ("laser_top_long_edge_topview", "edges", -1400, -311, 270, -138, "down"),
        ("laser_bottom_long_edge_topview", "edges", -1400, 122, 438, 335, "up"),
        ("laser_short_edge_topview", "edges", -87, -565, 122, 506, "right"),
    ),
    "8.1.4": (
        ("ball_2_top_ball", "circle", -768, -59, 272, 944, "right"),
    ),
    "2.1.2": (
        ("ball_1_side_ball", "circle", -403, 180, -131, 390, "right"),
        ("laser_lasing_edge_sideview", "edges", -495, -48, 24, -4, "down"),
        ("laser_air_edge_sideview", "edges", -388, -2, 22, 48, "up"),
        ("laser_short_edge_sideview", "edges", -25, -46, 37, 53, "left"),
    ),
    "3.1.1": (
        ("ball_1_side_ball", "circle", -48, -215, 345, 178, "right"),
        ("laser_lasing_edge_sideview", "edges", -468, -67, 34, 12, "down"),
        ("laser_air_edge_sideview", "edges", -418, -8, 40, 93, "up"),
        ("laser_short_edge_sideview", "edges", -42, -89, 48, 78, "left"),
    ),
    "3.1.2": (
        ("ball_1_side_ball", "circle", -16, -361, 938, 604, "right"),
        ("laser_lasing_edge_sideview", "edges", -1015, -174, 133, -22, "down"),
        ("laser_air_edge_sideview", "edges", -1003, -6, 105, 176, "up"),
        ("laser_short_edge_sideview", "edges", -161, -182, 51, 168, "left"),
    ),
    "6.1.2": (
        ("ball_2_side_ball", "circle", 251, 69, 551, 310, "right"),
        ("laser_lasing_edge_sideview", "edges", -460, -46, 40, 5, "down"),
        ("laser_air_edge_sideview", "edges", -404, -24, 44, 58, "up"),
        ("laser_short_edge_sideview", "edges", -30, -43, 23, 48, "left"),
    ),
    "7.1.1": (
        ("ball_2_side_ball", "circle", 168, -196, 676, 379, "right"),
        ("laser_lasing_edge_sideview", "edges", -679, -122, 78, -4, "down"),
        ("laser_air_edge_sideview", "edges", -812, -32, 109, 76, "up"),
        ("laser_short_edge_sideview", "edges", -50, -84, 93, 142, "left"),
    ),
    "7.1.2": (
        ("ball_2_side_ball", "circle", 642, -399, 1678, 841, "right"),
        ("laser_lasing_edge_sideview", "edges", -734, -168, 156, -8, "down"),
        ("laser_air_edge_sideview", "edges", -734, -82, 151, 204, "up"),
        ("laser_short_edge_sideview", "edges", -49, -175, 131, 220, "left"),
    ),
}

# These predictions reuse only the reviewed, anchor-relative envelopes above.
# They are drawn separately from both image-derived feature bounds and active
# operator ROIs; displaying one never runs recognition or confirms a role.
STRUCTURAL_ANCHOR_PREDICTED_ROI_GUIDE_SPECS = {
    "laser_top_long_edge_topview": ("RECTANGLE TOP / PREDICTED ROI", "top_left"),
    "laser_bottom_long_edge_topview": (
        "RECTANGLE BOTTOM / PREDICTED ROI",
        "bottom_left",
    ),
    "laser_short_edge_topview": ("LASER SHORT EDGE / PREDICTED ROI", "top_right"),
    "trench_left_laser_topview": ("TRENCH LEFT (LASER) / PREDICTED ROI", "top_right"),
    "trench_side_right": ("TRENCH SIDE / PREDICTED ROI", "top_right"),
    "laser_lasing_edge_sideview": (
        "OVERHANG LASING SIDE / PREDICTED ROI",
        "top_left",
    ),
    "laser_air_edge_sideview": ("OVERHANG AIR SIDE / PREDICTED ROI", "bottom_left"),
    "laser_short_edge_sideview": ("OVERHANG SHORT SIDE / PREDICTED ROI", "bottom_right"),
}


def _anchor_intensity_image(gray_image: np.ndarray) -> np.ndarray | None:
    if gray_image.ndim != 2 or gray_image.shape[::-1] != STRUCTURAL_ANCHOR_IMAGE_SIZE_PX:
        return None
    image = np.asarray(gray_image, dtype=np.float64)
    if image.size == 0 or not np.all(np.isfinite(image)):
        return None
    maximum = float(np.max(image))
    if maximum <= 1.0:
        image = image * 255.0
    return np.clip(image, 0.0, 255.0)


def _top_dark_mask(
    image: np.ndarray,
    profile: StructuralAnchorProfile,
) -> tuple[np.ndarray, float]:
    """Segment genuinely dark top-view material and bridge narrow scratches."""

    scale = TOP_DARK_DOWNSAMPLE
    small = cv2.resize(
        image,
        (image.shape[1] // scale, image.shape[0] // scale),
        interpolation=cv2.INTER_AREA,
    )
    small = cv2.GaussianBlur(small, (5, 5), 0)
    threshold, dark_mask = cv2.threshold(
        small.astype(np.uint8),
        0,
        255,
        cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU,
    )
    span = profile.expected_span_px / scale
    close_width = max(7, int(round(0.25 * span)) | 1)
    dark_mask = cv2.morphologyEx(
        dark_mask,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (close_width, 5)),
    )
    return dark_mask, float(threshold)


def _largest_top_dark_object_mask(
    dark_mask: np.ndarray,
    profile: StructuralAnchorProfile,
    support_bounds: tuple[float, float, float, float] | None = None,
) -> np.ndarray | None:
    """Select the dark object that supports the accepted top rectangle.

    Before a rectangle is available, area is the tie-breaker among components
    near the calibrated x position. Once yellow bounds have been accepted,
    overlap with those bounds takes priority so cyan cannot jump to a larger,
    unrelated trench component.
    """

    scale = TOP_DARK_DOWNSAMPLE
    if profile.y_search_range_px is None:
        y_low, y_high = 0, dark_mask.shape[0]
    else:
        search_margin = math.ceil(profile.x_search_radius_px / scale)
        y_low = max(0, profile.y_search_range_px[0] // scale - search_margin)
        y_high = min(
            dark_mask.shape[0],
            math.ceil(profile.y_search_range_px[1] / scale) + search_margin,
        )
    if y_high <= y_low:
        return None

    component_count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        dark_mask[y_low:y_high],
        connectivity=8,
    )
    reference_x = profile.reference_x_px / scale
    search_radius = profile.x_search_radius_px / scale
    candidates: list[tuple[int, int, int]] = []
    for label in range(1, component_count):
        left = int(statistics[label, cv2.CC_STAT_LEFT])
        width = int(statistics[label, cv2.CC_STAT_WIDTH])
        right = left + width
        distance = 0.0 if left <= reference_x <= right else min(
            abs(reference_x - left),
            abs(reference_x - right),
        )
        if distance <= search_radius:
            overlap = 0
            if support_bounds is not None:
                support_left = max(0, int(math.floor(support_bounds[0] / scale)))
                support_top = max(y_low, int(math.floor(support_bounds[1] / scale)))
                support_right = min(
                    dark_mask.shape[1],
                    int(math.ceil(support_bounds[2] / scale)) + 1,
                )
                support_bottom = min(
                    y_high,
                    int(math.ceil(support_bounds[3] / scale)) + 1,
                )
                if support_right > support_left and support_bottom > support_top:
                    overlap = int(
                        np.count_nonzero(
                            labels[
                                support_top - y_low : support_bottom - y_low,
                                support_left:support_right,
                            ]
                            == label
                        )
                    )
            candidates.append(
                (overlap, int(statistics[label, cv2.CC_STAT_AREA]), label)
            )
    if not candidates:
        return None

    if support_bounds is not None:
        supported = [candidate for candidate in candidates if candidate[0] > 0]
        if not supported:
            return None
        _overlap, _area, selected_label = max(supported)
    else:
        _overlap, _area, selected_label = max(candidates, key=lambda row: row[1])
    selected = np.zeros_like(dark_mask)
    selected[y_low:y_high][labels == selected_label] = 255
    return selected


def _top_dark_run_candidates(
    row_darkness: np.ndarray,
    y_low: int,
    y_high: int,
    expected_span: float,
) -> tuple[tuple[float, int, int], ...]:
    """Return scored dense horizontal runs, rejecting large unrelated shadows."""

    active = (row_darkness[y_low:y_high] >= TOP_DARK_ROW_FRACTION).astype(np.uint8)
    gap_size = max(3, int(round(0.08 * expected_span)) | 1)
    active = cv2.morphologyEx(
        active[:, np.newaxis],
        cv2.MORPH_CLOSE,
        np.ones((gap_size, 1), dtype=np.uint8),
    )[:, 0]

    candidates: list[tuple[float, int, int]] = []
    start: int | None = None
    for index, is_active in enumerate(np.append(active, 0)):
        if is_active and start is None:
            start = index
        if is_active or start is None:
            continue
        top = y_low + start
        bottom = y_low + index
        run_span = bottom - top
        span_ratio = run_span / max(expected_span, 1.0)
        start = None
        if not 0.42 <= span_ratio <= 1.70:
            continue

        outside_depth = max(2, int(round(0.25 * expected_span)))
        inside_darkness = float(np.mean(row_darkness[top:bottom]))
        above = row_darkness[max(0, top - outside_depth) : top]
        below = row_darkness[bottom : min(len(row_darkness), bottom + outside_depth)]
        above_darkness = float(np.mean(above)) if above.size else inside_darkness
        below_darkness = float(np.mean(below)) if below.size else inside_darkness
        contrast = max(0.0, inside_darkness - 0.5 * (above_darkness + below_darkness))
        if contrast < TOP_DARK_MIN_CONTRAST:
            continue
        height_score = math.exp(-abs(math.log(max(span_ratio, 1e-9))))
        score = 0.45 * inside_darkness + 0.35 * height_score + 0.20 * contrast
        candidates.append((float(score), top, bottom))
    return tuple(candidates)


def _detect_top_dark_rectangle(
    image: np.ndarray,
    profile: StructuralAnchorProfile,
) -> tuple[float, float, float, float, float, float] | None:
    """Find the dense horizontal part of the real dark top-view silhouette."""

    dark_mask, threshold = _top_dark_mask(image, profile)
    object_mask = _largest_top_dark_object_mask(dark_mask, profile)
    if object_mask is None:
        return None
    scale = TOP_DARK_DOWNSAMPLE
    span = profile.expected_span_px / scale
    reference_x = profile.reference_x_px / scale
    left_reach = max(100.0, 2.20 * span)
    gap = max(2.0, 0.06 * span)
    if profile.y_search_range_px is None:
        y_low, y_high = 2, dark_mask.shape[0] - 2
    else:
        search_margin = math.ceil(profile.x_search_radius_px / scale)
        y_low = max(2, profile.y_search_range_px[0] // scale - search_margin)
        y_high = min(
            dark_mask.shape[0] - 2,
            math.ceil(profile.y_search_range_px[1] / scale) + search_margin,
        )
    if y_high <= y_low:
        return None

    # Sample strips that end at five plausible horizontal translations. A
    # single fixed strip can include the vertical trench after a left shift,
    # making the real rectangle appear too tall. All strips remain inside the
    # profile's already-bounded endpoint search radius.
    search_radius = profile.x_search_radius_px / scale
    strip_offsets = np.linspace(-search_radius, search_radius, 5)
    candidates: list[tuple[float, int, int]] = []
    for strip_offset in strip_offsets:
        strip_reference_x = reference_x + float(strip_offset)
        left = max(0, int(round(strip_reference_x - left_reach)))
        right = min(dark_mask.shape[1], int(round(strip_reference_x - gap)))
        if right <= left:
            continue
        row_darkness = np.mean(dark_mask[:, left:right] > 0, axis=1).astype(np.float64)
        row_darkness = np.convolve(
            row_darkness,
            np.ones(3, dtype=float) / 3.0,
            mode="same",
        )
        candidates.extend(
            _top_dark_run_candidates(row_darkness, y_low, y_high, span)
        )
    if not candidates:
        return None
    score, top, bottom = max(candidates, key=lambda candidate: candidate[0])
    if score < TOP_DARK_MIN_SCORE:
        return None
    return (
        float(profile.reference_x_px),
        float((top + bottom) * scale / 2.0),
        float(top * scale),
        float(bottom * scale),
        score,
        threshold,
    )


def _top_dark_silhouette_contours(
    image: np.ndarray,
    profile: StructuralAnchorProfile,
    support_bounds: tuple[float, float, float, float],
) -> tuple[tuple[tuple[float, float], ...], ...]:
    """Trace the dark component that actually supports the accepted rectangle."""

    dark_mask, _threshold = _top_dark_mask(image, profile)
    object_mask = _largest_top_dark_object_mask(
        dark_mask,
        profile,
        support_bounds=support_bounds,
    )
    if object_mask is None:
        return ()
    scale = TOP_DARK_DOWNSAMPLE
    raw_contours, _hierarchy = cv2.findContours(
        object_mask,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not raw_contours:
        return ()

    contour = max(raw_contours, key=cv2.contourArea)
    perimeter = float(cv2.arcLength(contour, True))
    simplified = cv2.approxPolyDP(contour, max(0.75, 0.003 * perimeter), True)
    points = tuple(
        (float(point[0][0] * scale), float(point[0][1] * scale))
        for point in simplified
    )
    if len(points) < 3:
        return ()
    return ((*points, points[0]),)


def _top_rectangle_appendage_match(
    horizontal_edge_image: np.ndarray,
    top: int,
    bottom: int,
    anchor_x: float,
    profile: StructuralAnchorProfile,
) -> _TopAppendageMatch | None:
    """Find the narrow appendage from its two parallel horizontal edges."""

    edge_half_height = 6

    def edge_row_profile(y: int) -> np.ndarray:
        return np.mean(
            horizontal_edge_image[
                max(0, y - edge_half_height) : min(
                    horizontal_edge_image.shape[0], y + edge_half_height + 1
                )
            ],
            axis=0,
        )

    top_profile = np.convolve(
        edge_row_profile(top),
        np.ones(9, dtype=float) / 9.0,
        mode="same",
    )
    bottom_profile = np.convolve(
        edge_row_profile(bottom),
        np.ones(9, dtype=float) / 9.0,
        mode="same",
    )
    span = float(bottom - top)
    search_left = max(0, int(round(anchor_x - max(900.0, 3.5 * span))))
    search_right = min(
        len(top_profile),
        int(round(anchor_x + profile.x_search_radius_px)),
    )
    if search_right - search_left < 40:
        return None

    local_slice = slice(search_left, search_right)
    top_scale = float(np.percentile(top_profile[local_slice], 90))
    bottom_scale = float(np.percentile(bottom_profile[local_slice], 90))
    if top_scale <= 1e-9 or bottom_scale <= 1e-9:
        return None
    paired_edges = np.minimum(top_profile / top_scale, bottom_profile / bottom_scale)
    paired_edges = np.convolve(
        paired_edges,
        np.ones(11, dtype=float) / 11.0,
        mode="same",
    )

    minimum_width = max(40.0, 0.20 * span)
    maximum_end_distance = 150.0
    close_width = max(15, int(round(0.15 * span)) | 1)
    for edge_threshold in (
        TOP_APPENDAGE_EDGE_THRESHOLD,
        TOP_APPENDAGE_EDGE_FALLBACK_THRESHOLD,
    ):
        active = (paired_edges >= edge_threshold).astype(np.uint8)
        active = cv2.morphologyEx(
            active[np.newaxis, :],
            cv2.MORPH_CLOSE,
            np.ones((1, close_width), dtype=np.uint8),
        )[0]
        candidates: list[tuple[float, int, int]] = []
        start: int | None = None
        for index, is_active in enumerate(np.append(active, 0)):
            if is_active and start is None:
                start = index
            if is_active or start is None:
                continue
            run_start = start
            run_end = index
            start = None
            if run_end <= search_left or run_start >= search_right:
                continue
            clipped_start = max(run_start, search_left)
            clipped_end = min(run_end, search_right)
            if (
                clipped_end - clipped_start >= minimum_width
                and clipped_start < anchor_x - max(20.0, 0.08 * span)
                and clipped_end > anchor_x - maximum_end_distance
            ):
                quality = (clipped_end - clipped_start) - 0.5 * abs(clipped_end - anchor_x)
                candidates.append((quality, clipped_start, clipped_end))
        if candidates:
            quality, appendage_left, detected_end = max(candidates)
            return _TopAppendageMatch(
                bounds=(
                    float(appendage_left),
                    float(top),
                    float(detected_end),
                    float(bottom),
                ),
                score=float(quality),
            )
    return None


def _side_bright_silhouette(
    image: np.ndarray,
    top: int,
    bottom: int,
    anchor_x: float,
    profile: StructuralAnchorProfile,
    bright_segmentation: tuple[np.ndarray, float] | None = None,
) -> tuple[
    tuple[tuple[tuple[float, float], ...], ...],
    float,
    float | None,
    tuple[float, float, float, float] | None,
]:
    """Trace the bright chip strip selected by the validated side edge pair.

    The side feature is a thin bright object inside the dark trench cavity.
    The already-validated horizontal edge pair supplies its vertical band and
    right endpoint. Thresholding is limited to that band and endpoint so a
    saturated background region cannot absorb the small chip component.
    """

    if bright_segmentation is None:
        blurred = cv2.GaussianBlur(image, (5, 5), 0).astype(np.uint8)
        threshold, bright_mask = cv2.threshold(
            blurred,
            0,
            255,
            cv2.THRESH_BINARY + cv2.THRESH_OTSU,
        )
        threshold = float(threshold)
    else:
        bright_mask, threshold = bright_segmentation
    span = max(1.0, float(bottom - top))
    margin = max(2, int(round(0.04 * span)))
    band_top = max(0, int(round(top - margin)))
    band_bottom = min(image.shape[0], int(round(bottom + margin)) + 1)
    right_margin = max(4, int(round(0.03 * span)))
    right_limit = min(image.shape[1], int(round(anchor_x)) + right_margin + 1)
    if band_bottom <= band_top or right_limit <= 0:
        return (), float(threshold), None, None

    restricted = bright_mask[band_top:band_bottom, :right_limit].copy()
    restricted = cv2.morphologyEx(
        restricted,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 3)),
    )
    component_count, labels, statistics, _centroids = cv2.connectedComponentsWithStats(
        restricted,
        connectivity=8,
    )
    candidates: list[tuple[float, int]] = []
    endpoint_tolerance = max(30.0, 0.25 * profile.x_search_radius_px)
    expected_width = profile.expected_width_px
    for label in range(1, component_count):
        left = int(statistics[label, cv2.CC_STAT_LEFT])
        width = int(statistics[label, cv2.CC_STAT_WIDTH])
        height = int(statistics[label, cv2.CC_STAT_HEIGHT])
        area = int(statistics[label, cv2.CC_STAT_AREA])
        right = left + width - 1
        endpoint_error = abs(right - anchor_x)
        if endpoint_error > endpoint_tolerance:
            continue
        if width < max(20.0, 1.4 * span) or height < max(4.0, 0.3 * span):
            continue
        if expected_width is not None:
            width_ratio = width / float(expected_width)
            if not 0.55 <= width_ratio <= 1.55:
                continue
        fill_score = area / max(float(width * height), 1.0)
        aspect_score = min(1.0, width / max(2.0 * height, 1.0))
        endpoint_score = math.exp(
            -endpoint_error / max(8.0, 0.12 * profile.x_search_radius_px)
        )
        score = 0.50 * fill_score + 0.25 * aspect_score + 0.25 * endpoint_score
        if score >= SIDE_BRIGHT_MIN_SCORE:
            candidates.append((float(score), label))
    if not candidates:
        return (), float(threshold), None, None

    score, selected_label = max(candidates)
    selected = np.zeros_like(restricted)
    selected[labels == selected_label] = 255
    raw_contours, _hierarchy = cv2.findContours(
        selected,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    if not raw_contours:
        return (), float(threshold), None, None
    contour = max(raw_contours, key=cv2.contourArea)
    perimeter = float(cv2.arcLength(contour, True))
    simplified = cv2.approxPolyDP(contour, max(0.75, 0.002 * perimeter), True)
    points = tuple(
        (float(point[0][0]), float(point[0][1] + band_top))
        for point in simplified
    )
    if len(points) < 3:
        return (), float(threshold), None, None
    selected_left = float(statistics[selected_label, cv2.CC_STAT_LEFT])
    selected_top = float(statistics[selected_label, cv2.CC_STAT_TOP] + band_top)
    selected_right = selected_left + float(statistics[selected_label, cv2.CC_STAT_WIDTH]) - 1.0
    selected_bottom = selected_top + float(statistics[selected_label, cv2.CC_STAT_HEIGHT]) - 1.0
    return (
        ((*points, points[0]),),
        float(threshold),
        score,
        (selected_left, selected_top, selected_right, selected_bottom),
    )


def _top_endpoint_candidate(
    horizontal_edge_image: np.ndarray,
    top: int,
    bottom: int,
    profile: StructuralAnchorProfile,
) -> tuple[float, float]:
    """Locate the short-side transition for one proposed horizontal pair."""

    edge_half_height = 6

    def edge_row_profile(y: int) -> np.ndarray:
        return np.mean(
            horizontal_edge_image[
                max(0, y - edge_half_height) : min(
                    horizontal_edge_image.shape[0],
                    y + edge_half_height + 1,
                )
            ],
            axis=0,
        )

    endpoint_profile = (edge_row_profile(top) + edge_row_profile(bottom)) / 2.0
    endpoint_profile = np.convolve(
        endpoint_profile,
        np.ones(9, dtype=float) / 9.0,
        mode="same",
    )
    endpoint_window = 30
    moving_mean = np.convolve(
        endpoint_profile,
        np.ones(endpoint_window, dtype=float) / endpoint_window,
        mode="same",
    )
    endpoint_scores = np.full_like(moving_mean, -math.inf)
    endpoint_scores[endpoint_window:-endpoint_window] = (
        moving_mean[: -2 * endpoint_window]
        - moving_mean[2 * endpoint_window :]
    )
    search_low = max(
        endpoint_window,
        profile.reference_x_px - profile.x_search_radius_px,
    )
    search_high = min(
        horizontal_edge_image.shape[1] - endpoint_window,
        profile.reference_x_px + profile.x_search_radius_px,
    )
    if search_high <= search_low:
        return float(profile.reference_x_px), 0.0
    candidate_x = search_low + int(np.argmax(endpoint_scores[search_low:search_high]))
    return float(candidate_x), float(endpoint_scores[candidate_x])


def _side_endpoint_candidate(
    horizontal_edge_image: np.ndarray,
    top: int,
    bottom: int,
    profile: StructuralAnchorProfile,
) -> tuple[float, float]:
    """Locate the side-view short edge for one proposed bright strip."""

    edge_half_height = 6

    def edge_row_profile(y: int) -> np.ndarray:
        return np.mean(
            horizontal_edge_image[
                max(0, y - edge_half_height) : min(
                    horizontal_edge_image.shape[0],
                    y + edge_half_height + 1,
                )
            ],
            axis=0,
        )

    endpoint_profile = (edge_row_profile(top) + edge_row_profile(bottom)) / 2.0
    endpoint_profile = np.convolve(
        endpoint_profile,
        np.ones(7, dtype=float) / 7.0,
        mode="same",
    )
    endpoint_window = 15
    moving_mean = np.convolve(
        endpoint_profile,
        np.ones(endpoint_window, dtype=float) / endpoint_window,
        mode="same",
    )
    endpoint_scores = np.full_like(moving_mean, -math.inf)
    endpoint_scores[endpoint_window:-endpoint_window] = (
        moving_mean[: -2 * endpoint_window]
        - moving_mean[2 * endpoint_window :]
    )
    search_low = max(
        endpoint_window,
        profile.reference_x_px - profile.x_search_radius_px,
    )
    search_high = min(
        horizontal_edge_image.shape[1] - endpoint_window,
        profile.reference_x_px + profile.x_search_radius_px,
    )
    if search_high <= search_low:
        return float(profile.reference_x_px), 0.0
    candidate_x = search_low + int(np.argmax(endpoint_scores[search_low:search_high]))
    return float(candidate_x), float(endpoint_scores[candidate_x])


def _refine_top_dark_anchor(
    image: np.ndarray,
    capture_id: str,
    profile: StructuralAnchorProfile,
    coarse_x: float,
    coarse_y: float,
    coarse_top: float,
    coarse_bottom: float,
    area_score: float,
    dark_threshold: float,
) -> StructuralAnchor:
    """Refine an accepted dark rectangle; keep its coarse result if edges are damaged."""

    blurred = cv2.GaussianBlur(image, (5, 5), 0)
    slice_right = profile.reference_x_px - 30
    slice_left = max(0, slice_right - 300)
    row_profile = np.mean(blurred[:, slice_left:slice_right], axis=1)
    row_profile = np.convolve(row_profile, np.ones(15, dtype=float) / 15.0, mode="same")
    row_gradient = np.gradient(row_profile)

    best_pair_score = -math.inf
    best_y1 = int(round(coarse_y - profile.expected_span_px / 2.0))
    best_y2 = int(round(coarse_y + profile.expected_span_px / 2.0))
    refine_radius = max(120, int(round(0.25 * profile.expected_span_px)))
    for span in range(
        max(8, int(0.72 * profile.expected_span_px)),
        int(1.30 * profile.expected_span_px) + 1,
        4,
    ):
        pair_scores = -row_gradient[:-span] + row_gradient[span:]
        search_low = max(30, int(round(coarse_y - refine_radius - span / 2.0)))
        search_high = min(
            len(pair_scores) - 30,
            int(round(coarse_y + refine_radius - span / 2.0)),
        )
        if search_high <= search_low:
            continue
        y1 = search_low + int(np.argmax(pair_scores[search_low:search_high]))
        score = float(pair_scores[y1])
        if score > best_pair_score:
            best_pair_score = score
            best_y1 = y1
            best_y2 = y1 + span

    if best_pair_score < profile.min_edge_pair_score:
        best_pair_score = 0.0
        best_y1 = int(round(coarse_y - profile.expected_span_px / 2.0))
        best_y2 = int(round(coarse_y + profile.expected_span_px / 2.0))

    horizontal_edge_image = np.abs(cv2.Sobel(blurred, cv2.CV_64F, 0, 1, ksize=3))

    # Pair-gradient strength alone can prefer a nearby trench edge under a
    # lighting or horizontal-position change. Compare it with small
    # quarter-resolution corrections around the accepted dark band and keep
    # the pair whose two edges form the longest coherent rectangle.
    gradient_pair = (best_y1, best_y2)
    pair_candidates: dict[tuple[int, int], float] = {
        (best_y1, best_y2): max(0.0, best_pair_score),
    }
    coarse_top_px = int(round(coarse_top))
    coarse_bottom_px = int(round(coarse_bottom))
    for top_offset in (-8, -4, 0, 4, 8):
        for bottom_offset in (-8, -4, 0, 4, 8):
            candidate_top = coarse_top_px + top_offset
            candidate_bottom = coarse_bottom_px + bottom_offset
            if not (1 <= candidate_top < candidate_bottom < image.shape[0] - 1):
                continue
            candidate_span = candidate_bottom - candidate_top
            if not (
                0.72 * profile.expected_span_px
                <= candidate_span
                <= 1.30 * profile.expected_span_px
            ):
                continue
            pair_candidates[(candidate_top, candidate_bottom)] = max(
                0.0,
                float(-row_gradient[candidate_top] + row_gradient[candidate_bottom]),
            )

    evaluated_pairs: list[
        tuple[
            tuple[int, int],
            float,
            _TopAppendageMatch,
            float,
            float,
            float,
        ]
    ] = []
    for (candidate_top, candidate_bottom), candidate_pair_score in pair_candidates.items():
        candidate_match = _top_rectangle_appendage_match(
            horizontal_edge_image,
            candidate_top,
            candidate_bottom,
            float(profile.reference_x_px),
            profile,
        )
        if candidate_match is None:
            continue
        candidate_endpoint_x, candidate_endpoint_score = _top_endpoint_candidate(
            horizontal_edge_image,
            candidate_top,
            candidate_bottom,
            profile,
        )
        candidate_joint_score = candidate_match.score * max(candidate_endpoint_score, 0.0)
        evaluated_pairs.append(
            (
                (candidate_top, candidate_bottom),
                candidate_pair_score,
                candidate_match,
                candidate_endpoint_x,
                candidate_endpoint_score,
                candidate_joint_score,
            )
        )

    appendage_match: _TopAppendageMatch | None = None
    selected_pair_score = max(0.0, best_pair_score)
    selected_endpoint_x = coarse_x
    selected_endpoint_score = 0.0
    if evaluated_pairs:
        def position_adjusted_joint_score(row):
            position_penalty = 1.0 + abs(row[3] - profile.reference_x_px) / max(
                float(profile.x_search_radius_px),
                1.0,
            )
            return row[5] / position_penalty

        def evaluated_rank(row):
            return (
                row[4] >= profile.min_endpoint_score,
                position_adjusted_joint_score(row),
                row[2].score,
                row[1],
            )

        selected = max(evaluated_pairs, key=evaluated_rank)
        gradient = next(
            (row for row in evaluated_pairs if row[0] == gradient_pair),
            None,
        )
        if gradient is not None and gradient[4] >= profile.min_endpoint_score:
            # Preserve the calibrated gradient pair unless another pair has
            # more than twice its combined endpoint/parallel-edge evidence.
            # This avoids hopping between neighboring scratches while still
            # replacing the visibly wrong fine-ball pair.
            selected = gradient
            strongest = max(evaluated_pairs, key=evaluated_rank)
            if (
                strongest[4] >= profile.min_endpoint_score
                and position_adjusted_joint_score(strongest)
                > 2.0 * max(position_adjusted_joint_score(gradient), 1e-9)
            ):
                selected = strongest
        (
            (best_y1, best_y2),
            selected_pair_score,
            appendage_match,
            selected_endpoint_x,
            selected_endpoint_score,
            _selected_joint_score,
        ) = selected

    anchor_x = coarse_x
    endpoint_score = 0.0
    if appendage_match is None:
        selected_endpoint_x, selected_endpoint_score = _top_endpoint_candidate(
            horizontal_edge_image,
            best_y1,
            best_y2,
            profile,
        )
    if selected_endpoint_score >= profile.min_endpoint_score:
        anchor_x = selected_endpoint_x
        endpoint_score = selected_endpoint_score

    appendage_bounds = None
    if appendage_match is not None:
        appendage_left, appendage_top, detected_end, appendage_bottom = (
            appendage_match.bounds
        )
        if abs(detected_end - anchor_x) <= 12.0:
            anchor_x = detected_end
        appendage_bounds = (
            appendage_left,
            appendage_top,
            anchor_x,
            appendage_bottom,
        )
        best_y1 = int(round(appendage_top))
        best_y2 = int(round(appendage_bottom))

    anchor_y = float((best_y1 + best_y2) / 2.0)
    anchor_span = float(best_y2 - best_y1)
    return StructuralAnchor(
        capture_id=capture_id,
        view="top",
        x=anchor_x,
        y=anchor_y,
        span=anchor_span,
        edge_pair_score=selected_pair_score,
        endpoint_score=endpoint_score,
        area_score=area_score,
        dark_threshold=dark_threshold,
        silhouette_contours=(
            _top_dark_silhouette_contours(image, profile, appendage_bounds)
            if appendage_bounds is not None
            else ()
        ),
        appendage_bounds=appendage_bounds,
    )


def detect_structural_anchor(gray_image: np.ndarray, capture_id: str) -> StructuralAnchor | None:
    """Locate the laser/trench structure used to translate cleanroom ROIs.

    Top views close the dark outline, select the largest connected object in
    the structural band, and locate its horizontal rectangular appendage from
    the appendage's parallel edges. Side views locate the thin bright chip
    object inside the black trench cavity and retain its connected outline.
    Bounds and score gates come only from the three reviewed chip runs above.
    """

    profile = STRUCTURAL_ANCHOR_PROFILES.get(str(capture_id))
    image = _anchor_intensity_image(gray_image)
    if profile is None or image is None:
        return None

    authority_expected_anchor: tuple[float, float] | None = None
    authority_cache_key: tuple[str, str] | None = None
    registration = _authority_translation_prior(image, str(capture_id), profile)
    if registration is not None:
        chip_name, dx, dy, _response = registration
        authority_cache_key = (chip_name, str(capture_id))
        cached_authority_anchor = _AUTHORITY_ANCHOR_CACHE.get(authority_cache_key)
        if cached_authority_anchor is not None:
            cached_anchor, origin_dx, origin_dy = cached_authority_anchor
            return _translate_structural_anchor(
                cached_anchor,
                float(round(dx - origin_dx)),
                float(round(dy - origin_dy)),
            )
        reviewed_anchor = _authority_reviewed_anchor(
            chip_name,
            str(capture_id),
            profile.view,
        )
        if reviewed_anchor is not None:
            authority_expected_anchor = (
                reviewed_anchor[0] + dx,
                reviewed_anchor[1] + dy,
            )
            shifted_y_range = (
                None
                if profile.y_search_range_px is None
                else (
                    int(round(profile.y_search_range_px[0] + dy)),
                    int(round(profile.y_search_range_px[1] + dy)),
                )
            )
            profile = replace(
                profile,
                reference_x_px=int(round(authority_expected_anchor[0])),
                y_search_range_px=shifted_y_range,
            )

    if profile.view == "top":
        area_match = _detect_top_dark_rectangle(image, profile)
        if area_match is None:
            return None
        (
            coarse_x,
            coarse_y,
            coarse_top,
            coarse_bottom,
            area_score,
            dark_threshold,
        ) = area_match
        anchor = _refine_top_dark_anchor(
            image,
            str(capture_id),
            profile,
            coarse_x,
            coarse_y,
            coarse_top,
            coarse_bottom,
            area_score,
            dark_threshold,
        )
        if authority_expected_anchor is not None and anchor.appendage_bounds is not None:
            expected_x = float(authority_expected_anchor[0])
            appendage_left, appendage_top, _appendage_right, appendage_bottom = (
                anchor.appendage_bounds
            )
            anchor = replace(
                anchor,
                x=expected_x,
                appendage_bounds=(
                    appendage_left,
                    appendage_top,
                    expected_x,
                    appendage_bottom,
                ),
            )
        if (
            authority_cache_key is not None
            and registration is not None
            and abs(registration[1]) <= 1.0
            and abs(registration[2]) <= 6.0
        ):
            _AUTHORITY_ANCHOR_CACHE[authority_cache_key] = (
                anchor,
                registration[1],
                registration[2],
            )
        return anchor

    blurred = cv2.GaussianBlur(image, (5, 5), 0)
    horizontal_edge_image = np.abs(cv2.Sobel(blurred, cv2.CV_64F, 0, 1, ksize=3))
    bright_threshold, bright_mask = cv2.threshold(
        blurred.astype(np.uint8),
        0,
        255,
        cv2.THRESH_BINARY + cv2.THRESH_OTSU,
    )
    bright_segmentation = (bright_mask, float(bright_threshold))
    pair_candidates: dict[tuple[int, int], list[tuple[float, float]]] = {}
    side_strip_offsets = (
        (0.0,)
        if authority_expected_anchor is not None
        else tuple(
            np.linspace(
                -profile.x_search_radius_px,
                profile.x_search_radius_px,
                7,
            )
        )
    )
    for strip_offset in side_strip_offsets:
        slice_right = int(round(profile.reference_x_px + strip_offset - 20.0))
        slice_left = max(0, slice_right - 200)
        slice_right = min(image.shape[1], slice_right)
        if slice_right - slice_left < 40:
            continue
        row_profile = np.mean(blurred[:, slice_left:slice_right], axis=1)
        row_profile = np.convolve(
            row_profile,
            np.ones(5, dtype=float) / 5.0,
            mode="same",
        )
        row_gradient = np.gradient(row_profile)
        strip_pairs: list[tuple[float, int, int]] = []
        for span in range(
            max(8, int(0.65 * profile.expected_span_px)),
            int(1.40 * profile.expected_span_px) + 1,
            2,
        ):
            pair_scores = row_gradient[:-span] - row_gradient[span:]
            if authority_expected_anchor is not None:
                vertical_radius = max(60.0, 1.50 * profile.expected_span_px)
                search_low = max(
                    30,
                    int(round(authority_expected_anchor[1] - vertical_radius - span / 2.0)),
                )
                search_high = min(
                    len(pair_scores) - 30,
                    int(round(authority_expected_anchor[1] + vertical_radius - span / 2.0)),
                )
            elif profile.y_search_range_px is None:
                search_low = 30
                search_high = len(pair_scores) - 30
            else:
                search_low = max(
                    30,
                    profile.y_search_range_px[0] - profile.x_search_radius_px,
                )
                search_high = min(
                    len(pair_scores) - 30,
                    profile.y_search_range_px[1]
                    + profile.x_search_radius_px
                    - span,
                )
            if search_high <= search_low:
                continue
            y1 = search_low + int(np.argmax(pair_scores[search_low:search_high]))
            score = float(pair_scores[y1])
            strip_pairs.append((score, y1, y1 + span))
        for score, y1, y2 in strip_pairs:
            pair_candidates.setdefault((y1, y2), []).append(
                (score, float(strip_offset))
            )

    accepted: list[
        tuple[
            float,
            float,
            float,
            float,
            float,
            tuple[tuple[tuple[float, float], ...], ...],
            float,
            float,
            tuple[float, float, float, float],
        ]
    ] = []
    for (top, bottom), pair_sources in pair_candidates.items():
        viable_sources = [
            source
            for source in pair_sources
            if source[0] >= profile.min_edge_pair_score
        ]
        if not viable_sources:
            continue
        endpoint_x, endpoint_score = _side_endpoint_candidate(
            horizontal_edge_image,
            top,
            bottom,
            profile,
        )
        if endpoint_score < profile.min_endpoint_score:
            continue
        contours, bright_threshold, area_score, bounds = _side_bright_silhouette(
            image,
            top,
            bottom,
            endpoint_x,
            profile,
            bright_segmentation=bright_segmentation,
        )
        if area_score is None or bounds is None or not contours:
            continue
        width = bounds[2] - bounds[0]
        expected_width = max(float(profile.expected_width_px or width), 1.0)
        width_score = math.exp(-abs(math.log(max(width / expected_width, 1e-9))))
        endpoint_displacement = bounds[2] - profile.reference_x_px
        bounds_center_y = (bounds[1] + bounds[3]) / 2.0
        position_score = (
            1.0
            if authority_expected_anchor is None
            else math.exp(
                -(
                    abs(bounds[2] - authority_expected_anchor[0])
                    + abs(bounds_center_y - authority_expected_anchor[1])
                )
                / max(20.0, 0.50 * profile.expected_span_px)
            )
        )
        evidence_score, edge_pair_score, strip_consistency = max(
            (
                0.25 * area_score
                + 0.15 * width_score
                + 0.15
                * math.exp(
                    -abs(strip_offset - endpoint_displacement)
                    / max(profile.x_search_radius_px / 3.0, 1.0)
                )
                + 0.10
                * min(
                    2.0,
                    source_edge_score / max(profile.min_edge_pair_score, 1e-9),
                )
                / 2.0
                + 0.10
                * min(2.0, endpoint_score / max(profile.min_endpoint_score, 1e-9))
                / 2.0
                + 0.25 * position_score,
                source_edge_score,
                math.exp(
                    -abs(strip_offset - endpoint_displacement)
                    / max(profile.x_search_radius_px / 3.0, 1.0)
                ),
            )
            for source_edge_score, strip_offset in viable_sources
        )
        accepted.append(
            (
                evidence_score,
                edge_pair_score,
                endpoint_score,
                area_score,
                bright_threshold,
                contours,
                width_score,
                strip_consistency,
                bounds,
            )
        )
    if not accepted:
        return None

    (
        _evidence_score,
        edge_pair_score,
        endpoint_score,
        area_score,
        bright_threshold,
        silhouette_contours,
        _width_score,
        _strip_consistency,
        side_overhang_bounds,
    ) = max(accepted, key=lambda row: (row[0], row[7], row[6], row[3]))
    anchor_x = side_overhang_bounds[2]
    anchor_y = (side_overhang_bounds[1] + side_overhang_bounds[3]) / 2.0
    anchor_span = side_overhang_bounds[3] - side_overhang_bounds[1]
    anchor = StructuralAnchor(
        capture_id=str(capture_id),
        view=profile.view,
        x=float(anchor_x),
        y=float(anchor_y),
        span=float(anchor_span),
        edge_pair_score=edge_pair_score,
        endpoint_score=endpoint_score,
        area_score=area_score,
        bright_threshold=bright_threshold,
        silhouette_contours=silhouette_contours,
        side_overhang_bounds=side_overhang_bounds,
    )
    if (
        authority_cache_key is not None
        and registration is not None
        and abs(registration[1]) <= 1.0
        and abs(registration[2]) <= 6.0
    ):
        _AUTHORITY_ANCHOR_CACHE[authority_cache_key] = (
            anchor,
            registration[1],
            registration[2],
        )
    return anchor


def _project_structural_anchor_rois(
    anchor: StructuralAnchor,
) -> tuple[tuple[str, VisionROI], ...]:
    """Project reviewed ROI envelopes without promoting them to active ROIs."""

    templates = STRUCTURAL_ANCHOR_ROI_TEMPLATES.get(anchor.capture_id, ())
    if not templates:
        return ()
    width, height = STRUCTURAL_ANCHOR_IMAGE_SIZE_PX
    allowed_roles = {
        role
        for role, _label in CAPTURE_FEATURE_ROLE_OPTIONS.get(anchor.capture_id, ())
        if role != "ignore"
    }
    role_rois: list[tuple[str, VisionROI]] = []
    for role, kind, x1, y1, x2, y2, orientation in templates:
        if role not in allowed_roles:
            continue
        roi = VisionROI(
            kind=kind,
            x1=max(0.0, min(float(width), anchor.x + x1)),
            y1=max(0.0, min(float(height), anchor.y + y1)),
            x2=max(0.0, min(float(width), anchor.x + x2)),
            y2=max(0.0, min(float(height), anchor.y + y2)),
            orientation=orientation,
        ).normalized
        if roi.width >= 3.0 and roi.height >= 3.0:
            role_rois.append((role, roi))
    return tuple(role_rois)


def predicted_structural_roi_guides(
    anchor: StructuralAnchor,
) -> tuple[PredictedROIGuide, ...]:
    """Return predictions for the requested top and side structural edge ROIs."""

    guides: list[PredictedROIGuide] = []
    for role, roi in _project_structural_anchor_rois(anchor):
        guide_spec = STRUCTURAL_ANCHOR_PREDICTED_ROI_GUIDE_SPECS.get(role)
        if guide_spec is None:
            continue
        label, label_corner = guide_spec
        guides.append(
            PredictedROIGuide(
                role=role,
                label=label,
                roi=roi,
                label_corner=label_corner,
            )
        )
    return tuple(guides)


def anchored_default_rois(gray_image: np.ndarray, capture_id: str) -> AnchoredROIResult | None:
    """Project three-chip-authority ROI envelopes from the detected structure."""

    anchor = detect_structural_anchor(gray_image, capture_id)
    if anchor is None:
        return None
    role_rois = _project_structural_anchor_rois(anchor)
    if not role_rois:
        return None
    return AnchoredROIResult(anchor=anchor, role_rois=role_rois)


RECOGNIZERS = (
    VisionRecognizer(
        name="skimage_hough_sized",
        display_name="scikit-image Hough size-prior",
        mode="skimage_hough_sized",
        quantile=0.985,
    ),
    VisionRecognizer(
        name="blur_tolerant_hough",
        display_name="Blur-tolerant Hough",
        mode="blur_tolerant_hough",
        quantile=0.985,
    ),
    VisionRecognizer(
        name="large_transition_hough",
        display_name="Large dark/bright transition lines",
        mode="large_transition_hough",
        quantile=0.985,
    ),
    VisionRecognizer(
        name="first_edge_rake_spoke",
        display_name="First edge rake + radial spoke",
        mode="first_edge_rake_spoke",
        quantile=0.985,
    ),
)
RECOGNIZER_BY_NAME = {recognizer.name: recognizer for recognizer in RECOGNIZERS}
DEFAULT_GEOMETRY_RECOGNIZER_NAME = "skimage_hough_sized"
DEFAULT_CIRCLE_RECOGNIZER_NAME = "blur_tolerant_hough"
DEFAULT_RECOGNIZER_NAME = DEFAULT_GEOMETRY_RECOGNIZER_NAME
CLEANROOM_AUTOMATIC_RECOGNIZER_LABEL = "Automatic (cleanroom defaults)"
GEOMETRY_RECOGNIZER_NAMES = (
    "skimage_hough_sized",
    "blur_tolerant_hough",
    "large_transition_hough",
    "first_edge_rake_spoke",
)
PREDICTED_ROI_RECOGNIZER_NAMES = (
    "large_transition_hough",
    "first_edge_rake_spoke",
)
HOUGH_GEOMETRY_RECOGNIZER_NAMES = frozenset(GEOMETRY_RECOGNIZER_NAMES)
CLEANROOM_UI_ROI_CHOICES = (
    ("Edge ROI", "edges"),
    ("Ball circle ROI", "circle"),
)
CLEANROOM_UI_ROI_KINDS = frozenset(value for _label, value in CLEANROOM_UI_ROI_CHOICES)
CLEANROOM_UI_SHAPE_KINDS = frozenset({"line", "circle"})
@dataclass(frozen=True)
class VisionPosition:
    id: str
    label: str
    batches: tuple[str, ...]
    machine_positions_um: dict[str, Any] | None = None
    camera_settings: dict[str, Any] | None = None

    @property
    def display_name(self) -> str:
        if self.label:
            return f"{self.id} - {self.label}"
        return self.id


@dataclass(frozen=True)
class VisionPositionImage:
    position_id: str
    position_label: str
    batch: str
    path: Path
    machine_positions_um: dict[str, Any] | None = None
    camera_settings: dict[str, Any] | None = None
    standard_positions_path: Path | None = None
    default_rois: tuple[VisionROI, ...] = ()
    default_roi_roles: tuple[str, ...] = ()

    @property
    def display_name(self) -> str:
        return f"{self.batch} - {self.path.name}"


@dataclass(frozen=True)
class VisionPositionLibrary:
    positions: tuple[VisionPosition, ...]
    images: tuple[VisionPositionImage, ...]

    def position(self, position_id: str) -> VisionPosition | None:
        normalized_id = normalize_standard_position_id(position_id)
        for position in self.positions:
            if position.id == normalized_id:
                return position
        return None

    def images_for_position(self, position_id: str) -> tuple[VisionPositionImage, ...]:
        normalized_id = normalize_standard_position_id(position_id)
        return tuple(image for image in self.images if image.position_id == normalized_id)


def normalize_standard_position_id(value: Any) -> str:
    text = str(value).strip()
    if LEGACY_POSITION_ID_RE.fullmatch(text):
        return f"{int(text)}.0.0"
    return text


def standard_position_sort_key(position_id: str) -> tuple[int, tuple[int, int, int], str]:
    normalized_id = normalize_standard_position_id(position_id)
    if SEMANTIC_POSITION_ID_RE.fullmatch(normalized_id):
        numeric_id = normalized_id[:-1] if normalized_id.endswith(("R", "B")) else normalized_id
        parts = tuple(int(part) for part in numeric_id.split("."))
        return (0, parts, normalized_id)
    return (1, (0, 0, 0), normalized_id)


def load_standard_position_library(
    image_root: str | Path = DEFAULT_STANDARD_POSITION_IMAGE_ROOT,
    *,
    batch_names: Sequence[str] | None = DEFAULT_STANDARD_BATCH_NAMES,
    role_defaults_path: str | Path = DEFAULT_ROLE_DEFAULTS_PATH,
) -> VisionPositionLibrary:
    """Load only current cleanroom reference pictures from ``image_root``."""

    root = Path(image_root)
    position_labels: dict[str, str] = {}
    position_batches: dict[str, set[str]] = {}
    position_machine_positions: dict[str, dict[str, Any]] = {}
    position_camera_settings: dict[str, dict[str, Any]] = {}
    images: list[VisionPositionImage] = []
    seen_images: set[tuple[str, Path]] = set()
    defaults = load_role_default_rois(role_defaults_path)

    for batch_dir in _iter_batch_dirs(root, batch_names=batch_names):
        metadata_path = batch_dir / "standard_positions.json"
        is_flat_reference = (
            batch_dir.resolve() == root.resolve()
            and not metadata_path.is_file()
            and not batch_dir.name.lower().startswith("v")
        )
        batch = CLEANROOM_REFERENCE_BATCH if is_flat_reference else batch_dir.name
        for raw_position in _read_batch_positions(batch_dir):
            position_id = normalize_standard_position_id(raw_position.get("id", ""))
            if position_id not in CURRENT_CLEANROOM_CAPTURE_IDS:
                continue
            label = str(raw_position.get("label") or "").strip()
            _record_position(position_id, label, batch, position_labels, position_batches)
            machine_positions = _position_machine_positions(raw_position)
            camera_settings = _position_camera_settings(raw_position)
            pairs = defaults.get(position_id, ())
            if machine_positions is not None:
                position_machine_positions[position_id] = machine_positions
            if camera_settings is not None:
                position_camera_settings[position_id] = camera_settings

            for captured_image in _position_captured_images(raw_position):
                image_path = batch_dir / str(captured_image)
                _record_image(
                    position_id,
                    label,
                    batch,
                    image_path,
                    images,
                    seen_images,
                    machine_positions_um=machine_positions,
                    camera_settings=camera_settings,
                    standard_positions_path=metadata_path,
                    default_rois=tuple(roi for _role, roi in pairs),
                    default_roi_roles=tuple(role for role, _roi in pairs),
                )

        for image_path in _iter_image_files(batch_dir):
            position_id = _infer_position_id_from_image_path(image_path)
            if position_id not in CURRENT_CLEANROOM_CAPTURE_IDS:
                continue
            if position_id not in position_labels:
                _record_position(position_id, "", batch, position_labels, position_batches)
            pairs = defaults.get(position_id, ())
            _record_image(
                position_id,
                position_labels.get(position_id, ""),
                batch,
                image_path,
                images,
                seen_images,
                machine_positions_um=position_machine_positions.get(position_id),
                camera_settings=position_camera_settings.get(position_id),
                standard_positions_path=metadata_path,
                default_rois=tuple(roi for _role, roi in pairs),
                default_roi_roles=tuple(role for role, _roi in pairs),
            )

    positions = tuple(
        VisionPosition(
            id=position_id,
            label=position_labels[position_id],
            batches=tuple(sorted(position_batches[position_id], key=_batch_sort_key)),
            machine_positions_um=deepcopy(position_machine_positions.get(position_id)),
            camera_settings=deepcopy(position_camera_settings.get(position_id)),
        )
        for position_id in sorted(position_labels, key=standard_position_sort_key)
    )
    images.sort(
        key=lambda image: (
            standard_position_sort_key(image.position_id),
            _batch_sort_key(image.batch),
            image.path.name.lower(),
        )
    )
    return VisionPositionLibrary(positions=positions, images=tuple(images))


def load_compatible_run_picture_library(
    run_directory: str | Path,
    *,
    role_defaults_path: str | Path = DEFAULT_ROLE_DEFAULTS_PATH,
) -> VisionPositionLibrary:
    """Load the latest accepted pictures from one fully validated cleanroom run."""

    from cleanroom.programs.ball_alignment import load_compatible_run_evidence

    loaded = load_compatible_run_evidence(str(run_directory))
    run_id = str(loaded["run_id"])
    batch = f"{RUN_EVIDENCE_BATCH_PREFIX}{run_id}"
    defaults = load_role_default_rois(role_defaults_path)
    position_labels: dict[str, str] = {}
    position_batches: dict[str, set[str]] = {}
    images: list[VisionPositionImage] = []
    seen_images: set[tuple[str, Path]] = set()

    for capture_id, raw_capture in loaded["captures"].items():
        capture_key = normalize_standard_position_id(capture_id)
        if capture_key not in CURRENT_CLEANROOM_CAPTURE_IDS or not isinstance(raw_capture, dict):
            continue
        image_path = Path(str(raw_capture["raw_image_path"]))
        review = raw_capture.get("review") if isinstance(raw_capture.get("review"), dict) else {}
        pairs = defaults.get(capture_key, ())
        label = CAPTURE_REVIEW_CONTEXT_LABELS[capture_key]
        _record_position(capture_key, label, batch, position_labels, position_batches)
        _record_image(
            capture_key,
            label,
            batch,
            image_path,
            images,
            seen_images,
            machine_positions_um=(
                review.get("machine_positions_after_grab_um")
                if isinstance(review.get("machine_positions_after_grab_um"), dict)
                else None
            ),
            camera_settings=(
                review.get("camera_settings")
                if isinstance(review.get("camera_settings"), dict)
                else None
            ),
            default_rois=tuple(roi for _role, roi in pairs),
            default_roi_roles=tuple(role for role, _roi in pairs),
        )

    positions = tuple(
        VisionPosition(
            id=position_id,
            label=position_labels[position_id],
            batches=tuple(sorted(position_batches[position_id], key=_batch_sort_key)),
        )
        for position_id in sorted(position_labels, key=standard_position_sort_key)
    )
    images.sort(key=lambda image: standard_position_sort_key(image.position_id))
    if not images:
        raise ValueError(f"compatible run {run_id} contains no current cleanroom pictures")
    return VisionPositionLibrary(positions=positions, images=tuple(images))


def load_structural_anchor_authority_library(
    authority_root: str | Path = DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_ROOT,
    *,
    chip_name: str = DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_CHIP,
) -> VisionPositionLibrary:
    """Load one exact three-chip-authority run without merging the runs.

    These completed runs predate the current acquisition contract, so they are
    intentionally loaded as read-only vision evidence rather than passed
    through the active-run compatibility gate.
    """

    root = Path(authority_root)
    if not root.is_dir():
        raise FileNotFoundError(f"three-chip authority folder does not exist: {root}")
    if chip_name not in STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS:
        raise ValueError(f"unknown three-chip authority selection: {chip_name}")

    position_labels: dict[str, str] = {}
    position_batches: dict[str, set[str]] = {}
    images: list[VisionPositionImage] = []
    seen_images: set[tuple[str, Path]] = set()

    selected_runs = ((chip_name, STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS[chip_name]),)
    for selected_chip_name, expected_run_id in selected_runs:
        evidence_root = root / selected_chip_name / "cleanroom_run_evidence"
        candidates = tuple(path for path in evidence_root.glob("*") if path.is_dir())
        matching_runs: list[tuple[Path, dict[str, Any]]] = []
        for run_directory in candidates:
            manifest_path = run_directory / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if str(manifest.get("run_id") or "") == expected_run_id:
                matching_runs.append((run_directory, manifest))
        if len(matching_runs) != 1:
            raise ValueError(
                f"{selected_chip_name} must contain exactly authority run {expected_run_id}; "
                f"found {len(matching_runs)}"
            )

        run_directory, manifest = matching_runs[0]
        latest_by_capture = manifest.get("latest_by_capture")
        if not isinstance(latest_by_capture, dict):
            raise ValueError(f"authority run {expected_run_id} has no latest_by_capture map")
        if set(latest_by_capture) != set(CURRENT_CLEANROOM_CAPTURE_IDS):
            raise ValueError(f"authority run {expected_run_id} does not contain the exact current capture set")

        batch = f"{STRUCTURAL_ANCHOR_AUTHORITY_BATCH_PREFIX}{selected_chip_name}"
        for capture_id in sorted(CURRENT_CLEANROOM_CAPTURE_IDS, key=standard_position_sort_key):
            latest = latest_by_capture[capture_id]
            if not isinstance(latest, dict):
                raise ValueError(f"authority run {expected_run_id} capture {capture_id} has no latest record")
            try:
                revision = int(latest["revision"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(
                    f"authority run {expected_run_id} capture {capture_id} has an invalid revision"
                ) from exc
            revision_directory = run_directory / "captures" / capture_id / f"revision_{revision:03d}"
            image_path = revision_directory / "raw_image.bmp"
            review_path = revision_directory / "review.json"
            if not image_path.is_file() or not review_path.is_file():
                raise FileNotFoundError(
                    f"authority run {expected_run_id} capture {capture_id} revision {revision} is incomplete"
                )
            try:
                review = json.loads(review_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ValueError(f"invalid authority review: {review_path}") from exc
            if (
                str(review.get("run_id") or "") != expected_run_id
                or str(review.get("capture_id") or "") != capture_id
                or int(review.get("revision") or 0) != revision
            ):
                raise ValueError(f"authority review identity mismatch: {review_path}")

            label = CAPTURE_REVIEW_CONTEXT_LABELS[capture_id]
            _record_position(capture_id, label, batch, position_labels, position_batches)
            _record_image(
                capture_id,
                label,
                batch,
                image_path,
                images,
                seen_images,
                machine_positions_um=(
                    review.get("machine_positions_after_grab_um")
                    if isinstance(review.get("machine_positions_after_grab_um"), dict)
                    else None
                ),
                camera_settings=(
                    review.get("camera_settings")
                    if isinstance(review.get("camera_settings"), dict)
                    else None
                ),
                default_rois=(),
                default_roi_roles=(),
            )

    positions = tuple(
        VisionPosition(
            id=capture_id,
            label=position_labels[capture_id],
            batches=tuple(sorted(position_batches[capture_id])),
        )
        for capture_id in sorted(position_labels, key=standard_position_sort_key)
    )
    images.sort(key=lambda image: standard_position_sort_key(image.position_id))
    expected_image_count = len(CURRENT_CLEANROOM_CAPTURE_IDS)
    if len(images) != expected_image_count:
        raise ValueError(f"three-chip authority library has {len(images)} images; expected {expected_image_count}")
    return VisionPositionLibrary(positions=positions, images=tuple(images))


def _record_position(
    position_id: str,
    label: str,
    batch: str,
    labels: dict[str, str],
    batches: dict[str, set[str]],
) -> None:
    labels.setdefault(position_id, label)
    if label and not labels[position_id]:
        labels[position_id] = label
    batches.setdefault(position_id, set()).add(batch)


def _record_image(
    position_id: str,
    label: str,
    batch: str,
    image_path: Path,
    images: list[VisionPositionImage],
    seen_images: set[tuple[str, Path]],
    *,
    machine_positions_um: dict[str, Any] | None = None,
    camera_settings: dict[str, Any] | None = None,
    standard_positions_path: Path | None = None,
    default_rois: tuple[VisionROI, ...] = (),
    default_roi_roles: tuple[str, ...] = (),
) -> None:
    if image_path.suffix.lower() not in IMAGE_EXTENSIONS or not image_path.is_file():
        return
    key = (position_id, image_path.resolve())
    if key in seen_images:
        return
    seen_images.add(key)
    images.append(
        VisionPositionImage(
            position_id=position_id,
            position_label=label,
            batch=batch,
            path=image_path,
            machine_positions_um=deepcopy(machine_positions_um),
            camera_settings=deepcopy(camera_settings),
            standard_positions_path=(
                standard_positions_path if standard_positions_path and standard_positions_path.is_file() else None
            ),
            default_rois=tuple(default_rois),
            default_roi_roles=tuple(default_roi_roles),
        )
    )


def load_role_default_rois(path: str | Path = DEFAULT_ROLE_DEFAULTS_PATH) -> dict[str, tuple[tuple[str, VisionROI], ...]]:
    """Load only finite, feature-specific canonical ROI defaults."""

    defaults_path = Path(path)
    if not defaults_path.is_file():
        return {}
    try:
        raw = json.loads(defaults_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    captures = raw.get("capture_defaults") if isinstance(raw, dict) else None
    if not isinstance(captures, dict):
        return {}
    result: dict[str, tuple[tuple[str, VisionROI], ...]] = {}
    for capture_id, role_entries in captures.items():
        capture_key = str(capture_id)
        if capture_key not in CURRENT_CLEANROOM_CAPTURE_IDS or not isinstance(role_entries, dict):
            continue
        allowed_roles = {
            role
            for role, _label in CAPTURE_FEATURE_ROLE_OPTIONS[capture_key]
            if role != "ignore"
        }
        parsed: list[tuple[str, VisionROI]] = []
        for role, entry in role_entries.items():
            if str(role) not in allowed_roles:
                continue
            roi_data = entry.get("roi") if isinstance(entry, dict) else None
            if not isinstance(roi_data, dict):
                continue
            roi_kind = str(roi_data.get("kind") or "").strip()
            if roi_kind not in CLEANROOM_UI_ROI_KINDS:
                continue
            try:
                roi = VisionROI(
                    kind=roi_kind,
                    x1=float(roi_data["x1"]),
                    y1=float(roi_data["y1"]),
                    x2=float(roi_data["x2"]),
                    y2=float(roi_data["y2"]),
                    orientation=str(roi_data.get("orientation") or "right"),
                    expected_radius_px=(
                        float(roi_data["expected_radius_px"])
                        if roi_data.get("expected_radius_px") is not None
                        else None
                    ),
                ).normalized
            except (KeyError, TypeError, ValueError):
                continue
            expected_roi_kind = "circle" if "ball" in str(role) else "edges"
            if (
                roi.kind == expected_roi_kind
                and all(math.isfinite(value) for value in (roi.x1, roi.y1, roi.x2, roi.y2))
                and roi.width >= 3.0
                and roi.height >= 3.0
            ):
                parsed.append((str(role), roi))
        if parsed:
            result[capture_key] = tuple(parsed)
    return result


def _position_machine_positions(raw_position: dict[str, Any]) -> dict[str, Any] | None:
    value = raw_position.get("machine_positions_um")
    return deepcopy(value) if isinstance(value, dict) else None


def _position_camera_settings(raw_position: dict[str, Any]) -> dict[str, Any] | None:
    value = raw_position.get("camera_settings")
    return deepcopy(value) if isinstance(value, dict) else None


def _position_captured_images(raw_position: dict[str, Any]) -> tuple[str, ...]:
    captured_images = raw_position.get("captured_images")
    if isinstance(captured_images, list):
        return tuple(str(image) for image in captured_images if image)
    captured_image = raw_position.get("captured_image")
    if captured_image:
        return (str(captured_image),)
    return ()


def _iter_batch_dirs(
    root: Path,
    *,
    batch_names: Sequence[str] | None = DEFAULT_STANDARD_BATCH_NAMES,
) -> tuple[Path, ...]:
    if not root.is_dir():
        return ()
    allowed_batches = None if batch_names is None else {str(batch).lower() for batch in batch_names}
    is_direct_batch = (root / "standard_positions.json").is_file()
    if is_direct_batch:
        candidates = (root,)
    elif root.name.lower().startswith("v"):
        candidates = (root,)
    elif any(path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS for path in root.iterdir()):
        candidates = (root,)
    else:
        candidates = tuple(path for path in root.iterdir() if path.is_dir() and path.name.lower().startswith("v"))
    if allowed_batches is not None and not is_direct_batch:
        candidates = tuple(path for path in candidates if path.name.lower() in allowed_batches)
    return tuple(
        sorted(
            candidates,
            key=lambda path: _batch_sort_key(path.name),
        )
    )


def _iter_image_files(batch_dir: Path) -> tuple[Path, ...]:
    return tuple(
        sorted(
            (
                path
                for path in batch_dir.iterdir()
                if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
            ),
            key=lambda path: path.name.lower(),
        )
    )


def _read_batch_positions(batch_dir: Path) -> tuple[dict[str, Any], ...]:
    metadata_path = batch_dir / "standard_positions.json"
    if not metadata_path.is_file():
        return ()
    try:
        data = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ()
    positions = data.get("positions")
    if not isinstance(positions, list):
        return ()
    return tuple(position for position in positions if isinstance(position, dict))


def _infer_position_id_from_image_path(path: Path) -> str:
    match = IMAGE_POSITION_STEM_RE.fullmatch(path.stem)
    if not match:
        return ""
    return normalize_standard_position_id(match.group("id"))


def _batch_sort_key(batch: str) -> tuple[int, int, str]:
    match = re.fullmatch(r"v(\d+)", batch, flags=re.IGNORECASE)
    if match:
        return (0, int(match.group(1)), batch.lower())
    if batch.startswith(RUN_EVIDENCE_BATCH_PREFIX):
        run_id = batch[len(RUN_EVIDENCE_BATCH_PREFIX) :]
        timestamp_match = re.match(r"^(\d{8})T(\d{6})", run_id)
        timestamp = int("".join(timestamp_match.groups())) if timestamp_match else 0
        # Negative timestamps keep the newest run first while retaining a
        # deterministic fallback for non-timestamped development runs.
        return (1, -timestamp, batch.lower())
    return (1, 0, batch.lower())


def fit_subsample_factor(
    image_width: int,
    image_height: int,
    viewport_width: int,
    viewport_height: int,
) -> int:
    if image_width <= 0 or image_height <= 0:
        return 1
    width_ratio = image_width / max(viewport_width, 1)
    height_ratio = image_height / max(viewport_height, 1)
    return max(1, math.ceil(max(width_ratio, height_ratio)))


def read_grayscale_image(path: str | Path) -> np.ndarray:
    from matplotlib import image as mpl_image

    raw = np.asarray(mpl_image.imread(str(path)))
    if raw.ndim == 2:
        gray = raw.astype(float, copy=False)
    elif raw.ndim == 3 and raw.shape[2] >= 3:
        channels = raw[..., :3].astype(float, copy=False)
        gray = 0.2126 * channels[..., 0] + 0.7152 * channels[..., 1] + 0.0722 * channels[..., 2]
    else:
        raise ValueError(f"unsupported image array shape: {raw.shape}")
    if np.issubdtype(raw.dtype, np.integer):
        max_value = float(np.iinfo(raw.dtype).max)
        if max_value > 0.0:
            gray = gray / max_value
    gray = np.nan_to_num(gray, nan=0.0, posinf=1.0, neginf=0.0)
    if gray.size and gray.max() > 1.0:
        gray = gray / max(float(gray.max()), 1.0)
    return np.clip(gray, 0.0, 1.0)


def detect_coarse_top_ball_circle(
    gray_image: np.ndarray,
    rois: Sequence[VisionROI],
    capture_id: str,
) -> VisionCircle:
    """Detect only the direct top-view ball and exclude the lower mirror."""

    if capture_id not in COARSE_TOP_CAPTURE_IDS:
        raise ValueError(f"{capture_id} is not a cleanroom coarse top capture")
    if gray_image.ndim != 2 or not rois:
        raise ValueError("coarse top recognition requires a grayscale image and ROI")

    from cleanroom.domain.detection_support import auto_detect_gross_ball_circle

    height, width = gray_image.shape
    direct_view_max_y = int(math.floor(height * DIRECT_TOP_VIEW_MAX_Y_FRACTION))
    roi = rois[0].normalized
    x1 = max(0, int(math.floor(roi.x1)))
    y1 = max(0, int(math.floor(roi.y1)))
    x2 = min(width, int(math.ceil(roi.x2)))
    y2 = min(direct_view_max_y, int(math.ceil(roi.y2)))
    if x2 <= x1 or y2 <= y1:
        raise ValueError(
            "coarse top ROI does not overlap the upper direct camera view; "
            "the lower mirror is not valid for this capture"
        )

    roi_short_edge = float(min(x2 - x1, y2 - y1))
    spec = {
        "roi": [x1, y1, x2, y2],
        "min_radius_px": max(3, int(round(0.08 * roi_short_edge))),
        "max_radius_px": max(4, int(round(0.49 * roi_short_edge))),
    }
    gray_float = np.asarray(gray_image, dtype=float)
    if gray_float.size and float(np.nanmax(gray_float)) <= 1.0:
        gray_float = gray_float * 255.0
    gray_u8 = np.clip(gray_float, 0.0, 255.0).astype(np.uint8)
    shape = auto_detect_gross_ball_circle(gray_u8, spec, capture_id)
    if float(shape["y"]) >= direct_view_max_y:
        raise ValueError("coarse top detection entered the lower mirror region")
    return VisionCircle(
        x=float(shape["x"]),
        y=float(shape["y"]),
        radius=float(shape["radius"]),
        score=float(shape["score"]),
        label=f"{capture_id} upper direct-view ball",
    )


def recognize_coarse_top_ball(
    gray_image: np.ndarray,
    rois: Sequence[VisionROI],
    capture_id: str,
) -> VisionRecognitionResult:
    try:
        circle = detect_coarse_top_ball_circle(gray_image, rois, capture_id)
    except (ImportError, RuntimeError, TypeError, ValueError) as exc:
        return VisionRecognitionResult(
            algorithm_name="cleanroom_coarse_top_ball",
            display_name="Cleanroom coarse top ball",
            lines=(),
            circles=(),
            message=f"Coarse top ball not detected; lower mirror excluded: {exc}",
        )
    return VisionRecognitionResult(
        algorithm_name="cleanroom_coarse_top_ball",
        display_name="Cleanroom coarse top ball",
        lines=(),
        circles=(circle,),
        message=(
            f"Detected {capture_id} ball in the upper direct camera view; "
            "lower mirror excluded"
        ),
    )


def detect_side_trench_ruler_lines(
    gray_image: np.ndarray,
    rois: Sequence[VisionROI],
) -> tuple[VisionLine, VisionLine] | tuple[()]:
    """Propose the two horizontal mirror lines whose physical spacing is 300 um."""

    if gray_image.ndim != 2 or not rois:
        return ()
    height, width = gray_image.shape
    x1 = max(0, int(min(roi.normalized.x1 for roi in rois)))
    y1 = max(0, int(min(roi.normalized.y1 for roi in rois)))
    x2 = min(width, int(math.ceil(max(roi.normalized.x2 for roi in rois))))
    y2 = min(height, int(math.ceil(max(roi.normalized.y2 for roi in rois))))
    if x2 - x1 < 40 or y2 - y1 < 30:
        return ()

    crop = np.clip(gray_image[y1:y2, x1:x2], 0.0, 1.0).astype(np.float64)
    if crop.shape[0] < 9:
        return ()
    vertical_gradient = np.abs(np.diff(crop, axis=0))
    coverage = max(1, int(vertical_gradient.shape[1] * 0.2))
    # Average the strongest 20% of each row's vertical edges. This keeps a
    # trench line that is visible on only one side of a tower while rejecting
    # small local ball highlights.
    gradient = np.mean(np.sort(vertical_gradient, axis=1)[:, -coverage:], axis=1)
    candidates = [
        index
        for index in range(5, gradient.size - 5)
        if gradient[index] == np.max(gradient[index - 4 : index + 5])
    ]
    candidates.sort(key=lambda index: float(gradient[index]), reverse=True)
    pair: tuple[int, int] | None = None
    pair_score = -math.inf
    for first in candidates[:30]:
        for second in candidates[:30]:
            separation = abs(second - first)
            if not 50 <= separation <= 1000:
                continue
            ordered = tuple(sorted((first, second)))
            score = float(gradient[ordered[0]] + gradient[ordered[1]])
            if score > pair_score:
                pair = ordered
                pair_score = score
    if pair is None:
        return ()

    floor_raw_y = float(y1 + pair[0])
    top_raw_y = float(y1 + pair[1])
    floor = VisionLine(
        x1=float(x1),
        y1=floor_raw_y,
        x2=float(x2 - 1),
        y2=floor_raw_y,
        score=float(gradient[pair[0]]),
        label="trench floor proposal (mirror raw top)",
    )
    top = VisionLine(
        x1=float(x1),
        y1=top_raw_y,
        x2=float(x2 - 1),
        y2=top_raw_y,
        score=float(gradient[pair[1]]),
        label="trench top proposal (mirror raw bottom)",
    )
    return floor, top


def photo_image_from_grayscale(gray_image: np.ndarray, *, master: tk.Misc | None = None) -> tk.PhotoImage:
    """Build a Tk image from a normalized grayscale array without Pillow."""

    if gray_image.ndim != 2:
        raise ValueError(f"expected a 2D grayscale image, got shape {gray_image.shape}")
    height, width = gray_image.shape
    if width <= 0 or height <= 0:
        raise ValueError("cannot display an empty image")
    gray_u8 = np.clip(np.rint(gray_image * 255.0), 0, 255).astype(np.uint8, copy=False)
    header = f"P5\n{width} {height}\n255\n".encode("ascii")
    return tk.PhotoImage(master=master, data=header + gray_u8.tobytes())


def load_display_photo_image(
    path: str | Path,
    gray_image: np.ndarray | None = None,
    *,
    master: tk.Misc | None = None,
) -> tk.PhotoImage:
    """Load an image for Tk display, falling back to grayscale PGM for BMP captures."""

    try:
        return tk.PhotoImage(master=master, file=str(path))
    except tk.TclError:
        if gray_image is None:
            gray_image = read_grayscale_image(path)
        return photo_image_from_grayscale(gray_image, master=master)


def recognize_shapes(
    gray_image: np.ndarray,
    algorithm_name: str = DEFAULT_RECOGNIZER_NAME,
    rois: tuple[VisionROI, ...] | list[VisionROI] = (),
    *,
    geometry_sensitivity: float | None = None,
    feature_role: str | None = None,
) -> VisionRecognitionResult:
    try:
        recognizer = RECOGNIZER_BY_NAME[algorithm_name]
    except KeyError as exc:
        raise ValueError(f"unknown cleanroom recognizer: {algorithm_name}") from exc
    geometry_sensitivity_value = (
        DEFAULT_GEOMETRY_SENSITIVITY
        if geometry_sensitivity is None
        else clamp_geometry_sensitivity(geometry_sensitivity)
    )
    analysis, scale = downsample_for_recognition(gray_image)
    selected_rois = tuple(rois)
    if not selected_rois:
        raise ValueError(ROI_REQUIRED_MESSAGE)
    unsupported_kinds = sorted({roi.kind for roi in selected_rois} - CLEANROOM_UI_ROI_KINDS)
    if unsupported_kinds:
        raise ValueError(
            "unsupported cleanroom ROI kind(s): " + ", ".join(unsupported_kinds)
        )
    if recognizer.mode == "first_edge_rake_spoke":
        return _recognize_first_edge_rake_spoke(
            analysis,
            selected_rois,
            scale,
            geometry_sensitivity_value,
            feature_role=feature_role,
        )
    edge_rois = tuple(roi for roi in selected_rois if roi.kind == "edges")
    circle_rois = tuple(roi for roi in selected_rois if roi.kind == "circle")
    edge_source_mask = (
        recognition_mask_for_rois(
            analysis,
            recognizer,
            edge_rois,
            scale,
            sensitivity=geometry_sensitivity_value,
        )
        if edge_rois
        else np.zeros_like(analysis, dtype=bool)
    )
    circle_recognizer = recognizer
    if recognizer.mode == "large_transition_hough":
        # The new recognizer is deliberately line-specific. Side-view reviews
        # mix line and circle ROIs, so retain the established blur-tolerant
        # circle detector instead of making the line choice regress ball
        # recognition.
        circle_recognizer = RECOGNIZER_BY_NAME[DEFAULT_CIRCLE_RECOGNIZER_NAME]
    circle_source_mask = (
        recognition_mask_for_rois(
            analysis,
            circle_recognizer,
            circle_rois,
            scale,
            sensitivity=geometry_sensitivity_value,
        )
        if circle_rois
        else np.zeros_like(analysis, dtype=bool)
    )
    line_mask = mask_for_rois(edge_source_mask, edge_rois, scale)
    circle_mask = (
        mask_for_rois(circle_source_mask, circle_rois, scale)
        if circle_rois
        else np.zeros_like(analysis, dtype=bool)
    )

    lines = [
        *_projection_lines(line_mask, scale),
        *_component_lines(line_mask, scale),
        *_library_hough_lines(line_mask, edge_rois, scale, recognizer, geometry_sensitivity_value),
    ]
    lines = tuple(_dedupe_lines(lines))
    circles = tuple(
        _dedupe_circles(
            [
                *_component_circles(circle_mask, scale),
                *_library_hough_circles(
                    analysis,
                    circle_mask,
                    circle_rois,
                    scale,
                    circle_recognizer,
                    geometry_sensitivity_value,
                ),
            ]
        )
    )
    message = (
        f"{recognizer.display_name}: {len(lines)} edge line(s), "
        f"{len(circles)} circle(s) inside {len(selected_rois)} ROI(s)"
    )
    return VisionRecognitionResult(
        algorithm_name=recognizer.name,
        display_name=recognizer.display_name,
        lines=lines,
        circles=circles,
        message=message,
    )


def _merge_recognition_results(*results: VisionRecognitionResult | None) -> VisionRecognitionResult:
    present = [result for result in results if result is not None]
    if not present:
        return VisionRecognitionResult(
            algorithm_name="none",
            display_name="No detection",
            lines=(),
            circles=(),
            message="No cleanroom recognizer result was available.",
        )
    return VisionRecognitionResult(
        algorithm_name="+".join(result.algorithm_name for result in present),
        display_name=" + ".join(result.display_name for result in present),
        lines=sum((result.lines for result in present), ()),
        circles=sum((result.circles for result in present), ()),
        message="; ".join(result.message for result in present),
    )


def recognize_cleanroom_defaults(
    gray_image: np.ndarray,
    rois: tuple[VisionROI, ...] | list[VisionROI],
    capture_id: str,
    *,
    geometry_sensitivity: float = DEFAULT_GEOMETRY_SENSITIVITY,
    feature_role: str | None = None,
) -> VisionRecognitionResult:
    """Run the same circle/edge split used by the active cleanroom review UI."""

    selected_rois = tuple(rois)
    if not selected_rois:
        raise ValueError(ROI_REQUIRED_MESSAGE)
    circle_rois = tuple(roi for roi in selected_rois if roi.kind == "circle")
    other_rois = tuple(roi for roi in selected_rois if roi.kind != "circle")

    if capture_id in COARSE_TOP_CAPTURE_IDS and circle_rois:
        circle_result = recognize_coarse_top_ball(gray_image, circle_rois, capture_id)
    elif circle_rois:
        circle_result = recognize_shapes(
            gray_image,
            DEFAULT_CIRCLE_RECOGNIZER_NAME,
            circle_rois,
            geometry_sensitivity=geometry_sensitivity,
            feature_role=feature_role,
        )
    else:
        circle_result = None

    geometry_result = (
        recognize_shapes(
            gray_image,
            DEFAULT_GEOMETRY_RECOGNIZER_NAME,
            other_rois,
            geometry_sensitivity=geometry_sensitivity,
            feature_role=feature_role,
        )
        if other_rois
        else None
    )
    result = _merge_recognition_results(circle_result, geometry_result)

    if capture_id in SIDE_VIEW_CAPTURE_IDS:
        edge_rois = tuple(roi for roi in selected_rois if roi.kind == "edges")
        trench_lines = detect_side_trench_ruler_lines(gray_image, edge_rois)
        if trench_lines:
            result = VisionRecognitionResult(
                algorithm_name=f"{result.algorithm_name}+two_line_trench_ruler",
                display_name=f"{result.display_name} + two-line trench ruler",
                lines=tuple(trench_lines) + result.lines,
                circles=result.circles,
                message=f"{result.message}; proposed side-view trench top/floor lines",
            )
    return result


def _recognize_first_edge_rake_spoke(
    gray_image: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
    *,
    feature_role: str | None,
) -> VisionRecognitionResult:
    """Outside-to-inside first-edge searches following the supplied NI plan.

    Line ROIs use a median-filtered rake with one profile every three pixels
    and reject fits more than five degrees from the axis implied by the saved
    outside-to-inside search direction.
    Circle ROIs use two-degree radial spokes in a +/-10 percent annulus with
    bilinear sampling.  The annulus comes only from an explicit
    ``expected_radius_px`` calibration; the rough ROI supplies the search
    center, not a made-up radius.  No gripper sector is masked until reviewed
    per-view sector metadata exists.
    """

    edge_rois = tuple(roi for roi in rois if roi.kind == "edges")
    circle_rois = tuple(roi for roi in rois if roi.kind == "circle")
    lines = tuple(
        _first_edge_rake_lines(
            gray_image,
            edge_rois,
            scale,
            sensitivity,
            feature_role=feature_role,
        )
    )
    circles = tuple(
        _first_edge_spoke_circles(
            gray_image,
            circle_rois,
            scale,
            sensitivity,
            # The plan identifies a masked sector only for one specific close
            # side view. No per-capture sector calibration is stored yet.
            exclude_upper_left=False,
        )
    )
    uncalibrated_circle_rois = sum(
        1 for roi in circle_rois if roi.expected_radius_px is None
    )
    message = (
        "First edge rake + radial spoke: "
        f"{len(lines)} first-edge line(s), {len(circles)} outside-in circle(s) "
        f"inside {len(rois)} ROI. {uncalibrated_circle_rois} circle ROI(s) lack the required "
        "operator-reviewed expected_radius_px calibration and were skipped."
    )
    return VisionRecognitionResult(
        algorithm_name="first_edge_rake_spoke",
        display_name="First edge rake + radial spoke",
        lines=lines,
        circles=circles,
        message=message,
    )


def _first_edge_rake_lines(
    gray_image: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
    *,
    feature_role: str | None,
) -> list[VisionLine]:
    if not rois:
        return []
    smooth = cv2.medianBlur(grayscale_to_uint8(gray_image), FIRST_EDGE_MEDIAN_KERNEL)
    result: list[VisionLine] = []
    for raw_roi in rois:
        roi = raw_roi.normalized
        x1, y1, x2, y2 = roi_bounds(roi, scale, smooth.shape[1], smooth.shape[0])
        if x2 - x1 < 3 or y2 - y1 < 3:
            continue
        crop = smooth[y1:y2, x1:x2].astype(np.float32)
        direction = _first_edge_role_direction(feature_role) or _first_edge_rake_direction(
            crop,
            roi.orientation,
        )
        vertical_search = direction in {"up", "down"}
        profiles = crop[:, ::FIRST_EDGE_RAKE_STEP_PX].T if vertical_search else crop[::FIRST_EDGE_RAKE_STEP_PX, :]
        reversed_search = direction in {"up", "left"}
        if reversed_search:
            profiles = profiles[:, ::-1]
        gradients = np.abs(np.diff(profiles, axis=1))
        if gradients.size == 0:
            continue
        threshold = _first_edge_strength_threshold(gradients, sensitivity)
        points: list[tuple[float, float]] = []
        strengths: list[float] = []
        for profile_index, gradient in enumerate(gradients):
            hits = np.flatnonzero(gradient >= threshold)
            if hits.size == 0:
                continue
            edge_index = float(hits[0]) + 0.5
            if reversed_search:
                edge_index = float(profiles.shape[1] - 1) - edge_index
            strength = float(gradient[int(hits[0])])
            if vertical_search:
                px = float(x1 + profile_index * FIRST_EDGE_RAKE_STEP_PX)
                py = float(y1) + edge_index
            else:
                px = float(x1) + edge_index
                py = float(y1 + profile_index * FIRST_EDGE_RAKE_STEP_PX)
            points.append((px * scale, py * scale))
            strengths.append(strength)
        minimum_points = max(3, math.ceil(profiles.shape[0] * FIRST_EDGE_MIN_POINT_FRACTION))
        if len(points) < minimum_points:
            continue
        fitted = _robust_first_edge_line(points, vertical_search=vertical_search)
        if fitted is None:
            continue
        x_start, y_start, x_end, y_end, inlier_fraction = fitted
        fitted_angle_deg = math.degrees(math.atan2(y_end - y_start, x_end - x_start)) % 180.0
        expected_angle_deg = 0.0 if vertical_search else 90.0
        angle_deviation_deg = abs(fitted_angle_deg - expected_angle_deg)
        angle_deviation_deg = min(angle_deviation_deg, 180.0 - angle_deviation_deg)
        if angle_deviation_deg > FIRST_EDGE_MAX_AXIS_DEVIATION_DEG:
            continue
        contrast_score = min(1.0, float(np.median(strengths)) / max(threshold * 2.0, 1.0))
        result.append(
            VisionLine(
                x1=x_start,
                y1=y_start,
                x2=x_end,
                y2=y_end,
                score=max(0.0, min(1.0, inlier_fraction * contrast_score)),
                label=f"first-edge rake {direction}",
            )
        )
    return result


def roi_bounds(
    roi: VisionROI,
    scale: int,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int]:
    normalized = roi.normalized
    x1 = max(0, min(image_width, int(math.floor(normalized.x1 / scale))))
    y1 = max(0, min(image_height, int(math.floor(normalized.y1 / scale))))
    x2 = max(0, min(image_width, int(math.ceil(normalized.x2 / scale))))
    y2 = max(0, min(image_height, int(math.ceil(normalized.y2 / scale))))
    return x1, y1, x2, y2


def _first_edge_role_direction(feature_role: str | None) -> str:
    """Map role names that explicitly identify a rectangle side to NI directions."""

    return {
        "laser_top_long_edge_topview": "down",
        "laser_bottom_long_edge_topview": "up",
        "laser_lasing_edge_sideview": "down",
        "laser_air_edge_sideview": "up",
        "laser_short_edge_topview": "right",
        "trench_left_laser_topview": "right",
        "trench_side_right": "left",
        "laser_short_edge_sideview": "left",
    }.get(str(feature_role or ""), "")


def _first_edge_rake_direction(crop: np.ndarray, orientation: str) -> str:
    """Resolve legacy ROI direction from shape and bright-background evidence."""

    height, width = crop.shape
    normalized = orientation if orientation in {"left", "right", "up", "down"} else ""
    if width >= 1.5 * height:
        if normalized in {"up", "down"}:
            return normalized
        band = max(1, height // 5)
        return "down" if float(np.median(crop[:band])) >= float(np.median(crop[-band:])) else "up"
    if height >= 1.5 * width:
        if normalized in {"left", "right"}:
            return normalized
        band = max(1, width // 5)
        return "right" if float(np.median(crop[:, :band])) >= float(np.median(crop[:, -band:])) else "left"
    return normalized or "right"


def _first_edge_strength_threshold(gradients: np.ndarray, sensitivity: float) -> float:
    values = np.asarray(gradients, dtype=np.float32).ravel()
    noise = float(np.median(values))
    strong = float(np.quantile(values, 0.90))
    # Higher UI sensitivity accepts a weaker first physical transition.  The
    # floor remains above the median profile noise instead of being repeatedly
    # lowered for defocus, as required by the supplied plan.
    fraction = 0.55 - 0.35 * clamp_geometry_sensitivity(sensitivity)
    return max(2.0, noise + max(0.0, strong - noise) * fraction)


def _robust_first_edge_line(
    points: list[tuple[float, float]],
    *,
    vertical_search: bool,
) -> tuple[float, float, float, float, float] | None:
    values = np.asarray(points, dtype=np.float32)
    keep = np.ones(len(values), dtype=bool)
    for _iteration in range(2):
        selected = values[keep]
        if len(selected) < 3:
            return None
        vx, vy, x0, y0 = (float(value) for value in cv2.fitLine(selected, cv2.DIST_L2, 0, 0.01, 0.01).ravel())
        residual = np.abs((values[:, 0] - x0) * vy - (values[:, 1] - y0) * vx)
        median = float(np.median(residual[keep]))
        mad = float(np.median(np.abs(residual[keep] - median)))
        limit = max(2.0, median + 2.5 * max(mad, 0.5))
        keep = residual <= limit
    selected = values[keep]
    if len(selected) < 3:
        return None
    vx, vy, x0, y0 = (float(value) for value in cv2.fitLine(selected, cv2.DIST_L2, 0, 0.01, 0.01).ravel())
    if vertical_search:
        x_start = float(np.min(selected[:, 0]))
        x_end = float(np.max(selected[:, 0]))
        if abs(vx) < 1e-9:
            return None
        y_start = y0 + (x_start - x0) * vy / vx
        y_end = y0 + (x_end - x0) * vy / vx
    else:
        y_start = float(np.min(selected[:, 1]))
        y_end = float(np.max(selected[:, 1]))
        if abs(vy) < 1e-9:
            return None
        x_start = x0 + (y_start - y0) * vx / vy
        x_end = x0 + (y_end - y0) * vx / vy
    return x_start, y_start, x_end, y_end, float(len(selected)) / float(len(values))


def _first_edge_spoke_circles(
    gray_image: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
    *,
    exclude_upper_left: bool,
) -> list[VisionCircle]:
    if not rois:
        return []
    smooth = cv2.medianBlur(grayscale_to_uint8(gray_image), FIRST_EDGE_MEDIAN_KERNEL).astype(np.float32)
    result: list[VisionCircle] = []
    for raw_roi in rois:
        roi = raw_roi.normalized
        center_x = (roi.x1 + roi.x2) / (2.0 * scale)
        center_y = (roi.y1 + roi.y2) / (2.0 * scale)
        if roi.expected_radius_px is None or not math.isfinite(roi.expected_radius_px):
            continue
        nominal_radius = float(roi.expected_radius_px) / scale
        if nominal_radius < 3.0:
            continue
        radii = np.arange(
            nominal_radius * FIRST_EDGE_RADIUS_MAX_FACTOR,
            nominal_radius * FIRST_EDGE_RADIUS_MIN_FACTOR - 0.5,
            -1.0,
            dtype=np.float32,
        )
        angles = np.deg2rad(np.arange(0.0, 360.0, FIRST_EDGE_SPOKE_STEP_DEG, dtype=np.float32))
        if exclude_upper_left:
            angles = angles[~((np.sin(angles) < 0.0) & (np.cos(angles) < 0.0))]
        map_x = center_x + np.cos(angles)[:, None] * radii[None, :]
        map_y = center_y + np.sin(angles)[:, None] * radii[None, :]
        profiles = cv2.remap(
            smooth,
            map_x.astype(np.float32),
            map_y.astype(np.float32),
            interpolation=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        gradients = np.abs(np.diff(profiles, axis=1))
        if gradients.size == 0:
            continue
        threshold = _first_edge_strength_threshold(gradients, sensitivity)
        points: list[tuple[float, float]] = []
        strengths: list[float] = []
        for angle_index, gradient in enumerate(gradients):
            hits = np.flatnonzero(gradient >= threshold)
            if hits.size == 0:
                continue
            hit = int(hits[0])
            radius = 0.5 * float(radii[hit] + radii[hit + 1])
            angle = float(angles[angle_index])
            points.append(
                (
                    (center_x + math.cos(angle) * radius) * scale,
                    (center_y + math.sin(angle) * radius) * scale,
                )
            )
            strengths.append(float(gradient[hit]))
        minimum_points = max(12, math.ceil(len(angles) * FIRST_EDGE_MIN_POINT_FRACTION))
        if len(points) < minimum_points:
            continue
        fitted = _robust_first_edge_circle(points)
        if fitted is None:
            continue
        fitted_x, fitted_y, fitted_radius, inlier_fraction, roundness = fitted
        nominal_scaled = nominal_radius * scale
        if not (
            nominal_scaled * FIRST_EDGE_RADIUS_MIN_FACTOR
            <= fitted_radius
            <= nominal_scaled * FIRST_EDGE_RADIUS_MAX_FACTOR
        ):
            continue
        roundness_limit = max(2.0, fitted_radius * FIRST_EDGE_MAX_ROUNDNESS_FRACTION)
        if roundness > roundness_limit:
            continue
        contrast_score = min(1.0, float(np.median(strengths)) / max(threshold * 2.0, 1.0))
        score = inlier_fraction * contrast_score * max(0.0, 1.0 - roundness / roundness_limit)
        result.append(
            VisionCircle(
                x=fitted_x,
                y=fitted_y,
                radius=fitted_radius,
                score=max(0.0, min(1.0, score)),
                label="outside-in first-edge spoke",
            )
        )
    return result


def _robust_first_edge_circle(
    points: list[tuple[float, float]],
) -> tuple[float, float, float, float, float] | None:
    values = np.asarray(points, dtype=np.float64)
    keep = np.ones(len(values), dtype=bool)
    fitted: tuple[float, float, float] | None = None
    for _iteration in range(3):
        selected = values[keep]
        if len(selected) < 3:
            return None
        matrix = np.column_stack((2.0 * selected[:, 0], 2.0 * selected[:, 1], np.ones(len(selected))))
        target = selected[:, 0] ** 2 + selected[:, 1] ** 2
        center_x, center_y, offset = np.linalg.lstsq(matrix, target, rcond=None)[0]
        radius_squared = float(offset + center_x**2 + center_y**2)
        if radius_squared <= 0.0:
            return None
        radius = math.sqrt(radius_squared)
        fitted = (float(center_x), float(center_y), radius)
        residual = np.abs(np.hypot(values[:, 0] - center_x, values[:, 1] - center_y) - radius)
        median = float(np.median(residual[keep]))
        mad = float(np.median(np.abs(residual[keep] - median)))
        keep = residual <= max(2.0, median + 2.5 * max(mad, 0.5))
    if fitted is None or int(np.count_nonzero(keep)) < 3:
        return None
    selected = values[keep]
    matrix = np.column_stack((2.0 * selected[:, 0], 2.0 * selected[:, 1], np.ones(len(selected))))
    target = selected[:, 0] ** 2 + selected[:, 1] ** 2
    center_x, center_y, offset = np.linalg.lstsq(matrix, target, rcond=None)[0]
    radius_squared = float(offset + center_x**2 + center_y**2)
    if radius_squared <= 0.0:
        return None
    radius = math.sqrt(radius_squared)
    residual = np.abs(np.hypot(values[keep, 0] - center_x, values[keep, 1] - center_y) - radius)
    return (
        float(center_x),
        float(center_y),
        radius,
        float(np.count_nonzero(keep)) / float(len(values)),
        float(np.std(residual)),
    )


def downsample_for_recognition(gray_image: np.ndarray) -> tuple[np.ndarray, int]:
    if gray_image.ndim != 2:
        raise ValueError("shape recognition expects a 2D grayscale image")
    return gray_image, 1


def mask_for_rois(mask: np.ndarray, rois: tuple[VisionROI, ...], scale: int) -> np.ndarray:
    if not rois:
        return mask
    roi_mask = roi_mask_for_shape(mask.shape, rois, scale)
    if roi_mask is None:
        return np.zeros_like(mask, dtype=bool)
    return mask & roi_mask


def roi_mask_for_shape(
    image_shape: tuple[int, int],
    rois: tuple[VisionROI, ...],
    scale: int,
) -> np.ndarray | None:
    if not rois:
        return None
    height, width = image_shape
    mask = np.zeros(image_shape, dtype=bool)
    yy, xx = np.ogrid[:height, :width]
    full_x = xx * scale
    full_y = yy * scale
    for roi in rois:
        normalized = roi.normalized
        if normalized.width < 2.0 or normalized.height < 2.0:
            continue
        if normalized.kind == "circle":
            mask |= circle_roi_mask(full_x, full_y, normalized)
        elif normalized.kind == "edges":
            mask |= (
                (full_x >= normalized.x1)
                & (full_x <= normalized.x2)
                & (full_y >= normalized.y1)
                & (full_y <= normalized.y2)
            )
    return mask


def point_in_roi(x: float, y: float, roi: VisionROI) -> bool:
    normalized = roi.normalized
    if normalized.kind == "circle":
        return bool(circle_roi_mask(np.asarray([[x]]), np.asarray([[y]]), normalized)[0, 0])
    if normalized.kind == "edges":
        return normalized.x1 <= x <= normalized.x2 and normalized.y1 <= y <= normalized.y2
    return False


def roi_detection_color(roi_index: int) -> str:
    """Return a stable high-contrast overlay color for one 1-based ROI index."""

    normalized_index = max(1, int(roi_index))
    return ROI_DETECTION_COLORS[(normalized_index - 1) % len(ROI_DETECTION_COLORS)]


def clip_line_to_edge_roi(
    line: VisionLine,
    roi: VisionROI,
) -> tuple[float, float, float, float] | None:
    """Clip a detected line to one rectangular edge ROI using Liang-Barsky."""

    normalized = roi.normalized
    if normalized.kind != "edges":
        return None
    x1, y1 = float(line.x1), float(line.y1)
    delta_x = float(line.x2) - x1
    delta_y = float(line.y2) - y1
    lower, upper = 0.0, 1.0
    for direction, distance in (
        (-delta_x, x1 - normalized.x1),
        (delta_x, normalized.x2 - x1),
        (-delta_y, y1 - normalized.y1),
        (delta_y, normalized.y2 - y1),
    ):
        if abs(direction) <= 1e-12:
            if distance < 0.0:
                return None
            continue
        ratio = distance / direction
        if direction < 0.0:
            lower = max(lower, ratio)
        else:
            upper = min(upper, ratio)
        if lower > upper:
            return None
    return (
        x1 + lower * delta_x,
        y1 + lower * delta_y,
        x1 + upper * delta_x,
        y1 + upper * delta_y,
    )


def point_to_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    """Return the shortest distance from one image point to a line segment."""

    point_x, point_y = point
    start_x, start_y = start
    end_x, end_y = end
    delta_x = end_x - start_x
    delta_y = end_y - start_y
    length_squared = delta_x * delta_x + delta_y * delta_y
    if length_squared <= 1e-12:
        return math.hypot(point_x - start_x, point_y - start_y)
    fraction = max(
        0.0,
        min(
            1.0,
            ((point_x - start_x) * delta_x + (point_y - start_y) * delta_y)
            / length_squared,
        ),
    )
    nearest_x = start_x + fraction * delta_x
    nearest_y = start_y + fraction * delta_y
    return math.hypot(point_x - nearest_x, point_y - nearest_y)


def default_feature_role_for_selection(shape_kind: str, source: str) -> str:
    """Avoid inventing a cleanroom role when no capture contract is known."""

    del shape_kind, source
    return "ignore"


def initial_selected_recognition_items(session: dict[str, Any]) -> list[dict[str, Any]]:
    selected = session.get("selected_recognition")
    if not isinstance(selected, dict):
        return []
    items: list[dict[str, Any]] = []
    for roi_key in sorted(selected):
        values = selected.get(roi_key)
        if isinstance(values, list):
            items.extend(value for value in values if isinstance(value, dict))
    return items


def recognition_payload_center(item: dict[str, Any]) -> tuple[float, float] | None:
    shape = item.get("shape")
    if not isinstance(shape, dict):
        return None
    kind = str(item.get("shape_kind") or "")
    try:
        if kind == "circle":
            return float(shape["x"]), float(shape["y"])
        if kind == "line":
            return (
                0.5 * (float(shape["x1"]) + float(shape["x2"])),
                0.5 * (float(shape["y1"]) + float(shape["y2"])),
            )
    except (KeyError, TypeError, ValueError):
        return None
    return None


def expected_role_for_capture(capture_id: str, shape_kind: str) -> str:
    offered = tuple(
        role
        for role, _label in CAPTURE_FEATURE_ROLE_OPTIONS.get(str(capture_id), ())
        if role != "ignore"
    )
    if shape_kind == "circle":
        candidates = tuple(role for role in offered if "ball" in role)
    elif shape_kind == "line":
        candidates = tuple(role for role in offered if "ball" not in role)
    else:
        candidates = ()
    for preferred in (
        "laser_air_edge_sideview",
        "laser_short_edge_topview",
        "trench_left_laser_topview",
    ):
        if preferred in candidates:
            return preferred
    return candidates[0] if candidates else "ignore"


def circle_roi_mask(full_x: np.ndarray, full_y: np.ndarray, roi: VisionROI) -> np.ndarray:
    center_x = 0.5 * (roi.x1 + roi.x2)
    center_y = 0.5 * (roi.y1 + roi.y2)
    radius = 0.5 * max(roi.width, roi.height)
    return (full_x - center_x) ** 2 + (full_y - center_y) ** 2 <= radius**2


def recognition_mask(
    gray_image: np.ndarray,
    recognizer: VisionRecognizer,
    *,
    sensitivity: float | None = None,
) -> np.ndarray:
    if not gray_image.size:
        return np.zeros_like(gray_image, dtype=bool)

    if recognizer.mode == "skimage_hough_sized":
        mask = skimage_canny_mask(gray_image, sensitivity=sensitivity)
        if not mask.any():
            mask = high_feature_mask(gradient_magnitude(gray_image), recognizer.quantile)
    elif recognizer.mode == "blur_tolerant_hough":
        mask = blur_tolerant_canny_mask(gray_image, sensitivity=sensitivity)
        if not mask.any():
            mask = skimage_canny_mask(gray_image, sensitivity=sensitivity)
    elif recognizer.mode == "large_transition_hough":
        mask = large_transition_line_mask(gray_image, sensitivity=sensitivity)
        if not mask.any():
            mask = blur_tolerant_canny_mask(gray_image, sensitivity=sensitivity)
    else:
        raise ValueError(f"unknown recognizer mode: {recognizer.mode}")

    cleaned = clean_binary_mask(mask)
    return cleaned if cleaned.any() else mask


def recognition_mask_for_rois(
    gray_image: np.ndarray,
    recognizer: VisionRecognizer,
    rois: tuple[VisionROI, ...],
    scale: int,
    *,
    sensitivity: float | None = None,
) -> np.ndarray:
    """Evaluate a recognizer only inside ROIs and place crops in a full-size mask."""

    result = np.zeros_like(gray_image, dtype=bool)
    height, width = gray_image.shape
    context = max(1, int(math.ceil(32 / max(scale, 1))))
    for bounds, _roi in _rectangular_search_bounds(gray_image.shape, rois, scale):
        x1, y1, x2, y2 = bounds
        crop_x1 = max(0, x1 - context)
        crop_y1 = max(0, y1 - context)
        crop_x2 = min(width, x2 + context)
        crop_y2 = min(height, y2 + context)
        crop_mask = recognition_mask(
            gray_image[crop_y1:crop_y2, crop_x1:crop_x2],
            recognizer,
            sensitivity=sensitivity,
        )
        result[crop_y1:crop_y2, crop_x1:crop_x2] |= crop_mask
    return result


def clamp_geometry_sensitivity(value: float) -> float:
    return min(MAX_GEOMETRY_SENSITIVITY, max(MIN_GEOMETRY_SENSITIVITY, float(value)))


def sensitivity_from_scale_x(x: float, width: float, minimum: float, maximum: float) -> float:
    slider_padding = 8.0
    usable_width = max(float(width) - 2.0 * slider_padding, 1.0)
    position = min(1.0, max(0.0, (float(x) - slider_padding) / usable_width))
    return float(minimum) + position * (float(maximum) - float(minimum))


def geometry_sensitivity_from_scale_x(x: float, width: float) -> float:
    return clamp_geometry_sensitivity(
        sensitivity_from_scale_x(
            x,
            width,
            MIN_GEOMETRY_SENSITIVITY,
            MAX_GEOMETRY_SENSITIVITY,
        )
    )


def high_feature_mask(feature: np.ndarray, quantile: float) -> np.ndarray:
    feature = np.nan_to_num(feature.astype(float, copy=False), nan=0.0, posinf=0.0, neginf=0.0)
    if not feature.size or float(feature.max()) <= 1e-12:
        return np.zeros_like(feature, dtype=bool)
    threshold = float(np.quantile(feature, quantile))
    mask = feature > threshold
    if not mask.any():
        mask = feature >= float(feature.max())
    return mask


def grayscale_to_uint8(gray_image: np.ndarray) -> np.ndarray:
    values = np.asarray(gray_image)
    if values.dtype == np.uint8:
        return values
    if np.issubdtype(values.dtype, np.integer):
        maximum = float(np.iinfo(values.dtype).max)
        return np.rint(np.clip(values.astype(np.float64), 0.0, maximum) * (255.0 / maximum)).astype(np.uint8)
    finite = np.nan_to_num(values.astype(np.float64), nan=0.0, posinf=1.0, neginf=0.0)
    if finite.size and float(np.max(finite)) > 1.0:
        return np.rint(np.clip(finite, 0.0, 255.0)).astype(np.uint8)
    return np.rint(np.clip(finite, 0.0, 1.0) * 255.0).astype(np.uint8)


def skimage_canny_mask(gray_image: np.ndarray, *, sensitivity: float | None = None) -> np.ndarray:
    sensitivity_value = (
        DEFAULT_GEOMETRY_SENSITIVITY
        if sensitivity is None
        else clamp_geometry_sensitivity(sensitivity)
    )
    low_threshold = max(0.01, 0.075 - 0.05 * sensitivity_value)
    high_threshold = max(low_threshold + 0.02, 0.23 - 0.15 * sensitivity_value)
    return np.asarray(
        canny(
            gray_image.astype(float, copy=False),
            sigma=2.0,
            low_threshold=low_threshold,
            high_threshold=high_threshold,
        ),
        dtype=bool,
    )


def blur_tolerant_canny_mask(gray_image: np.ndarray, *, sensitivity: float | None = None) -> np.ndarray:
    sensitivity_value = (
        DEFAULT_GEOMETRY_SENSITIVITY
        if sensitivity is None
        else clamp_geometry_sensitivity(sensitivity)
    )
    gray_u8 = grayscale_to_uint8(gray_image)
    if min(gray_u8.shape) >= 5:
        blurred = cv2.GaussianBlur(gray_u8, (0, 0), 1.8 + 2.2 * (1.0 - sensitivity_value))
    else:
        blurred = gray_u8
    return np.asarray(
        canny(
            blurred.astype(np.float64) / 255.0,
            sigma=1.1 + 1.9 * (1.0 - sensitivity_value),
            low_threshold=max(0.01, 0.05 - 0.03 * sensitivity_value),
            high_threshold=max(0.04, 0.18 - 0.10 * sensitivity_value),
        ),
        dtype=bool,
    )


def large_transition_line_mask(gray_image: np.ndarray, *, sensitivity: float | None = None) -> np.ndarray:
    """Find either polarity of a broad, blurred intensity transition.

    The cleanroom line roles sit on boundaries between large dark and bright
    regions, rather than on isolated one-pixel strokes.  Multi-scale Canny
    masks retain the transition centre after substantial optical blur, while
    quantile-derived thresholds avoid assuming a fixed dark-to-bright polarity
    or absolute contrast.  A small close bridges specks; the Hough stage owns
    longer gaps.
    """

    sensitivity_value = (
        DEFAULT_GEOMETRY_SENSITIVITY
        if sensitivity is None
        else clamp_geometry_sensitivity(sensitivity)
    )
    gray = np.nan_to_num(
        gray_image.astype(np.float64, copy=False),
        nan=0.0,
        posinf=1.0,
        neginf=0.0,
    )
    if not gray.size or float(gray.max() - gray.min()) <= 1e-6:
        return np.zeros_like(gray, dtype=bool)

    low_value, high_value = np.quantile(gray, (0.01, 0.99))
    if float(high_value - low_value) > 1e-6:
        gray = np.clip((gray - low_value) / (high_value - low_value), 0.0, 1.0)
    gray_u8 = grayscale_to_uint8(gray)

    # The largest scale is intentionally well beyond the existing
    # blur_tolerant_hough path.  Higher sensitivity lowers the adaptive edge
    # threshold, not the blur scale, so the selector remains easy to reason
    # about in the lab UI.
    sigmas = (2.5, 5.0, 9.0)
    high_quantile = 0.96 - 0.10 * sensitivity_value
    combined = np.zeros_like(gray_u8, dtype=np.uint8)
    for sigma in sigmas:
        blurred = cv2.GaussianBlur(gray_u8, (0, 0), sigmaX=sigma, sigmaY=sigma)
        gradient_x = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
        gradient_y = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
        magnitude = cv2.magnitude(gradient_x, gradient_y)
        positive = magnitude[magnitude > 1e-6]
        if not positive.size:
            continue
        high_threshold = max(4.0, float(np.quantile(positive, high_quantile)))
        low_threshold = max(1.0, 0.35 * high_threshold)
        combined |= cv2.Canny(
            blurred,
            low_threshold,
            high_threshold,
            apertureSize=3,
            L2gradient=True,
        )

    if not combined.any():
        return combined.astype(bool)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    closed = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, kernel, iterations=1)
    return closed > 0


def gradient_magnitude(gray_image: np.ndarray) -> np.ndarray:
    gy, gx = np.gradient(gray_image.astype(float, copy=False))
    return np.hypot(gx, gy)


def clean_binary_mask(mask: np.ndarray) -> np.ndarray:
    if mask.size == 0:
        return mask.astype(bool)
    padded = np.pad(mask.astype(np.uint8), 1)
    neighbors = (
        padded[:-2, :-2]
        + padded[:-2, 1:-1]
        + padded[:-2, 2:]
        + padded[1:-1, :-2]
        + padded[1:-1, 1:-1]
        + padded[1:-1, 2:]
        + padded[2:, :-2]
        + padded[2:, 1:-1]
        + padded[2:, 2:]
    )
    return mask & (neighbors >= 2)


def _projection_lines(mask: np.ndarray, scale: int) -> list[VisionLine]:
    height, width = mask.shape
    lines: list[VisionLine] = []

    row_threshold = max(10, int(width * 0.18))
    row_groups = _consecutive_groups(np.flatnonzero(mask.sum(axis=1) >= row_threshold))
    for group in row_groups[:12]:
        rows = np.asarray(group)
        xs = np.flatnonzero(mask[rows].any(axis=0))
        if xs.size < row_threshold:
            continue
        y = float(rows.mean() * scale)
        lines.append(
            VisionLine(
                x1=float(xs.min() * scale),
                y1=y,
                x2=float(xs.max() * scale),
                y2=y,
                score=min(1.0, float(xs.size / max(width, 1))),
                label="horizontal",
            )
        )

    column_threshold = max(10, int(height * 0.18))
    column_groups = _consecutive_groups(np.flatnonzero(mask.sum(axis=0) >= column_threshold))
    for group in column_groups[:12]:
        columns = np.asarray(group)
        ys = np.flatnonzero(mask[:, columns].any(axis=1))
        if ys.size < column_threshold:
            continue
        x = float(columns.mean() * scale)
        lines.append(
            VisionLine(
                x1=x,
                y1=float(ys.min() * scale),
                x2=x,
                y2=float(ys.max() * scale),
                score=min(1.0, float(ys.size / max(height, 1))),
                label="vertical",
            )
        )
    return lines


def _component_lines(mask: np.ndarray, scale: int) -> list[VisionLine]:
    lines: list[VisionLine] = []
    for component in _connected_components(mask, min_pixels=18):
        xs, ys = component
        if xs.size < 18:
            continue
        width = float(xs.max() - xs.min() + 1)
        height = float(ys.max() - ys.min() + 1)
        if max(width, height) < 18:
            continue
        coords = np.column_stack((xs.astype(float), ys.astype(float)))
        center = coords.mean(axis=0)
        centered = coords - center
        cov = centered.T @ centered / max(len(coords) - 1, 1)
        values, vectors = np.linalg.eigh(cov)
        order = np.argsort(values)
        major = max(float(values[order[-1]]), 1e-9)
        minor = max(float(values[order[0]]), 1e-9)
        if major / minor < 10.0:
            continue
        direction = vectors[:, order[-1]]
        projection = centered @ direction
        start = center + direction * projection.min()
        end = center + direction * projection.max()
        if float(np.linalg.norm(end - start)) < 24.0:
            continue
        lines.append(
            VisionLine(
                x1=float(start[0] * scale),
                y1=float(start[1] * scale),
                x2=float(end[0] * scale),
                y2=float(end[1] * scale),
                score=min(1.0, major / (major + minor)),
                label="component",
            )
        )
    return lines


def _component_circles(mask: np.ndarray, scale: int) -> list[VisionCircle]:
    circles: list[VisionCircle] = []
    for xs, ys in _connected_components(mask, min_pixels=24):
        width = float(xs.max() - xs.min() + 1)
        height = float(ys.max() - ys.min() + 1)
        radius = 0.25 * (width + height)
        if radius < 5.0:
            continue
        aspect = max(width, height) / max(min(width, height), 1.0)
        if aspect > 1.35:
            continue
        area = float(xs.size)
        circumference = max(2.0 * math.pi * radius, 1.0)
        fill_ratio = area / max(width * height, 1.0)
        if fill_ratio < 0.08 or fill_ratio > 0.85:
            continue
        circles.append(
            VisionCircle(
                x=float(0.5 * (xs.min() + xs.max()) * scale),
                y=float(0.5 * (ys.min() + ys.max()) * scale),
                radius=float(radius * scale),
                score=min(1.0, area / circumference),
                label="component",
            )
        )
    circles.sort(key=lambda circle: circle.score, reverse=True)
    return circles[:20]


def clamp_vacuum_gap_arc_fraction(value: float) -> float:
    return min(MAX_VACUUM_GAP_ARC_FRACTION, max(MIN_VACUUM_GAP_ARC_FRACTION, float(value)))


def _vacuum_gap_expected_coverage(gap_fraction: float) -> float:
    return max(0.5, 1.0 - clamp_vacuum_gap_arc_fraction(gap_fraction))


def _vacuum_gap_normalize_score(score: float, vacuum_gap_arc_fraction: float) -> float:
    if vacuum_gap_arc_fraction <= 0.0:
        return max(0.05, min(0.99, float(score)))
    return max(0.05, min(0.99, float(score) / _vacuum_gap_expected_coverage(vacuum_gap_arc_fraction)))


def _vacuum_gap_hough_threshold(base_threshold: float, vacuum_gap_arc_fraction: float) -> float:
    if vacuum_gap_arc_fraction <= 0.0:
        return float(base_threshold)
    return max(0.02, float(base_threshold) * _vacuum_gap_expected_coverage(vacuum_gap_arc_fraction))


def _incomplete_circle_arc_support(
    edge_mask: np.ndarray,
    center_x: float,
    center_y: float,
    radius: float,
    *,
    vacuum_gap_arc_fraction: float,
) -> float:
    """Score circumference edge support; with vacuum bias, tolerate one contiguous missing arc."""
    gap_fraction = clamp_vacuum_gap_arc_fraction(vacuum_gap_arc_fraction)
    if radius < 2.0 or edge_mask.size == 0:
        return 0.0
    sample_count = max(36, int(round(2.0 * math.pi * radius)))
    angles = np.linspace(0.0, 2.0 * math.pi, sample_count, endpoint=False)
    xs = np.round(center_x + radius * np.cos(angles)).astype(np.int32)
    ys = np.round(center_y + radius * np.sin(angles)).astype(np.int32)
    height, width = edge_mask.shape
    valid = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
    if not np.any(valid):
        return 0.0
    hits = np.zeros(sample_count, dtype=bool)
    hits[valid] = edge_mask[ys[valid], xs[valid]].astype(bool)
    coverage = float(np.mean(hits))
    if gap_fraction <= 0.0:
        return coverage

    # Prefer a single contiguous missing sector near the expected vacuum gap size.
    missing = ~hits
    doubled = np.concatenate([missing, missing])
    longest_gap = 0
    run = 0
    for value in doubled:
        if value:
            run += 1
            longest_gap = max(longest_gap, run)
        else:
            run = 0
    longest_gap = min(longest_gap, sample_count)
    gap_allow = max(1, int(round(gap_fraction * sample_count)))
    gap_excess = max(0, longest_gap - gap_allow) / float(sample_count)
    # Coverage near (1 - gap) with one compact gap ranks like a complete circle.
    adjusted = coverage / _vacuum_gap_expected_coverage(gap_fraction)
    compact_gap_bonus = 0.08 if longest_gap <= gap_allow + max(1, sample_count // 40) else 0.0
    return max(0.0, min(1.0, adjusted - 1.25 * gap_excess + compact_gap_bonus))


def _blur_tolerant_hough_circles(
    gray_image: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
    *,
    vacuum_gap_arc_fraction: float = DEFAULT_VACUUM_GAP_ARC_FRACTION,
) -> list[VisionCircle]:
    circles: list[VisionCircle] = []
    sensitivity = clamp_geometry_sensitivity(sensitivity)
    for bounds, roi in _rectangular_search_bounds(gray_image.shape, rois, scale):
        x1, y1, x2, y2 = bounds
        crop = grayscale_to_uint8(gray_image[y1:y2, x1:x2])
        if crop.size == 0:
            continue
        blurred = cv2.GaussianBlur(crop, (0, 0), 2.0 + 2.0 * (1.0 - sensitivity))
        edges = canny(
            blurred.astype(np.float64) / 255.0,
            sigma=1.1 + 1.9 * (1.0 - sensitivity),
            low_threshold=max(0.01, 0.05 - 0.03 * sensitivity),
            high_threshold=max(0.04, 0.18 - 0.10 * sensitivity),
        )
        roi_radius = max(5.0, 0.5 * min(roi.width, roi.height) / max(scale, 1))
        if vacuum_gap_arc_fraction:
            min_radius = max(4, int(0.28 * roi_radius))
            max_radius = max(min_radius + 2, int(1.70 * roi_radius))
            peak_spacing = max(4, int(0.22 * roi_radius))
        else:
            min_radius = max(4, int(0.30 * roi_radius))
            max_radius = max(min_radius + 2, int(1.65 * roi_radius))
            peak_spacing = max(4, int(0.25 * roi_radius))
        radius_step = max(1, int((max_radius - min_radius) / 24))
        hough_radii = np.arange(min_radius, max_radius + 1, radius_step)
        if hough_radii.size == 0:
            continue
        hough_res = hough_circle(edges.astype(bool), hough_radii)
        peak_threshold = _vacuum_gap_hough_threshold(
            0.05 + 0.16 * (1.0 - sensitivity),
            vacuum_gap_arc_fraction,
        )
        accums, centers_x, centers_y, radii = hough_circle_peaks(
            hough_res,
            hough_radii,
            total_num_peaks=8,
            min_xdistance=peak_spacing,
            min_ydistance=peak_spacing,
            threshold=peak_threshold,
        )
        roi_center_x = 0.5 * (roi.x1 + roi.x2)
        roi_center_y = 0.5 * (roi.y1 + roi.y2)
        crop_circles: list[VisionCircle] = []
        for accum, local_x, local_y, radius in zip(accums, centers_x, centers_y, radii):
            circle_x = (x1 + float(local_x)) * scale
            circle_y = (y1 + float(local_y)) * scale
            circle_radius = float(radius) * scale
            if not point_in_roi(circle_x, circle_y, roi):
                continue
            center_bonus = 1.0 - min(
                1.0,
                math.hypot(circle_x - roi_center_x, circle_y - roi_center_y)
                / max(roi_radius * scale * 2.5, 1.0),
            )
            arc_support = _incomplete_circle_arc_support(
                edges.astype(bool),
                float(local_x),
                float(local_y),
                float(radius),
                vacuum_gap_arc_fraction=vacuum_gap_arc_fraction,
            )
            accum_score = _vacuum_gap_normalize_score(float(accum), vacuum_gap_arc_fraction)
            if vacuum_gap_arc_fraction:
                score = max(
                    0.05,
                    min(0.99, 0.45 * accum_score + 0.30 * center_bonus + 0.25 * arc_support),
                )
            else:
                score = max(0.05, min(0.99, 0.65 * min(1.0, float(accum)) + 0.35 * center_bonus))
            crop_circles.append(
                VisionCircle(
                    x=float(circle_x),
                    y=float(circle_y),
                    radius=float(circle_radius),
                    score=float(score),
                    label="blur-tolerant hough",
                )
            )
        crop_circles.sort(key=lambda circle: circle.score, reverse=True)
        circles.extend(crop_circles[:3])
    return circles


def _library_hough_lines(
    mask: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    recognizer: VisionRecognizer,
    sensitivity: float,
) -> list[VisionLine]:
    if recognizer.mode in {"skimage_hough_sized", "blur_tolerant_hough"}:
        return _skimage_hough_lines(mask, rois, scale, sensitivity)
    if recognizer.mode == "large_transition_hough":
        return _large_transition_hough_lines(mask, rois, scale, sensitivity)
    return []


def _library_hough_circles(
    gray_image: np.ndarray,
    mask: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    recognizer: VisionRecognizer,
    sensitivity: float,
) -> list[VisionCircle]:
    if not rois:
        return []
    if recognizer.mode == "skimage_hough_sized":
        return _skimage_hough_circles(mask, rois, scale, sensitivity)
    if recognizer.mode == "blur_tolerant_hough":
        return _blur_tolerant_hough_circles(gray_image, rois, scale, sensitivity)
    return []


def _skimage_hough_lines(
    mask: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
) -> list[VisionLine]:
    sensitivity = clamp_geometry_sensitivity(sensitivity)
    lines: list[VisionLine] = []
    for bounds, _roi in _rectangular_search_bounds(mask.shape, rois, scale):
        x1, y1, x2, y2 = bounds
        crop = mask[y1:y2, x1:x2]
        if crop.size == 0 or not crop.any():
            continue
        crop_height, crop_width = crop.shape
        max_dimension = max(crop_width, crop_height)
        min_dimension = min(crop_width, crop_height)
        raw_lines = probabilistic_hough_line(
            crop,
            threshold=max(8, int((0.07 - 0.04 * sensitivity) * min_dimension)),
            line_length=max(8, int((0.24 - 0.14 * sensitivity) * max_dimension)),
            line_gap=max(3, int((0.01 + 0.07 * sensitivity) * max_dimension)),
        )
        for (local_x1, local_y1), (local_x2, local_y2) in raw_lines[:30]:
            length = math.hypot(local_x2 - local_x1, local_y2 - local_y1)
            lines.append(
                VisionLine(
                    x1=(x1 + float(local_x1)) * scale,
                    y1=(y1 + float(local_y1)) * scale,
                    x2=(x1 + float(local_x2)) * scale,
                    y2=(y1 + float(local_y2)) * scale,
                    score=min(1.0, length / max(crop_width, crop_height, 1)),
                    label="skimage hough",
                )
            )
    return lines


def _large_transition_hough_lines(
    mask: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
) -> list[VisionLine]:
    """Join long, possibly interrupted transition edges inside line ROIs."""

    sensitivity = clamp_geometry_sensitivity(sensitivity)
    lines: list[VisionLine] = []
    for bounds, roi in _rectangular_search_bounds(mask.shape, rois, scale):
        x1, y1, x2, y2 = bounds
        crop = mask[y1:y2, x1:x2]
        if crop.size == 0 or not crop.any():
            continue
        crop_height, crop_width = crop.shape
        max_dimension = max(crop_width, crop_height)
        min_dimension = min(crop_width, crop_height)
        line_gap = max(5, int((0.08 + 0.14 * sensitivity) * max_dimension))
        raw_lines = probabilistic_hough_line(
            crop,
            threshold=max(5, int((0.045 - 0.025 * sensitivity) * min_dimension)),
            line_length=max(6, int((0.16 - 0.10 * sensitivity) * max_dimension)),
            line_gap=line_gap,
            rng=0,
        )
        crop_lines: list[VisionLine] = []
        for (local_x1, local_y1), (local_x2, local_y2) in raw_lines[:60]:
            length = math.hypot(local_x2 - local_x1, local_y2 - local_y1)
            support = _line_mask_support(
                crop,
                float(local_x1),
                float(local_y1),
                float(local_x2),
                float(local_y2),
            )
            length_ratio = min(1.0, length / max(max_dimension, 1))
            score = min(1.0, length_ratio * (0.35 + 0.65 * support))
            crop_lines.append(
                VisionLine(
                    x1=(x1 + float(local_x1)) * scale,
                    y1=(y1 + float(local_y1)) * scale,
                    x2=(x1 + float(local_x2)) * scale,
                    y2=(y1 + float(local_y2)) * scale,
                    score=score,
                    label="large-transition hough",
                )
            )
        lines.extend(
            _merge_axis_aligned_hough_lines(
                crop_lines,
                roi,
                line_gap * scale,
                label="large-transition hough",
            )
        )
    return lines


def _line_mask_support(
    mask: np.ndarray,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    radius: int = 2,
) -> float:
    sample_count = max(2, int(math.ceil(math.hypot(x2 - x1, y2 - y1))) + 1)
    xs = np.rint(np.linspace(x1, x2, sample_count)).astype(int)
    ys = np.rint(np.linspace(y1, y2, sample_count)).astype(int)
    supported = np.zeros(sample_count, dtype=bool)
    for offset_y in range(-radius, radius + 1):
        sample_y = np.clip(ys + offset_y, 0, mask.shape[0] - 1)
        for offset_x in range(-radius, radius + 1):
            sample_x = np.clip(xs + offset_x, 0, mask.shape[1] - 1)
            supported |= mask[sample_y, sample_x]
    return float(supported.mean())


def _skimage_hough_circles(
    mask: np.ndarray,
    rois: tuple[VisionROI, ...],
    scale: int,
    sensitivity: float,
) -> list[VisionCircle]:
    sensitivity = clamp_geometry_sensitivity(sensitivity)
    circles: list[VisionCircle] = []
    for bounds, roi in _rectangular_search_bounds(mask.shape, rois, scale):
        x1, y1, x2, y2 = bounds
        crop = mask[y1:y2, x1:x2]
        if crop.size == 0 or not crop.any():
            continue
        roi_radius = max(5.0, 0.5 * min(roi.width, roi.height) / max(scale, 1))
        min_radius = max(4, int(0.70 * roi_radius))
        max_radius = max(min_radius + 2, int(1.30 * roi_radius))
        min_distance = max(4, int(0.45 * roi_radius))
        radius_step = max(1, int((max_radius - min_radius) / 24))
        hough_radii = np.arange(min_radius, max_radius + 1, radius_step)
        if hough_radii.size == 0:
            continue
        hough_res = hough_circle(crop.astype(bool), hough_radii)
        accums, centers_x, centers_y, radii = hough_circle_peaks(
            hough_res,
            hough_radii,
            total_num_peaks=8,
            min_xdistance=min_distance,
            min_ydistance=min_distance,
            threshold=0.08 + 0.18 * (1.0 - sensitivity),
        )
        crop_circles: list[VisionCircle] = []
        for accum, local_x, local_y, radius in zip(accums, centers_x, centers_y, radii):
            circle_x = (x1 + float(local_x)) * scale
            circle_y = (y1 + float(local_y)) * scale
            circle_radius = float(radius) * scale
            if not point_in_roi(circle_x, circle_y, roi):
                continue
            score = _circle_roi_prior_score(
                circle_x,
                circle_y,
                circle_radius,
                roi,
                roi_radius,
                scale,
                base_score=min(1.0, float(accum)),
            )
            crop_circles.append(
                VisionCircle(
                    x=float(circle_x),
                    y=float(circle_y),
                    radius=float(circle_radius),
                    score=float(score),
                    label="skimage hough size-prior",
                )
            )
        crop_circles.sort(key=lambda circle: circle.score, reverse=True)
        circles.extend(crop_circles)
    return circles


def _circle_roi_prior_score(
    circle_x: float,
    circle_y: float,
    circle_radius: float,
    roi: VisionROI,
    roi_radius: float,
    scale: int,
    *,
    base_score: float,
) -> float:
    roi_center_x = 0.5 * (roi.x1 + roi.x2)
    roi_center_y = 0.5 * (roi.y1 + roi.y2)
    target_radius = roi_radius * max(scale, 1)
    radius_error = abs(circle_radius - target_radius) / max(target_radius, 1.0)
    center_error = math.hypot(circle_x - roi_center_x, circle_y - roi_center_y) / max(target_radius, 1.0)
    prior_score = 1.0 - 0.62 * min(radius_error, 1.0) - 0.25 * min(center_error, 1.0)
    return max(0.05, min(0.99, 0.55 * min(max(base_score, 0.0), 1.0) + 0.45 * prior_score))


def _merge_axis_aligned_hough_lines(
    lines: list[VisionLine],
    roi: VisionROI,
    max_gap: float,
    *,
    label: str = "opencv hough",
) -> list[VisionLine]:
    if len(lines) <= 1:
        return lines

    angle_tolerance = 0.18
    max_gap = max(4.0, float(max_gap))
    coord_tolerance = max(5.0, min(18.0, 0.35 * max_gap))
    horizontal: list[tuple[float, float, float, float, float]] = []
    vertical: list[tuple[float, float, float, float, float]] = []
    other: list[VisionLine] = []

    for line in lines:
        dx = line.x2 - line.x1
        dy = line.y2 - line.y1
        length = math.hypot(dx, dy)
        if length <= 0.0:
            continue
        angle = math.atan2(dy, dx)
        horizontal_delta = min(abs(angle), abs(math.pi - abs(angle)))
        vertical_delta = abs(abs(angle) - math.pi / 2.0)
        if horizontal_delta <= angle_tolerance:
            horizontal.append(
                (
                    0.5 * (line.y1 + line.y2),
                    min(line.x1, line.x2),
                    max(line.x1, line.x2),
                    line.score,
                    length,
                )
            )
        elif vertical_delta <= angle_tolerance:
            vertical.append(
                (
                    0.5 * (line.x1 + line.x2),
                    min(line.y1, line.y2),
                    max(line.y1, line.y2),
                    line.score,
                    length,
                )
            )
        else:
            other.append(line)

    merged = [
        *_merge_axis_line_entries(
            horizontal,
            roi,
            max_gap,
            coord_tolerance,
            horizontal=True,
            label=label,
        ),
        *_merge_axis_line_entries(
            vertical,
            roi,
            max_gap,
            coord_tolerance,
            horizontal=False,
            label=label,
        ),
        *other,
    ]
    return merged or lines


def _merge_axis_line_entries(
    entries: list[tuple[float, float, float, float, float]],
    roi: VisionROI,
    max_gap: float,
    coord_tolerance: float,
    *,
    horizontal: bool,
    label: str,
) -> list[VisionLine]:
    if not entries:
        return []

    clusters: list[list[tuple[float, float, float, float, float]]] = []
    for entry in sorted(entries, key=lambda item: item[0]):
        if not clusters:
            clusters.append([entry])
            continue
        current = clusters[-1]
        average_coord = sum(item[0] * item[4] for item in current) / max(
            sum(item[4] for item in current),
            1e-9,
        )
        if abs(entry[0] - average_coord) <= coord_tolerance:
            current.append(entry)
        else:
            clusters.append([entry])

    result: list[VisionLine] = []
    for cluster in clusters:
        intervals = sorted(cluster, key=lambda item: item[1])
        current_start = intervals[0][1]
        current_end = intervals[0][2]
        weighted_coord_sum = intervals[0][0] * intervals[0][4]
        weight_sum = intervals[0][4]
        best_score = intervals[0][3]

        def flush_interval() -> None:
            if current_end <= current_start:
                return
            coord = weighted_coord_sum / max(weight_sum, 1e-9)
            span = current_end - current_start
            target_span = max(roi.width if horizontal else roi.height, 1.0)
            score = min(1.0, max(best_score, span / target_span))
            if horizontal:
                result.append(
                    VisionLine(
                        x1=float(current_start),
                        y1=float(coord),
                        x2=float(current_end),
                        y2=float(coord),
                        score=score,
                        label=label,
                    )
                )
            else:
                result.append(
                    VisionLine(
                        x1=float(coord),
                        y1=float(current_start),
                        x2=float(coord),
                        y2=float(current_end),
                        score=score,
                        label=label,
                    )
                )

        for coord, start, end, score, length in intervals[1:]:
            if start - current_end <= max_gap:
                current_end = max(current_end, end)
                weighted_coord_sum += coord * length
                weight_sum += length
                best_score = max(best_score, score)
            else:
                flush_interval()
                current_start = start
                current_end = end
                weighted_coord_sum = coord * length
                weight_sum = length
                best_score = score
        flush_interval()
    return result


def _rectangular_search_bounds(
    image_shape: tuple[int, int],
    rois: tuple[VisionROI, ...],
    scale: int,
) -> list[tuple[tuple[int, int, int, int], VisionROI]]:
    height, width = image_shape
    if not rois:
        return []
    bounds: list[tuple[tuple[int, int, int, int], VisionROI]] = []
    for roi in rois:
        normalized = roi.normalized
        x1 = max(0, int(math.floor(normalized.x1 / max(scale, 1))))
        y1 = max(0, int(math.floor(normalized.y1 / max(scale, 1))))
        x2 = min(width, int(math.ceil(normalized.x2 / max(scale, 1))) + 1)
        y2 = min(height, int(math.ceil(normalized.y2 / max(scale, 1))) + 1)
        if x2 - x1 < 3 or y2 - y1 < 3:
            continue
        bounds.append(((x1, y1, x2, y2), normalized))
    return bounds


def _dedupe_circles(circles: list[VisionCircle]) -> list[VisionCircle]:
    result: list[VisionCircle] = []
    for circle in sorted(
        circles,
        key=lambda item: (0 if item.label == "component" else 1, item.score),
        reverse=True,
    ):
        duplicate = False
        for existing in result:
            center_delta = math.hypot(circle.x - existing.x, circle.y - existing.y)
            radius_delta = abs(circle.radius - existing.radius)
            if center_delta < max(6.0, 0.18 * max(circle.radius, existing.radius)) and radius_delta < max(
                5.0,
                0.20 * existing.radius,
            ):
                duplicate = True
                break
        if duplicate:
            continue
        result.append(circle)
        if len(result) >= 20:
            break
    return result


def _connected_components(mask: np.ndarray, min_pixels: int) -> list[tuple[np.ndarray, np.ndarray]]:
    height, width = mask.shape
    visited = np.zeros(mask.shape, dtype=bool)
    components: list[tuple[np.ndarray, np.ndarray]] = []
    true_pixels = np.argwhere(mask)
    for y0, x0 in true_pixels:
        if visited[y0, x0]:
            continue
        stack = [(int(y0), int(x0))]
        visited[y0, x0] = True
        xs: list[int] = []
        ys: list[int] = []
        while stack:
            y, x = stack.pop()
            xs.append(x)
            ys.append(y)
            for neighbor_y in range(max(0, y - 1), min(height, y + 2)):
                for neighbor_x in range(max(0, x - 1), min(width, x + 2)):
                    if visited[neighbor_y, neighbor_x] or not mask[neighbor_y, neighbor_x]:
                        continue
                    visited[neighbor_y, neighbor_x] = True
                    stack.append((neighbor_y, neighbor_x))
        if len(xs) >= min_pixels:
            components.append((np.asarray(xs), np.asarray(ys)))
    return components


def _consecutive_groups(values: np.ndarray) -> list[list[int]]:
    if values.size == 0:
        return []
    groups: list[list[int]] = [[int(values[0])]]
    for value in values[1:]:
        current = int(value)
        if current == groups[-1][-1] + 1:
            groups[-1].append(current)
        else:
            groups.append([current])
    return groups


def _dedupe_lines(lines: list[VisionLine]) -> list[VisionLine]:
    result: list[VisionLine] = []
    for line in sorted(lines, key=lambda item: item.score, reverse=True):
        midpoint = (0.5 * (line.x1 + line.x2), 0.5 * (line.y1 + line.y2))
        angle = math.atan2(line.y2 - line.y1, line.x2 - line.x1)
        duplicate = False
        for existing in result:
            existing_midpoint = (
                0.5 * (existing.x1 + existing.x2),
                0.5 * (existing.y1 + existing.y2),
            )
            existing_angle = math.atan2(existing.y2 - existing.y1, existing.x2 - existing.x1)
            angle_delta = abs(math.atan2(math.sin(angle - existing_angle), math.cos(angle - existing_angle)))
            midpoint_delta = math.hypot(midpoint[0] - existing_midpoint[0], midpoint[1] - existing_midpoint[1])
            if midpoint_delta < 8.0 and min(angle_delta, abs(math.pi - angle_delta)) < 0.12:
                duplicate = True
                break
        if not duplicate:
            result.append(line)
        if len(result) >= 30:
            break
    return result


class VisionRecognitionLab(tk.Toplevel):
    """Cleanroom-only UI for current capture pictures, ROIs, and recognizers."""

    def __init__(
        self,
        master: tk.Misc | None = None,
        *,
        image_root: str | Path = DEFAULT_STANDARD_POSITION_IMAGE_ROOT,
        authority_run_root: str | Path | None = DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_ROOT,
        authority_chip_name: str = DEFAULT_STRUCTURAL_ANCHOR_AUTHORITY_CHIP,
        captured_image_path: str | Path | None = None,
        session_done_callback: Callable[[], None] | None = None,
        show_session_done_button: bool = False,
        initial_session: dict[str, Any] | None = None,
        capture_id: str | None = None,
    ) -> None:
        super().__init__(master)
        self.image_root = Path(image_root)
        self.authority_run_root = Path(authority_run_root) if authority_run_root is not None else None
        if authority_chip_name not in STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS:
            raise ValueError(f"unknown three-chip authority selection: {authority_chip_name}")
        self.authority_chip_name = authority_chip_name
        self._authority_run_display_to_chip = {
            f"{chip_name} | {STRUCTURAL_ANCHOR_AUTHORITY_CHIP_RUNS[chip_name]}": chip_name
            for chip_name in STRUCTURAL_ANCHOR_AUTHORITY_CHIP_ORDER
        }
        self._captured_image_path = Path(captured_image_path) if captured_image_path is not None else None
        self._session_done_callback = session_done_callback
        self._show_session_done_button = show_session_done_button
        # The standalone authority-image lab is an exploratory tool: locate the
        # chip silhouette first, then wait for the operator to draw the ROI in
        # which shapes should be recognized. Captured production sessions keep
        # their established automatic ROI contract.
        self._manual_roi_detection_mode = self._captured_image_path is None
        self._initial_session = deepcopy(initial_session) if isinstance(initial_session, dict) else None
        self._capture_id = str(capture_id or "").strip()
        self._feature_role_options = feature_role_options_for_capture(self._capture_id)
        self._feature_role_keys = tuple(role for role, _label in self._feature_role_options)
        self._feature_role_display_values = tuple(label for _role, label in self._feature_role_options)
        self._session_saved = False
        self._session_cancelled = False
        self._session_skipped = False
        self._loaded_run_directory: Path | None = None
        self.library = VisionPositionLibrary(positions=(), images=())
        self._position_display_to_id: dict[str, str] = {}
        self._image_item_to_image: dict[str, VisionPositionImage] = {}
        self._current_images: tuple[VisionPositionImage, ...] = ()
        self._selected_image: VisionPositionImage | None = None
        self._source_gray_image: np.ndarray | None = None
        self._source_photo_image: tk.PhotoImage | None = None
        self._photo_image: tk.PhotoImage | None = None
        self._image_canvas_item: int | None = None
        self._display_origin = (0, 0)
        self._display_subsample = 1.0
        self._view_scale: float | None = None
        self._fit_to_window = True
        self._rois: list[VisionROI] = []
        self._roi_drag: dict[str, float | str] | None = None
        self._roi_preview_item: int | None = None
        self._canvas_pan_active = False
        self._pending_recognition_after_id: str | None = None
        self._geometry_recognizer_display_to_name = {
            CLEANROOM_AUTOMATIC_RECOGNIZER_LABEL: "",
            **{
                recognizer.display_name: recognizer.name
                for recognizer in RECOGNIZERS
                if recognizer.name in GEOMETRY_RECOGNIZER_NAMES
            },
        }
        self._recognizer_display_to_name = self._geometry_recognizer_display_to_name
        self._predicted_roi_recognizer_display_to_name = {
            RECOGNIZER_BY_NAME[name].display_name: name
            for name in PREDICTED_ROI_RECOGNIZER_NAMES
        }
        self._recognition_result: VisionRecognitionResult | None = None
        self._recognition_tree_items: dict[str, VisionRecognitionTreeItem] = {}
        # Keep production helpers for the initial cleanroom view. Once the
        # operator chooses a dropdown recognizer, run that recognizer alone so
        # its result is not replaced or mixed with legacy detections.
        self._recognizer_explicitly_selected = False
        self._recognition_item_role_overrides: dict[str, str] = {}
        self._selected_recognition_item_ids: set[str] = set()
        self._selected_recognition_item_order: list[str] = []
        self._active_recognition_item_ids: set[str] = set()
        self._roi_role_hints: dict[int, str] = {}
        self._predicted_active_roi_indices: set[int] = set()
        self._structural_anchor: StructuralAnchor | None = None

        review_context = CAPTURE_REVIEW_CONTEXT_LABELS.get(self._capture_id)
        self.title(
            f"{VISION_RECOGNITION_LAB_TITLE} - {self._capture_id} - {review_context}"
            if review_context
            else VISION_RECOGNITION_LAB_TITLE
        )
        self.minsize(1040, 680)
        self.geometry("1180x760")
        self._build_ui()
        if self._captured_image_path is not None:
            self.load_captured_image(self._captured_image_path)
            if self._initial_session:
                self.preload_review_session(self._initial_session)
        else:
            self.reload_library()

    def _build_ui(self) -> None:
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        style = ttk.Style(self)
        style.configure("LabTitle.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("SectionTitle.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Muted.TLabel", foreground="#5b6573")
        style.configure("Status.TLabel", padding=(8, 6))

        top = ttk.Frame(self, padding=(10, 8, 10, 6))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(0, weight=1)

        ttk.Label(top, text="Vision Recognition Lab", style="LabTitle.TLabel").grid(
            row=0,
            column=0,
            sticky="w",
        )
        ttk.Label(
            top,
            text="Three-run structural-anchor and ROI review",
            style="Muted.TLabel",
        ).grid(row=0, column=1, sticky="e")

        navigation = ttk.Frame(top)
        navigation.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        navigation.columnconfigure(1, weight=2)
        navigation.columnconfigure(4, weight=3)

        ttk.Label(navigation, text="Run").grid(row=0, column=0, padx=(0, 5), sticky="w")
        self.authority_run_var = tk.StringVar(
            value=next(
                display
                for display, chip_name in self._authority_run_display_to_chip.items()
                if chip_name == self.authority_chip_name
            )
        )
        self.authority_run_combobox = ttk.Combobox(
            navigation,
            textvariable=self.authority_run_var,
            values=tuple(self._authority_run_display_to_chip),
            state="readonly",
            width=42,
        )
        self.authority_run_combobox.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self.authority_run_combobox.bind("<<ComboboxSelected>>", self._on_authority_run_selected)
        self.reference_button = ttk.Button(navigation, text="Reload", command=self._show_reference_pictures)
        self.reference_button.grid(row=0, column=2, sticky="w", padx=(0, 14))

        ttk.Label(navigation, text="Capture").grid(row=0, column=3, padx=(0, 5), sticky="w")
        self.position_var = tk.StringVar(value="")
        self.position_combobox = ttk.Combobox(
            navigation,
            textvariable=self.position_var,
            state="readonly",
            width=46,
        )
        self.position_combobox.grid(row=0, column=4, sticky="ew", padx=(0, 6))
        self.position_combobox.bind("<<ComboboxSelected>>", self._on_position_selected)
        self.refresh_button = ttk.Button(navigation, text="Refresh", command=self.reload_library)
        self.refresh_button.grid(row=0, column=5, sticky="e")
        # Kept as an attribute for captured-session state management, but not
        # exposed: the standalone lab is deliberately limited to the three
        # authority runs and cannot browse older saved runs.
        self.load_run_button = ttk.Button(top, text="Other runs disabled", state="disabled")

        self.position_summary_var = tk.StringVar(value="")
        self.position_summary_label = ttk.Label(
            top,
            textvariable=self.position_summary_var,
            anchor="w",
            style="Muted.TLabel",
        )
        self.position_summary_label.grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(4, 0),
        )

        main = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        main.grid(row=1, column=0, sticky="nsew", padx=10, pady=(0, 4))

        image_panel = ttk.Frame(main, padding=(0, 0, 8, 0))
        image_panel.rowconfigure(1, weight=1)
        image_panel.columnconfigure(0, weight=1)
        main.add(image_panel, weight=5)

        self.show_silhouette_overlay_var = tk.BooleanVar(value=True)
        self.show_feature_bounds_overlay_var = tk.BooleanVar(value=True)
        self.show_predicted_roi_overlay_var = tk.BooleanVar(value=True)
        self.show_detection_overlay_var = tk.BooleanVar(value=True)
        image_toolbar = ttk.Frame(image_panel)
        image_toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        image_toolbar.columnconfigure(1, weight=1)
        ttk.Label(image_toolbar, text="Image", style="SectionTitle.TLabel").grid(
            row=0,
            column=0,
            sticky="w",
        )
        ttk.Label(
            image_toolbar,
            text=(
                "Cyan: silhouette    Yellow: feature bounds    "
                "Violet: predicted ROI    Orange: your ROI"
            ),
            style="Muted.TLabel",
        ).grid(row=0, column=1, sticky="w", padx=(12, 8))
        ttk.Checkbutton(
            image_toolbar,
            text="Cyan",
            variable=self.show_silhouette_overlay_var,
            command=self._render_current_image,
            style="Toolbutton",
        ).grid(row=0, column=2, sticky="e", padx=(0, 3))
        ttk.Checkbutton(
            image_toolbar,
            text="Yellow",
            variable=self.show_feature_bounds_overlay_var,
            command=self._render_current_image,
            style="Toolbutton",
        ).grid(row=0, column=3, sticky="e", padx=(0, 3))
        ttk.Checkbutton(
            image_toolbar,
            text="Violet",
            variable=self.show_predicted_roi_overlay_var,
            command=self._render_current_image,
            style="Toolbutton",
        ).grid(row=0, column=4, sticky="e", padx=(0, 8))
        ttk.Checkbutton(
            image_toolbar,
            text="Detections",
            variable=self.show_detection_overlay_var,
            command=self._render_current_image,
            style="Toolbutton",
        ).grid(row=0, column=5, sticky="e", padx=(0, 8))
        ttk.Button(image_toolbar, text="-", width=3, command=self._zoom_out).grid(
            row=0,
            column=6,
            sticky="e",
        )
        ttk.Button(image_toolbar, text="Fit", width=5, command=self._fit_image_to_window).grid(
            row=0,
            column=7,
            sticky="e",
            padx=3,
        )
        ttk.Button(image_toolbar, text="100%", width=6, command=self._show_actual_size).grid(
            row=0,
            column=8,
            sticky="e",
        )
        ttk.Button(image_toolbar, text="+", width=3, command=self._zoom_in).grid(
            row=0,
            column=9,
            sticky="e",
            padx=(3, 0),
        )

        canvas_frame = ttk.Frame(image_panel)
        canvas_frame.grid(row=1, column=0, sticky="nsew")
        canvas_frame.rowconfigure(0, weight=1)
        canvas_frame.columnconfigure(0, weight=1)
        self.image_canvas = tk.Canvas(
            canvas_frame,
            background="#101318",
            highlightthickness=0,
        )
        self.image_canvas.grid(row=0, column=0, sticky="nsew")
        self.image_canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.image_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.image_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.image_canvas.bind("<ButtonPress-2>", self._on_canvas_pan_press)
        self.image_canvas.bind("<B2-Motion>", self._on_canvas_pan_drag)
        self.image_canvas.bind("<ButtonRelease-2>", self._on_canvas_pan_release)
        self.image_canvas.bind("<ButtonPress-3>", self._on_canvas_pan_press)
        self.image_canvas.bind("<B3-Motion>", self._on_canvas_pan_drag)
        self.image_canvas.bind("<ButtonRelease-3>", self._on_canvas_pan_release)
        self.image_canvas.bind("<MouseWheel>", self._on_canvas_mouse_wheel)
        self.image_canvas.bind("<Button-4>", self._on_canvas_mouse_wheel)
        self.image_canvas.bind("<Button-5>", self._on_canvas_mouse_wheel)
        self.image_canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas_x_scroll = ttk.Scrollbar(canvas_frame, orient=tk.HORIZONTAL, command=self.image_canvas.xview)
        self.canvas_y_scroll = ttk.Scrollbar(canvas_frame, orient=tk.VERTICAL, command=self.image_canvas.yview)
        self.canvas_x_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas_y_scroll.grid(row=0, column=1, sticky="ns")
        self.image_canvas.configure(
            xscrollcommand=self._set_canvas_xscroll,
            yscrollcommand=self._set_canvas_yscroll,
        )

        self.image_status_var = tk.StringVar(value="")
        image_footer = ttk.Frame(image_panel)
        image_footer.grid(row=2, column=0, sticky="ew", pady=(5, 0))
        image_footer.columnconfigure(0, weight=1)
        ttk.Label(image_footer, textvariable=self.image_status_var, anchor="w").grid(
            row=0,
            column=0,
            sticky="ew",
        )
        ttk.Label(
            image_footer,
            text=(
                "Wheel: zoom  |  Middle/right drag: pan  |  "
                "Click detection: select  |  Drag empty area: draw ROI"
            ),
            style="Muted.TLabel",
        ).grid(row=0, column=1, sticky="e", padx=(8, 0))

        sidebar = ttk.Frame(main, padding=(8, 0, 0, 0), width=380)
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(0, weight=1)
        main.add(sidebar, weight=0)

        self.inspector_notebook = ttk.Notebook(sidebar)
        self.inspector_notebook.grid(row=0, column=0, sticky="nsew")
        roi_tab = ttk.Frame(self.inspector_notebook, padding=8)
        self.detection_tab = ttk.Frame(self.inspector_notebook, padding=8)
        self.inspector_notebook.add(roi_tab, text="ROIs")
        self.inspector_notebook.add(self.detection_tab, text="Detections")
        roi_tab.columnconfigure(0, weight=1)
        roi_tab.rowconfigure(2, weight=1)
        self.detection_tab.columnconfigure(0, weight=1)
        self.detection_tab.rowconfigure(1, weight=1)

        source_frame = ttk.LabelFrame(roi_tab, text="Current frame", padding=(6, 4))
        source_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        source_frame.rowconfigure(0, weight=1)
        source_frame.columnconfigure(0, weight=1)
        tree_frame = ttk.Frame(source_frame)
        tree_frame.grid(row=0, column=0, sticky="nsew")
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        self.image_tree = ttk.Treeview(
            tree_frame,
            columns=("batch", "file"),
            show="headings",
            selectmode="browse",
            height=3,
        )
        self.image_tree.heading("batch", text="Source")
        self.image_tree.heading("file", text="Image")
        self.image_tree.column("batch", width=92, stretch=False)
        self.image_tree.column("file", width=210, stretch=True)
        self.image_tree.grid(row=0, column=0, sticky="nsew")
        self.image_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.image_tree.yview)
        self.image_scroll.grid(row=0, column=1, sticky="ns")
        self.image_tree.configure(yscrollcommand=self.image_scroll.set)
        self.image_tree.bind("<<TreeviewSelect>>", self._on_image_selected)

        tools = ttk.LabelFrame(roi_tab, text="ROI tools", padding=(8, 6))
        tools.grid(row=1, column=0, sticky="ew")
        tools.columnconfigure(0, weight=1)
        tools.columnconfigure(1, weight=1)
        self.shape_tool_var = tk.StringVar(value="edges")
        ttk.Label(tools, text="Draw on image").grid(row=0, column=0, columnspan=2, sticky="w")
        for column, (label, value) in enumerate(CLEANROOM_UI_ROI_CHOICES):
            ttk.Radiobutton(
                tools,
                text=label,
                value=value,
                variable=self.shape_tool_var,
                command=self._on_tool_selected,
            ).grid(row=1, column=column, sticky="w", pady=(3, 1))
        roi_buttons = ttk.Frame(tools)
        roi_buttons.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        roi_buttons.columnconfigure(0, weight=1)
        roi_buttons.columnconfigure(1, weight=1)
        ttk.Button(roi_buttons, text="Clear ROIs", command=self.clear_rois).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 4),
        )
        self.roi_count_var = tk.StringVar(value="ROIs: 0")
        ttk.Label(roi_buttons, textvariable=self.roi_count_var, anchor="e").grid(row=0, column=1, sticky="ew")
        ttk.Separator(tools, orient=tk.HORIZONTAL).grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(8, 6),
        )
        ttk.Label(tools, text="Chip anchor", style="SectionTitle.TLabel").grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="w",
        )
        ttk.Label(
            tools,
            text=(
                "Cyan/yellow geometry comes from the current image. Violet boxes project "
                "reviewed ROI envelopes from that anchor. Choose an edge algorithm below, "
                "then run detection; predicted ROIs stay violet while your ROIs stay orange."
                if self._manual_roi_detection_mode
                else (
                    "Cyan/yellow geometry comes from the current image. Violet boxes are "
                    "anchor-projected ROI predictions; orange boxes are active ROIs."
                )
            ),
            style="Muted.TLabel",
            wraplength=310,
        ).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(2, 5))
        ttk.Label(tools, text="Edge algorithm").grid(
            row=6,
            column=0,
            sticky="w",
            padx=(0, 6),
        )
        default_predicted_recognizer = RECOGNIZER_BY_NAME[
            PREDICTED_ROI_RECOGNIZER_NAMES[0]
        ].display_name
        self.predicted_roi_recognizer_var = tk.StringVar(value=default_predicted_recognizer)
        self.predicted_roi_recognizer_combobox = ttk.Combobox(
            tools,
            textvariable=self.predicted_roi_recognizer_var,
            values=tuple(self._predicted_roi_recognizer_display_to_name),
            state="readonly",
            width=24,
        )
        self.predicted_roi_recognizer_combobox.grid(
            row=6,
            column=1,
            sticky="ew",
            pady=(0, 5),
        )
        ttk.Button(
            tools,
            text="Run edge detection in violet ROIs",
            command=self.run_predicted_roi_recognition,
        ).grid(row=7, column=0, columnspan=2, sticky="ew")
        ttk.Label(
            tools,
            text="Opens Detections; results remain unconfirmed. Use the toolbar toggle to hide them.",
            style="Muted.TLabel",
            wraplength=310,
        ).grid(row=8, column=0, columnspan=2, sticky="w", pady=(4, 0))

        default_recognizer = CLEANROOM_AUTOMATIC_RECOGNIZER_LABEL
        algorithm = ttk.LabelFrame(self.detection_tab, text="Recognition", padding=(8, 6))
        algorithm.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        algorithm.columnconfigure(1, weight=1)
        self.recognizer_var = tk.StringVar(value=default_recognizer)
        self.geometry_recognizer_label = ttk.Label(algorithm, text="Mode")
        self.geometry_recognizer_label.grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.recognizer_combobox = ttk.Combobox(
            algorithm,
            textvariable=self.recognizer_var,
            values=tuple(self._geometry_recognizer_display_to_name),
            state="readonly",
            width=26,
        )
        self.recognizer_combobox.grid(row=0, column=1, columnspan=2, sticky="ew", pady=(0, 5))
        self.recognizer_combobox.bind("<<ComboboxSelected>>", self._on_recognizer_selected)
        self.geometry_sensitivity_var = tk.DoubleVar(value=DEFAULT_GEOMETRY_SENSITIVITY)
        self.geometry_sensitivity_text_var = tk.StringVar(value=f"{DEFAULT_GEOMETRY_SENSITIVITY:.2f}")
        self.geometry_sensitivity_label = ttk.Label(algorithm, text="Sensitivity")
        self.geometry_sensitivity_label.grid(row=1, column=0, sticky="w", padx=(0, 6))
        self.geometry_sensitivity_frame = ttk.Frame(algorithm)
        self.geometry_sensitivity_frame.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(0, 5))
        self.geometry_sensitivity_frame.columnconfigure(0, weight=1)
        self.geometry_sensitivity_scale = ttk.Scale(
            self.geometry_sensitivity_frame,
            from_=MIN_GEOMETRY_SENSITIVITY,
            to=MAX_GEOMETRY_SENSITIVITY,
            orient=tk.HORIZONTAL,
            variable=self.geometry_sensitivity_var,
            command=self._on_geometry_sensitivity_changed,
        )
        self.geometry_sensitivity_scale.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.geometry_sensitivity_scale.bind("<Button-1>", self._on_geometry_sensitivity_scale_mouse)
        self.geometry_sensitivity_scale.bind("<B1-Motion>", self._on_geometry_sensitivity_scale_mouse)
        self.geometry_sensitivity_entry = ttk.Entry(
            self.geometry_sensitivity_frame,
            textvariable=self.geometry_sensitivity_text_var,
            width=6,
            justify="right",
        )
        self.geometry_sensitivity_entry.grid(row=0, column=1, sticky="e")
        self.geometry_sensitivity_entry.bind("<Return>", self._on_geometry_sensitivity_entry_commit)
        self.geometry_sensitivity_entry.bind("<KP_Enter>", self._on_geometry_sensitivity_entry_commit)
        self.geometry_sensitivity_entry.bind("<FocusOut>", self._on_geometry_sensitivity_entry_commit)
        ttk.Button(algorithm, text="Run detection", command=self.run_recognition).grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            padx=(0, 4),
        )
        ttk.Button(algorithm, text="Clear", command=self.clear_recognition).grid(
            row=2,
            column=2,
            sticky="ew",
        )
        self.skip_coarse_button: ttk.Button | None = None
        result_frame = ttk.LabelFrame(self.detection_tab, text="Detected features", padding=(6, 4))
        result_frame.grid(row=1, column=0, sticky="nsew")
        result_frame.rowconfigure(0, weight=1)
        result_frame.columnconfigure(0, weight=1)
        self.recognition_tree = ttk.Treeview(
            result_frame,
            columns=("use", "roi", "type", "role", "target", "score"),
            displaycolumns=("use", "roi", "type", "role", "score"),
            show="headings",
            selectmode="extended",
            height=10,
        )
        self.recognition_tree.heading("use", text="Use")
        self.recognition_tree.heading("roi", text="ROI")
        self.recognition_tree.heading("type", text="Kind")
        self.recognition_tree.heading("role", text="Role")
        self.recognition_tree.heading("target", text="Target")
        self.recognition_tree.heading("score", text="Score")
        self.recognition_tree.column("use", width=38, stretch=False)
        self.recognition_tree.column("roi", width=40, stretch=False)
        self.recognition_tree.column("type", width=52, stretch=False)
        self.recognition_tree.column("role", width=155, stretch=True)
        self.recognition_tree.column("target", width=0, stretch=False)
        self.recognition_tree.column("score", width=48, stretch=False)
        self.recognition_tree.grid(row=0, column=0, sticky="nsew")
        result_scroll = ttk.Scrollbar(result_frame, orient=tk.VERTICAL, command=self.recognition_tree.yview)
        result_scroll.grid(row=0, column=1, sticky="ns")
        self.recognition_tree.configure(yscrollcommand=result_scroll.set)
        self.recognition_tree.bind("<<TreeviewSelect>>", self._on_recognition_tree_selected)
        self.recognition_tree.bind("<Double-1>", self._use_selected_recognition_row)
        self.recognition_tree.bind("<Return>", self._use_selected_recognition_row)

        recognition_actions = ttk.Frame(result_frame)
        recognition_actions.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        recognition_actions.columnconfigure(0, weight=1)
        recognition_actions.columnconfigure(1, weight=1)
        recognition_actions.columnconfigure(2, weight=0)
        ttk.Button(recognition_actions, text="Use selected", command=self._use_selected_recognition_row).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=(0, 4),
        )
        ttk.Button(recognition_actions, text="Deselect", command=self._clear_selected_recognition_roi).grid(
            row=0,
            column=1,
            sticky="ew",
            padx=(0, 4),
        )
        review_context = CAPTURE_REVIEW_CONTEXT_LABELS.get(self._capture_id)
        role_row = 2
        self.feature_role_context_var = tk.StringVar(
            value=f"Review target: {review_context}" if review_context else ""
        )
        self.feature_role_context_label = ttk.Label(
            recognition_actions,
            textvariable=self.feature_role_context_var,
            anchor="w",
        )
        self.feature_role_context_label.grid(
            row=1,
            column=0,
            columnspan=5,
            sticky="ew",
            pady=(4, 0),
        )
        self.feature_role_label = ttk.Label(recognition_actions, text="Feature role")
        self.feature_role_label.grid(
            row=role_row,
            column=0,
            sticky="w",
            pady=(4, 0),
        )
        initial_role = self._feature_role_keys[0] if self._feature_role_keys else ""
        self.feature_role_var = tk.StringVar(
            value=feature_role_display_label(initial_role, self._capture_id)
        )
        self.feature_role_combobox = ttk.Combobox(
            recognition_actions,
            textvariable=self.feature_role_var,
            values=self._feature_role_display_values,
            state="readonly" if self._feature_role_keys else "disabled",
            width=34,
        )
        self.feature_role_combobox.grid(
            row=role_row,
            column=1,
            columnspan=1,
            sticky="ew",
            pady=(4, 0),
            padx=(0, 4),
        )
        self.set_feature_role_button = ttk.Button(
            recognition_actions,
            text="Set role",
            command=self._set_selected_recognition_role,
        )
        self.set_feature_role_button.grid(
            row=role_row,
            column=2,
            sticky="ew",
            pady=(4, 0),
        )

        session_actions = ttk.Frame(sidebar)
        session_actions.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        session_actions.columnconfigure(0, weight=1)
        session_actions.columnconfigure(1, weight=1)
        if self._show_session_done_button:
            ttk.Button(session_actions, text="Save + Close", command=self._finish_session).grid(
                row=0,
                column=0,
                sticky="ew",
                padx=(0, 4),
            )
            ttk.Button(session_actions, text="Cancel", command=self._cancel_session).grid(
                row=0,
                column=1,
                sticky="ew",
            )
            if self._capture_id in COARSE_TOP_CAPTURE_IDS:
                self.skip_coarse_button = ttk.Button(
                    session_actions,
                    text="Skip coarse - assume aligned",
                    command=self._skip_coarse_session,
                )
                self.skip_coarse_button.grid(
                    row=1,
                    column=0,
                    columnspan=2,
                    sticky="ew",
                    pady=(4, 0),
                )

        self.tool_status_var = tk.StringVar(value="Cleanroom image lab ready")
        ttk.Separator(self, orient=tk.HORIZONTAL).grid(row=2, column=0, sticky="ew")
        self.tool_status_label = ttk.Label(
            self,
            textvariable=self.tool_status_var,
            anchor="w",
            wraplength=1050,
            style="Status.TLabel",
        )
        self.tool_status_label.grid(
            row=3,
            column=0,
            sticky="ew",
        )
        self._refresh_parameter_visibility()

    def _set_canvas_xscroll(self, first: str, last: str) -> None:
        self.canvas_x_scroll.set(first, last)
        if float(first) <= 0.0001 and float(last) >= 0.9999:
            self.canvas_x_scroll.grid_remove()
        else:
            self.canvas_x_scroll.grid()

    def _set_canvas_yscroll(self, first: str, last: str) -> None:
        self.canvas_y_scroll.set(first, last)
        if float(first) <= 0.0001 and float(last) >= 0.9999:
            self.canvas_y_scroll.grid_remove()
        else:
            self.canvas_y_scroll.grid()

    def _fit_image_to_window(self) -> None:
        if self._source_photo_image is None:
            return
        self._fit_to_window = True
        self._view_scale = None
        self._render_current_image()

    def _show_actual_size(self) -> None:
        if self._source_photo_image is None:
            return
        self._fit_to_window = False
        self._view_scale = 1.0
        self._render_current_image()

    def _change_zoom(self, direction: int) -> None:
        if self._source_photo_image is None:
            return
        levels = self._view_scale_levels()
        if len(levels) <= 1:
            return
        current_scale = self._view_scale if self._view_scale is not None else levels[0]
        current_index = min(range(len(levels)), key=lambda index: abs(levels[index] - current_scale))
        next_index = max(0, min(len(levels) - 1, current_index + direction))
        if next_index == current_index:
            return
        canvas_width, canvas_height = self._canvas_viewport_size()
        center_canvas_x = self.image_canvas.canvasx(canvas_width / 2.0)
        center_canvas_y = self.image_canvas.canvasy(canvas_height / 2.0)
        image_point = self._canvas_to_image_point(center_canvas_x, center_canvas_y)
        self._fit_to_window = next_index == 0
        self._view_scale = None if self._fit_to_window else levels[next_index]
        self._render_current_image(
            anchor_image_point=image_point,
            anchor_canvas_point=(canvas_width / 2.0, canvas_height / 2.0),
        )

    def _zoom_in(self) -> None:
        self._change_zoom(1)

    def _zoom_out(self) -> None:
        self._change_zoom(-1)

    def _apply_capture_context(self, capture_id: str | None) -> None:
        """Apply one library image's cleanroom capture contract to the UI."""

        normalized = normalize_standard_position_id(capture_id or "")
        self._capture_id = normalized if normalized in CAPTURE_REVIEW_CONTEXT_LABELS else ""
        self._feature_role_options = feature_role_options_for_capture(self._capture_id)
        self._feature_role_keys = tuple(role for role, _label in self._feature_role_options)
        self._feature_role_display_values = tuple(label for _role, label in self._feature_role_options)
        review_context = CAPTURE_REVIEW_CONTEXT_LABELS.get(self._capture_id)
        self.title(
            f"{VISION_RECOGNITION_LAB_TITLE} - {self._capture_id} - {review_context}"
            if review_context
            else VISION_RECOGNITION_LAB_TITLE
        )
        self.feature_role_context_var.set(
            f"Review target: {review_context}"
            if review_context
            else "No current cleanroom capture context; role assignment is disabled"
        )
        self.feature_role_combobox.configure(
            values=self._feature_role_display_values,
            state="readonly" if self._feature_role_keys else "disabled",
        )
        if hasattr(self, "set_feature_role_button"):
            self.set_feature_role_button.configure(state="normal" if self._feature_role_keys else "disabled")
        initial_role = self._feature_role_keys[0] if self._feature_role_keys else ""
        self.feature_role_var.set(feature_role_display_label(initial_role, self._capture_id))
        self._recognition_item_role_overrides.clear()

    def reload_library(self) -> None:
        if self._captured_image_path is not None:
            self.load_captured_image(self._captured_image_path)
            return
        if self._loaded_run_directory is None:
            authority_root = getattr(self, "authority_run_root", None)
            if authority_root is None:
                library = load_standard_position_library(self.image_root)
            else:
                try:
                    library = load_structural_anchor_authority_library(
                        authority_root,
                        chip_name=self.authority_chip_name,
                    )
                except (FileNotFoundError, OSError, TypeError, ValueError) as exc:
                    self.position_summary_var.set(f"Three-chip authority library rejected: {exc}")
                    return
        else:
            try:
                library = load_compatible_run_picture_library(self._loaded_run_directory)
            except (FileNotFoundError, OSError, TypeError, ValueError) as exc:
                self.position_summary_var.set(f"Saved run rejected: {exc}")
                return
        self._install_library(library)

    def _install_library(self, library: VisionPositionLibrary) -> None:
        self.library = library
        self._position_display_to_id = {
            position.display_name: position.id
            for position in self.library.positions
        }
        values = tuple(position.display_name for position in self.library.positions)
        # ttk may select the first value as soon as a readonly combobox's
        # values are configured. Capture the real prior selection first so a
        # fresh window starts on the first active reviewed capture.
        current_id = self.selected_position_id()
        self.position_combobox.configure(values=values)
        if values:
            if current_id and self.library.position(current_id) is not None:
                self.select_position(current_id)
            elif self.library.position(DEFAULT_START_POSITION_ID) is not None:
                self.select_position(DEFAULT_START_POSITION_ID)
            else:
                self.position_var.set(values[0])
                self._populate_images_for_selected_position()
        else:
            self.position_var.set("")
            self._populate_images(())
            self.position_summary_var.set("No current cleanroom capture images found")

    def _show_reference_pictures(self) -> None:
        self._loaded_run_directory = None
        self.reload_library()

    def _on_authority_run_selected(self, _event: tk.Event | None = None) -> None:
        selected = self._authority_run_display_to_chip.get(self.authority_run_var.get())
        if selected is None or selected == self.authority_chip_name:
            return
        self.authority_chip_name = selected
        self._loaded_run_directory = None
        self.reload_library()

    def _choose_saved_run(self) -> None:
        selected = filedialog.askdirectory(
            parent=self,
            title="Choose a compatible cleanroom saved-run folder",
            initialdir=str(DEFAULT_RUN_EVIDENCE_ROOT),
            mustexist=True,
        )
        if not selected:
            return
        run_directory = Path(selected)
        try:
            library = load_compatible_run_picture_library(run_directory)
        except (FileNotFoundError, OSError, TypeError, ValueError) as exc:
            messagebox.showerror(
                "Saved run rejected",
                f"This folder is not a current compatible cleanroom run:\n\n{exc}",
                parent=self,
            )
            return
        self._loaded_run_directory = run_directory
        self._install_library(library)

    def load_captured_image(self, image_path: str | Path) -> None:
        path = Path(image_path)
        capture_id = self._capture_id or "captured"
        pairs = load_role_default_rois(DEFAULT_ROLE_DEFAULTS_PATH).get(self._capture_id, ())
        image = VisionPositionImage(
            position_id=capture_id,
            position_label="captured image",
            batch="capture",
            path=path,
            default_rois=tuple(roi for _role, roi in pairs),
            default_roi_roles=tuple(role for role, _roi in pairs),
        )
        position = VisionPosition(id=capture_id, label="captured image", batches=("capture",))
        self.library = VisionPositionLibrary(positions=(position,), images=(image,))
        self._position_display_to_id = {position.display_name: position.id}
        self.position_combobox.configure(values=(position.display_name,), state="disabled")
        self.refresh_button.configure(state="disabled")
        self.reference_button.configure(state="disabled")
        self.load_run_button.configure(state="disabled")
        if hasattr(self, "authority_run_combobox"):
            self.authority_run_combobox.configure(state="disabled")
        self.position_var.set(position.display_name)
        self.position_summary_var.set(f"Cleanroom capture {capture_id} | {path}")
        self._populate_images((image,))

    def preload_review_session(self, session: dict[str, Any]) -> None:
        """Load baseline ROIs, run live recognition, and preselect nearest proposals."""

        raw_rois = session.get("rois")
        if not isinstance(raw_rois, list):
            raw_rois = []
        self._rois = []
        self._roi_role_hints = {}
        self._predicted_active_roi_indices = set()
        for raw_roi in raw_rois:
            if not isinstance(raw_roi, dict):
                continue
            roi_kind = str(raw_roi.get("kind") or "").strip()
            if roi_kind not in CLEANROOM_UI_ROI_KINDS:
                continue
            try:
                roi = VisionROI(
                    kind=roi_kind,
                    x1=float(raw_roi["x1"]),
                    y1=float(raw_roi["y1"]),
                    x2=float(raw_roi["x2"]),
                    y2=float(raw_roi["y2"]),
                    orientation=str(raw_roi.get("orientation") or "right"),
                    expected_radius_px=(
                        float(raw_roi["expected_radius_px"])
                        if raw_roi.get("expected_radius_px") is not None
                        else None
                    ),
                ).normalized
            except (KeyError, TypeError, ValueError):
                continue
            if roi.kind in CLEANROOM_UI_ROI_KINDS and roi.width >= 3.0 and roi.height >= 3.0:
                self._rois.append(roi)
        self._update_roi_count()
        self._refresh_parameter_visibility()
        if self._rois:
            self.run_recognition()
            self._preselect_nearest_initial_features(session)
        else:
            self._render_current_image()
        self.tool_status_var.set(
            "Baseline proposals loaded on the live image; review, replace, assign roles, then save."
        )

    def _preselect_nearest_initial_features(self, session: dict[str, Any]) -> None:
        expected = initial_selected_recognition_items(session)
        if not expected or not self._recognition_tree_items:
            return
        used: set[str] = set()
        for expected_item in expected:
            expected_kind = str(expected_item.get("shape_kind") or "")
            expected_center = recognition_payload_center(expected_item)
            if expected_center is None:
                continue
            expected_roi_index = int(expected_item.get("roi_index") or 0)
            candidates: list[tuple[float, str]] = []
            for item_id, item in self._recognition_tree_items.items():
                if item_id in used or item.shape_kind != expected_kind:
                    continue
                if expected_roi_index and item.roi_index != expected_roi_index:
                    continue
                current_center = self._shape_center(item.shape_kind, item.shape)
                distance = math.hypot(
                    current_center[0] - expected_center[0],
                    current_center[1] - expected_center[1],
                )
                candidates.append((distance, item_id))
            if not candidates:
                continue
            distance, item_id = min(candidates)
            roi = self._rois[self._recognition_tree_items[item_id].roi_index - 1]
            if distance > 0.4 * math.hypot(roi.width, roi.height):
                continue
            used.add(item_id)
            self._selected_recognition_item_ids.add(item_id)
            self._selected_recognition_item_order.append(item_id)
            role = str(expected_item.get("feature_role") or "").strip()
            if not role:
                role = expected_role_for_capture(self._capture_id, expected_kind)
            if role in self._feature_role_keys:
                self._recognition_item_role_overrides[item_id] = role
        self._update_recognition_tree_selection_marks()
        self._render_current_image()

    def selected_position_id(self) -> str:
        raw = self.position_var.get().strip()
        if raw in self._position_display_to_id:
            return self._position_display_to_id[raw]
        return normalize_standard_position_id(raw.split(" - ", 1)[0])

    def select_position(self, position_id: str) -> None:
        normalized_id = normalize_standard_position_id(position_id)
        position = self.library.position(normalized_id)
        if position is None:
            return
        self.position_var.set(position.display_name)
        self._populate_images_for_selected_position()

    def current_images(self) -> tuple[VisionPositionImage, ...]:
        return self._current_images

    def current_rois(self) -> tuple[VisionROI, ...]:
        return tuple(self._rois)

    def reviewed_mirror_roi_payload(self) -> dict[str, float] | None:
        if self._capture_id not in {"2.1.1", "3.1.1", "3.1.2", "6.1.1", "7.1.1", "7.1.2"} or not self._rois:
            return None
        return {
            "x1": min(roi.normalized.x1 for roi in self._rois),
            "y1": min(roi.normalized.y1 for roi in self._rois),
            "x2": max(roi.normalized.x2 for roi in self._rois),
            "y2": max(roi.normalized.y2 for roi in self._rois),
            "source": "reviewed_union_of_side_rois",
        }

    def add_roi(self, roi: VisionROI, *, detect_shapes: bool = False) -> None:
        normalized = roi.normalized
        if normalized.kind not in CLEANROOM_UI_ROI_KINDS:
            if hasattr(self, "tool_status_var"):
                self.tool_status_var.set("Only edge and ball-circle ROIs are available in the cleanroom UI")
            return
        if normalized.width < 3.0 or normalized.height < 3.0:
            return
        had_result = self._recognition_result is not None
        self._rois.append(normalized)
        self._update_roi_count()
        self._refresh_parameter_visibility()
        if had_result or detect_shapes:
            self.run_recognition(preserve_view=True)
        else:
            self._render_current_image()

    def clear_rois(self) -> None:
        self._cancel_pending_recognition()
        self._rois.clear()
        self._roi_role_hints = {}
        self._predicted_active_roi_indices = set()
        self._roi_drag = None
        self._roi_preview_item = None
        self._recognition_result = None
        self._populate_recognition_tree(None)
        self._update_roi_count()
        self._refresh_parameter_visibility()
        self._render_current_image()
        self.tool_status_var.set("ROIs: 0")

    def selected_recognizer_name(self) -> str:
        display_name = self.recognizer_var.get().strip()
        return self._geometry_recognizer_display_to_name.get(display_name, DEFAULT_GEOMETRY_RECOGNIZER_NAME)

    def selected_predicted_roi_recognizer_name(self) -> str:
        display_name = self.predicted_roi_recognizer_var.get().strip()
        return self._predicted_roi_recognizer_display_to_name.get(
            display_name,
            PREDICTED_ROI_RECOGNIZER_NAMES[0],
        )

    def selected_geometry_sensitivity(self) -> float:
        return clamp_geometry_sensitivity(self.geometry_sensitivity_var.get())

    def selected_recognition_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for selection_index, item_id in enumerate(self._ordered_selected_recognition_item_ids(), start=1):
            item = self._recognition_tree_items.get(item_id)
            if item is None:
                continue
            payload.setdefault(f"roi_{item.roi_index}", []).append(
                self._recognition_tree_item_to_dict(
                    item,
                    selection_index=selection_index,
                    feature_role=self._feature_role_for_item_id(item_id),
                )
            )
        return payload

    def current_session_payload(self, status: str) -> dict[str, Any]:
        if self._selected_image is None:
            raise ValueError("No image is loaded.")
        dimensions = None
        if self._source_gray_image is not None:
            dimensions = {
                "image_width_px": int(self._source_gray_image.shape[1]),
                "image_height_px": int(self._source_gray_image.shape[0]),
            }
        return vision_session_payload(
            image_path=self._selected_image.path,
            rois=self.current_rois(),
            result=self._recognition_result,
            status=status,
            selected_recognition=self.selected_recognition_payload(),
            capture_id=self._capture_id or None,
            mirror_roi=self.reviewed_mirror_roi_payload(),
            image_dimensions_px=dimensions,
        )

    def run_recognition(self, *, preserve_view: bool = False) -> VisionRecognitionResult | None:
        if self._source_gray_image is None:
            self.tool_status_var.set("Recognition: no image loaded")
            return None
        view_state = self._canvas_view_state() if preserve_view else None
        self._cancel_pending_recognition()
        if not self._rois:
            self._recognition_result = None
            self._populate_recognition_tree(None)
            self._render_current_image()
            if view_state is not None:
                self._restore_canvas_view_state(view_state)
            self.tool_status_var.set(ROI_REQUIRED_MESSAGE)
            return None
        default_side_ball_role = next(
            (
                role
                for role in getattr(self._selected_image, "default_roi_roles", ())
                if role.endswith("_side_ball")
            ),
            None,
        )
        use_cleanroom_defaults = not getattr(self, "_recognizer_explicitly_selected", False)
        if use_cleanroom_defaults:
            result = recognize_cleanroom_defaults(
                self._source_gray_image,
                tuple(self._rois),
                self._capture_id,
                geometry_sensitivity=self.selected_geometry_sensitivity(),
                feature_role=default_side_ball_role,
            )
        else:
            result = recognize_shapes(
                self._source_gray_image,
                self.selected_recognizer_name(),
                tuple(self._rois),
                geometry_sensitivity=self.selected_geometry_sensitivity(),
                feature_role=default_side_ball_role,
            )
        self._recognition_result = result
        self._populate_recognition_tree(result)
        self._render_current_image()
        if view_state is not None:
            self._restore_canvas_view_state(view_state)
        self.tool_status_var.set(
            f"{result.display_name}: {len(result.lines)} edge lines, "
            f"{len(result.circles)} circles inside {len(self._rois)} ROI(s)"
        )
        return result

    def clear_recognition(self) -> None:
        self._cancel_pending_recognition()
        self._recognition_result = None
        self._populate_recognition_tree(None)
        self._render_current_image()
        self.tool_status_var.set("Recognition cleared")

    def run_predicted_roi_recognition(self) -> VisionRecognitionResult | None:
        """Activate the visible predictions and run one chosen edge recognizer."""

        if self._source_gray_image is None:
            self.tool_status_var.set("Violet ROI recognition: no image loaded")
            return None
        anchor = self._structural_anchor
        if anchor is None:
            self.tool_status_var.set(
                "Violet ROI recognition: no silhouette anchor; re-detect the silhouette first"
            )
            return None
        predictions = predicted_structural_roi_guides(anchor)
        if not predictions:
            self.tool_status_var.set(
                f"Violet ROI recognition: no reviewed predictions for {anchor.capture_id}"
            )
            return None

        recognizer_name = self.selected_predicted_roi_recognizer_name()
        recognizer = RECOGNIZER_BY_NAME[recognizer_name]
        self.recognizer_var.set(recognizer.display_name)
        self._recognizer_explicitly_selected = True
        self._rois = [prediction.roi for prediction in predictions]
        self._roi_role_hints = {
            index: prediction.role
            for index, prediction in enumerate(predictions, start=1)
        }
        self._predicted_active_roi_indices = set(range(1, len(predictions) + 1))
        self._update_roi_count()
        self._refresh_parameter_visibility()
        result = self.run_recognition(preserve_view=True)
        if result is not None:
            if hasattr(self, "inspector_notebook") and hasattr(self, "detection_tab"):
                self.inspector_notebook.select(self.detection_tab)
            roles = ", ".join(prediction.role for prediction in predictions)
            self.tool_status_var.set(
                f"{recognizer.display_name}: ran {len(predictions)} violet ROI(s) for {roles}; "
                "detections are unconfirmed proposals"
            )
        return result

    def reanchor_current_image(self) -> AnchoredROIResult | None:
        """Re-run the silhouette detector; production mode also restores projected ROIs."""

        if self._source_gray_image is None or self._selected_image is None:
            self.tool_status_var.set("Structural anchor: no image loaded")
            return None
        capture_id = self._capture_id or self._selected_image.position_id
        if getattr(self, "_manual_roi_detection_mode", False):
            anchor = detect_structural_anchor(self._source_gray_image, capture_id)
            self._structural_anchor = anchor
            self._render_current_image()
            if anchor is None:
                self.tool_status_var.set(
                    f"Silhouette not found for {capture_id}; draw an ROI to detect shapes manually"
                )
                return None
            self.tool_status_var.set(
                f"Silhouette re-detected at ({anchor.x:.0f}, {anchor.y:.0f}); "
                "predicted ROI guides refreshed; draw an ROI to detect shapes"
            )
            return AnchoredROIResult(anchor=anchor, role_rois=())

        anchored = anchored_default_rois(self._source_gray_image, capture_id)
        if anchored is None:
            self._structural_anchor = None
            self._render_current_image()
            self.tool_status_var.set(
                f"Structural anchor not found for {capture_id}; ROIs were left unchanged"
            )
            return None

        self._structural_anchor = anchored.anchor
        self._rois = [roi for _role, roi in anchored.role_rois]
        self._predicted_active_roi_indices = set()
        self._roi_role_hints = {
            index: role
            for index, (role, _roi) in enumerate(anchored.role_rois, start=1)
        }
        self._recognition_item_role_overrides.clear()
        self._selected_recognition_item_ids.clear()
        self._selected_recognition_item_order.clear()
        self._active_recognition_item_ids.clear()
        self._recognition_result = None
        self._populate_recognition_tree(None)
        self._update_roi_count()
        self._refresh_parameter_visibility()
        self.run_recognition(preserve_view=True)
        roles = ", ".join(role for role, _roi in anchored.role_rois)
        anchor_description = (
            "top largest dark object and rectangle appendage"
            if anchored.anchor.view == "top"
            else "side bright-chip silhouette"
        )
        self.tool_status_var.set(
            f"Re-anchored from {anchor_description} at "
            f"({anchored.anchor.x:.0f}, {anchored.anchor.y:.0f}); {roles}"
        )
        return anchored

    def _finish_session(self) -> None:
        self._session_saved = True
        self._session_cancelled = False
        self._session_skipped = False
        if self._session_done_callback is not None:
            self._session_done_callback()
            return
        self.destroy()

    def _skip_coarse_session(self) -> None:
        if self._capture_id not in COARSE_TOP_CAPTURE_IDS:
            self.tool_status_var.set("Skip is available only for cleanroom coarse top captures")
            return
        self._session_saved = True
        self._session_cancelled = False
        self._session_skipped = True
        if self._session_done_callback is not None:
            self._session_done_callback()
            return
        self.destroy()

    def _cancel_session(self) -> None:
        self._session_saved = False
        self._session_cancelled = True
        self._session_skipped = False
        if self._session_done_callback is not None:
            self._session_done_callback()
            return
        self.destroy()

    def _on_position_selected(self, _event: tk.Event | None = None) -> None:
        self._populate_images_for_selected_position()

    def _populate_images_for_selected_position(self) -> None:
        position_id = self.selected_position_id()
        position = self.library.position(position_id)
        images = self.library.images_for_position(position_id)
        self._populate_images(images)
        if position is None:
            self.position_summary_var.set("")
            return
        batch_text = ", ".join(position.batches) if position.batches else "no image sources"
        self.position_summary_var.set(
            f"Capture {position.id} - {position.label or CAPTURE_REVIEW_CONTEXT_LABELS.get(position.id, 'cleanroom')} "
            f"| sources: {batch_text} | images: {len(images)}"
        )

    def _populate_images(self, images: tuple[VisionPositionImage, ...]) -> None:
        self._current_images = images
        self._image_item_to_image.clear()
        if hasattr(self, "image_scroll"):
            if len(images) > 3:
                self.image_scroll.grid()
            else:
                self.image_scroll.grid_remove()
        for item_id in self.image_tree.get_children():
            self.image_tree.delete(item_id)
        for index, image in enumerate(images):
            item_id = f"image_{index}"
            self._image_item_to_image[item_id] = image
            self.image_tree.insert("", "end", iid=item_id, values=(image.batch, self._image_tree_file_label(image)))
        if images:
            first_item = "image_0"
            self.image_tree.selection_set(first_item)
            self.image_tree.focus(first_item)
            self._load_image(images[0])
        else:
            self._clear_image("No captured image for this position")

    def _image_tree_file_label(self, image: VisionPositionImage) -> str:
        if image.batch.startswith((RUN_EVIDENCE_BATCH_PREFIX, STRUCTURAL_ANCHOR_AUTHORITY_BATCH_PREFIX)):
            return f"{image.path.parent.name}/{image.path.name}"
        if image.batch and image.batch != "capture":
            try:
                return image.path.relative_to(self.image_root / image.batch).as_posix()
            except ValueError:
                pass
        return image.path.name

    def _on_image_selected(self, _event: tk.Event | None = None) -> None:
        selection = self.image_tree.selection()
        if not selection:
            return
        image = self._image_item_to_image.get(selection[0])
        if image is not None:
            self._load_image(image)

    def _load_image(self, image: VisionPositionImage) -> None:
        self._cancel_pending_recognition()
        self.image_canvas.delete("all")
        self._selected_image = image
        capture_context = self._capture_id if image.batch == "capture" and self._capture_id else image.position_id
        self._apply_capture_context(capture_context)
        self._source_photo_image = None
        self._source_gray_image = None
        self._photo_image = None
        self._image_canvas_item = None
        self._view_scale = None
        self._fit_to_window = True
        self._recognition_result = None
        self._structural_anchor = None
        self._rois.clear()
        self._roi_role_hints = {}
        self._predicted_active_roi_indices = set()
        self._update_roi_count()
        self._refresh_parameter_visibility()
        self._populate_recognition_tree(None)
        recognition_error = ""
        try:
            gray_image = read_grayscale_image(image.path)
        except (OSError, ValueError) as exc:
            gray_image = None
            recognition_error = f"Recognition unavailable: {exc}"
        try:
            photo = load_display_photo_image(image.path, gray_image, master=self)
        except (OSError, ValueError, tk.TclError) as exc:
            self._clear_image(f"Could not load {image.path.name}: {exc}")
            return
        self._source_gray_image = gray_image
        self._source_photo_image = photo
        manual_roi_detection = getattr(self, "_manual_roi_detection_mode", False)
        anchored_result = None
        if gray_image is not None and capture_context in STRUCTURAL_ANCHOR_PROFILES:
            if manual_roi_detection:
                self._structural_anchor = detect_structural_anchor(gray_image, capture_context)
            else:
                anchored_result = anchored_default_rois(gray_image, capture_context)
                self._structural_anchor = anchored_result.anchor if anchored_result is not None else None
        self._render_current_image()
        if recognition_error:
            self.tool_status_var.set(recognition_error)
        elif manual_roi_detection and self._structural_anchor is not None:
            self.tool_status_var.set(
                f"Silhouette found at ({self._structural_anchor.x:.0f}, "
                f"{self._structural_anchor.y:.0f}); draw an ROI to detect shapes"
            )
        elif manual_roi_detection:
            self.tool_status_var.set(
                f"Silhouette not found for {capture_context}; draw an ROI to detect shapes manually"
            )
        elif anchored_result is not None:
            self._rois = [roi for _role, roi in anchored_result.role_rois]
            self._roi_role_hints = {
                index: role
                for index, (role, _roi) in enumerate(anchored_result.role_rois, start=1)
            }
            anchored_roles = tuple(role for role, _roi in anchored_result.role_rois)
            self._update_roi_count()
            self._refresh_parameter_visibility()
            self.run_recognition()
            self.tool_status_var.set(
                f"Three-chip structural anchor {anchored_result.anchor.view} "
                f"({anchored_result.anchor.x:.0f}, {anchored_result.anchor.y:.0f}); "
                f"loaded {len(anchored_roles)} anchored ROI(s) for {', '.join(anchored_roles)}"
            )
        elif capture_context in STRUCTURAL_ANCHOR_PROFILES:
            self.tool_status_var.set(
                "Structural anchor not found with the three-chip profile; "
                "draw ROIs manually (legacy fixed ROIs were not loaded)"
            )
        elif image.default_rois:
            self._rois = list(image.default_rois)
            self._roi_role_hints = {
                index: role
                for index, role in enumerate(image.default_roi_roles, start=1)
            }
            self._update_roi_count()
            self._refresh_parameter_visibility()
            self.run_recognition()
            self.tool_status_var.set(
                f"Loaded and ran {len(image.default_rois)} saved default ROI(s) for "
                f"{', '.join(image.default_roi_roles)}"
            )
        else:
            self.tool_status_var.set(
                f"{capture_context} is a visual-only confirmation capture; no silhouette ROI contract"
            )

    def _render_current_image(
        self,
        *,
        anchor_image_point: tuple[float, float] | None = None,
        anchor_canvas_point: tuple[float, float] | None = None,
    ) -> None:
        if self._source_photo_image is None or self._selected_image is None:
            return

        canvas_width, canvas_height = self._canvas_viewport_size()
        if (
            not self._fit_to_window
            and anchor_image_point is None
            and self._image_canvas_item is not None
            and self._source_photo_image is not None
        ):
            center_canvas_x = self.image_canvas.canvasx(canvas_width / 2.0)
            center_canvas_y = self.image_canvas.canvasy(canvas_height / 2.0)
            anchor_image_point = self._canvas_to_image_point(center_canvas_x, center_canvas_y)
            anchor_canvas_point = (canvas_width / 2.0, canvas_height / 2.0)

        self.image_canvas.delete("all")
        source = self._source_photo_image
        image = self._selected_image
        source_width = source.width()
        source_height = source.height()
        fit_scale = 1.0 / fit_subsample_factor(source_width, source_height, canvas_width, canvas_height)
        requested_scale = (
            fit_scale
            if self._fit_to_window or self._view_scale is None
            else max(fit_scale, min(MAX_VIEW_SCALE, self._view_scale))
        )
        display, actual_scale = self._display_photo_for_scale(source, requested_scale)
        display_width = display.width()
        display_height = display.height()
        x = max(0, (canvas_width - display_width) // 2)
        y = max(0, (canvas_height - display_height) // 2)
        scroll_width = max(canvas_width, display_width + 2 * x)
        scroll_height = max(canvas_height, display_height + 2 * y)

        self._photo_image = display
        self._display_origin = (x, y)
        self._display_subsample = 1.0 / actual_scale
        self._view_scale = actual_scale
        self._image_canvas_item = self.image_canvas.create_image(x, y, image=display, anchor="nw")
        self.image_canvas.configure(scrollregion=(0, 0, scroll_width, scroll_height))
        if anchor_image_point is not None and anchor_canvas_point is not None:
            self._scroll_to_image_point(anchor_image_point, anchor_canvas_point, scroll_width, scroll_height)
        elif display_width <= canvas_width and display_height <= canvas_height:
            self.image_canvas.xview_moveto(0.0)
            self.image_canvas.yview_moveto(0.0)
        scale_text = f"{actual_scale * 100:.0f}%"
        self.image_status_var.set(
            f"{image.position_id}  |  {source_width} x {source_height} px  |  "
            f"{scale_text}{' fitted' if self._fit_to_window else ''}"
        )
        self._draw_roi_overlay()
        self._draw_structural_anchor_overlay()
        self._draw_recognition_overlay()

    def _display_photo_for_scale(self, source: tk.PhotoImage, scale: float) -> tuple[tk.PhotoImage, float]:
        if scale >= 1.0:
            zoom = max(1, min(int(MAX_VIEW_SCALE), int(round(scale))))
            return source.zoom(zoom, zoom), float(zoom)
        subsample = max(1, int(round(1.0 / max(scale, 1e-9))))
        return source.subsample(subsample, subsample), 1.0 / subsample

    def _scroll_to_image_point(
        self,
        image_point: tuple[float, float],
        canvas_point: tuple[float, float],
        scroll_width: int,
        scroll_height: int,
    ) -> None:
        canvas_width, canvas_height = self._canvas_viewport_size()
        image_canvas_x, image_canvas_y = self._image_to_canvas_point(*image_point)
        target_left = max(0.0, min(image_canvas_x - canvas_point[0], float(max(scroll_width - canvas_width, 0))))
        target_top = max(0.0, min(image_canvas_y - canvas_point[1], float(max(scroll_height - canvas_height, 0))))
        if scroll_width > canvas_width:
            self.image_canvas.xview_moveto(target_left / max(float(scroll_width), 1.0))
        else:
            self.image_canvas.xview_moveto(0.0)
        if scroll_height > canvas_height:
            self.image_canvas.yview_moveto(target_top / max(float(scroll_height), 1.0))
        else:
            self.image_canvas.yview_moveto(0.0)

    def _view_scale_levels(self) -> tuple[float, ...]:
        if self._source_photo_image is None:
            return (1.0,)
        source_width = self._source_photo_image.width()
        source_height = self._source_photo_image.height()
        canvas_width, canvas_height = self._canvas_viewport_size()
        fit_scale = 1.0 / fit_subsample_factor(source_width, source_height, canvas_width, canvas_height)
        levels = [fit_scale]
        levels.extend(1.0 / denominator for denominator in (8, 6, 5, 4, 3, 2))
        levels.extend(float(zoom) for zoom in range(1, int(MAX_VIEW_SCALE) + 1))
        return tuple(sorted({round(level, 6) for level in levels if fit_scale <= level <= MAX_VIEW_SCALE}))

    def _canvas_viewport_size(self) -> tuple[int, int]:
        width = self.image_canvas.winfo_width()
        height = self.image_canvas.winfo_height()
        if width <= 1 or height <= 1:
            self.update_idletasks()
            width = self.image_canvas.winfo_width()
            height = self.image_canvas.winfo_height()
        return max(width, 1), max(height, 1)

    def _canvas_view_state(self) -> tuple[tuple[float, float], tuple[float, float]]:
        return self.image_canvas.xview(), self.image_canvas.yview()

    def _restore_canvas_view_state(self, state: tuple[tuple[float, float], tuple[float, float]]) -> None:
        xview, yview = state
        if xview:
            self.image_canvas.xview_moveto(xview[0])
        if yview:
            self.image_canvas.yview_moveto(yview[0])

    def _on_canvas_configure(self, _event: tk.Event | None = None) -> None:
        self._render_current_image()

    def _clear_image(self, message: str) -> None:
        self._cancel_pending_recognition()
        self._selected_image = None
        self._source_gray_image = None
        self._source_photo_image = None
        self._photo_image = None
        self._image_canvas_item = None
        self._view_scale = None
        self._fit_to_window = True
        self._recognition_result = None
        self._structural_anchor = None
        self._rois.clear()
        self._roi_role_hints = {}
        self._predicted_active_roi_indices = set()
        self._update_roi_count()
        self._refresh_parameter_visibility()
        self._populate_recognition_tree(None)
        self.image_canvas.delete("all")
        self.image_canvas.configure(scrollregion=(0, 0, 1, 1))
        self.image_canvas.create_text(20, 20, text=message, anchor="nw", fill="#f1f1f1")
        self.image_status_var.set(message)

    def _on_recognizer_selected(self, _event: tk.Event | None = None) -> None:
        self._recognizer_explicitly_selected = (
            bool(self.selected_recognizer_name()) if hasattr(self, "recognizer_var") else True
        )
        self._refresh_parameter_visibility()
        self._clear_stale_recognition(
            "Detection mode changed; press Run to update the current ROIs"
        )

    def _on_geometry_sensitivity_changed(self, value: str | None = None) -> None:
        sensitivity = clamp_geometry_sensitivity(
            float(value) if value is not None else self.geometry_sensitivity_var.get()
        )
        self.geometry_sensitivity_text_var.set(f"{sensitivity:.2f}")
        if self._recognition_result is not None:
            self._schedule_recognition_rerun()

    def _on_geometry_sensitivity_entry_commit(self, _event: tk.Event | None = None) -> str:
        try:
            sensitivity = clamp_geometry_sensitivity(float(self.geometry_sensitivity_text_var.get()))
        except ValueError:
            sensitivity = self.selected_geometry_sensitivity()
        self.geometry_sensitivity_var.set(sensitivity)
        self._on_geometry_sensitivity_changed(str(sensitivity))
        return "break"

    def _on_geometry_sensitivity_scale_mouse(self, event: tk.Event) -> str:
        width = max(self.geometry_sensitivity_scale.winfo_width(), 1)
        sensitivity = geometry_sensitivity_from_scale_x(float(event.x), float(width))
        self.geometry_sensitivity_var.set(sensitivity)
        self._on_geometry_sensitivity_changed(str(sensitivity))
        return "break"

    def _clear_stale_recognition(self, message: str) -> None:
        self._cancel_pending_recognition()
        if self._recognition_result is not None:
            view_state = self._canvas_view_state()
            self._recognition_result = None
            self._populate_recognition_tree(None)
            self._render_current_image()
            self._restore_canvas_view_state(view_state)
        self.tool_status_var.set(message)

    def _refresh_parameter_visibility(self) -> None:
        if not hasattr(self, "geometry_sensitivity_label"):
            return
        selected_tool = self.shape_tool_var.get() if hasattr(self, "shape_tool_var") else ""
        geometry_visible = selected_tool in CLEANROOM_UI_ROI_KINDS or any(
            roi.kind in CLEANROOM_UI_ROI_KINDS for roi in self._rois
        )

        self._set_parameter_row_visible(
            (self.geometry_recognizer_label, self.recognizer_combobox),
            geometry_visible,
        )
        selected_recognizer = self.selected_recognizer_name()
        self._set_parameter_row_visible(
            (self.geometry_sensitivity_label, self.geometry_sensitivity_frame),
            geometry_visible
            and (not selected_recognizer or selected_recognizer in HOUGH_GEOMETRY_RECOGNIZER_NAMES),
        )

    @staticmethod
    def _set_parameter_row_visible(widgets: tuple[tk.Widget, ...], visible: bool) -> None:
        for widget in widgets:
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

    def _schedule_recognition_rerun(self) -> None:
        self._cancel_pending_recognition()
        self._pending_recognition_after_id = self.after(
            RECOGNITION_RERUN_DELAY_MS,
            self._run_scheduled_recognition,
        )

    def _run_scheduled_recognition(self) -> None:
        self._pending_recognition_after_id = None
        if self._recognition_result is not None:
            self.run_recognition(preserve_view=True)

    def _cancel_pending_recognition(self) -> None:
        if self._pending_recognition_after_id is None:
            return
        try:
            self.after_cancel(self._pending_recognition_after_id)
        except tk.TclError:
            pass
        self._pending_recognition_after_id = None

    def _on_tool_selected(self) -> None:
        self._refresh_parameter_visibility()
        self.tool_status_var.set(f"Selected: {self.shape_tool_var.get()}")

    def _recognition_item_distance_from_point(
        self,
        item: VisionRecognitionTreeItem,
        image_point: tuple[float, float],
    ) -> float:
        if item.shape_kind == "line":
            line = item.shape
            roi_index = item.roi_index - 1
            clipped = None
            if 0 <= roi_index < len(self._rois):
                clipped = clip_line_to_edge_roi(line, self._rois[roi_index])
            if clipped is None:
                clipped = (line.x1, line.y1, line.x2, line.y2)
            return point_to_segment_distance(
                image_point,
                (float(clipped[0]), float(clipped[1])),
                (float(clipped[2]), float(clipped[3])),
            )
        if item.shape_kind == "circle":
            circle = item.shape
            return abs(
                math.hypot(
                    image_point[0] - float(circle.x),
                    image_point[1] - float(circle.y),
                )
                - float(circle.radius)
            )
        return math.inf

    def _recognition_item_at_image_point(
        self,
        image_point: tuple[float, float],
    ) -> str | None:
        show_variable = getattr(self, "show_detection_overlay_var", None)
        if show_variable is not None and not show_variable.get():
            return None
        threshold_image_px = DETECTION_HIT_WIDTH_PX * max(
            getattr(self, "_display_subsample", 1.0),
            1e-12,
        )
        candidates = [
            (self._recognition_item_distance_from_point(item, image_point), item_id)
            for item_id, item in getattr(self, "_recognition_tree_items", {}).items()
        ]
        candidates = [candidate for candidate in candidates if candidate[0] <= threshold_image_px]
        if not candidates:
            return None
        return min(candidates, key=lambda candidate: candidate[0])[1]

    def _select_recognition_item_from_canvas(self, item_id: str) -> None:
        if item_id not in self._recognition_tree_items:
            return
        self.recognition_tree.selection_set(item_id)
        self.recognition_tree.focus(item_id)
        self.recognition_tree.see(item_id)
        self._on_recognition_tree_selected()
        if hasattr(self, "inspector_notebook") and hasattr(self, "detection_tab"):
            self.inspector_notebook.select(self.detection_tab)
        item = self._recognition_tree_items[item_id]
        self.tool_status_var.set(
            f"Selected R{item.roi_index} {item.shape_kind}; use 'Use selected' to confirm it"
        )

    def _cancel_roi_drag(self) -> None:
        self._roi_drag = None
        self.image_canvas.delete("roi_preview")
        self._roi_preview_item = None

    def _on_canvas_pan_press(self, event: tk.Event) -> str:
        self._cancel_roi_drag()
        self._canvas_pan_active = True
        self.image_canvas.scan_mark(event.x, event.y)
        self.image_canvas.configure(cursor="fleur")
        return "break"

    def _on_canvas_pan_drag(self, event: tk.Event) -> str:
        if getattr(self, "_canvas_pan_active", False):
            self.image_canvas.scan_dragto(event.x, event.y, gain=1)
        return "break"

    def _on_canvas_pan_release(self, _event: tk.Event) -> str:
        self._canvas_pan_active = False
        self.image_canvas.configure(cursor="")
        return "break"

    def _on_canvas_press(self, event: tk.Event) -> str:
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image_point(canvas_x, canvas_y)
        recognition_item_id = self._recognition_item_at_image_point((image_x, image_y))
        if recognition_item_id is not None:
            self._cancel_roi_drag()
            self._select_recognition_item_from_canvas(recognition_item_id)
            return "break"
        tool = self.shape_tool_var.get()
        if tool in CLEANROOM_UI_ROI_KINDS and self._source_photo_image is not None:
            self._roi_drag = {
                "kind": tool,
                "start_x": image_x,
                "start_y": image_y,
                "current_x": image_x,
                "current_y": image_y,
            }
            self._draw_roi_preview()
            return "break"
        self.tool_status_var.set(
            f"Selected: {self.shape_tool_var.get()} | x={int(image_x)}, y={int(image_y)}"
        )
        return "break"

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._roi_drag is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image_point(canvas_x, canvas_y)
        self._roi_drag["current_x"] = image_x
        self._roi_drag["current_y"] = image_y
        self._draw_roi_preview()

    def _on_canvas_mouse_wheel(self, event: tk.Event) -> str:
        if self._source_photo_image is None:
            return "break"
        levels = self._view_scale_levels()
        if len(levels) <= 1:
            return "break"
        delta = getattr(event, "delta", 0)
        button_number = getattr(event, "num", None)
        direction = 1 if delta > 0 or button_number == 4 else -1
        current_scale = self._view_scale if self._view_scale is not None else levels[0]
        current_index = min(range(len(levels)), key=lambda index: abs(levels[index] - current_scale))
        next_index = max(0, min(len(levels) - 1, current_index + direction))
        if next_index == current_index:
            return "break"
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_point = self._canvas_to_image_point(canvas_x, canvas_y)
        self._fit_to_window = next_index == 0
        self._view_scale = None if self._fit_to_window else levels[next_index]
        self._render_current_image(
            anchor_image_point=image_point,
            anchor_canvas_point=(float(event.x), float(event.y)),
        )
        return "break"

    def _on_canvas_release(self, event: tk.Event) -> None:
        if self._roi_drag is None:
            return
        canvas_x = self.image_canvas.canvasx(event.x)
        canvas_y = self.image_canvas.canvasy(event.y)
        image_x, image_y = self._canvas_to_image_point(canvas_x, canvas_y)
        kind = str(self._roi_drag["kind"])
        if kind not in CLEANROOM_UI_ROI_KINDS:
            self._roi_drag = None
            self.image_canvas.delete("roi_preview")
            self._roi_preview_item = None
            self.tool_status_var.set("Only edge and ball-circle ROIs are available in the cleanroom UI")
            return
        start_x = float(self._roi_drag["start_x"])
        start_y = float(self._roi_drag["start_y"])
        if kind == "circle":
            radius = max(abs(image_x - start_x), abs(image_y - start_y))
            roi = VisionROI("circle", start_x - radius, start_y - radius, start_x + radius, start_y + radius)
        else:
            roi = VisionROI("edges", start_x, start_y, image_x, image_y)
        self._roi_drag = None
        self.image_canvas.delete("roi_preview")
        self._roi_preview_item = None
        self.add_roi(roi, detect_shapes=True)

    def _draw_recognition_overlay(self) -> None:
        result = self._recognition_result
        show_variable = getattr(self, "show_detection_overlay_var", None)
        if result is None or (show_variable is not None and not show_variable.get()):
            return

        drawn = 0
        for line in result.lines[:MAX_OVERLAY_ITEMS]:
            line_drawn = False
            for roi_index, roi in enumerate(self._rois, start=1):
                clipped = clip_line_to_edge_roi(line, roi)
                if clipped is None:
                    continue
                x1, y1 = self._image_to_canvas_point(clipped[0], clipped[1])
                x2, y2 = self._image_to_canvas_point(clipped[2], clipped[3])
                self.image_canvas.create_line(
                    x1,
                    y1,
                    x2,
                    y2,
                    fill=roi_detection_color(roi_index),
                    width=2,
                    tags=("recognition_overlay", "line", f"roi_{roi_index}_detection"),
                )
                drawn += 1
                line_drawn = True
            if not line_drawn:
                x1, y1 = self._image_to_canvas_point(line.x1, line.y1)
                x2, y2 = self._image_to_canvas_point(line.x2, line.y2)
                self.image_canvas.create_line(
                    x1,
                    y1,
                    x2,
                    y2,
                    fill=roi_detection_color(1),
                    width=2,
                    tags=("recognition_overlay", "line"),
                )
                drawn += 1

        for circle in result.circles[:MAX_OVERLAY_ITEMS]:
            x, y = self._image_to_canvas_point(circle.x, circle.y)
            radius = circle.radius / self._display_subsample
            roi_indexes = self._roi_indexes_for_shape("circle", circle) or (1,)
            for roi_index in roi_indexes:
                self.image_canvas.create_oval(
                    x - radius,
                    y - radius,
                    x + radius,
                    y + radius,
                    outline=roi_detection_color(roi_index),
                    width=2,
                    tags=("recognition_overlay", "circle", f"roi_{roi_index}_detection"),
                )
                drawn += 1

        drawn += self._draw_active_recognition_overlay()
        drawn += self._draw_selected_recognition_overlay()
        if drawn:
            self.image_canvas.tag_raise("recognition_overlay")
            self.image_canvas.tag_raise("active_recognition")
            self.image_canvas.tag_raise("selected_recognition")

    def _draw_structural_anchor_overlay(self) -> None:
        anchor = getattr(self, "_structural_anchor", None)
        legacy_variable = getattr(self, "show_structural_anchor_var", None)

        def overlay_enabled(variable_name: str) -> bool:
            variable = getattr(self, variable_name, None)
            if variable is not None:
                return bool(variable.get())
            return legacy_variable is None or bool(legacy_variable.get())

        show_silhouette = overlay_enabled("show_silhouette_overlay_var")
        show_feature_bounds = overlay_enabled("show_feature_bounds_overlay_var")
        show_predicted_rois = overlay_enabled("show_predicted_roi_overlay_var")
        if anchor is None or not any((show_silhouette, show_feature_bounds, show_predicted_rois)):
            return
        x, y = self._image_to_canvas_point(anchor.x, anchor.y)
        short = max(7.0, min(16.0, 10.0 / self._display_subsample))
        color = "#00f0ff"
        guide_color = "#ffe45c"
        predicted_color = "#c98cff"
        tags = ("structural_anchor_overlay",)

        def draw_roi_guide(
            bounds: tuple[float, float, float, float],
            label: str,
            *,
            line_color: str = guide_color,
            dash: tuple[int, int] = (7, 3),
            label_corner: str = "bottom_left",
        ) -> None:
            left, top, right, bottom = bounds
            guide_points = tuple(
                self._image_to_canvas_point(point_x, point_y)
                for point_x, point_y in (
                    (left, top),
                    (right, top),
                    (right, bottom),
                    (left, bottom),
                    (left, top),
                )
            )
            self.image_canvas.create_line(
                *(coordinate for point in guide_points for coordinate in point),
                fill=line_color,
                width=3,
                dash=dash,
                tags=tags,
            )
            label_points = {
                "top_left": (left, top, "sw", -4),
                "top_right": (right, top, "se", -4),
                "bottom_right": (right, bottom, "ne", 4),
                "bottom_left": (left, bottom, "nw", 4),
            }
            (
                label_image_x,
                label_image_y,
                text_anchor,
                label_offset,
            ) = label_points[label_corner]
            label_x, label_y = self._image_to_canvas_point(label_image_x, label_image_y)
            self.image_canvas.create_text(
                label_x,
                label_y + label_offset,
                text=label,
                fill=line_color,
                anchor=text_anchor,
                font=("Segoe UI", 9, "bold"),
                tags=tags,
            )

        canvas_contours = tuple(
            tuple(self._image_to_canvas_point(point_x, point_y) for point_x, point_y in contour)
            for contour in anchor.silhouette_contours
        )
        label = ""
        label_x = x + short + 4
        label_y = y - short - 2
        if anchor.view == "top":
            if show_silhouette:
                for contour in canvas_contours:
                    self.image_canvas.create_line(
                        *(coordinate for point in contour for coordinate in point),
                        fill=color,
                        width=2,
                        tags=tags,
                    )
            if show_feature_bounds and anchor.appendage_bounds is not None:
                draw_roi_guide(anchor.appendage_bounds, "TOP RECTANGLE / ROI GUIDE")
            threshold_text = (
                f" <= {anchor.dark_threshold:.0f}"
                if anchor.dark_threshold is not None
                else ""
            )
            score_text = f" | {anchor.area_score:.2f}" if anchor.area_score is not None else ""
            label = f"LARGEST BLACK OBJECT{threshold_text}{score_text}"
        else:
            if show_silhouette:
                for contour in canvas_contours:
                    self.image_canvas.create_line(
                        *(coordinate for point in contour for coordinate in point),
                        fill=color,
                        width=2,
                        tags=tags,
                    )
            if show_feature_bounds and anchor.side_overhang_bounds is not None:
                draw_roi_guide(anchor.side_overhang_bounds, "SIDE OVERHANG / ROI GUIDE")
            threshold_text = (
                f" >= {anchor.bright_threshold:.0f}"
                if anchor.bright_threshold is not None
                else ""
            )
            score_text = f" | {anchor.area_score:.2f}" if anchor.area_score is not None else ""
            label = f"BRIGHT CHIP IN BLACK CAVITY{threshold_text}{score_text}"

        if canvas_contours:
            label_x = min(point[0] for contour in canvas_contours for point in contour)
            label_y = min(point[1] for contour in canvas_contours for point in contour) - 5

        if show_predicted_rois:
            predicted_active_indexes = getattr(self, "_predicted_active_roi_indices", set())
            for prediction_index, prediction in enumerate(
                predicted_structural_roi_guides(anchor),
                start=1,
            ):
                roi = prediction.roi
                prediction_label = prediction.label
                if prediction_index in predicted_active_indexes:
                    prediction_label = f"R{prediction_index} / {prediction_label}"
                draw_roi_guide(
                    (roi.x1, roi.y1, roi.x2, roi.y2),
                    prediction_label,
                    line_color=predicted_color,
                    dash=(4, 3),
                    label_corner=prediction.label_corner,
                )
        if show_silhouette:
            self.image_canvas.create_line(x - short, y, x + short, y, fill=color, width=2, tags=tags)
            self.image_canvas.create_line(x, y - short, x, y + short, fill=color, width=2, tags=tags)
            self.image_canvas.create_text(
                label_x,
                label_y,
                text=label,
                fill=color,
                anchor="sw",
                font=("Segoe UI", 9, "bold"),
                tags=tags,
            )
        self.image_canvas.tag_raise("structural_anchor_overlay")

    def _draw_active_recognition_overlay(self) -> int:
        drawn = 0
        for item_id in sorted(self._active_recognition_item_ids):
            item = self._recognition_tree_items.get(item_id)
            if item is None or item_id in self._selected_recognition_item_ids:
                continue
            drawn += self._draw_recognition_item_highlight(
                item,
                color="#00a8ff",
                width=3,
                tags=("recognition_overlay", "active_recognition"),
            )
        return drawn

    def _draw_selected_recognition_overlay(self) -> int:
        drawn = 0
        selected_items = [
            self._recognition_tree_items[item_id]
            for item_id in self._selected_recognition_item_ids
            if item_id in self._recognition_tree_items
        ]
        for item in selected_items:
            drawn += self._draw_recognition_item_highlight(
                item,
                color="#ff2a6d",
                width=3,
                tags=("recognition_overlay", "selected_recognition"),
            )
        return drawn

    def _draw_recognition_item_highlight(
        self,
        item: VisionRecognitionTreeItem,
        *,
        color: str,
        width: int,
        tags: tuple[str, ...],
    ) -> int:
        if item.shape_kind == "line":
            shape = item.shape
            x1, y1 = self._image_to_canvas_point(shape.x1, shape.y1)
            x2, y2 = self._image_to_canvas_point(shape.x2, shape.y2)
            self.image_canvas.create_line(x1, y1, x2, y2, fill=color, width=width, tags=tags)
            return 1
        if item.shape_kind == "circle":
            return self._draw_highlight_circle(item.shape, color=color, width=width, tags=tags)
        return 0

    def _draw_highlight_circle(
        self,
        circle: VisionCircle,
        *,
        color: str,
        width: int,
        tags: tuple[str, ...],
    ) -> int:
        x, y = self._image_to_canvas_point(circle.x, circle.y)
        radius = max(5.0, (circle.radius or 5.0) / self._display_subsample)
        self.image_canvas.create_oval(
            x - radius,
            y - radius,
            x + radius,
            y + radius,
            outline=color,
            width=width,
            tags=tags,
        )
        center_size = 6
        self.image_canvas.create_line(
            x - center_size,
            y,
            x + center_size,
            y,
            fill=color,
            width=max(1, width - 1),
            tags=tags,
        )
        self.image_canvas.create_line(
            x,
            y - center_size,
            x,
            y + center_size,
            fill=color,
            width=max(1, width - 1),
            tags=tags,
        )
        return 3

    def _draw_roi_overlay(self) -> None:
        predicted_indexes = getattr(self, "_predicted_active_roi_indices", set())
        drawn = False
        for index, roi in enumerate(self._rois, start=1):
            if index in predicted_indexes:
                continue
            self._draw_roi_shape(roi, tags=("roi_overlay", f"roi_{index}"), width=2)
            drawn = True
        if drawn:
            self.image_canvas.tag_raise("roi_overlay")

    def _recognition_tree_item_to_dict(
        self,
        item: VisionRecognitionTreeItem,
        *,
        selection_index: int | None = None,
        feature_role: str | None = None,
    ) -> dict[str, Any]:
        shape = item.shape
        if item.shape_kind == "line":
            shape_payload = vision_line_to_dict(shape)
        elif item.shape_kind == "circle":
            shape_payload = vision_circle_to_dict(shape)
        else:
            raise ValueError(f"unsupported cleanroom shape kind: {item.shape_kind}")
        payload = {
            "roi_index": item.roi_index,
            "roi": vision_roi_to_dict(self._rois[item.roi_index - 1]),
            "shape_kind": item.shape_kind,
            "source": item.source,
            "feature_role": feature_role or self._feature_role_for_item_id(item.item_id),
            "shape": shape_payload,
        }
        if selection_index is not None:
            payload["selection_index"] = int(selection_index)
        return payload

    def _shape_center(self, shape_kind: str, shape: Any) -> tuple[float, float]:
        if shape_kind == "line":
            return 0.5 * (shape.x1 + shape.x2), 0.5 * (shape.y1 + shape.y2)
        if shape_kind == "circle":
            return float(shape.x), float(shape.y)
        raise ValueError(f"unsupported shape kind: {shape_kind}")

    def _compatible_roi_kinds(self, shape_kind: str) -> frozenset[str]:
        if shape_kind == "line":
            return frozenset({"edges"})
        if shape_kind == "circle":
            return frozenset({"circle"})
        return frozenset()

    def _roi_indexes_for_shape(self, shape_kind: str, shape: Any) -> tuple[int, ...]:
        center_x, center_y = self._shape_center(shape_kind, shape)
        compatible_kinds = self._compatible_roi_kinds(shape_kind)
        return tuple(
            index
            for index, roi in enumerate(self._rois, start=1)
            if roi.kind in compatible_kinds and point_in_roi(center_x, center_y, roi)
        )

    def _insert_recognition_tree_rows(
        self,
        row: int,
        *,
        shape_kind: str,
        shape: Any,
        type_label: str,
        target: str,
        score: float,
        source: str,
    ) -> int:
        for roi_index in self._roi_indexes_for_shape(shape_kind, shape):
            item_id = f"{shape_kind}_{row}"
            self._recognition_tree_items[item_id] = VisionRecognitionTreeItem(
                item_id=item_id,
                roi_index=roi_index,
                shape_kind=shape_kind,
                shape=shape,
                source=source,
            )
            role = self._feature_role_for_item_id(item_id)
            self.recognition_tree.insert(
                "",
                "end",
                iid=item_id,
                values=(
                    "",
                    f"R{roi_index}",
                    type_label,
                    feature_role_display_label(role, self._capture_id),
                    target,
                    f"{score:.2f}",
                ),
            )
            row += 1
        return row

    def _recognition_tree_selected_item_ids(self) -> tuple[str, ...]:
        selected = tuple(
            item_id for item_id in self.recognition_tree.selection() if item_id in self._recognition_tree_items
        )
        if selected:
            focused = self.recognition_tree.focus()
            if focused in selected:
                return (focused, *(item_id for item_id in selected if item_id != focused))
            return selected
        item_id = self.recognition_tree.focus()
        if item_id in self._recognition_tree_items:
            return (item_id,)
        return ()

    def _ordered_selected_recognition_item_ids(self) -> tuple[str, ...]:
        ordered = [
            item_id
            for item_id in self._selected_recognition_item_order
            if item_id in self._selected_recognition_item_ids and item_id in self._recognition_tree_items
        ]
        missing = [
            item_id
            for item_id in self.recognition_tree.get_children()
            if item_id in self._selected_recognition_item_ids and item_id not in ordered
        ]
        return tuple(ordered + missing)

    def _default_feature_role_for_item_id(self, item_id: str) -> str:
        item = self._recognition_tree_items[item_id]
        role_hint = getattr(self, "_roi_role_hints", {}).get(item.roi_index)
        if role_hint in self._feature_role_keys:
            return role_hint
        if self._capture_id in CAPTURE_FEATURE_ROLE_OPTIONS:
            expected_role = expected_role_for_capture(self._capture_id, item.shape_kind)
            if expected_role in self._feature_role_keys:
                return expected_role
            return self._feature_role_keys[0]
        return default_feature_role_for_selection(item.shape_kind, item.source)

    def _feature_role_for_item_id(self, item_id: str) -> str:
        return self._recognition_item_role_overrides.get(item_id) or self._default_feature_role_for_item_id(item_id)

    def _on_recognition_tree_selected(self, _event: tk.Event | None = None) -> None:
        self._active_recognition_item_ids = set(self._recognition_tree_selected_item_ids())
        selected_ids = self._recognition_tree_selected_item_ids()
        if selected_ids and hasattr(self, "feature_role_var"):
            self.feature_role_var.set(
                feature_role_display_label(
                    self._feature_role_for_item_id(selected_ids[0]),
                    self._capture_id,
                )
            )
        self._render_current_image()

    def _use_selected_recognition_row(self, _event: tk.Event | None = None) -> str:
        item_ids = self._recognition_tree_selected_item_ids()
        if not item_ids:
            return "break"
        for item_id in item_ids:
            self._selected_recognition_item_ids.add(item_id)
            if item_id not in self._selected_recognition_item_order:
                self._selected_recognition_item_order.append(item_id)
        self._active_recognition_item_ids = set(item_ids)
        self._update_recognition_tree_selection_marks()
        self._render_current_image()
        return "break"

    def _set_selected_recognition_role(self) -> None:
        selected_label = self.feature_role_var.get().strip()
        role = feature_role_from_display_label(selected_label, self._capture_id)
        if role is None or role not in self._feature_role_keys:
            context = CAPTURE_REVIEW_CONTEXT_LABELS.get(self._capture_id, "this review")
            self.tool_status_var.set(f"Role is not valid for {context}")
            return
        item_ids = self._recognition_tree_selected_item_ids()
        if not item_ids:
            self.tool_status_var.set("Select a detected shape before setting a role")
            return
        for item_id in item_ids:
            if item_id in self._recognition_tree_items:
                default_role = self._default_feature_role_for_item_id(item_id)
                if role == default_role:
                    self._recognition_item_role_overrides.pop(item_id, None)
                else:
                    self._recognition_item_role_overrides[item_id] = role
        self._update_recognition_tree_selection_marks()
        self._render_current_image()
        self.tool_status_var.set(
            f"Role: {feature_role_display_label(role, self._capture_id)}"
        )

    def _clear_selected_recognition_roi(self) -> None:
        item_ids = set(self._recognition_tree_selected_item_ids())
        if item_ids:
            self._selected_recognition_item_ids.difference_update(item_ids)
            self._selected_recognition_item_order = [
                item_id for item_id in self._selected_recognition_item_order if item_id not in item_ids
            ]
            self.tool_status_var.set("Deselected selected detection")
        else:
            self._selected_recognition_item_ids.clear()
            self._selected_recognition_item_order.clear()
            self.tool_status_var.set("Deselected all detections")
        self._update_recognition_tree_selection_marks()
        self._render_current_image()

    def _update_recognition_tree_selection_marks(self) -> None:
        for item_id in self.recognition_tree.get_children():
            values = list(self.recognition_tree.item(item_id, "values"))
            if len(values) < 6:
                continue
            values[0] = "Yes" if item_id in self._selected_recognition_item_ids else ""
            values[3] = feature_role_display_label(
                self._feature_role_for_item_id(item_id),
                self._capture_id,
            )
            self.recognition_tree.item(item_id, values=tuple(values))

    def _draw_roi_preview(self) -> None:
        if self._roi_drag is None:
            return
        if self._roi_preview_item is not None:
            self.image_canvas.delete("roi_preview")
            self._roi_preview_item = None
        kind = str(self._roi_drag["kind"])
        if kind not in CLEANROOM_UI_ROI_KINDS:
            return
        start_x = float(self._roi_drag["start_x"])
        start_y = float(self._roi_drag["start_y"])
        current_x = float(self._roi_drag["current_x"])
        current_y = float(self._roi_drag["current_y"])
        if kind == "circle":
            radius = max(abs(current_x - start_x), abs(current_y - start_y))
            roi = VisionROI("circle", start_x - radius, start_y - radius, start_x + radius, start_y + radius)
        else:
            roi = VisionROI("edges", start_x, start_y, current_x, current_y)
        self._roi_preview_item = self._draw_roi_shape(
            roi,
            tags=("roi_overlay", "roi_preview"),
            width=2,
            dash=(4, 3),
        )

    def _draw_roi_shape(
        self,
        roi: VisionROI,
        *,
        tags: tuple[str, ...],
        width: int,
        dash: tuple[int, int] | None = None,
    ) -> int:
        normalized = roi.normalized
        if normalized.kind not in CLEANROOM_UI_ROI_KINDS:
            raise ValueError(f"unsupported cleanroom UI ROI kind: {normalized.kind}")
        x1, y1 = self._image_to_canvas_point(normalized.x1, normalized.y1)
        x2, y2 = self._image_to_canvas_point(normalized.x2, normalized.y2)
        color = "#ff4fd8" if normalized.kind == "circle" else "#ff9f1c"
        if normalized.kind == "circle":
            return self.image_canvas.create_oval(
                x1,
                y1,
                x2,
                y2,
                outline=color,
                width=width,
                dash=dash,
                tags=tags,
            )
        return self.image_canvas.create_rectangle(
            x1,
            y1,
            x2,
            y2,
            outline=color,
            width=width,
            dash=dash,
            tags=tags,
        )

    def _populate_recognition_tree(self, result: VisionRecognitionResult | None) -> None:
        if not hasattr(self, "recognition_tree"):
            return
        for item_id in self.recognition_tree.get_children():
            self.recognition_tree.delete(item_id)
        self._recognition_tree_items.clear()
        self._recognition_item_role_overrides.clear()
        self._selected_recognition_item_ids.clear()
        self._selected_recognition_item_order.clear()
        self._active_recognition_item_ids.clear()
        if result is None:
            return
        row = 0
        for line in result.lines[:30]:
            row = self._insert_recognition_tree_rows(
                row,
                shape_kind="line",
                shape=line,
                type_label="Line",
                target=f"{line.label} ({line.x1:.0f},{line.y1:.0f})",
                score=line.score,
                source="line",
            )
        for circle in result.circles[:20]:
            row = self._insert_recognition_tree_rows(
                row,
                shape_kind="circle",
                shape=circle,
                type_label="Circle",
                target=f"({circle.x:.0f},{circle.y:.0f}) r={circle.radius:.0f}",
                score=circle.score,
                source="circle",
            )

    def _image_to_canvas_point(self, x: float, y: float) -> tuple[float, float]:
        origin_x, origin_y = self._display_origin
        return origin_x + x / self._display_subsample, origin_y + y / self._display_subsample

    def _canvas_to_image_point(self, x: float, y: float) -> tuple[float, float]:
        origin_x, origin_y = self._display_origin
        image_x = max(0.0, (x - origin_x) * self._display_subsample)
        image_y = max(0.0, (y - origin_y) * self._display_subsample)
        if self._source_photo_image is not None:
            image_x = min(image_x, float(max(self._source_photo_image.width() - 1, 0)))
            image_y = min(image_y, float(max(self._source_photo_image.height() - 1, 0)))
        return image_x, image_y

    def _update_roi_count(self) -> None:
        if hasattr(self, "roi_count_var"):
            self.roi_count_var.set(f"ROIs: {len(self._rois)}")

    def destroy(self) -> None:
        self._cancel_pending_recognition()
        super().destroy()


def vision_roi_to_dict(roi: VisionROI) -> dict[str, Any]:
    normalized = roi.normalized
    payload = {
        "kind": normalized.kind,
        "x1": normalized.x1,
        "y1": normalized.y1,
        "x2": normalized.x2,
        "y2": normalized.y2,
        "orientation": normalized.orientation,
    }
    if normalized.expected_radius_px is not None:
        payload["expected_radius_px"] = normalized.expected_radius_px
    return payload


def vision_line_to_dict(line: VisionLine) -> dict[str, Any]:
    return {
        "x1": line.x1,
        "y1": line.y1,
        "x2": line.x2,
        "y2": line.y2,
        "score": line.score,
        "label": line.label,
    }


def vision_circle_to_dict(circle: VisionCircle) -> dict[str, Any]:
    return {
        "x": circle.x,
        "y": circle.y,
        "radius": circle.radius,
        "score": circle.score,
        "label": circle.label,
    }


def vision_result_to_dict(result: VisionRecognitionResult | None) -> dict[str, Any] | None:
    if result is None:
        return None
    return {
        "algorithm_name": result.algorithm_name,
        "display_name": result.display_name,
        "message": result.message,
        "lines": [vision_line_to_dict(line) for line in result.lines],
        "circles": [vision_circle_to_dict(circle) for circle in result.circles],
    }


def _write_json(path: str | Path, payload: dict[str, Any]) -> str:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return str(output_path)


def vision_session_payload(
    *,
    image_path: str | Path,
    rois: Sequence[VisionROI],
    result: VisionRecognitionResult | None,
    status: str,
    ok: bool = True,
    selected_recognition: dict[str, Any] | None = None,
    capture_id: str | None = None,
    mirror_roi: dict[str, Any] | None = None,
    image_dimensions_px: dict[str, int] | None = None,
    action: str | None = None,
) -> dict[str, Any]:
    roi_payload = [vision_roi_to_dict(roi) for roi in rois]
    payload = {
        "schema_version": 3,
        "ok": ok,
        "action": action or ("vision_lab_saved" if roi_payload else "vision_lab_closed_without_rois"),
        "status": status,
        "session_status": status,
        "yase_display": status,
        "image_path": str(image_path),
        "roi_count": len(roi_payload),
        "ready_for_recognition": bool(roi_payload),
        "rois": roi_payload,
        "recognition_result": vision_result_to_dict(result),
        "selected_recognition": selected_recognition or {},
    }
    if capture_id:
        payload["capture_id"] = capture_id
    if mirror_roi:
        payload["mirror_roi"] = deepcopy(mirror_roi)
        payload["mirror_view"] = True
        payload["mirror_flip_y"] = True
    if image_dimensions_px:
        payload["image_dimensions_px"] = deepcopy(image_dimensions_px)
    return payload


def coarse_skip_session_payload(
    *,
    image_path: str | Path,
    capture_id: str,
    image_dimensions_px: dict[str, int] | None = None,
) -> dict[str, Any]:
    if capture_id not in COARSE_TOP_CAPTURE_IDS:
        raise ValueError("assume-aligned skip is allowed only for cleanroom coarse top captures")
    payload = vision_session_payload(
        image_path=image_path,
        rois=(),
        result=None,
        status=(
            f"Operator skipped coarse review for {capture_id} and assumed the "
            "current position is aligned"
        ),
        ok=True,
        capture_id=capture_id,
        image_dimensions_px=image_dimensions_px,
        action=COARSE_SKIP_ACTION,
    )
    payload["skip_assume_aligned"] = True
    payload["operator_decision"] = "assume_current_coarse_position_is_correct"
    payload["skip_scope"] = "coarse_alignment_only"
    return payload


def run_vision_recognition_lab_session(
    image_path: str | Path,
    *,
    roi_output_path: str | Path | None = None,
    result_output_path: str | Path | None = None,
    initial_session: dict[str, Any] | None = None,
    capture_id: str | None = None,
) -> dict[str, Any]:
    source_path = Path(image_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"captured image does not exist: {source_path}")

    root = tk.Tk()
    root.withdraw()
    finished = False

    def finish() -> None:
        nonlocal finished
        finished = True
        root.quit()

    lab = VisionRecognitionLab(
        root,
        captured_image_path=source_path,
        session_done_callback=finish,
        show_session_done_button=True,
        initial_session=initial_session,
        capture_id=capture_id,
    )
    lab.protocol("WM_DELETE_WINDOW", lab._cancel_session)  # pylint: disable=protected-access
    try:
        root.mainloop()
        image_dimensions_px = (
            {
                "image_width_px": int(lab._source_gray_image.shape[1]),  # pylint: disable=protected-access
                "image_height_px": int(lab._source_gray_image.shape[0]),  # pylint: disable=protected-access
            }
            if lab._source_gray_image is not None  # pylint: disable=protected-access
            else None
        )
        if lab._session_skipped:  # pylint: disable=protected-access
            payload = coarse_skip_session_payload(
                image_path=source_path,
                capture_id=str(capture_id or ""),
                image_dimensions_px=image_dimensions_px,
            )
            if result_output_path is not None:
                payload["result_output_path"] = str(Path(result_output_path))
                _write_json(result_output_path, payload)
            return payload
        if lab._session_cancelled or not lab._session_saved:  # pylint: disable=protected-access
            payload = vision_session_payload(
                image_path=source_path,
                rois=(),
                result=None,
                status="Vision review cancelled; no memory update is allowed",
                ok=False,
                capture_id=capture_id,
                action="vision_lab_cancelled",
            )
            if result_output_path is not None:
                payload["result_output_path"] = str(Path(result_output_path))
                _write_json(result_output_path, payload)
            return payload
        status = "Vision recognition lab closed"
        if not finished:
            status = "Vision recognition lab ended"
        payload = vision_session_payload(
            image_path=source_path,
            rois=lab.current_rois(),
            result=lab._recognition_result,  # pylint: disable=protected-access
            status=status,
            selected_recognition=lab.selected_recognition_payload(),
            capture_id=capture_id,
            mirror_roi=lab.reviewed_mirror_roi_payload(),
            image_dimensions_px=image_dimensions_px,
        )
        if roi_output_path is not None:
            roi_payload = {
                "schema_version": payload["schema_version"],
                "image_path": payload["image_path"],
                "roi_count": payload["roi_count"],
                "rois": payload["rois"],
            }
            payload["roi_output_path"] = _write_json(roi_output_path, roi_payload)
        if result_output_path is not None:
            payload["result_output_path"] = str(Path(result_output_path))
            _write_json(result_output_path, payload)
        return payload
    finally:
        try:
            lab.destroy()
        except tk.TclError:
            pass
        try:
            root.destroy()
        except tk.TclError:
            pass


def run_vision_recognition_lab_from_params(params_in: dict[str, Any]) -> dict[str, Any]:
    image_path = params_in.get("image_path")
    if not image_path:
        raise ValueError("image_path is required")
    if params_in.get("dry_run"):
        gray_image = read_grayscale_image(image_path)
        payload = vision_session_payload(
            image_path=image_path,
            rois=(),
            result=None,
            status=f"dry run loaded {gray_image.shape[1]} x {gray_image.shape[0]} image",
        )
        result_output_path = params_in.get("result_output_path")
        if result_output_path:
            payload["result_output_path"] = str(Path(result_output_path))
            _write_json(result_output_path, payload)
        return payload
    return run_vision_recognition_lab_session(
        image_path,
        roi_output_path=params_in.get("roi_output_path"),
        result_output_path=params_in.get("result_output_path"),
        initial_session=params_in.get("initial_session"),
        capture_id=params_in.get("capture_id"),
    )


class VisionRecognitionLabStep(TMPythonStatementJ):
    """TMPython entrypoint that opens the existing ROI UI on a freshly captured image."""

    def run(self, params_in: dict[str, Any]) -> dict[str, Any]:
        try:
            return run_vision_recognition_lab_from_params(params_in)
        except Exception as exc:  # fail closed for YASE callers
            return {
                "schema_version": 3,
                "ok": False,
                "action": "abort",
                "status": f"VisionRecognitionLabStep failed: {exc}",
                "session_status": f"VisionRecognitionLabStep failed: {exc}",
                "yase_display": f"VisionRecognitionLabStep failed: {exc}",
                "traceback": traceback.format_exc(),
            }


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Open the cleanroom vision recognition lab.")
    parser.add_argument("--image", help="Open one cleanroom capture instead of the reference and saved-run library.")
    parser.add_argument(
        "--capture-id",
        help="Apply the matching capture role labels while reviewing --image.",
    )
    parser.add_argument("--roi-output", help="Write drawn ROIs to this JSON file when the lab closes.")
    parser.add_argument("--result-output", help="Write the full lab session result to this JSON file when the lab closes.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> dict[str, Any] | None:
    args = _parse_args(argv)
    if args.image:
        payload = run_vision_recognition_lab_session(
            args.image,
            roi_output_path=args.roi_output,
            result_output_path=args.result_output,
            capture_id=args.capture_id,
        )
        print(json.dumps(payload, sort_keys=True))
        return payload
    root = tk.Tk()
    root.withdraw()
    lab = VisionRecognitionLab(root)
    lab.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return None


def _activate_current_rb_capture_contract() -> None:
    """Bind the active Lab UI directly to the new cleanroom R/B IDs."""

    module_dir = str(python_root())
    if module_dir not in sys.path:
        sys.path.insert(0, module_dir)
    from cleanroom.programs.ball_alignment import CAPTURE_SPECS as active_specs, ROLE_SPECS as active_roles

    global DEFAULT_START_POSITION_ID
    global COARSE_TOP_CAPTURE_IDS
    global SIDE_VIEW_CAPTURE_IDS
    global CAPTURE_REVIEW_CONTEXT_LABELS
    global CURRENT_CLEANROOM_CAPTURE_IDS
    global CAPTURE_FEATURE_ROLE_OPTIONS

    DEFAULT_START_POSITION_ID = "2.1.1R"
    COARSE_TOP_CAPTURE_IDS = frozenset(
        capture_id
        for capture_id, spec in active_specs.items()
        if str(spec.get("view") or "") == "coarse_top"
    )
    SIDE_VIEW_CAPTURE_IDS = frozenset(
        capture_id
        for capture_id, spec in active_specs.items()
        if "side" in str(spec.get("view") or "")
    )
    CAPTURE_REVIEW_CONTEXT_LABELS = {
        capture_id: (
            f"{str(spec['target']).replace('_', ' ').upper()} - "
            f"{str(spec['view']).replace('_', ' ').upper()} "
            f"{str(spec['target_kind']).upper()}"
        )
        for capture_id, spec in active_specs.items()
    }
    CURRENT_CLEANROOM_CAPTURE_IDS = frozenset(active_specs)
    CAPTURE_FEATURE_ROLE_OPTIONS = {
        capture_id: (
            *(
                (role, role.replace("_", " ").title())
                for role in active_roles[capture_id]
            ),
            ("ignore", "Ignore this detection"),
        )
        for capture_id in active_specs
    }


_activate_current_rb_capture_contract()


if __name__ == "__main__":
    main()
