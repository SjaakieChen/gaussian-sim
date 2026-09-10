"""Cleanroom ball placement workflow for TMPython/YASE.

This module is intentionally self-contained. It imports no archived workflow
code; the data and formulas below are the active cleanroom contract.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from standard_cleanroom_run_storage import temporary_directory
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:  # pragma: no cover - exercised only inside TMPython.
    from tmpython.statement import TMPythonStatementJ
except Exception:  # pragma: no cover - local unit-test fallback.
    class TMPythonStatementJ:  # type: ignore[no-redef]
        pass


JsonDict = dict[str, Any]

SCHEMA_VERSION = 4
RUN_SCOPED_MEMORY_KEYS = (
    "capture_records",
    "capture_history",
    "camera_centering_plans",
    "transitions",
    "y_position_tracking",
    "xz_position_tracking",
    "workflow_status",
    "final_placement_diagnostics",
    "final_inspection",
    "final_placement_evidence",
)

DEFAULT_BALL_DIAMETER_UM = 500.0
DEFAULT_BALL_RADIUS_UM = DEFAULT_BALL_DIAMETER_UM / 2.0
# These are editable image-calibration defaults, not ball or placement sizes.
# Start Run records one immutable pair for the whole run.
LASER_RECTANGLE_SHORT_EDGE_UM = 500.0
LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM = 150.0
MEASUREMENT_SCALE_SCHEMA_VERSION = 1
TOP_VIEW_SCALE_REFERENCE_KEY = "top_view_laser_short_edge_um"
SIDE_VIEW_SCALE_REFERENCE_KEY = "side_view_lasing_to_air_height_um"
DEFAULT_MEASUREMENT_SCALE_REFERENCES_UM = {
    TOP_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SHORT_EDGE_UM,
    SIDE_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
}
PLACEMENT_PARAMETERS_SCHEMA_VERSION = 2
FOCAL_LENGTH_BALL_LENS_KEY = "focal_length_ball_lens_um"
DEFAULT_FOCAL_LENGTH_BALL_LENS_UM = 39.0
LASER_OVERHEAD_KEY = "laser_overhead_um"
DEFAULT_LASER_OVERHEAD_UM = 50.0
TRENCH_SIDE_SURFACE_GAP_UM = 150.0
# Clearance between the ball surface and the air edge for the rise-and-clear
# route. Named for the air edge because that is the reference it is actually
# measured from; it was previously called a trench-top clearance, which the
# code never located independently of the air edge.
RISE_AND_CLEAR_SURFACE_CLEARANCE_UM = 700.0
DEFAULT_OVERHANG_UM = 50.0
MIN_SIDE_CALIBRATION_LENGTH_PX = 3.0
# Default-only compatibility values. Runtime routes derive these coordinates
# from the immutable side reference selected in Start Run.
AIR_EDGE_SIDE_Y_DOWN_UM = -LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM
LASER_CLEARANCE_UM = 100.0
BALL_1_PARK_DELTA_Y_UM = 1500.0
BALL_1_PARK_DELTA_Z_UM = 1500.0
RISE_AND_CLEAR_X_CLEARANCE_UM = 100.0
# Preserved empirical approach height, not a derived one. This was previously
# computed as a ball centre 100 um above a trench floor 300 um below the trench
# top, which returned -50 um only because a 500 um ball cannot fit a 300 um
# trench. That floor dimension no longer describes the real part, so the value
# it happened to produce is stated directly and the dead arithmetic is gone.
# The commanded motion is unchanged: this still resolves to -200 um.
COARSE_APPROACH_ABOVE_AIR_EDGE_UM = 50.0
COARSE_TRENCH_TARGET_SIDE_Y_DOWN_UM = (
    AIR_EDGE_SIDE_Y_DOWN_UM - COARSE_APPROACH_ABOVE_AIR_EDGE_UM
)
RISE_AND_CLEAR_TARGET_SIDE_Y_DOWN_UM = AIR_EDGE_SIDE_Y_DOWN_UM - (
    RISE_AND_CLEAR_SURFACE_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM
)
ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM = 20000.0
BALL_2_ENTRY_MACHINE_Y_BIAS_UM = 400.0
APPLIED_MOVE_POSITION_TOLERANCE_UM = 1.0
CAPTURE_SETTINGS_SETTLE_DELAY_MS = 100
MANUAL_POSITION_SETTINGS_SETTLE_DELAY_MS = 100
FINAL_INSPECTION_SETTINGS_SETTLE_DELAY_MS = 50
OPTICAL_POST_SETUP_SETTLE_DELAY_MS = 50

TOP_VIEW_LONG_EDGE_ROLES = (
    "laser_top_long_edge_topview",
    "laser_bottom_long_edge_topview",
)
FINE_TOP_VIEW_LINE_ROLES = (
    *TOP_VIEW_LONG_EDGE_ROLES,
    "laser_short_edge_topview",
)
COARSE_TOP_VIEW_LINE_ROLES = (
    *TOP_VIEW_LONG_EDGE_ROLES,
    "trench_left_laser_topview",
)
# Fine top is the placement frame. Keep this compatibility name limited to
# code paths that operate on the zoomed, actual laser-short-edge view.
TOP_VIEW_LINE_ROLES = FINE_TOP_VIEW_LINE_ROLES
SIDE_VIEW_LINE_ROLES = (
    "laser_lasing_edge_sideview",
    "laser_air_edge_sideview",
    "laser_short_edge_sideview",
)


# Fine-top Machine X zero is the reviewed laser short edge. The non-zoomed
# 6.1.1R view independently measures trench-left to trench-right; the run's
# editable laser overhead converts that raw span to laser-short-edge to
# trench-right. Final X is expressed as the editable focal-length surface gap,
# so each ball center is one radius farther inward from its corresponding wall.
FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID = "6.1.1R"
FINAL_X_TARGET_CONVENTION = (
    "fine_laser_short_edge_ball1__trench_span_minus_overhead_ball2_v5"
)
# Pose and lighting are taken verbatim from the operator's manual save of
# 2026-08-18, not from a provisional constant. They are copied in rather than
# read from log/manual_saved_position_images at run time: that archive is
# runtime-mutable and is deliberately absent from deployment snapshots.
FINAL_INSPECTION_CAMERA_POSE_UM = {
    "machine_x_um": -36967.500,
    "machine_y_um": -45371.250,
    "machine_z_um": -96066.750,
    "zoom_um": 6000.000,
}
FINAL_INSPECTION_SETTINGS = {
    "exposure": 24955.0,
    "Illu_Coax": 0.3,
    "Illu_1": 0.9,
    "Illu_2": 0.9,
}
# Operator-requested standalone optimizer preset.  The generated optimizer
# applies it once after the setup UI is accepted and before entering its first
# operation loop.  The separate common/differential evaluation deliberately
# preserves the live settings supplied by its operator.
OPTICAL_OPTIMIZATION_SETTINGS = {
    "exposure": 10000.0,
    "Illu_Coax": 0.0,
    "Illu_1": 0.0,
    "Illu_2": 0.0,
}
FINAL_INSPECTION_POSE_PROVENANCE = {
    "source": "manual_saved_position_image",
    "save_label": "final placement top view grating side coarse",
    "archive_folder_relative_to_python_env": (
        "log/manual_saved_position_images/final_placement_top_view_grating_side_coarse/"
        "copy_001_2026-08-18T10_04_55Z"
    ),
    "saved_at_utc": "2026-08-18T10:04:55Z",
    "saved_image_sha256": "c8fe58ac6be2ce0a4e2990bc619eea6d884ae16dd83d2c14da1df0b4cb2d3be2",
}

MACHINE_AXES = ("machine_x_um", "machine_y_um", "machine_z_um")
STAGE_FOR_AXIS = {
    ("camera", "machine_x_um"): "Camera_X",
    ("camera", "machine_y_um"): "Camera_Y",
    ("camera", "machine_z_um"): "Camera_Z",
    ("tower_1", "machine_x_um"): "Align_X1",
    ("tower_1", "machine_y_um"): "Align_Y1",
    ("tower_1", "machine_z_um"): "Align_Z1",
    ("tower_2", "machine_x_um"): "Align_X2",
    ("tower_2", "machine_y_um"): "Align_Y2",
    ("tower_2", "machine_z_um"): "Align_Z2",
    ("zoom", "zoom_um"): "Zoom",
}
AXIS_FOR_STAGE = {stage: axis for axis, stage in STAGE_FOR_AXIS.items()}
TARGET_TOWER = {"ball_1": "tower_1", "ball_2": "tower_2"}

# Position anchors pair a reviewed vision coordinate with the raw tower pose
# from that exact grab. The split coarse-top image establishes coarse X/Z and
# the split coarse-side image establishes coarse Y. Later captures promote the active anchor to a more precise
# candidate without discarding the still-valid coarse fallback.  Every move
# reads the current tower pose afresh, so commanded or manual motion after the
# source image is included exactly once.
COARSE_XZ_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.1.1B", "ball_2": "6.1.1B"}
COARSE_Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.1.2B", "ball_2": "6.1.2B"}
Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "3.1.2B", "ball_2": "7.1.2B"}
XZ_ANCHOR_REFERENCE_CAPTURE = {"ball_1": "4.1.3R", "ball_2": "8.1.3R"}
XZ_ANCHOR_BALL_CAPTURE = {"ball_1": "4.1.4B", "ball_2": "8.1.4B"}
Y_ANCHOR_PRECISION_ORDER = ("coarse", "refined")
XZ_ANCHOR_PRECISION_ORDER = ("coarse", "fine")
# v3 moved the side_y_down zero from P_air_short to P_lasing_short. The token
# change is load-bearing: y_position_anchor() rejects any anchor that does not
# carry it, so anchors measured against the old origin fail closed and force a
# fresh side capture instead of silently placing 150 um off.
SIDE_Y_CONVENTION = "p_lasing_short_origin_air_to_lasing_signed_axis_v3"
FINE_XZ_ANCHOR_CONVENTION = "fine_top_laser_short_edge_and_ball_machine_xz_v4"
TOP_X_COORDINATE_CONVENTION = (
    "capture_specific_left_reference_x0__fine_laser__coarse_trench_left__v3"
)

CALIBRATION_BY_TARGET = {
    "ball_1": {
        "pickup_position_id": "1.1",
        "entry_position_id": "2.1",
        "tower": "tower_1",
    },
    "ball_2": {
        "pickup_position_id": "5.1",
        "entry_position_id": "6.1",
        "tower": "tower_2",
    },
}

ROLE_SPECS: dict[str, list[str]] = {
    "2.1.1R": [*COARSE_TOP_VIEW_LINE_ROLES],
    "2.1.1B": ["ball_1_gross_ball"],
    "2.1.2R": [*SIDE_VIEW_LINE_ROLES],
    "2.1.2B": ["ball_1_side_ball"],
    "2.2.1": [],
    "3.1.1R": [*SIDE_VIEW_LINE_ROLES],
    "3.1.1B": ["ball_1_side_ball"],
    "3.1.2R": [*SIDE_VIEW_LINE_ROLES],
    "3.1.2B": ["ball_1_side_ball"],
    "4.1.1R": [*COARSE_TOP_VIEW_LINE_ROLES],
    "4.1.1B": ["ball_1_top_ball"],
    "4.1.2R": [*TOP_VIEW_LINE_ROLES],
    "4.1.2B": ["ball_1_top_ball"],
    "4.1.3R": [*TOP_VIEW_LINE_ROLES],
    "4.1.4B": ["ball_1_top_ball"],
    "6.1.1R": [*COARSE_TOP_VIEW_LINE_ROLES, "trench_side_right"],
    "6.1.1B": ["ball_2_gross_ball"],
    "6.1.2R": [*SIDE_VIEW_LINE_ROLES],
    "6.1.2B": ["ball_2_side_ball"],
    "6.2.1": [],
    "7.1.1R": [*SIDE_VIEW_LINE_ROLES],
    "7.1.1B": ["ball_2_side_ball"],
    "7.1.2R": [*SIDE_VIEW_LINE_ROLES],
    "7.1.2B": ["ball_2_side_ball"],
    "8.1.1R": [*COARSE_TOP_VIEW_LINE_ROLES],
    "8.1.1B": ["ball_2_top_ball"],
    "8.1.2R": [*TOP_VIEW_LINE_ROLES],
    "8.1.2B": ["ball_2_top_ball"],
    "8.1.3R": [*TOP_VIEW_LINE_ROLES],
    "8.1.4B": ["ball_2_top_ball"],
}

CAPTURE_SPECS: dict[str, JsonDict] = {
    "2.1.1R": {"position_id": "2.1", "target": "ball_1", "view": "coarse_top", "target_kind": "rectangle", "pair_capture_id": "2.1.1B"},
    "2.1.1B": {"position_id": "2.1", "target": "ball_1", "view": "coarse_top", "target_kind": "ball", "pair_capture_id": "2.1.1R"},
    "2.1.2R": {"position_id": "2.1", "target": "ball_1", "view": "coarse_side", "target_kind": "rectangle", "live_pose_only": True, "pair_capture_id": "2.1.2B"},
    "2.1.2B": {"position_id": "2.1", "target": "ball_1", "view": "coarse_side", "target_kind": "ball", "pair_capture_id": "2.1.2R"},
    "2.2.1": {
        "position_id": "2.2",
        "target": "ball_1",
        "view": "side_confirm",
        "target_kind": "visual",
        "operator_review_required": False,
    },
    "3.1.1R": {"position_id": "3.1", "target": "ball_1", "view": "side_zoom_intermediate", "target_kind": "rectangle", "pair_capture_id": "3.1.1B"},
    "3.1.1B": {"position_id": "3.1", "target": "ball_1", "view": "side_zoom_intermediate", "target_kind": "ball", "pair_capture_id": "3.1.1R"},
    "3.1.2R": {"position_id": "3.1", "target": "ball_1", "view": "side_zoom_refine", "target_kind": "rectangle", "pair_capture_id": "3.1.2B"},
    "3.1.2B": {"position_id": "3.1", "target": "ball_1", "view": "side_zoom_refine", "target_kind": "ball", "pair_capture_id": "3.1.2R"},
    "4.1.1R": {"position_id": "4.1", "target": "ball_1", "view": "top_ball_and_laser_confirm", "target_kind": "rectangle", "pair_capture_id": "4.1.1B"},
    "4.1.1B": {"position_id": "4.1", "target": "ball_1", "view": "top_ball_and_laser_confirm", "target_kind": "ball", "pair_capture_id": "4.1.1R"},
    "4.1.2R": {"position_id": "4.1", "target": "ball_1", "view": "top_half_zoom", "target_kind": "rectangle", "pair_capture_id": "4.1.2B"},
    "4.1.2B": {"position_id": "4.1", "target": "ball_1", "view": "top_half_zoom", "target_kind": "ball", "pair_capture_id": "4.1.2R"},
    "4.1.3R": {"position_id": "4.1", "target": "ball_1", "view": "fine_top_laser", "target_kind": "rectangle", "pair_capture_id": "4.1.4B"},
    "4.1.4B": {"position_id": "4.1", "target": "ball_1", "view": "fine_top_ball", "target_kind": "ball", "pair_capture_id": "4.1.3R"},
    "6.1.1R": {"position_id": "6.1", "target": "ball_2", "view": "coarse_top", "target_kind": "rectangle", "pair_capture_id": "6.1.1B"},
    "6.1.1B": {"position_id": "6.1", "target": "ball_2", "view": "coarse_top", "target_kind": "ball", "pair_capture_id": "6.1.1R"},
    "6.1.2R": {"position_id": "6.1", "target": "ball_2", "view": "coarse_side", "target_kind": "rectangle", "live_pose_only": True, "pair_capture_id": "6.1.2B"},
    "6.1.2B": {"position_id": "6.1", "target": "ball_2", "view": "coarse_side", "target_kind": "ball", "pair_capture_id": "6.1.2R"},
    "6.2.1": {
        "position_id": "6.2",
        "target": "ball_2",
        "view": "side_confirm",
        "target_kind": "visual",
        "operator_review_required": False,
    },
    "7.1.1R": {"position_id": "7.1", "target": "ball_2", "view": "side_zoom_intermediate", "target_kind": "rectangle", "pair_capture_id": "7.1.1B"},
    "7.1.1B": {"position_id": "7.1", "target": "ball_2", "view": "side_zoom_intermediate", "target_kind": "ball", "pair_capture_id": "7.1.1R"},
    "7.1.2R": {"position_id": "7.1", "target": "ball_2", "view": "side_zoom_refine", "target_kind": "rectangle", "pair_capture_id": "7.1.2B"},
    "7.1.2B": {"position_id": "7.1", "target": "ball_2", "view": "side_zoom_refine", "target_kind": "ball", "pair_capture_id": "7.1.2R"},
    "8.1.1R": {"position_id": "8.1", "target": "ball_2", "view": "top_ball_and_laser_confirm", "target_kind": "rectangle", "pair_capture_id": "8.1.1B"},
    "8.1.1B": {"position_id": "8.1", "target": "ball_2", "view": "top_ball_and_laser_confirm", "target_kind": "ball", "pair_capture_id": "8.1.1R"},
    "8.1.2R": {"position_id": "8.1", "target": "ball_2", "view": "top_half_zoom", "target_kind": "rectangle", "pair_capture_id": "8.1.2B"},
    "8.1.2B": {"position_id": "8.1", "target": "ball_2", "view": "top_half_zoom", "target_kind": "ball", "pair_capture_id": "8.1.2R"},
    "8.1.3R": {"position_id": "8.1", "target": "ball_2", "view": "fine_top_laser", "target_kind": "rectangle", "pair_capture_id": "8.1.4B"},
    "8.1.4B": {"position_id": "8.1", "target": "ball_2", "view": "fine_top_ball", "target_kind": "ball", "pair_capture_id": "8.1.3R"},
}

CAPTURE_ORDER_BY_TARGET = {
    "ball_1": ["2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1", "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B", "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B"],
    "ball_2": ["6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1", "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B", "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B"],
}

MANDATORY_AUTOFOCUS_CAPTURE_IDS = frozenset(
    {
        "3.1.2R",
        "3.1.2B",
        "4.1.3R",
        "4.1.4B",
        "7.1.2R",
        "7.1.2B",
        "8.1.3R",
        "8.1.4B",
    }
)
WORKFLOW_AUTOFOCUS_CAPTURE_IDS = frozenset(
    capture_id
    for capture_id, spec in CAPTURE_SPECS.items()
    if bool(spec.get("operator_review_required", True))
)

CAPTURE_FOCUS_POLICY: dict[str, JsonDict] = {
    capture_id: {
        # Every operator-reviewed workflow capture offers Retake and Autofocus.
        # The original fine-side/fine-top captures remain the only mandatory
        # autofocus steps; all earlier review captures expose it as an option.
        "enabled": capture_id in WORKFLOW_AUTOFOCUS_CAPTURE_IDS,
        "mandatory_before_review": capture_id in MANDATORY_AUTOFOCUS_CAPTURE_IDS,
        "stage": "Camera_Y",
        "roi_kind": (
            "circle"
            if CAPTURE_SPECS[capture_id]["target_kind"] == "ball"
            else "rectangle"
        ),
        "roi_source": "operator_reviewed_yellow",
        "operator_confirmation_required": capture_id in WORKFLOW_AUTOFOCUS_CAPTURE_IDS,
    }
    for capture_id in CAPTURE_SPECS
}
ALLOWED_AUTOFOCUS_ROI_SOURCES = frozenset(
    {"operator_reviewed_yellow", "operator_reviewed_selection"}
)

CAPTURE_CONTRACT_VERSION = 9
CAPTURE_ID_SCHEME = "cleanroom_r_b_capture_ids_v2"
ACTIVE_RUN_CONTRACT_VERSION = 6
OVERLAY_SNAPSHOT_SCHEMA_VERSION = 2


def capture_contract_payload(capture_id: str) -> JsonDict:
    """Return the portable identity required before reusing saved capture evidence.

    Capture IDs were renamed between historical migrations, so an ID alone is
    not enough to prove that an archived image represents the current step.
    The demo and ROI tooling require this contract on new run/manual evidence
    before treating it as current-contract evidence.
    """

    if capture_id not in CAPTURE_SPECS:
        raise ValueError(f"unknown capture_id {capture_id}")
    spec = CAPTURE_SPECS[capture_id]
    return {
        "schema_version": CAPTURE_CONTRACT_VERSION,
        "record_type": "cleanroom_capture_contract",
        "capture_id_scheme": CAPTURE_ID_SCHEME,
        "capture_id": capture_id,
        "position_id": str(spec["position_id"]),
        "target": str(spec["target"]),
        "view": str(spec["view"]),
        "operator_review_required": bool(spec.get("operator_review_required", True)),
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "fine_xz_anchor_convention": FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
        "required_roles": list(ROLE_SPECS[capture_id]),
        "focus_policy": deepcopy_json(CAPTURE_FOCUS_POLICY[capture_id]),
    }

# An accepted source capture calculates and stores one absolute Camera_X/Z
# target for the later zoom entry. The coarse 2.1.1/6.1.1 captures combine top
# X with labeled side Y; 3.1.1/7.1.1 then recenter the refined side view.
# Fine-top sources 4.1.1/8.1.1 and 4.1.2/8.1.2 use top X and top Y only. YASE
# reads the remembered target immediately before the destination capture and
# never re-derives it from the current camera pose.
CAMERA_CENTERING_DESTINATION_BY_SOURCE = {
    "2.1.2B": "3.1.1R",
    "6.1.2B": "7.1.1R",
    "3.1.1B": "3.1.2R",
    "7.1.1B": "7.1.2R",
    "4.1.1B": "4.1.2R",
    "8.1.1B": "8.1.2R",
    "4.1.2B": "4.1.3R",
    "8.1.2B": "8.1.3R",
}
SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS = frozenset({"2.1.2B", "6.1.2B"})
COARSE_TOP_CAPTURE_BY_SIDE_SOURCE = {"2.1.2B": "2.1.1B", "6.1.2B": "6.1.1B"}
SIDE_RECENTER_CAMERA_CENTERING_SOURCE_IDS = frozenset({"3.1.1B", "7.1.1B"})
TOP_VIEW_CAMERA_CENTERING_SOURCE_IDS = frozenset({"4.1.1B", "8.1.1B", "4.1.2B", "8.1.2B"})
CAMERA_CENTERING_SOURCE_BY_DESTINATION = {
    destination: source
    for source, destination in CAMERA_CENTERING_DESTINATION_BY_SOURCE.items()
}
CAMERA_CENTERING_PRESERVE_THROUGH = {}
TRANSITION_ORDER_BY_TARGET = {
    "ball_1": ["1.2.0", "2.2.0", "4.1.0", "4.2.0", "9.2.0"],
    "ball_2": ["5.2.0", "6.2.0", "8.1.0", "9.1.0"],
}
TRANSITION_SPECS: dict[str, JsonDict] = {
    "2.2.0": {
        "target": "ball_1",
        "kind": "coarse_to_trench",
        "coarse_top_rectangle_capture_id": "2.1.1R",
        "coarse_top_ball_capture_id": "2.1.1B",
        "coarse_side_rectangle_capture_id": "2.1.2R",
        "coarse_side_ball_capture_id": "2.1.2B",
    },
    "6.2.0": {
        "target": "ball_2",
        "kind": "coarse_to_trench",
        "coarse_top_rectangle_capture_id": "6.1.1R",
        "coarse_top_ball_capture_id": "6.1.1B",
        "coarse_side_rectangle_capture_id": "6.1.2R",
        "coarse_side_ball_capture_id": "6.1.2B",
    },
    "4.1.0": {
        "target": "ball_1",
        "kind": "rise_and_clear_laser",
        "coarse_rectangle_capture_id": "2.1.1R",
        "coarse_ball_capture_id": "2.1.1B",
        "refine_rectangle_capture_id": "3.1.2R",
        "refine_ball_capture_id": "3.1.2B",
    },
    "8.1.0": {
        "target": "ball_2",
        "kind": "rise_and_clear_laser",
        "coarse_rectangle_capture_id": "6.1.1R",
        "coarse_ball_capture_id": "6.1.1B",
        "refine_rectangle_capture_id": "7.1.2R",
        "refine_ball_capture_id": "7.1.2B",
    },
    "4.2.0": {
        "target": "ball_1",
        "kind": "park_ball_1",
        "ball_capture_id": "4.1.4B",
    },
    "9.2.0": {
        "target": "ball_1",
        "kind": "final_place",
        "refine_rectangle_capture_id": "3.1.2R",
        "refine_ball_capture_id": "3.1.2B",
        "laser_capture_id": "4.1.3R",
        "ball_capture_id": "4.1.4B",
    },
    "9.1.0": {
        "target": "ball_2",
        "kind": "final_place",
        "refine_rectangle_capture_id": "7.1.2R",
        "refine_ball_capture_id": "7.1.2B",
        "laser_capture_id": "8.1.3R",
        "ball_capture_id": "8.1.4B",
        "trench_span_capture_id": FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID,
    },
}
FINAL_PLACEMENT_TRANSITION_ORDER = ("9.1.0", "9.2.0")

def _camera_settings(
    *,
    exposure: float,
    zoom_um: float,
    illu_coax: float = 0.9,
    illu_1: float = 0.9,
    illu_2: float = 0.9,
    source: str = "canonical root capture contract",
) -> JsonDict:
    return {
        "exposure": float(exposure),
        "Illu_Coax": float(illu_coax),
        "Illu_1": float(illu_1),
        "Illu_2": float(illu_2),
        "zoom_um": float(zoom_um),
        "source": source,
    }


CAPTURE_LIGHTING_PRESETS: dict[str, tuple[float, float, float, float]] = {
    "2.1.1R": (200000.0, 0.05, 0.0, 0.0),
    "2.1.1B": (200000.0, 0.05, 0.0, 0.0),
    "2.1.2R": (200000.0, 0.05, 0.0, 0.0),
    "2.1.2B": (200000.0, 0.05, 0.0, 0.0),
    "2.2.1": (10990.0, 0.9, 0.9, 0.9),
    "3.1.1R": (100000.0, 0.2, 0.0, 0.0),
    "3.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "3.1.2R": (200000.0, 0.2, 0.0, 0.0),
    "3.1.2B": (200000.0, 0.2, 0.0, 0.0),
    "4.1.1R": (100000.0, 0.2, 0.0, 0.0),
    "4.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "4.1.2R": (100000.0, 0.2, 0.0, 0.0),
    "4.1.2B": (100000.0, 0.2, 0.0, 0.0),
    "4.1.3R": (200000.0, 0.2, 0.0, 0.0),
    "4.1.4B": (75005.0, 0.9, 0.0, 0.0),
    "6.1.1R": (200000.0, 0.05, 0.0, 0.0),
    "6.1.1B": (200000.0, 0.05, 0.0, 0.0),
    "6.1.2R": (200000.0, 0.05, 0.0, 0.0),
    "6.1.2B": (200000.0, 0.05, 0.0, 0.0),
    "6.2.1": (10990.0, 0.9, 0.9, 0.9),
    "7.1.1R": (100000.0, 0.2, 0.0, 0.0),
    "7.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "7.1.2R": (200000.0, 0.2, 0.0, 0.0),
    "7.1.2B": (200000.0, 0.2, 0.0, 0.0),
    "8.1.1R": (100000.0, 0.2, 0.0, 0.0),
    "8.1.1B": (100000.0, 0.2, 0.0, 0.0),
    "8.1.2R": (100000.0, 0.2, 0.0, 0.0),
    "8.1.2B": (100000.0, 0.2, 0.0, 0.0),
    "8.1.3R": (200000.0, 0.2, 0.9, 0.9),
    "8.1.4B": (75005.0, 0.9, 0.0, 0.0),
}


def _regime_camera_settings(capture_id: str, *, zoom_um: float) -> JsonDict:
    exposure, illu_coax, illu_1, illu_2 = CAPTURE_LIGHTING_PRESETS[capture_id]
    return _camera_settings(
        exposure=exposure,
        zoom_um=zoom_um,
        illu_coax=illu_coax,
        illu_1=illu_1,
        illu_2=illu_2,
        source="explicit active cleanroom lighting regime",
    )


def _camera_only_position(position_id: str, label: str, *, exposure: float = 10990.0) -> JsonDict:
    return {
        "canonical_position_id": position_id,
        "label": label,
        "machine_positions_um": {
            "camera": {
                "machine_x_um": -38997.0,
                "machine_y_um": -45996.0,
                "machine_z_um": -97694.0,
            }
        },
        "camera_settings": _camera_settings(exposure=exposure, zoom_um=0.0),
    }


# Active data is expressed directly in the canonical current names. Historical numeric
# identifiers are intentionally not used as intermediate dictionary keys, so a
# later edit cannot accidentally revive a retired Ball 2 calibration alias.
DEFAULT_CLEANROOM_DATA: JsonDict = {
    "schema_version": SCHEMA_VERSION,
    "description": (
        "Migration V21 canonical R/B cleanroom source data. Position 1.1 and 5.1 are the "
        "operator-trusted Ball 1 and Ball 2 calibration coordinates; 2.1 and 6.1 "
        "are the operator-trusted chip-entry coordinates. Historical workflow "
        "logic is not inherited."
    ),
    "stored_positions": {
        "1.1": {
            "canonical_position_id": "1.1",
            "label": "ball_1_calibration",
            "coordinate_provenance": "operator-trusted August 4 manual Ball 1 calibration save",
            "machine_positions_um": {
                "tower_1": {"machine_x_um": -26622.991842, "machine_y_um": 11199.999301, "machine_z_um": 50397.838237},
                "camera": {"machine_x_um": -74996.25, "machine_y_um": -44001.0, "machine_z_um": -60395.25},
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": _camera_settings(exposure=10990.0, zoom_um=0.0),
        },
        "2.1": {
            "canonical_position_id": "2.1",
            "label": "ball_1_chip_entry",
            "coordinate_provenance": "operator-trusted August 4 manual Ball 1 chip-entry save",
            "machine_positions_um": {
                "tower_1": {"machine_x_um": 4376.941408, "machine_y_um": 12699.999263, "machine_z_um": 14398.140471},
                "camera": {"machine_x_um": -38997.0, "machine_y_um": -45495.75, "machine_z_um": -97694.25},
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": _camera_settings(exposure=10990.0, zoom_um=0.0),
        },
        "2.2": _camera_only_position("2.2", "ball_1_wide_side"),
        "3.1": _camera_only_position("3.1", "ball_1_fine_side"),
        "4.1": _camera_only_position("4.1", "ball_1_fine_top"),
        "5.1": {
            "canonical_position_id": "5.1",
            "label": "ball_2_calibration",
            "coordinate_provenance": "operator-trusted August 4 manual Ball 2 calibration save",
            "machine_positions_um": {
                "tower_2": {"machine_x_um": 35300.00183, "machine_y_um": 11599.981292, "machine_z_um": -34100.009371},
                "camera": {"machine_x_um": -3500.25, "machine_y_um": -45996.75, "machine_z_um": -119193.75},
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": _camera_settings(exposure=10990.0, zoom_um=0.0),
        },
        "6.1": {
            "canonical_position_id": "6.1",
            "label": "ball_2_chip_entry",
            "coordinate_provenance": "operator-trusted August 4 manual Ball 2 chip-entry save",
            "machine_positions_um": {
                "tower_2": {"machine_x_um": 499.948286, "machine_y_um": 12599.939334, "machine_z_um": -14899.891906},
                "camera": {"machine_x_um": -38997.0, "machine_y_um": -45996.75, "machine_z_um": -97694.25},
                "zoom": {"zoom_um": 0.0},
            },
            "camera_settings": _camera_settings(exposure=10990.0, zoom_um=0.0),
        },
        "6.2": _camera_only_position("6.2", "ball_2_wide_side"),
        "7.1": _camera_only_position("7.1", "ball_2_fine_side"),
        "8.1": _camera_only_position("8.1", "ball_2_fine_top", exposure=10100.0),
    },
    "capture_camera_pose_overrides": {
        "2.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -45495.75, "machine_z_um": -97694.25},
        "2.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -45495.75, "machine_z_um": -97694.25},
        "2.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -45495.75, "machine_z_um": -97694.25},
        "2.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -45495.75, "machine_z_um": -97694.25},
        "2.2.1": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0},
        "3.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "3.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "3.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "3.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "4.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -45095.0, "machine_z_um": -97694.0},
        "4.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -45095.0, "machine_z_um": -97694.0},
        "4.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -44997.0, "machine_z_um": -97694.0},
        "4.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -44997.0, "machine_z_um": -97694.0},
        "4.1.3R": {"machine_y_um": -44997.0},
        "4.1.4B": {"machine_y_um": -44997.0},
        "6.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -45996.75, "machine_z_um": -97694.25},
        "6.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -45996.75, "machine_z_um": -97694.25},
        "6.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -45996.75, "machine_z_um": -97694.25},
        "6.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -45996.75, "machine_z_um": -97694.25},
        "6.2.1": {"machine_x_um": -38997.0, "machine_y_um": -45996.0, "machine_z_um": -97694.0},
        "7.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "7.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "7.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "7.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -47798.0, "machine_z_um": -97694.0},
        "8.1.1R": {"machine_x_um": -38997.0, "machine_y_um": -45095.0, "machine_z_um": -97694.0},
        "8.1.1B": {"machine_x_um": -38997.0, "machine_y_um": -45095.0, "machine_z_um": -97694.0},
        "8.1.2R": {"machine_x_um": -38997.0, "machine_y_um": -44997.0, "machine_z_um": -97694.0},
        "8.1.2B": {"machine_x_um": -38997.0, "machine_y_um": -44997.0, "machine_z_um": -97694.0},
        "8.1.3R": {"machine_y_um": -44997.0},
        "8.1.4B": {"machine_y_um": -44997.0},
    },
    "capture_settings_overrides": {
        "2.1.1R": _regime_camera_settings("2.1.1R", zoom_um=0.0),
        "2.1.1B": _regime_camera_settings("2.1.1B", zoom_um=0.0),
        "2.1.2R": _regime_camera_settings("2.1.2R", zoom_um=0.0),
        "2.1.2B": _regime_camera_settings("2.1.2B", zoom_um=0.0),
        "2.2.1": _regime_camera_settings("2.2.1", zoom_um=0.0),
        "3.1.1R": _regime_camera_settings("3.1.1R", zoom_um=2000.0),
        "3.1.1B": _regime_camera_settings("3.1.1B", zoom_um=2000.0),
        "3.1.2R": _regime_camera_settings("3.1.2R", zoom_um=4500.0),
        "3.1.2B": _regime_camera_settings("3.1.2B", zoom_um=4500.0),
        "4.1.1R": _regime_camera_settings("4.1.1R", zoom_um=0.0),
        "4.1.1B": _regime_camera_settings("4.1.1B", zoom_um=0.0),
        "4.1.2R": _regime_camera_settings("4.1.2R", zoom_um=2000.0),
        "4.1.2B": _regime_camera_settings("4.1.2B", zoom_um=2000.0),
        "4.1.3R": _regime_camera_settings("4.1.3R", zoom_um=4000.0),
        "4.1.4B": _regime_camera_settings("4.1.4B", zoom_um=4000.0),
        "6.1.1R": _regime_camera_settings("6.1.1R", zoom_um=0.0),
        "6.1.1B": _regime_camera_settings("6.1.1B", zoom_um=0.0),
        "6.1.2R": _regime_camera_settings("6.1.2R", zoom_um=0.0),
        "6.1.2B": _regime_camera_settings("6.1.2B", zoom_um=0.0),
        "6.2.1": _regime_camera_settings("6.2.1", zoom_um=0.0),
        "7.1.1R": _regime_camera_settings("7.1.1R", zoom_um=2000.0),
        "7.1.1B": _regime_camera_settings("7.1.1B", zoom_um=2000.0),
        "7.1.2R": _regime_camera_settings("7.1.2R", zoom_um=4500.0),
        "7.1.2B": _regime_camera_settings("7.1.2B", zoom_um=4500.0),
        "8.1.1R": _regime_camera_settings("8.1.1R", zoom_um=0.0),
        "8.1.1B": _regime_camera_settings("8.1.1B", zoom_um=0.0),
        "8.1.2R": _regime_camera_settings("8.1.2R", zoom_um=2000.0),
        "8.1.2B": _regime_camera_settings("8.1.2B", zoom_um=2000.0),
        "8.1.3R": _regime_camera_settings("8.1.3R", zoom_um=4000.0),
        "8.1.4B": _regime_camera_settings("8.1.4B", zoom_um=4000.0),
    },
    "role_specs": copy.deepcopy(ROLE_SPECS),
    "role_defaults": {"capture_defaults": {}},
}


@dataclass(frozen=True)
class Circle:
    x: float
    y: float
    radius: float


@dataclass(frozen=True)
class Line:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def x_mid(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def y_mid(self) -> float:
        return 0.5 * (self.y1 + self.y2)


@dataclass(frozen=True)
class Rectangle:
    corners: tuple[tuple[float, float], ...]


def utc_now_text() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def deepcopy_json(value: Any) -> Any:
    return copy.deepcopy(value)


def as_dict(value: Any) -> JsonDict:
    return value if isinstance(value, dict) else {}


def finite_float(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    return result


def exact_integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an exact integer")
    return value


def positive_float(value: Any, label: str) -> float:
    result = finite_float(value, label)
    if result <= 0:
        raise ValueError(f"{label} must be positive")
    return result


def nonnegative_float(value: Any, label: str) -> float:
    result = finite_float(value, label)
    if result < 0:
        raise ValueError(f"{label} must be zero or positive")
    return result


def measurement_scale_snapshot(
    top_view_laser_short_edge_um: Any = LASER_RECTANGLE_SHORT_EDGE_UM,
    side_view_lasing_to_air_height_um: Any = LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
) -> JsonDict:
    """Build the immutable top/side image-scale contract for one run."""

    core = {
        "schema_version": MEASUREMENT_SCALE_SCHEMA_VERSION,
        TOP_VIEW_SCALE_REFERENCE_KEY: positive_float(
            top_view_laser_short_edge_um,
            TOP_VIEW_SCALE_REFERENCE_KEY,
        ),
        SIDE_VIEW_SCALE_REFERENCE_KEY: positive_float(
            side_view_lasing_to_air_height_um,
            SIDE_VIEW_SCALE_REFERENCE_KEY,
        ),
    }
    canonical = json.dumps(
        core,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return {
        **core,
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def validate_measurement_scale_snapshot(value: Any, label: str = "measurement_scale") -> JsonDict:
    """Validate values and digest, returning one normalized detached snapshot."""

    raw = as_dict(value)
    if not raw:
        raise ValueError(f"{label} is required")
    version = exact_integer(raw.get("schema_version"), f"{label}.schema_version")
    if version != MEASUREMENT_SCALE_SCHEMA_VERSION:
        raise ValueError(
            f"{label}.schema_version must be {MEASUREMENT_SCALE_SCHEMA_VERSION}"
        )
    normalized = measurement_scale_snapshot(
        raw.get(TOP_VIEW_SCALE_REFERENCE_KEY),
        raw.get(SIDE_VIEW_SCALE_REFERENCE_KEY),
    )
    supplied_digest = str(raw.get("sha256") or "").strip().lower()
    if supplied_digest != normalized["sha256"]:
        raise ValueError(f"{label}.sha256 does not match its scale values")
    return normalized


def measurement_scale_from_session(session: JsonDict) -> JsonDict:
    """Return a session's run scale, with fixed defaults only for legacy evidence."""

    raw = session.get("measurement_scale")
    if raw is None:
        return measurement_scale_snapshot()
    return validate_measurement_scale_snapshot(raw, "session.measurement_scale")


def measurement_scale_reference_um(session: JsonDict, key: str) -> float:
    if key not in DEFAULT_MEASUREMENT_SCALE_REFERENCES_UM:
        raise ValueError(f"unsupported measurement scale reference {key}")
    return positive_float(
        measurement_scale_from_session(session)[key],
        f"measurement_scale.{key}",
    )


def bind_session_measurement_scale(session: JsonDict, run_scale: JsonDict) -> None:
    """Bind a submitted review to the run scale and reject conflicting callers."""

    normalized = validate_measurement_scale_snapshot(run_scale, "active_run.measurement_scale")
    supplied = session.get("measurement_scale")
    if supplied is not None:
        submitted = validate_measurement_scale_snapshot(
            supplied,
            "review_session.measurement_scale",
        )
        if submitted != normalized:
            raise ValueError("review session measurement scale does not match the active run")
    session["measurement_scale"] = deepcopy_json(normalized)


def placement_parameters_snapshot(
    focal_length_ball_lens_um: Any = DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
    laser_overhead_um: Any = DEFAULT_LASER_OVERHEAD_UM,
) -> JsonDict:
    """Build the immutable final-placement parameter contract for one run."""

    core = {
        "schema_version": PLACEMENT_PARAMETERS_SCHEMA_VERSION,
        FOCAL_LENGTH_BALL_LENS_KEY: positive_float(
            focal_length_ball_lens_um,
            FOCAL_LENGTH_BALL_LENS_KEY,
        ),
        LASER_OVERHEAD_KEY: nonnegative_float(
            laser_overhead_um,
            LASER_OVERHEAD_KEY,
        ),
    }
    canonical = json.dumps(
        core,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return {
        **core,
        "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    }


def validate_placement_parameters_snapshot(
    value: Any,
    label: str = "placement_parameters",
) -> JsonDict:
    """Validate run placement values and digest, returning a detached snapshot."""

    raw = as_dict(value)
    if not raw:
        raise ValueError(f"{label} is required")
    version = exact_integer(raw.get("schema_version"), f"{label}.schema_version")
    if version != PLACEMENT_PARAMETERS_SCHEMA_VERSION:
        raise ValueError(
            f"{label}.schema_version must be {PLACEMENT_PARAMETERS_SCHEMA_VERSION}"
        )
    normalized = placement_parameters_snapshot(
        raw.get(FOCAL_LENGTH_BALL_LENS_KEY),
        raw.get(LASER_OVERHEAD_KEY),
    )
    supplied_digest = str(raw.get("sha256") or "").strip().lower()
    if supplied_digest != normalized["sha256"]:
        raise ValueError(f"{label}.sha256 does not match its placement values")
    return normalized


def bind_session_placement_parameters(session: JsonDict, run_parameters: JsonDict) -> None:
    """Bind a submitted review to the run's immutable placement parameters."""

    normalized = validate_placement_parameters_snapshot(
        run_parameters,
        "active_run.placement_parameters",
    )
    supplied = session.get("placement_parameters")
    if supplied is not None:
        submitted = validate_placement_parameters_snapshot(
            supplied,
            "review_session.placement_parameters",
        )
        if submitted != normalized:
            raise ValueError("review session placement parameters do not match the active run")
    session["placement_parameters"] = deepcopy_json(normalized)


def side_air_edge_y_down_um(session: JsonDict) -> float:
    return -measurement_scale_reference_um(session, SIDE_VIEW_SCALE_REFERENCE_KEY)


def coarse_trench_target_side_y_down_um(session: JsonDict) -> float:
    return side_air_edge_y_down_um(session) - COARSE_APPROACH_ABOVE_AIR_EDGE_UM


def rise_and_clear_target_side_y_down_um(session: JsonDict) -> float:
    return side_air_edge_y_down_um(session) - (
        RISE_AND_CLEAR_SURFACE_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM
    )


def required_text(mapping: JsonDict, key: str) -> str:
    value = str(mapping.get(key) or "").strip()
    if not value:
        raise ValueError(f"{key} is required")
    return value


def require_schema(params: JsonDict) -> None:
    version = exact_integer(params.get("schema_version"), "schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}")


def default_memory_path() -> Path:
    return Path.cwd() / "log" / "cleanroom_vision_memory.json"


def memory_path_from_params(params: JsonDict) -> Path:
    return Path(str(params.get("memory_path") or default_memory_path()))


def empty_memory(calibrations: JsonDict | None = None) -> JsonDict:
    memory: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "created_at_utc": utc_now_text(),
        "calibrations": deepcopy_json(calibrations or {}),
        "active_run": {},
    }
    for key in RUN_SCOPED_MEMORY_KEYS:
        memory[key] = {}
    return memory


def read_memory_file(params: JsonDict) -> JsonDict | None:
    path = memory_path_from_params(params)
    if not path.is_file():
        return None
    loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("cleanroom memory root must be a JSON object")
    return loaded


def load_memory(params: JsonDict) -> JsonDict:
    memory = read_memory_file(params)
    if memory is None:
        return empty_memory()
    version = exact_integer(memory.get("schema_version"), "memory schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"cleanroom memory schema_version {version} cannot drive schema {SCHEMA_VERSION}; "
            "launch Combined to create a fresh run before workflow motion"
        )
    memory.setdefault("calibrations", {})
    memory.setdefault("active_run", {})
    for key in RUN_SCOPED_MEMORY_KEYS:
        memory.setdefault(key, {})
    return memory


def load_memory_for_calibration_or_run_start(params: JsonDict) -> JsonDict:
    """Load only current-schema memory for calibration or run start."""

    memory = read_memory_file(params)
    if memory is None:
        return empty_memory()
    version = exact_integer(memory.get("schema_version"), "memory schema_version")
    if version != SCHEMA_VERSION:
        raise ValueError(
            f"cleanroom memory schema_version {version} is incompatible with schema "
            f"{SCHEMA_VERSION}; no legacy import or converter is supported"
        )
    memory.setdefault("calibrations", {})
    memory.setdefault("active_run", {})
    for key in RUN_SCOPED_MEMORY_KEYS:
        memory.setdefault(key, {})
    return memory


def persist_memory(memory: JsonDict, params: JsonDict) -> None:
    memory["schema_version"] = SCHEMA_VERSION
    memory["updated_at_utc"] = utc_now_text()
    path = Path(str(params.get("memory_output_path") or params.get("output_path") or memory_path_from_params(params)))
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(memory, indent=2, sort_keys=True), encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def load_cleanroom_data(params: JsonDict | None = None) -> JsonDict:
    params = params or {}
    data_path = params.get("data_path") or params.get("cleanroom_data_path")
    if data_path:
        path = Path(str(data_path))
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if exact_integer(data.get("schema_version"), "memory schema_version") != SCHEMA_VERSION:
                raise ValueError("cleanroom data schema_version mismatch")
            return data
    local = Path(__file__).with_name("cleanroom_data.json")
    if local.is_file():
        data = json.loads(local.read_text(encoding="utf-8"))
        if exact_integer(data.get("schema_version"), "memory schema_version") != SCHEMA_VERSION:
            raise ValueError("cleanroom data schema_version mismatch")
        return data
    return deepcopy_json(DEFAULT_CLEANROOM_DATA)


def stored_position(data: JsonDict, position_id: str) -> JsonDict:
    position = as_dict(as_dict(data.get("stored_positions")).get(position_id))
    if not position:
        raise ValueError(f"stored position {position_id} is missing")
    return position


def capture_settings(data: JsonDict, capture_id: str) -> JsonDict:
    override = as_dict(as_dict(data.get("capture_settings_overrides")).get(capture_id))
    if override:
        return deepcopy_json(override)
    position_id = str(as_dict(CAPTURE_SPECS.get(capture_id)).get("position_id") or capture_id)
    settings = as_dict(stored_position(data, position_id).get("camera_settings"))
    if not settings:
        raise ValueError(f"camera settings for capture {capture_id} are missing")
    result = deepcopy_json(settings)
    result.setdefault("source", f"stored position {position_id}")
    return result


def capture_camera_pose(data: JsonDict, capture_id: str) -> JsonDict:
    """Return the stored camera pose with capture-specific overrides applied."""
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"capture {capture_id} is not defined")
    position_id = str(spec.get("position_id") or "")
    base = as_dict(as_dict(stored_position(data, position_id).get("machine_positions_um")).get("camera"))
    result = deepcopy_json(base)
    override = as_dict(as_dict(data.get("capture_camera_pose_overrides")).get(capture_id))
    result.update(deepcopy_json(override))
    return result


def normalize_stage_axes(stage: str, raw: JsonDict) -> JsonDict:
    axes: JsonDict = {}
    aliases = {
        "machine_x_um": ("machine_x_um", "x", "X"),
        "machine_y_um": ("machine_y_um", "y", "Y"),
        "machine_z_um": ("machine_z_um", "z", "Z"),
        "zoom_um": ("zoom_um", "zoom"),
    }
    wanted = ("zoom_um",) if stage == "zoom" else MACHINE_AXES
    for canonical in wanted:
        for key in aliases[canonical]:
            if raw.get(key) is not None:
                axes[canonical] = finite_float(raw[key], f"{stage}.{canonical}")
                break
    return axes


def normalize_machine_positions(raw_positions: JsonDict) -> JsonDict:
    result: JsonDict = {}
    for stage in ("camera", "tower_1", "tower_2", "zoom"):
        raw_stage = as_dict(raw_positions.get(stage))
        axes = normalize_stage_axes(stage, raw_stage)
        if axes:
            result[stage] = axes
    if raw_positions.get("zoom_um") is not None:
        result.setdefault("zoom", {})["zoom_um"] = finite_float(raw_positions["zoom_um"], "zoom_um")
    return result


def machine_positions_from_flat_params(params: JsonDict, prefix: str = "") -> JsonDict:
    fields = {
        "camera": {
            "machine_x_um": f"{prefix}camera_machine_x_um",
            "machine_y_um": f"{prefix}camera_machine_y_um",
            "machine_z_um": f"{prefix}camera_machine_z_um",
        },
        "tower_1": {
            "machine_x_um": f"{prefix}tower_1_machine_x_um",
            "machine_y_um": f"{prefix}tower_1_machine_y_um",
            "machine_z_um": f"{prefix}tower_1_machine_z_um",
        },
        "tower_2": {
            "machine_x_um": f"{prefix}tower_2_machine_x_um",
            "machine_y_um": f"{prefix}tower_2_machine_y_um",
            "machine_z_um": f"{prefix}tower_2_machine_z_um",
        },
        "zoom": {"zoom_um": f"{prefix}zoom_um"},
    }
    result: JsonDict = {}
    for stage, axis_map in fields.items():
        axes = {axis: finite_float(params[key], key) for axis, key in axis_map.items() if params.get(key) is not None}
        if axes:
            result[stage] = axes
    return result


def required_machine_positions_payload(params: JsonDict, *, prefix: str = "") -> JsonDict:
    raw = as_dict(params.get(f"{prefix}machine_positions_um")) if prefix else as_dict(params.get("machine_positions_um"))
    if not raw:
        raw = machine_positions_from_flat_params(params, prefix=prefix)
    normalized = normalize_machine_positions(raw)
    require_complete_machine_pose(normalized, f"{prefix}machine_positions_um")
    return normalized


def capture_pose_pair(params: JsonDict) -> tuple[JsonDict, JsonDict]:
    before = normalize_machine_positions(
        as_dict(params.get("machine_positions_before_grab_um"))
        or machine_positions_from_flat_params(params, prefix="before_")
    )
    after = normalize_machine_positions(
        as_dict(params.get("machine_positions_after_grab_um"))
        or machine_positions_from_flat_params(params, prefix="after_")
    )
    if not before or not after:
        raise ValueError("retake-safe capture requires before and after machine positions from fresh QueryStage calls")
    require_complete_machine_pose(before, "machine_positions_before_grab_um")
    require_complete_machine_pose(after, "machine_positions_after_grab_um")
    return before, after


def require_complete_machine_pose(machine_positions: JsonDict, label: str) -> None:
    for stage in ("camera", "tower_1", "tower_2"):
        axes = as_dict(machine_positions.get(stage))
        for axis in MACHINE_AXES:
            if axis not in axes:
                raise ValueError(f"{label}.{stage}.{axis} is required")
            finite_float(axes[axis], f"{label}.{stage}.{axis}")
    zoom = as_dict(machine_positions.get("zoom"))
    if "zoom_um" not in zoom:
        raise ValueError(f"{label}.zoom.zoom_um is required")
    finite_float(zoom["zoom_um"], f"{label}.zoom.zoom_um")


def axis_value(machine_positions: JsonDict, stage: str, axis: str) -> float:
    return finite_float(as_dict(machine_positions.get(stage)).get(axis), f"{stage}.{axis}")


def stage_for(stage: str, axis: str) -> str:
    try:
        return STAGE_FOR_AXIS[(stage, axis)]
    except KeyError as exc:
        raise ValueError(f"unsupported stage axis {stage}.{axis}") from exc


def move_payload(
    *,
    stage: str,
    target_um: float,
    current_um: float | None,
    phase: str,
    note: str,
    metadata: JsonDict | None = None,
) -> JsonDict:
    delta = target_um - current_um if current_um is not None else 0.0
    return {
        "stage": stage,
        "target_um": float(target_um),
        "delta_um": float(delta),
        "move_mode": "Absolute",
        "velocity": "VelocityAlignMedium" if stage.startswith("Align_") else "VelocityCameraMedium",
        "phase": phase,
        "confirm_text": f"{phase}: move {stage} to {target_um:.3f} um ({note}).",
        "metadata": deepcopy_json(metadata or {}),
    }


def flatten_moves(moves: list[JsonDict], *, action: str, status: str, extra: JsonDict | None = None) -> JsonDict:
    response: JsonDict = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": action,
        "status": status,
        "move_count": len(moves),
        "planned_moves": deepcopy_json(moves),
    }
    for index, move in enumerate(moves, start=1):
        response[f"stage{index}"] = move["stage"]
        response[f"target{index}_um"] = move["target_um"]
        response[f"delta{index}_um"] = move["delta_um"]
        response[f"move_mode{index}"] = move.get("move_mode", "Absolute")
        response[f"confirm_text{index}"] = move.get("confirm_text", "")
        response[f"phase{index}"] = move.get("phase", "")
    if extra:
        response.update(extra)
    return response


RUN_NAME_SLUG_MAX_LENGTH = 20


def normalize_run_name(value: Any) -> str:
    """Return the stable, path-safe operator name used in the run ID."""

    raw = str(value or "").strip()
    if not raw:
        raise ValueError("run name is required")
    ascii_name = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    ascii_name = re.sub(r"\s+", "_", ascii_name)
    ascii_name = re.sub(r"[^A-Za-z0-9_-]", "", ascii_name)
    ascii_name = re.sub(r"_+", "_", ascii_name)
    ascii_name = re.sub(r"-+", "-", ascii_name).strip("_-")
    if not ascii_name:
        raise ValueError("run name must contain an ASCII letter or number")
    if len(ascii_name) > RUN_NAME_SLUG_MAX_LENGTH:
        raise ValueError(
            f"normalized run name is {len(ascii_name)} characters; maximum is "
            f"{RUN_NAME_SLUG_MAX_LENGTH}"
        )
    return ascii_name


def new_run_id(run_name: Any, *, local_now: datetime | None = None) -> str:
    """Build the timestamp-plus-name identity used by records and folders."""

    slug = normalize_run_name(run_name)
    timestamp = (local_now or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S")
    return f"{timestamp}_{slug}"


def open_run_name_dialog(params: JsonDict) -> JsonDict:
    """Open the one-time run name, scale, and placement UI on a subprocess main thread."""

    if "run_name" in params:
        return {
            "action": "submitted",
            "run_name": str(params.get("run_name") or ""),
            TOP_VIEW_SCALE_REFERENCE_KEY: params.get(
                TOP_VIEW_SCALE_REFERENCE_KEY,
                LASER_RECTANGLE_SHORT_EDGE_UM,
            ),
            SIDE_VIEW_SCALE_REFERENCE_KEY: params.get(
                SIDE_VIEW_SCALE_REFERENCE_KEY,
                LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
            ),
            FOCAL_LENGTH_BALL_LENS_KEY: params.get(
                FOCAL_LENGTH_BALL_LENS_KEY,
                DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
            ),
            LASER_OVERHEAD_KEY: params.get(
                LASER_OVERHEAD_KEY,
                DEFAULT_LASER_OVERHEAD_UM,
            ),
            "measurement_scale_source": (
                "explicit_start_run_parameters"
                if TOP_VIEW_SCALE_REFERENCE_KEY in params
                or SIDE_VIEW_SCALE_REFERENCE_KEY in params
                else "default_start_run_parameters"
            ),
            "placement_parameters_source": (
                "explicit_start_run_parameters"
                if FOCAL_LENGTH_BALL_LENS_KEY in params
                or LASER_OVERHEAD_KEY in params
                else "default_start_run_parameters"
            ),
        }
    runner = Path(__file__).with_name("_cleanroom_run_name_subprocess_runner.py")
    if not runner.is_file():
        raise ValueError("run-name subprocess runner is missing")
    with temporary_directory(prefix="cleanroom_run_name_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(
            json.dumps(
                {
                    "title": "Start cleanroom run",
                    "prompt": "Enter a short name for this run (maximum 20 characters).",
                    TOP_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SHORT_EDGE_UM,
                    SIDE_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
                    FOCAL_LENGTH_BALL_LENS_KEY: DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
                    LASER_OVERHEAD_KEY: DEFAULT_LASER_OVERHEAD_UM,
                }
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, str(runner), str(request_path), str(result_path)],
            check=True,
        )
        if not result_path.is_file():
            raise ValueError("run-name dialog exited without writing a result")
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise ValueError("run-name dialog returned malformed JSON")
        return result


def require_current_run(memory: JsonDict, *, allow_completed: bool = False) -> JsonDict:
    run = as_dict(memory.get("active_run"))
    run_id = str(run.get("run_id") or "").strip()
    status = str(run.get("status") or "").strip()
    if not run_id:
        raise ValueError(
            "no cleanroom run exists; launch Combined to create and complete a named run first"
        )
    allowed_statuses = {"active", "completed"} if allow_completed else {"active"}
    if status not in allowed_statuses:
        purpose = "standalone procedure" if allow_completed else "workflow motion"
        raise ValueError(
            f"cleanroom run {run_id} is {status or 'unavailable'} and cannot accept {purpose}; "
            "launch Combined to create a fresh named run"
        )
    if str(run.get("side_y_convention") or "") != SIDE_Y_CONVENTION:
        raise ValueError(
            f"cleanroom run {run_id} uses an incompatible side-Y convention; "
            "start a fresh run and repeat its captures before workflow motion"
        )
    if str(run.get("fine_xz_anchor_convention") or "") != FINE_XZ_ANCHOR_CONVENTION:
        raise ValueError(
            f"cleanroom run {run_id} uses an incompatible fine top-view X/Z anchor convention; "
            "start a fresh run and repeat its top captures before workflow motion"
        )
    if str(run.get("final_x_target_convention") or "") != FINAL_X_TARGET_CONVENTION:
        raise ValueError(
            f"cleanroom run {run_id} uses incompatible final Machine-X targets; "
            "start a fresh run and repeat its captures before workflow motion"
        )
    if str(run.get("top_x_coordinate_convention") or "") != TOP_X_COORDINATE_CONVENTION:
        raise ValueError(
            f"cleanroom run {run_id} uses an incompatible top-view Machine-X convention; "
            "start a fresh run and repeat its captures before workflow motion"
        )
    if (
        exact_integer(
            run.get("active_run_contract_version"),
            "active_run_contract_version",
        )
        != ACTIVE_RUN_CONTRACT_VERSION
    ):
        raise ValueError(
            f"cleanroom run {run_id} uses an incompatible active-run contract; "
            "start a fresh named run before workflow motion"
        )
    if exact_integer(run.get("capture_contract_version"), "capture_contract_version") != CAPTURE_CONTRACT_VERSION:
        raise ValueError(
            f"cleanroom run {run_id} uses an incompatible capture contract; "
            "start a fresh named run before workflow motion"
        )
    if "measurement_scale" in run:
        validate_measurement_scale_snapshot(
            run.get("measurement_scale"),
            "active_run.measurement_scale",
        )
    validate_placement_parameters_snapshot(
        run.get("placement_parameters"),
        "active_run.placement_parameters",
    )
    return run


def require_active_run(memory: JsonDict) -> JsonDict:
    return require_current_run(memory, allow_completed=False)


def require_entity_run_id(entity: JsonDict, run: JsonDict, label: str) -> None:
    expected = str(run.get("run_id") or "")
    actual = str(entity.get("run_id") or "")
    if actual != expected:
        raise ValueError(
            f"{label} belongs to run {actual or '<missing>'}, not active run {expected}; "
            "old run-scoped memory cannot be used"
        )


def dispatch(params_in: JsonDict) -> JsonDict:
    require_schema(params_in)
    command = required_text(params_in, "command")
    if command == "init":
        return init_memory(params_in)
    if command == "begin_run":
        return begin_run(params_in)
    if command == "require_active_run":
        return require_active_run_command(params_in)
    if command == "require_current_run":
        return require_current_run_command(params_in)
    if command == "complete_run":
        return complete_run(params_in)
    if command == "record_calibration":
        return record_calibration(params_in)
    if command == "require_calibration":
        return require_calibration_command(params_in)
    if command == "next_entry_move":
        return next_entry_move(params_in)
    if command == "record_capture":
        return record_capture(params_in)
    if command == "next_camera_center_move":
        return next_camera_center_move(params_in)
    if command == "next_transition_move":
        return next_transition_move(params_in)
    if command == "record_applied_move":
        return record_applied_move(params_in)
    if command == "validate_stage_readback":
        return validate_stage_readback(params_in)
    if command == "validate_safe_position_relative_move":
        return validate_safe_position_relative_move(params_in)
    if command == "validate_setting_readbacks":
        return validate_setting_readbacks(params_in)
    if command == "mark_workflow_ready":
        return mark_workflow_ready(params_in)
    if command == "final_ball_to_laser":
        return final_ball_to_laser(params_in)
    if command == "review_final_inspection":
        return review_final_inspection(params_in)
    raise ValueError(
        "command must be init, begin_run, require_active_run, require_current_run, complete_run, "
        "record_calibration, require_calibration, next_entry_move, "
        "record_capture, next_camera_center_move, next_transition_move, record_applied_move, "
        "validate_stage_readback, validate_safe_position_relative_move, validate_setting_readbacks, "
        "mark_workflow_ready, final_ball_to_laser, or review_final_inspection"
    )


def error_response(exc: Exception) -> JsonDict:
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": False,
        "action": "error",
        "status": str(exc),
        "move_count": 0,
    }


def validate_stage_readback(params: JsonDict) -> JsonDict:
    """Fail closed on a direct YASE move whose fresh absolute readback is wrong."""

    stage = required_text(params, "stage")
    if stage not in AXIS_FOR_STAGE:
        raise ValueError(f"stage {stage!r} is not in the cleanroom stage allowlist")
    expected = finite_float(params.get("expected_target_um"), "expected_target_um")
    readback = finite_float(params.get("readback_um"), "readback_um")
    tolerance = positive_float(
        params.get("tolerance_um", APPLIED_MOVE_POSITION_TOLERANCE_UM),
        "tolerance_um",
    )
    error = readback - expected
    if abs(error) > tolerance:
        raise ValueError(
            f"{stage} readback {readback:.6f} differs from target {expected:.6f} "
            f"by {error:+.6f} um; tolerance is {tolerance:.6f} um"
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "stage_readback_validated",
        "status": f"{stage} readback matches its commanded absolute target",
        "move_count": 0,
        "stage": stage,
        "expected_target_um": expected,
        "readback_um": readback,
        "readback_error_um": error,
        "tolerance_um": tolerance,
    }


def validate_safe_position_relative_move(params: JsonDict) -> JsonDict:
    """Validate a safe-position move while allowing controller clamping.

    A zero or short same-direction displacement is accepted because the
    controller owns the real travel limits. Motion opposite the requested
    safe direction beyond the readback tolerance fails closed.
    """

    stage = required_text(params, "stage")
    if stage not in AXIS_FOR_STAGE:
        raise ValueError(f"stage {stage!r} is not in the cleanroom stage allowlist")
    before = finite_float(params.get("before_um"), "before_um")
    after = finite_float(params.get("after_um"), "after_um")
    requested_delta = finite_float(params.get("requested_delta_um"), "requested_delta_um")
    tolerance = positive_float(
        params.get("tolerance_um", APPLIED_MOVE_POSITION_TOLERANCE_UM),
        "tolerance_um",
    )
    observed_delta = after - before
    requested_direction = 1.0 if requested_delta > 0.0 else -1.0
    directed_observed_delta = observed_delta * requested_direction
    if directed_observed_delta < -tolerance:
        raise ValueError(
            f"{stage} moved {observed_delta:+.6f} um opposite the requested "
            f"safe direction {requested_delta:+.6f} um; tolerance is "
            f"{tolerance:.6f} um"
        )
    shortfall = abs(requested_delta) - max(0.0, directed_observed_delta)
    clamped = shortfall > tolerance
    status = (
        f"{stage} stopped after {observed_delta:.6f} um of the requested "
        f"{requested_delta:+.6f} um; accepted and continuing"
        if clamped
        else f"{stage} completed the full requested safe-position move"
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "safe_position_relative_move_validated",
        "status": status,
        "move_count": 0,
        "stage": stage,
        "before_um": before,
        "after_um": after,
        "requested_delta_um": requested_delta,
        "observed_delta_um": observed_delta,
        "shortfall_um": shortfall,
        "clamped_by_controller_limit": clamped,
        "tolerance_um": tolerance,
    }


def validate_setting_readbacks(params: JsonDict) -> JsonDict:
    """Record finite exposure and illumination readbacks without rejecting overrides.

    Requested setpoints remain provenance.  The observed values are authoritative
    because an operator may deliberately adjust camera settings after a command.
    Stage-position readback validation is separate and remains fail-closed.
    """

    recorded: JsonDict = {}
    for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2"):
        setpoint_key = f"setpoint_{key}"
        actual_key = f"actual_{key}"
        if params.get(setpoint_key) is None:
            continue
        if params.get(actual_key) is None:
            raise ValueError(f"{key} readback is required")
        expected = finite_float(params[setpoint_key], setpoint_key)
        observed = finite_float(params[actual_key], actual_key)
        difference = observed - expected
        recorded[key] = {
            "setpoint": expected,
            "actual": observed,
            "difference": difference,
            "actual_is_authoritative": True,
        }
    if not recorded:
        raise ValueError("at least one setting setpoint/readback pair is required")
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "setting_readbacks_recorded",
        "status": "camera setting readbacks recorded; operator differences are allowed",
        "move_count": 0,
        "validated_settings": recorded,
        "setting_differences_allowed": True,
        "settle_delay_ms": CAPTURE_SETTINGS_SETTLE_DELAY_MS,
    }


class CleanroomWorkflowStep(TMPythonStatementJ):
    def run(self, params_in: JsonDict) -> JsonDict:
        try:
            return dispatch(params_in)
        except Exception as exc:  # pragma: no cover - TMPython boundary.
            return error_response(exc)


class CleanroomVisionReviewStep(CleanroomWorkflowStep):
    """Separate class name for YASE capture/review statements."""


def init_memory(params: JsonDict) -> JsonDict:
    memory = load_memory_for_calibration_or_run_start(params)
    memory["schema_version"] = SCHEMA_VERSION
    memory["last_initialized_at_utc"] = utc_now_text()
    memory.setdefault("calibrations", {})
    memory.setdefault("capture_records", {})
    memory.setdefault("capture_history", {})
    memory.setdefault("camera_centering_plans", {})
    memory.setdefault("transitions", {})
    memory.setdefault("y_position_tracking", {})
    memory.setdefault("xz_position_tracking", {})
    memory.setdefault("workflow_status", {})
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "initialized",
        "status": "cleanroom memory initialized",
        "move_count": 0,
    }


def begin_run(params: JsonDict) -> JsonDict:
    dialog = open_run_name_dialog(params)
    if str(dialog.get("action") or "") == "cancelled" or dialog.get("cancelled") is True:
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "run_start_cancelled",
            "status": "operator cancelled Start Run; existing cleanroom memory was not changed",
            "move_count": 0,
            "run_id": "",
        }
    run_name = str(dialog.get("run_name") or "").strip()
    run_name_slug = normalize_run_name(run_name)
    run_measurement_scale = measurement_scale_snapshot(
        dialog.get(
            TOP_VIEW_SCALE_REFERENCE_KEY,
            params.get(TOP_VIEW_SCALE_REFERENCE_KEY, LASER_RECTANGLE_SHORT_EDGE_UM),
        ),
        dialog.get(
            SIDE_VIEW_SCALE_REFERENCE_KEY,
            params.get(
                SIDE_VIEW_SCALE_REFERENCE_KEY,
                LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
            ),
        ),
    )
    run_placement_parameters = placement_parameters_snapshot(
        dialog.get(
            FOCAL_LENGTH_BALL_LENS_KEY,
            params.get(
                FOCAL_LENGTH_BALL_LENS_KEY,
                DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
            ),
        ),
        dialog.get(
            LASER_OVERHEAD_KEY,
            params.get(
                LASER_OVERHEAD_KEY,
                DEFAULT_LASER_OVERHEAD_UM,
            ),
        ),
    )
    measurement_scale_source = str(
        dialog.get("measurement_scale_source")
        or (
            "explicit_start_run_parameters"
            if TOP_VIEW_SCALE_REFERENCE_KEY in params
            or SIDE_VIEW_SCALE_REFERENCE_KEY in params
            else "default_start_run_values"
        )
    )
    placement_parameters_source = str(
        dialog.get("placement_parameters_source")
        or (
            "explicit_start_run_parameters"
            if FOCAL_LENGTH_BALL_LENS_KEY in params
            or LASER_OVERHEAD_KEY in params
            else "default_start_run_values"
        )
    )
    previous = load_memory_for_calibration_or_run_start(params)
    previous_run = as_dict(previous.get("active_run"))
    run_id = new_run_id(run_name)
    if str(previous_run.get("run_id") or "") == run_id:
        raise ValueError(f"run ID {run_id} already exists in active cleanroom memory")
    evidence_folder = default_evidence_root(params) / safe_path_component(run_id)
    if evidence_folder.exists():
        raise ValueError(f"run evidence folder already exists for {run_id}; choose another name")
    started_at = utc_now_text()
    evidence_folder.mkdir(parents=True, exist_ok=False)
    from standard_cleanroom_run_storage import bind_new_run
    bind_new_run(params, run_id)
    memory = empty_memory(as_dict(previous.get("calibrations")))
    memory["active_run"] = {
        "run_id": run_id,
        "run_evidence_dir": machine_path_text(evidence_folder),
        "run_name": run_name,
        "run_name_slug": run_name_slug,
        "status": "active",
        "active_run_contract_version": ACTIVE_RUN_CONTRACT_VERSION,
        "capture_contract_version": CAPTURE_CONTRACT_VERSION,
        "overlay_snapshot_schema_version": OVERLAY_SNAPSHOT_SCHEMA_VERSION,
        "side_y_convention": SIDE_Y_CONVENTION,
        "fine_xz_anchor_convention": FINE_XZ_ANCHOR_CONVENTION,
        "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "started_at_utc": started_at,
        "completed_at_utc": None,
        "latest_capture_revisions": {},
        "measurement_scale": deepcopy_json(run_measurement_scale),
        "measurement_scale_source": measurement_scale_source,
        "placement_parameters": deepcopy_json(run_placement_parameters),
        "placement_parameters_source": placement_parameters_source,
    }
    run_start_record = {
        "schema_version": SCHEMA_VERSION,
        "active_run_contract_version": ACTIVE_RUN_CONTRACT_VERSION,
        "capture_contract_version": CAPTURE_CONTRACT_VERSION,
        "record_type": "cleanroom_combined_run_start",
        "run_id": run_id,
        "run_name": run_name,
        "run_name_slug": run_name_slug,
        "started_at_utc": started_at,
        "run_evidence_dir": machine_path_text(evidence_folder),
        "measurement_scale": deepcopy_json(run_measurement_scale),
        "measurement_scale_source": measurement_scale_source,
        "placement_parameters": deepcopy_json(run_placement_parameters),
        "placement_parameters_source": placement_parameters_source,
        "replaced_previous_run": (
            {
                key: previous_run.get(key)
                for key in (
                    "run_id",
                    "run_name",
                    "status",
                    "started_at_utc",
                    "completed_at_utc",
                    "run_evidence_dir",
                )
            }
            if previous_run.get("run_id")
            else None
        ),
        "calibration_targets_preserved": sorted(as_dict(memory.get("calibrations"))),
    }
    write_json_atomic(evidence_folder / "run_start.json", run_start_record)
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "run_started",
        "status": f"started cleanroom run {run_id}; previous run-scoped memory was cleared",
        "move_count": 0,
        "run_id": run_id,
        "run_name": run_name,
        "run_name_slug": run_name_slug,
        "run_evidence_dir": machine_path_text(evidence_folder),
        "measurement_scale": deepcopy_json(run_measurement_scale),
        "measurement_scale_source": measurement_scale_source,
        "placement_parameters": deepcopy_json(run_placement_parameters),
        "placement_parameters_source": placement_parameters_source,
        "started_at_utc": started_at,
        "abandoned_run_id": previous_run.get("run_id"),
        "calibration_targets_preserved": sorted(as_dict(memory.get("calibrations"))),
    }


def require_active_run_command(params: JsonDict) -> JsonDict:
    run = require_active_run(load_memory(params))
    run_root = default_evidence_root(params) / safe_path_component(str(run["run_id"]))
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "active_run_confirmed",
        "status": f"cleanroom run {run['run_id']} is active",
        "move_count": 0,
        "run_id": run["run_id"],
        "run_evidence_dir": machine_path_text(run_root),
        "started_at_utc": run.get("started_at_utc"),
        "measurement_scale": deepcopy_json(run.get("measurement_scale")),
        "placement_parameters": deepcopy_json(run.get("placement_parameters")),
    }


def complete_run(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    run = require_active_run(memory)
    for target in ("ball_1", "ball_2"):
        require_workflow_ready(memory, target)
    if not run.get("final_placement_recorded_at_utc"):
        raise ValueError("final placement diagnostics must be recorded before the cleanroom run can be completed")
    diagnostics = as_dict(memory.get("final_placement_diagnostics"))
    require_entity_run_id(diagnostics, run, "final placement diagnostics")
    inspection = as_dict(memory.get("final_inspection"))
    require_entity_run_id(inspection, run, "final inspection")
    if inspection.get("accepted") is not True:
        raise ValueError("the fresh final inspection must be accepted before run completion")
    final_transitions = require_completed_final_transitions(memory, run)
    completion_positions = required_machine_positions_payload(params)
    validate_final_inspection_completion_binding(params, inspection, completion_positions)
    completed_at = utc_now_text()
    run["status"] = "completed"
    run["completed_at_utc"] = completed_at
    final_folder = (
        default_evidence_root(params)
        / safe_path_component(required_text(run, "run_id"))
        / "final_placement"
    )
    run["final_placement_evidence_folder"] = machine_path_text(final_folder)
    memory["active_run"] = run
    evidence = save_final_placement_evidence(
        params,
        memory,
        completion_positions=completion_positions,
        final_transitions=final_transitions,
    )
    # An evidence folder may already exist when this command is retried after a
    # persistence interruption.  In that case its completion timestamp is the
    # authoritative one and must also be used by operational memory.
    completed_at = required_text(evidence, "completed_at_utc")
    run["completed_at_utc"] = completed_at
    memory["final_placement_evidence"] = deepcopy_json(evidence)
    run["final_placement_evidence"] = {
        "record_folder": evidence["record_folder"],
        "final_image": evidence["saved_final_image_path"],
        "final_record": evidence["saved_final_record_path"],
        "checkpoint": evidence["saved_checkpoint_path"],
        "final_image_sha256": evidence["saved_final_image_sha256"],
        "checkpoint_sha256": evidence["checkpoint_sha256"],
    }
    memory["active_run"] = run
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "run_completed",
        "status": f"9.3.0 completed cleanroom run {run['run_id']}",
        "move_count": 0,
        "transition_id": "9.3.0",
        "run_id": run["run_id"],
        "completed_at_utc": completed_at,
        "final_placement_evidence_saved": True,
        "final_placement_evidence": evidence,
    }


def calibration_spec_for_params(params: JsonDict) -> tuple[str, JsonDict]:
    target = str(params.get("target") or "").strip()
    if not target:
        tower = str(params.get("tower") or "").strip()
        target = next((candidate for candidate, spec in CALIBRATION_BY_TARGET.items() if spec["tower"] == tower), "")
    if target not in CALIBRATION_BY_TARGET:
        raise ValueError("target must be ball_1 or ball_2 for calibration")
    return target, CALIBRATION_BY_TARGET[target]


def record_calibration(params: JsonDict) -> JsonDict:
    target, spec = calibration_spec_for_params(params)
    tower = str(spec["tower"])
    pickup_position_id = str(spec["pickup_position_id"])
    data = load_cleanroom_data(params)
    stored = normalize_machine_positions(as_dict(stored_position(data, pickup_position_id).get("machine_positions_um")))
    live = required_machine_positions_payload(params)
    offset = {
        axis: axis_value(live, tower, axis) - axis_value(stored, tower, axis)
        for axis in MACHINE_AXES
    }
    memory = load_memory_for_calibration_or_run_start(params)
    memory.setdefault("calibrations", {})[target] = {
        "target": target,
        "tower": tower,
        "pickup_position_id": pickup_position_id,
        "entry_position_id": spec["entry_position_id"],
        "recorded_at_utc": utc_now_text(),
        "stored_pickup_machine_positions_um": deepcopy_json(stored),
        "live_pickup_machine_positions_um": deepcopy_json(live),
        "daily_offset_um": offset,
        "offset_application_rule": "apply once to the first entry target only",
    }
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "calibration_recorded",
        "status": f"recorded {target} calibration offset from live {pickup_position_id}",
        "move_count": 0,
        "target": target,
        "tower": tower,
        "daily_offset_um": offset,
    }


def require_calibration_command(params: JsonDict) -> JsonDict:
    target, _spec = calibration_spec_for_params(params)
    require_calibration(load_memory_for_calibration_or_run_start(params), target)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "calibration_present",
        "status": f"{target} calibration is present",
        "move_count": 0,
    }


def require_calibration(memory: JsonDict, target: str) -> JsonDict:
    calibration = as_dict(as_dict(memory.get("calibrations")).get(target))
    if not calibration:
        raise ValueError(f"{target} calibration is required before entry move")
    return calibration


def next_entry_move(params: JsonDict) -> JsonDict:
    target, spec = calibration_spec_for_params(params)
    tower = str(spec["tower"])
    entry_position_id = str(spec["entry_position_id"])
    data = load_cleanroom_data(params)
    entry_position = stored_position(data, entry_position_id)
    entry_pose = normalize_machine_positions(as_dict(entry_position.get("machine_positions_um")))
    memory = load_memory(params)
    run = require_active_run(memory)
    transition_id = "1.2.0" if target == "ball_1" else "5.2.0"
    transitions = as_dict(memory.setdefault("transitions", {}))
    if transition_id in transitions:
        existing_raw = transitions.get(transition_id)
        if not isinstance(existing_raw, dict) or not existing_raw:
            raise ValueError(
                f"{target} entry marker for active run {run['run_id']} is malformed; "
                "refusing to overwrite uncertain run state. Start a new run."
            )
        existing_entry = existing_raw
        require_entity_run_id(existing_entry, run, f"transition {transition_id}")
        raise ValueError(
            f"{target} entry was already planned for active run {run['run_id']}; "
            "refusing to recreate or reuse the daily calibration offset. "
            "Start a new run before requesting another calibrated entry."
        )
    calibration = require_calibration(memory, target)
    offset = as_dict(calibration.get("daily_offset_um"))
    current = required_machine_positions_payload(params)
    target_axes = {
        axis: axis_value(entry_pose, tower, axis) + finite_float(offset.get(axis), f"{target}.daily_offset_um.{axis}")
        for axis in MACHINE_AXES
    }
    offset_adjusted_entry_y_um = target_axes["machine_y_um"]
    entry_machine_y_bias_um = BALL_2_ENTRY_MACHINE_Y_BIAS_UM if target == "ball_2" else 0.0
    entry_target_y_um = offset_adjusted_entry_y_um + entry_machine_y_bias_um
    target_axes["machine_y_um"] = entry_target_y_um
    stored_pickup = normalize_machine_positions(
        as_dict(calibration.get("stored_pickup_machine_positions_um"))
    )
    calibrated_pickup_y_um = (
        axis_value(stored_pickup, tower, "machine_y_um")
        + finite_float(offset.get("machine_y_um"), f"{target}.daily_offset_um.machine_y_um")
    )
    clearance_y_um = entry_target_y_um + ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM
    current_y_um = axis_value(current, tower, "machine_y_um")

    # The entry path is deliberately staged rather than passed through the
    # normal three-axis ordering helper. Align_Y first raises the ball to a
    # clearance height exactly 20000 um above the offset-adjusted stored X.1
    # entry target. Align_Z is
    # then committed before Align_X, and only after both lateral axes finish
    # does Align_Y lower to the offset-adjusted X.1 capture height.
    moves = [
        move_payload(
            stage=stage_for(tower, "machine_y_um"),
            target_um=clearance_y_um,
            current_um=current_y_um,
            phase=f"{target}_entry_raise_from_calibration",
            note=(
                f"stored {entry_position_id} entry Y plus daily offset plus "
                f"{entry_machine_y_bias_um:.0f} um configured {target} Y bias plus "
                f"{ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM:.0f} um"
            ),
            metadata={
                "calibrated_pickup_y_um": calibrated_pickup_y_um,
                "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
                "entry_machine_y_bias_um": entry_machine_y_bias_um,
                "entry_target_y_um": entry_target_y_um,
                "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
            },
        ),
        move_payload(
            stage=stage_for(tower, "machine_z_um"),
            target_um=target_axes["machine_z_um"],
            current_um=axis_value(current, tower, "machine_z_um"),
            phase=f"{target}_entry_z_before_x",
            note="stored entry Z plus daily calibration offset while held at clearance Y",
        ),
        move_payload(
            stage=stage_for(tower, "machine_x_um"),
            target_um=target_axes["machine_x_um"],
            current_um=axis_value(current, tower, "machine_x_um"),
            phase=f"{target}_entry_x_after_z",
            note="stored entry X plus daily calibration offset while held at clearance Y",
        ),
        move_payload(
            stage=stage_for(tower, "machine_y_um"),
            target_um=entry_target_y_um,
            current_um=clearance_y_um,
            phase=f"{target}_entry_lower_to_{entry_position_id}",
            note="stored entry Y plus daily calibration offset and configured target-specific Y bias after Z and X are complete",
        ),
    ]
    transitions[transition_id] = {
        "run_id": run["run_id"],
        "transition_id": transition_id,
        "target": target,
        "kind": "calibrated_entry",
        "status": "pending",
        "next_index": 0,
        "created_at_utc": utc_now_text(),
        "anchor_machine_positions_um": deepcopy_json(current),
        "planned_moves": deepcopy_json(moves),
        "target_axes_um": deepcopy_json(target_axes),
        "calibrated_pickup_y_um": calibrated_pickup_y_um,
        "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
        "entry_machine_y_bias_um": entry_machine_y_bias_um,
        "entry_target_y_um": entry_target_y_um,
        "clearance_machine_y_um": clearance_y_um,
        "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
        "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
        "daily_offset_um": deepcopy_json(offset),
        "calibration_offset_used": True,
        "calibration_offset_reuse_allowed": False,
        "entry_start_rule": "fresh arbitrary active-tower pose accepted once per active run",
    }
    memory["transitions"] = transitions
    persist_memory(memory, params)
    return flatten_moves(
        moves,
        action="entry_move_requested",
        status=f"{target} entry move targets stored {entry_position_id} plus the daily calibration offset and configured Y bias",
        extra={
            "run_id": run["run_id"],
            "target": target,
            "tower": tower,
            "entry_position_id": entry_position_id,
            "daily_offset_um": deepcopy_json(offset),
            "target_axes_um": target_axes,
            "calibrated_pickup_y_um": calibrated_pickup_y_um,
            "offset_adjusted_entry_y_um": offset_adjusted_entry_y_um,
            "entry_machine_y_bias_um": entry_machine_y_bias_um,
            "entry_target_y_um": entry_target_y_um,
            "clearance_machine_y_um": clearance_y_um,
            "clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
            "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
            "calibration_offset_used": True,
            "calibration_offset_reuse_allowed": False,
            "entry_start_rule": "fresh arbitrary active-tower pose accepted once per active run",
        },
    )


def ordered_tower_moves(
    *,
    tower: str,
    current_positions: JsonDict,
    target_axes: JsonDict,
    phase: str,
    note: str,
    metadata_by_axis: dict[str, JsonDict] | None = None,
) -> list[JsonDict]:
    metadata_by_axis = metadata_by_axis or {}
    current_y = axis_value(current_positions, tower, "machine_y_um")
    target_y = finite_float(target_axes.get("machine_y_um", current_y), f"{tower}.target.machine_y_um")
    order = []
    # machine_y_um increases upward (confirmed against the real machine: a
    # larger Align_Y value means the tower is physically higher); a larger
    # target_y is therefore a rise, so rise first, matching the fixed axis
    # order every other transition kind uses (never descend before lateral
    # motion is committed).
    if "machine_y_um" in target_axes and target_y > current_y:
        order.append("machine_y_um")
    for axis in ("machine_x_um", "machine_z_um"):
        if axis in target_axes:
            order.append(axis)
    if "machine_y_um" in target_axes and "machine_y_um" not in order:
        order.append("machine_y_um")
    moves = []
    for axis in order:
        target_um = finite_float(target_axes[axis], f"{tower}.{axis}.target")
        moves.append(
            move_payload(
                stage=stage_for(tower, axis),
                target_um=target_um,
                current_um=axis_value(current_positions, tower, axis),
                phase=phase,
                note=note,
                metadata=metadata_by_axis.get(axis),
            )
        )
    return moves


def record_capture(params: JsonDict) -> JsonDict:
    capture_id = required_text(params, "capture_id")
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    if not spec:
        raise ValueError(f"unsupported capture_id {capture_id}")
    memory = load_memory(params)
    run = require_active_run(memory)
    run_measurement_scale = (
        validate_measurement_scale_snapshot(
            run.get("measurement_scale"),
            "active_run.measurement_scale",
        )
        if run.get("measurement_scale") is not None
        else measurement_scale_snapshot()
    )
    run_placement_parameters = validate_placement_parameters_snapshot(
        run.get("placement_parameters"),
        "active_run.placement_parameters",
    )
    focus_policy = as_dict(CAPTURE_FOCUS_POLICY.get(capture_id))
    autofocus_allowed = bool(focus_policy.get("enabled"))
    autofocus_required = bool(focus_policy.get("mandatory_before_review"))
    raw_autofocus_completed = params.get("autofocus_completed", 0 if autofocus_required else 1)
    autofocus_completed_value = finite_float(
        raw_autofocus_completed,
        "autofocus_completed",
    )
    if autofocus_completed_value not in {0.0, 1.0}:
        raise ValueError("autofocus_completed must be exactly 0 or 1")
    autofocus_completed = autofocus_completed_value == 1.0
    review_session = as_dict(params.get("review_session"))
    if not review_session:
        if not bool(spec.get("operator_review_required", True)):
            review_session = automatic_capture_session(capture_id, required_text(params, "image_path"))
        else:
            ui_params = deepcopy_json(params)
            ui_params["autofocus_setup_only"] = autofocus_required and not autofocus_completed
            ui_params["measurement_scale"] = deepcopy_json(run_measurement_scale)
            ui_params["placement_parameters"] = deepcopy_json(run_placement_parameters)
            retake_seed_path = Path(str(params.get("retake_role_seeds_path") or ""))
            if retake_seed_path.is_file():
                seed_payload = json.loads(retake_seed_path.read_text(encoding="utf-8"))
                if isinstance(seed_payload, dict):
                    ui_params["retake_role_seeds"] = seed_payload
            if capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
                paired_top_capture_id = COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[capture_id]
                ui_params["paired_top_session"] = paired_session(memory, paired_top_capture_id)
                ui_params["paired_top_provenance"] = {
                    "captures": pair_provenance(memory, paired_top_capture_id)
                }
            if str(spec.get("target_kind")) == "ball":
                rectangle_record = paired_record(memory, capture_id)
                ui_params["paired_rectangle_session"] = deepcopy_json(rectangle_record.get("session"))
                ui_params["paired_rectangle_provenance"] = {
                    "run_id": rectangle_record.get("run_id"),
                    "capture_id": rectangle_record.get("capture_id"),
                    "revision": rectangle_record.get("revision"),
                    "source_image_sha256": rectangle_record.get("source_image_sha256"),
                }
            if capture_id in {"4.1.4B", "8.1.4B"}:
                reference_capture_id = "4.1.3R" if capture_id == "4.1.4B" else "8.1.3R"
                reference_record = recorded_capture(memory, reference_capture_id)
                ui_params["final_reference_session"] = deepcopy_json(reference_record.get("session"))
                ui_params["final_reference_provenance"] = {
                    "run_id": reference_record.get("run_id"),
                    "capture_id": reference_capture_id,
                    "revision": reference_record.get("revision"),
                    "source_image_sha256": reference_record.get("source_image_sha256"),
                }
                final_target = final_target_for(memory, str(spec["target"]))
                ui_params["final_target_coordinates_um"] = {
                    str(spec["target"]): {
                        axis: final_target[axis] for axis in MACHINE_AXES
                    }
                }
                if final_target.get("trench_span_measurement"):
                    ui_params["final_trench_span_measurement"] = deepcopy_json(
                        final_target["trench_span_measurement"]
                    )
            review_session = open_review_ui(ui_params)

    if str(review_session.get("action") or "") == "retake_requested":
        retake_role_seeds = as_dict(review_session.get("retake_role_seeds"))
        raw_retake_seed_path = str(params.get("retake_role_seeds_path") or "").strip()
        if raw_retake_seed_path:
            write_json_atomic(Path(raw_retake_seed_path), retake_role_seeds)
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "retake_requested",
            "status": f"operator requested a fresh image for {capture_id}; YASE must re-query stages and grab again",
            "move_count": 0,
            "memory_updated": False,
            "run_id": run["run_id"],
            "capture_id": capture_id,
            "retake_role_seeds": deepcopy_json(retake_role_seeds),
        }
    review_action = str(review_session.get("action") or "")
    if review_action == "autofocus_requested":
        if not autofocus_allowed:
            raise ValueError(f"autofocus is not permitted for {capture_id}")
        roi_source = str(review_session.get("roi_source") or "")
        if roi_source not in ALLOWED_AUTOFOCUS_ROI_SOURCES:
            raise ValueError("mandatory autofocus ROI must come from an operator-reviewed yellow or selected shape")
        source_image = Path(required_text(params, "image_path"))
        expected_source_hash = required_text(review_session, "source_image_sha256")
        if sha256_file(source_image) != expected_source_hash:
            raise ValueError("mandatory autofocus ROI belongs to a stale source image")
        roi = as_dict(review_session.get("roi"))
        roi_kind = required_text(roi, "kind")
        expected_kind = required_text(focus_policy, "roi_kind")
        if roi_kind != expected_kind:
            raise ValueError(
                f"{capture_id} autofocus requires a {expected_kind} reviewed ROI, not {roi_kind}"
            )
        if roi_kind == "circle":
            center_x = finite_float(roi.get("center_x"), "autofocus roi.center_x")
            center_y = finite_float(roi.get("center_y"), "autofocus roi.center_y")
            radius = positive_float(roi.get("radius"), "autofocus roi.radius")
            roi_x1, roi_y1 = center_x - radius, center_y - radius
            roi_x2, roi_y2 = center_x + radius, center_y + radius
        else:
            roi_x1 = finite_float(roi.get("x1"), "autofocus roi.x1")
            roi_y1 = finite_float(roi.get("y1"), "autofocus roi.y1")
            roi_x2 = finite_float(roi.get("x2"), "autofocus roi.x2")
            roi_y2 = finite_float(roi.get("y2"), "autofocus roi.y2")
            if roi_x2 - roi_x1 < 1.0 or roi_y2 - roi_y1 < 1.0:
                raise ValueError("autofocus rectangle must have non-zero width and height")
            center_x = (roi_x1 + roi_x2) / 2.0
            center_y = (roi_y1 + roi_y2) / 2.0
            radius = 0.0
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": True,
            "action": "autofocus_requested",
            "status": (
                f"operator configured autofocus for {capture_id}; the current frame remains "
                "unaccepted and becomes stale as soon as Camera_Y moves"
            ),
            "move_count": 0,
            "memory_updated": False,
            "run_id": run["run_id"],
            "capture_id": capture_id,
            "roi_source": roi_source,
            "roi_kind": roi_kind,
            "roi_x1": roi_x1,
            "roi_y1": roi_y1,
            "roi_x2": roi_x2,
            "roi_y2": roi_y2,
            "roi_center_x": center_x,
            "roi_center_y": center_y,
            "roi_radius": radius,
            "source_image_sha256": expected_source_hash,
        }
    if autofocus_required and not autofocus_completed:
        raise ValueError(
            f"{capture_id} requires Camera_Y autofocus from a reviewed ROI before capture review"
        )
    if review_session.get("cancelled") is True or str(review_session.get("action") or "") == "cancelled":
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": "cancelled",
            "status": f"operator cancelled review for {capture_id}; memory was not updated",
            "move_count": 0,
            "memory_updated": False,
            "run_id": run["run_id"],
        }

    raw_retake_seed_path = str(params.get("retake_role_seeds_path") or "").strip()
    if raw_retake_seed_path:
        Path(raw_retake_seed_path).unlink(missing_ok=True)

    before, after = capture_pose_pair(params)
    bind_session_measurement_scale(review_session, run_measurement_scale)
    bind_session_placement_parameters(review_session, run_placement_parameters)
    validate_reviewed_capture(capture_id, review_session)
    if capture_id == FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID:
        review_session["laser_short_edge_to_trench_right_measurement"] = (
            laser_short_edge_to_trench_right_measurement(review_session)
        )
    if capture_id in {"4.1.4B", "8.1.4B"}:
        target = str(spec["target"])
        expected_target = final_target_for(memory, target)
        submitted_targets = as_dict(review_session.get("final_target_coordinates_um"))
        submitted_target = as_dict(submitted_targets.get(target))
        if submitted_target:
            for axis in MACHINE_AXES:
                submitted_value = finite_float(
                    submitted_target.get(axis), f"submitted final preview {target}.{axis}"
                )
                expected_value = finite_float(
                    expected_target.get(axis), f"current final target {target}.{axis}"
                )
                if abs(submitted_value - expected_value) > 1e-6:
                    raise ValueError(
                        f"capture {capture_id} final-placement preview is stale for {axis}: "
                        f"{submitted_value:.6f} vs {expected_value:.6f}"
                    )
    records = as_dict(memory.setdefault("capture_records", {}))
    previous = as_dict(records.get(capture_id))
    if previous:
        require_entity_run_id(previous, run, f"capture {capture_id}")
    revision = int(previous.get("revision") or 0) + 1
    if previous:
        history = memory.setdefault("capture_history", {})
        prior = history.get(capture_id)
        if not isinstance(prior, list):
            prior = []
        archived = deepcopy_json(previous)
        archived["superseded_at_utc"] = utc_now_text()
        prior.append(archived)
        history[capture_id] = prior

    image_path = required_text(params, "image_path")
    source_image = Path(image_path)
    if not source_image.is_absolute():
        source_image = Path.cwd() / source_image
    if not source_image.is_file():
        raise FileNotFoundError(f"reviewed capture image was not found at {source_image}")
    source_image_sha256 = sha256_file(source_image)
    submitted_image_sha256 = str(review_session.get("source_image_sha256") or "")
    if submitted_image_sha256 and submitted_image_sha256 != source_image_sha256:
        raise ValueError(
            f"review session image binding is stale for {capture_id}; expected "
            f"{source_image_sha256}, received {submitted_image_sha256}"
        )
    validate_review_preview_binding(
        capture_id,
        review_session,
        after,
        source_image_sha256,
    )
    review_session["capture_id"] = capture_id
    review_session["revision"] = revision
    review_session["source_image_sha256"] = source_image_sha256
    preview_binding = as_dict(review_session.get("preview_binding"))
    if preview_binding:
        preview_binding["source_capture_revision"] = revision
        review_session["preview_binding"] = preview_binding
    calculation_session = (
        combine_review_sessions(
            as_dict(paired_record(memory, capture_id).get("session")),
            review_session,
        )
        if str(spec.get("target_kind")) == "ball"
        else review_session
    )
    if capture_id in {"3.1.2B", "7.1.2B"}:
        review_session["accepted_side_geometry"] = side_geometry(
            calculation_session, f"{spec['target']}_side_ball"
        )
    camera_prediction: JsonDict | None = None
    if capture_id in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
        # Recompute at the trusted workflow boundary from the submitted roles;
        # the UI preview and the remembered machine target therefore share the
        # same canonical geometry even if a caller supplied stale preview data.
        paired_top_session: JsonDict | None = None
        if capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
            paired_top_session = paired_session(
                memory, COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[capture_id]
            )
        camera_prediction = camera_center_prediction(
            capture_id,
            calculation_session,
            paired_top_session=paired_top_session,
        )
        review_session["camera_center_prediction"] = deepcopy_json(camera_prediction)
    invalidate_downstream_for_capture(memory, capture_id)

    record = {
        "run_id": run["run_id"],
        "capture_id": capture_id,
        "position_id": spec["position_id"],
        "target": spec["target"],
        "view": spec["view"],
        "target_kind": spec["target_kind"],
        "pair_capture_id": spec.get("pair_capture_id"),
        "operator_review_required": bool(spec.get("operator_review_required", True)),
        "revision": revision,
        "recorded_at_utc": utc_now_text(),
        "image_path": image_path,
        "source_image_sha256": source_image_sha256,
        "image_dimensions_px": image_dimensions_payload(image_path, review_session),
        "session": deepcopy_json(review_session),
        "machine_positions_before_grab_um": before,
        "machine_positions_after_grab_um": after,
        "machine_positions_um": after,
        "camera_settings": capture_settings_payload(params, after),
        "measurement_scale": deepcopy_json(run_measurement_scale),
        "placement_parameters": deepcopy_json(run_placement_parameters),
        "laser_short_edge_to_trench_right_measurement": deepcopy_json(
            review_session.get("laser_short_edge_to_trench_right_measurement")
        ),
        "fresh_pose_contract": {
            "retake_button_requeries_machine_coordinates": True,
            "pose_source": "YASE QueryStage before and after the exact reviewed grab",
        },
        "evidence_reference": {
            "run_id": run["run_id"],
            "capture_id": capture_id,
            "revision": revision,
            "operational_use": True,
        },
    }
    if camera_prediction is not None:
        record["camera_center_prediction"] = deepcopy_json(camera_prediction)
    records[capture_id] = record
    memory["capture_records"] = records
    if run.get("measurement_scale") is None:
        run["measurement_scale"] = deepcopy_json(run_measurement_scale)
        run["measurement_scale_source"] = "legacy_run_default_on_next_capture"
        memory["active_run"] = run
    update_position_anchors_after_capture(memory, capture_id, record)
    if camera_prediction is not None:
        plan = build_camera_centering_plan(record, memory)
        as_dict(memory.setdefault("camera_centering_plans", {}))[str(plan["destination_capture_id"])] = plan
    as_dict(memory["active_run"].setdefault("latest_capture_revisions", {}))[capture_id] = revision
    persist_memory(memory, params)
    evidence_saved = False
    evidence_warning = ""
    evidence: JsonDict = {}
    try:
        evidence = save_capture_evidence(params, record, memory=memory)
        evidence_saved = True
        if evidence.get("warnings"):
            evidence_warning = "; ".join(str(item) for item in evidence["warnings"])
    except Exception as exc:
        evidence_warning = f"debug evidence was not saved for {capture_id} revision {revision}: {exc}"
    review_word = "reviewed " if bool(spec.get("operator_review_required", True)) else "automatic no-review "
    status = f"recorded {review_word}cleanroom capture {capture_id} revision {revision} in run {run['run_id']}"
    if evidence_warning:
        status += f"; WARNING: {evidence_warning}"
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "capture_recorded",
        "status": status,
        "move_count": 0,
        "capture_id": capture_id,
        "revision": revision,
        "run_id": run["run_id"],
        "confirmed_role_count": len(ROLE_SPECS[capture_id]),
        "memory_updated": True,
        "evidence_saved": evidence_saved,
        "evidence_warning": evidence_warning,
        "evidence": evidence,
    }


def validate_review_preview_binding(
    capture_id: str,
    review_session: JsonDict,
    after_pose: JsonDict,
    source_image_sha256: str,
) -> None:
    """Reject a submitted preview that no longer describes the reviewed frame."""

    has_preview = any(
        review_session.get(key)
        for key in (
            "next_position_indicators",
            "camera_center_prediction",
            "accepted_side_geometry",
        )
    )
    binding = as_dict(review_session.get("preview_binding"))
    if has_preview and not binding:
        raise ValueError(f"capture {capture_id} preview is missing its freshness binding")
    if not binding:
        return
    if str(binding.get("capture_id") or "") != capture_id:
        raise ValueError(f"capture {capture_id} preview is bound to a different capture")
    if str(binding.get("source_image_sha256") or "") != source_image_sha256:
        raise ValueError(f"capture {capture_id} preview is bound to a stale image")
    preview_generation = int(binding.get("preview_generation") or 0)
    if preview_generation <= 0:
        raise ValueError(f"capture {capture_id} preview has no valid generation token")
    bound_roles = [str(role) for role in (binding.get("accepted_roles") or [])]
    if sorted(bound_roles) != sorted(confirmed_roles(review_session)):
        raise ValueError(f"capture {capture_id} preview is bound to stale accepted roles")
    bound_scale_digest = str(binding.get("measurement_scale_sha256") or "").strip()
    if bound_scale_digest:
        session_scale_digest = measurement_scale_from_session(review_session)["sha256"]
        if bound_scale_digest != session_scale_digest:
            raise ValueError(f"capture {capture_id} preview is bound to a stale measurement scale")
    bound_placement_digest = str(binding.get("placement_parameters_sha256") or "").strip()
    if bound_placement_digest:
        session_placement_digest = validate_placement_parameters_snapshot(
            review_session.get("placement_parameters"),
            "review_session.placement_parameters",
        )["sha256"]
        if bound_placement_digest != session_placement_digest:
            raise ValueError(
                f"capture {capture_id} preview is bound to stale placement parameters"
            )

    readbacks = as_dict(binding.get("camera_and_zoom_readbacks"))
    expected_by_key = {
        "after_camera_machine_x_um": axis_value(after_pose, "camera", "machine_x_um"),
        "after_camera_machine_y_um": axis_value(after_pose, "camera", "machine_y_um"),
        "after_camera_machine_z_um": axis_value(after_pose, "camera", "machine_z_um"),
        "after_zoom_um": axis_value(after_pose, "zoom", "zoom_um"),
        "camera_machine_x_um": axis_value(after_pose, "camera", "machine_x_um"),
        "camera_machine_y_um": axis_value(after_pose, "camera", "machine_y_um"),
        "camera_machine_z_um": axis_value(after_pose, "camera", "machine_z_um"),
        "zoom_um": axis_value(after_pose, "zoom", "zoom_um"),
    }
    for key, raw_value in readbacks.items():
        if key not in expected_by_key:
            continue
        observed = finite_float(raw_value, f"preview_binding.{key}")
        if abs(observed - expected_by_key[key]) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
            raise ValueError(
                f"capture {capture_id} preview has stale {key}: {observed:.6f} vs "
                f"fresh {expected_by_key[key]:.6f}"
            )


def open_review_ui(params: JsonDict) -> JsonDict:
    runner = Path(__file__).with_name("cleanroom_review_ui.py")
    if not runner.is_file():
        raise ValueError("cleanroom_review_ui.py is missing and no review_session was supplied")
    payload = deepcopy_json(params)
    with temporary_directory(prefix="cleanroom_review_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        payload["result_path"] = str(result_path)
        request_path.write_text(json.dumps(payload), encoding="utf-8")
        subprocess.run([sys.executable, str(runner), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise ValueError("review UI exited without writing a result")
        return json.loads(result_path.read_text(encoding="utf-8"))


def validate_reviewed_capture(capture_id: str, session: JsonDict) -> None:
    operator_review_required = bool(
        as_dict(CAPTURE_SPECS.get(capture_id)).get("operator_review_required", True)
    )
    if not operator_review_required:
        if session.get("operator_review_required") is not False:
            raise ValueError(f"capture {capture_id} is missing its automatic no-review contract")
        if confirmed_roles(session):
            raise ValueError(f"capture {capture_id} must not contain operator-selected roles")
        return
    required = ROLE_SPECS[capture_id]
    confirmed = confirmed_roles(session)
    missing = [role for role in required if role not in confirmed]
    if missing:
        raise ValueError(f"capture {capture_id} is missing confirmed roles: {', '.join(missing)}")


def automatic_capture_session(capture_id: str, image_path: str) -> JsonDict:
    """Create evidence metadata for a capture that deliberately has no review UI."""

    source = Path(image_path)
    if not source.is_absolute():
        source = Path.cwd() / source
    dimensions = bmp_dimensions(source)
    return {
        "action": "submitted",
        "capture_id": capture_id,
        "image_width_px": dimensions["image_width_px"],
        "image_height_px": dimensions["image_height_px"],
        "confirmed_role_count": 0,
        "selected_recognition": {},
        "operator_review_required": False,
        "review_mode": "automatic_capture_without_roles",
        "overlay_snapshot": {
            "schema_version": OVERLAY_SNAPSHOT_SCHEMA_VERSION,
            "coordinate_frame": "raw_image_pixels_origin_top_left",
            "defaults": [],
            "rois": [],
            "detections": [],
            "confirmed": [],
            "predictions": [],
        },
    }


def require_current_run_command(params: JsonDict) -> JsonDict:
    """Return the current run for standalone evidence-producing procedures.

    Unlike workflow motion, standalone optimization/evaluation is allowed both
    before and after combined-workflow completion. Repeated procedures append
    independent evidence folders and never consume a one-shot run marker.
    """

    run = require_current_run(load_memory(params), allow_completed=True)
    run_root = default_evidence_root(params) / safe_path_component(str(run["run_id"]))
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "current_run_confirmed",
        "status": f"cleanroom run {run['run_id']} is available for standalone procedures",
        "move_count": 0,
        "run_id": run["run_id"],
        "run_status": run.get("status"),
        "started_at_utc": run.get("started_at_utc"),
        "completed_at_utc": run.get("completed_at_utc"),
        "run_evidence_dir": machine_path_text(run_root),
        "measurement_scale": deepcopy_json(run.get("measurement_scale")),
        "placement_parameters": deepcopy_json(run.get("placement_parameters")),
    }


def confirmed_roles(session: JsonDict) -> set[str]:
    roles: set[str] = set()
    selected = as_dict(session.get("selected_recognition"))
    for key, value in selected.items():
        if key in ROLE_SPECS.get(str(session.get("capture_id") or ""), []) and isinstance(value, dict):
            roles.add(key)
        items = value if isinstance(value, list) else [value]
        for item in items:
            item_dict = as_dict(item)
            role = str(item_dict.get("feature_role") or item_dict.get("role") or "").strip()
            if role and role != "ignore":
                roles.add(role)
    for item in session.get("items") or []:
        item_dict = as_dict(item)
        role = str(item_dict.get("feature_role") or item_dict.get("role") or "").strip()
        if role and role != "ignore":
            roles.add(role)
    return roles


def combine_review_sessions(*sessions: JsonDict) -> JsonDict:
    """Combine accepted R and B geometry without creating a combined capture.

    The returned object exists only while calculations run. Each operational
    record, revision, image hash, and required-role contract remains separate.
    Pixel coordinates are intentionally combined directly because paired R/B
    steps preserve Camera X/Z and Zoom; Camera-Y autofocus scale differences
    are an accepted development limitation of this workflow.
    """

    usable = [as_dict(session) for session in sessions if as_dict(session)]
    if not usable:
        raise ValueError("at least one accepted review session is required")
    merged = deepcopy_json(usable[0])
    selected: JsonDict = {}
    items: list[JsonDict] = []
    scale_snapshots: list[JsonDict] = []
    for session in usable:
        selected.update(deepcopy_json(as_dict(session.get("selected_recognition"))))
        items.extend(deepcopy_json([as_dict(item) for item in session.get("items") or []]))
        if session.get("measurement_scale") is not None:
            scale_snapshots.append(
                validate_measurement_scale_snapshot(
                    session.get("measurement_scale"),
                    "paired session measurement_scale",
                )
            )
    if scale_snapshots:
        first_scale = scale_snapshots[0]
        if any(candidate != first_scale for candidate in scale_snapshots[1:]):
            raise ValueError("paired review sessions use conflicting run measurement scales")
        merged["measurement_scale"] = deepcopy_json(first_scale)
    merged["capture_id"] = "+".join(str(session.get("capture_id") or "") for session in usable)
    merged["selected_recognition"] = selected
    merged["items"] = items
    merged["paired_camera_y_scale_registration_ignored"] = True
    return merged


def paired_record(memory: JsonDict, capture_id: str) -> JsonDict:
    pair_capture_id = str(as_dict(CAPTURE_SPECS.get(capture_id)).get("pair_capture_id") or "")
    if not pair_capture_id:
        raise ValueError(f"capture {capture_id} has no R/B pair")
    return recorded_capture(memory, pair_capture_id)


def paired_session(memory: JsonDict, capture_id: str, session: JsonDict | None = None) -> JsonDict:
    pair = paired_record(memory, capture_id)
    pair_session = as_dict(pair.get("session"))
    current = as_dict(session) if session is not None else as_dict(recorded_capture(memory, capture_id).get("session"))
    if str(as_dict(CAPTURE_SPECS[capture_id]).get("target_kind")) == "ball":
        return combine_review_sessions(pair_session, current)
    return combine_review_sessions(current, pair_session)


def pair_provenance(memory: JsonDict, capture_id: str) -> list[JsonDict]:
    record = recorded_capture(memory, capture_id)
    pair = paired_record(memory, capture_id)
    ordered = (pair, record) if str(as_dict(CAPTURE_SPECS[capture_id]).get("target_kind")) == "ball" else (record, pair)
    return [
        {
            "capture_id": item.get("capture_id"),
            "revision": int(item.get("revision") or 0),
            "source_image_sha256": item.get("source_image_sha256"),
        }
        for item in ordered
    ]


def provenance_identity_by_capture(value: Any) -> dict[str, tuple[int, str]]:
    """Return an exact capture/revision/hash identity map for provenance lists."""

    if not isinstance(value, list):
        return {}
    identities: dict[str, tuple[int, str]] = {}
    for raw in value:
        item = as_dict(raw)
        capture_id = str(item.get("capture_id") or "").strip()
        image_hash = str(item.get("source_image_sha256") or "").strip()
        try:
            revision = int(item.get("revision") or 0)
        except (TypeError, ValueError):
            return {}
        if not capture_id or revision <= 0 or not image_hash or capture_id in identities:
            return {}
        identities[capture_id] = (revision, image_hash)
    return identities


def camera_plan_source_identity(plan: JsonDict) -> dict[str, tuple[int, str]]:
    """Read the complete R/B source identity frozen into a camera plan."""

    raw_capture_ids = plan.get("source_capture_ids")
    revisions = as_dict(plan.get("source_capture_revisions"))
    hashes = as_dict(plan.get("source_image_sha256_by_capture"))
    if not isinstance(raw_capture_ids, list):
        return {}
    capture_ids = [str(value or "").strip() for value in raw_capture_ids]
    if (
        not capture_ids
        or any(not capture_id for capture_id in capture_ids)
        or len(capture_ids) != len(set(capture_ids))
        or set(revisions) != set(capture_ids)
        or set(hashes) != set(capture_ids)
    ):
        return {}
    return provenance_identity_by_capture(
        [
            {
                "capture_id": capture_id,
                "revision": revisions[capture_id],
                "source_image_sha256": hashes[capture_id],
            }
            for capture_id in capture_ids
        ]
    )


def image_dimensions_payload(image_path: str, session: JsonDict) -> JsonDict:
    width = session.get("image_width_px")
    height = session.get("image_height_px")
    if width is not None and height is not None:
        return {"image_width_px": int(finite_float(width, "image_width_px")), "image_height_px": int(finite_float(height, "image_height_px"))}
    path = Path(image_path)
    if path.is_file():
        try:
            return bmp_dimensions(path)
        except Exception:
            pass
    return {"image_width_px": 0, "image_height_px": 0}


def bmp_dimensions(path: Path) -> JsonDict:
    with path.open("rb") as handle:
        header = handle.read(26)
    if len(header) < 26 or header[:2] != b"BM":
        raise ValueError("not a BMP file")
    width = int.from_bytes(header[18:22], "little", signed=True)
    height = int.from_bytes(header[22:26], "little", signed=True)
    return {"image_width_px": abs(width), "image_height_px": abs(height)}


def capture_settings_payload(params: JsonDict, after_pose: JsonDict) -> JsonDict:
    settings = as_dict(params.get("camera_settings"))
    result = deepcopy_json(settings)
    if not result:
        capture_id = str(params.get("capture_id") or "")
        result = capture_settings(load_cleanroom_data(params), capture_id)
    result["recorded_zoom_um"] = axis_value(after_pose, "zoom", "zoom_um")
    result["recorded_camera_pose_um"] = deepcopy_json(after_pose.get("camera"))
    actual_fields = {
        "actual_exposure": "exposure",
        "actual_Illu_Coax": "Illu_Coax",
        "actual_Illu_1": "Illu_1",
        "actual_Illu_2": "Illu_2",
    }
    actual = {}
    for source_key, result_key in actual_fields.items():
        if params.get(source_key) is not None:
            actual[result_key] = finite_float(params.get(source_key), source_key)
    result["actual_readbacks"] = actual
    result["actual_readback_complete"] = set(actual) == {"exposure", "Illu_Coax", "Illu_1", "Illu_2"}
    capture_id = str(params.get("capture_id") or "")
    raw_commanded = params.get("commanded_setting_keys")
    if isinstance(raw_commanded, list):
        commanded_keys = [str(key) for key in raw_commanded]
    else:
        commanded_keys = [
            key for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
            if key in settings
        ]
    raw_required = params.get("required_setting_readback_keys")
    required_readback_keys = (
        {str(key) for key in raw_required}
        if isinstance(raw_required, list)
        else set(commanded_keys)
    )
    if as_dict(CAPTURE_SPECS.get(capture_id)).get("live_pose_only"):
        required_readback_keys.update(("exposure", "Illu_Coax", "Illu_1", "Illu_2"))
    readback_record: JsonDict = {}
    for key in sorted(required_readback_keys):
        if key not in result:
            raise ValueError(f"capture {capture_id} has no recorded command setpoint for {key}")
        if key not in actual:
            raise ValueError(f"capture {capture_id} is missing required {key} readback")
        expected = finite_float(result[key], f"camera_settings.{key}")
        observed = finite_float(actual[key], f"actual_readbacks.{key}")
        difference = observed - expected
        readback_record[key] = {
            "requested": expected,
            "observed": observed,
            "difference": difference,
            "observed_is_authoritative": True,
        }
    # The preset is commanded only on the way into the first image. Retake and
    # the post-autofocus recapture re-enter after it, so this grab may be using
    # settings the operator chose. Never claim the workflow commanded those.
    raw_commanded_now = params.get("settings_commanded_this_acquisition")
    settings_commanded_now = (
        True
        if raw_commanded_now is None
        else finite_float(raw_commanded_now, "settings_commanded_this_acquisition") != 0.0
    )
    result["initial_requested_preset"] = {
        key: finite_float(result[key], f"camera_settings.{key}")
        for key in ("exposure", "Illu_Coax", "Illu_1", "Illu_2")
        if key in result
    }
    result["actual_settings_at_grab"] = deepcopy_json(actual)
    result["settings_commanded_this_acquisition"] = settings_commanded_now
    result["initial_preset_setting_keys"] = commanded_keys
    result["commanded_setting_keys"] = commanded_keys if settings_commanded_now else []
    result["required_readback_keys"] = sorted(required_readback_keys)
    result["readback_record"] = readback_record
    result["readbacks_recorded"] = True
    result["setting_differences_allowed"] = True
    return result


def safe_path_component(value: Any) -> str:
    text = str(value).strip()
    safe = "".join(char if char.isalnum() or char in "._-" else "_" for char in text)
    safe = "_".join(part for part in safe.split("_") if part)
    return safe or "record"


def machine_path_text(path: Path) -> str:
    return str(path).replace("\\", "/")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_file_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=str(destination.parent)
    )
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_json_atomic(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)


def publish_directory_atomic(staging: Path, destination: Path) -> None:
    """Publish one completed bundle, tolerating transient Windows file scans."""

    for attempt in range(8):
        try:
            os.replace(staging, destination)
            return
        except PermissionError:
            if destination.exists() or attempt == 7:
                raise
            time.sleep(0.05 * (attempt + 1))


def default_evidence_root(params: JsonDict) -> Path:
    configured = params.get("evidence_root_dir") or params.get("record_folder_root")
    if configured:
        root = Path(str(configured))
        return root if root.is_absolute() else Path.cwd() / root
    return memory_path_from_params(params).parent / "cleanroom_run_evidence"


def selected_role_records(session: JsonDict) -> JsonDict:
    roles: JsonDict = {}
    selected = as_dict(session.get("selected_recognition"))
    for role, raw_items in selected.items():
        items = raw_items if isinstance(raw_items, list) else [raw_items]
        normalized = []
        for raw in items:
            item = as_dict(raw)
            if not item:
                continue
            normalized.append(
                {
                    "feature_role": str(item.get("feature_role") or role),
                    "shape_kind": item.get("shape_kind"),
                    "shape": deepcopy_json(as_dict(item.get("shape"))),
                    "roi": deepcopy_json(as_dict(item.get("roi"))),
                    "source": item.get("source"),
                }
            )
        roles[str(role)] = normalized
    return roles


def fallback_overlay_snapshot(session: JsonDict) -> JsonDict:
    confirmed = []
    for role, items in selected_role_records(session).items():
        for item in items:
            confirmed.append({"role": role, **deepcopy_json(item)})
    return {
        "schema_version": OVERLAY_SNAPSHOT_SCHEMA_VERSION,
        "coordinate_frame": "raw_image_pixels_origin_top_left",
        "colors": {"prediction": "#ff4fd8"},
        "defaults": [],
        "rois": [],
        "detections": [],
        "confirmed": confirmed,
        "predictions": deepcopy_json(session.get("next_position_indicators") or []),
    }


def hex_to_bgr(value: str) -> tuple[int, int, int]:
    text = value.lstrip("#")
    if len(text) != 6:
        return (255, 255, 255)
    red, green, blue = (int(text[index : index + 2], 16) for index in (0, 2, 4))
    return blue, green, red


def render_annotated_image(source: Path, overlay: JsonDict, destination: Path) -> tuple[int, int]:
    import cv2  # type: ignore

    image = cv2.imread(str(source), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"OpenCV could not read accepted image {source}")
    height, width = image.shape[:2]

    def point(x: Any, y: Any) -> tuple[int, int]:
        return int(round(finite_float(x, "overlay x"))), int(round(finite_float(y, "overlay y")))

    def label_at(text: str, x: int, y: int, color: tuple[int, int, int]) -> None:
        cv2.putText(image, text, (x, max(12, y - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)

    def draw_shape(entry: JsonDict, color_hex: str, *, thickness: int = 2) -> None:
        kind = str(entry.get("shape_kind") or "")
        shape = as_dict(entry.get("shape"))
        color = hex_to_bgr(color_hex)
        label = str(entry.get("role") or entry.get("label") or "")
        if kind == "circle":
            center = point(shape.get("x"), shape.get("y"))
            radius = max(1, int(round(positive_float(shape.get("radius"), "overlay radius"))))
            cv2.circle(image, center, radius, color, thickness, cv2.LINE_AA)
            label_at(label, center[0], center[1] - radius, color)
        elif kind == "line":
            first = point(shape.get("x1"), shape.get("y1"))
            second = point(shape.get("x2"), shape.get("y2"))
            cv2.line(image, first, second, color, thickness, cv2.LINE_AA)
            label_at(label, (first[0] + second[0]) // 2, (first[1] + second[1]) // 2, color)
        elif kind == "rectangle":
            corners = shape.get("corners")
            if isinstance(corners, list) and len(corners) >= 4:
                points = [point(as_dict(corner).get("x"), as_dict(corner).get("y")) for corner in corners[:4]]
                for index, first in enumerate(points):
                    cv2.line(image, first, points[(index + 1) % len(points)], color, thickness, cv2.LINE_AA)
                label_at(label, sum(item[0] for item in points) // 4, min(item[1] for item in points), color)
            else:
                first = point(shape.get("x1"), shape.get("y1"))
                second = point(shape.get("x2"), shape.get("y2"))
                cv2.rectangle(image, first, second, color, thickness, cv2.LINE_AA)
                label_at(label, (first[0] + second[0]) // 2, min(first[1], second[1]), color)

    def draw_roi(item: JsonDict, color_hex: str, *, thickness: int = 2, label: str = "") -> None:
        kind = str(item.get("kind") or "")
        color = hex_to_bgr(color_hex)
        first = point(item.get("x1"), item.get("y1"))
        second = point(item.get("x2"), item.get("y2"))
        if kind == "circle":
            center = ((first[0] + second[0]) // 2, (first[1] + second[1]) // 2)
            axes = (max(1, abs(second[0] - first[0]) // 2), max(1, abs(second[1] - first[1]) // 2))
            cv2.ellipse(image, center, axes, 0, 0, 360, color, thickness, cv2.LINE_AA)
        else:
            cv2.rectangle(image, first, second, color, thickness, cv2.LINE_AA)
        if label:
            label_at(label, (first[0] + second[0]) // 2, min(first[1], second[1]), color)

    colors = as_dict(overlay.get("colors"))
    for entry in overlay.get("defaults") or []:
        item = as_dict(entry)
        roi = as_dict(item.get("roi"))
        if roi:
            draw_roi(
                roi,
                str(colors.get("default") or "#808080"),
                thickness=1,
                label=str(item.get("role") or item.get("label") or ""),
            )
    for roi in overlay.get("rois") or []:
        item = as_dict(roi)
        kind = str(item.get("kind") or "")
        draw_roi(item, str(as_dict(colors.get("roi")).get(kind) or "#27a4ff"), thickness=2)
    for entry in overlay.get("detections") or []:
        item = as_dict(entry)
        color = str(
            (colors.get("selected") if item.get("selected") else colors.get("detected"))
            or ("#ff2a6d" if item.get("selected") else "#39c96b")
        )
        draw_shape(item, color, thickness=4 if item.get("selected") else 2)
    for entry in overlay.get("loaded_seeds") or []:
        draw_shape(
            as_dict(entry),
            str(colors.get("loaded_seed") or "#2f7df6"),
            thickness=2,
        )
    for entry in overlay.get("confirmed") or []:
        draw_shape(as_dict(entry), str(colors.get("confirmed") or "#d6b100"), thickness=3)
    prediction_color = hex_to_bgr(str(colors.get("prediction") or "#ff4fd8"))
    for entry in overlay.get("predictions") or []:
        item = as_dict(entry)
        kind = str(item.get("kind") or "ball_target")
        if kind == "geometry_line":
            first = point(item.get("x1"), item.get("y1"))
            second = point(item.get("x2"), item.get("y2"))
            geometry_color = hex_to_bgr(str(item.get("color") or "#ff3b30"))
            cv2.line(
                image,
                first,
                second,
                geometry_color,
                max(1, int(item.get("width") or 3)),
                cv2.LINE_AA,
            )
            label = str(item.get("label") or "")
            if label:
                label_at(label, (first[0] + second[0]) // 2, (first[1] + second[1]) // 2, geometry_color)
            continue
        if kind == "recenter_arrow":
            first = point(item.get("x1"), item.get("y1"))
            second = point(item.get("x2"), item.get("y2"))
            cv2.arrowedLine(image, first, second, (255, 135, 39), 3, cv2.LINE_AA, tipLength=0.08)
            continue
        center = point(item.get("x"), item.get("y"))
        radius = max(8, int(round(positive_float(item.get("radius"), "prediction radius"))))
        arm = max(12, int(round(radius * 0.35)))
        if kind == "geometry_point":
            cv2.circle(image, center, 5, (48, 59, 255), -1, cv2.LINE_AA)
            label_at(str(item.get("label") or "geometry"), center[0], center[1], (48, 59, 255))
            continue
        if kind == "recenter_target":
            camera_color = (255, 135, 39)
            cv2.line(image, (center[0] - arm, center[1]), (center[0] + arm, center[1]), camera_color, 3, cv2.LINE_AA)
            cv2.line(image, (center[0], center[1] - arm), (center[0], center[1] + arm), camera_color, 3, cv2.LINE_AA)
            cv2.circle(image, center, 3, camera_color, -1, cv2.LINE_AA)
            label_at(str(item.get("label") or "recenter target"), center[0], center[1] - arm, camera_color)
            continue
        cv2.circle(image, center, radius, prediction_color, 4, cv2.LINE_AA)
        cv2.line(image, (center[0] - arm, center[1]), (center[0] + arm, center[1]), prediction_color, 4, cv2.LINE_AA)
        cv2.line(image, (center[0], center[1] - arm), (center[0], center[1] + arm), prediction_color, 4, cv2.LINE_AA)
        label_at(str(item.get("label") or "next"), center[0], center[1] - radius, prediction_color)

    destination.parent.mkdir(parents=True, exist_ok=True)
    success, encoded = cv2.imencode(".png", image)
    if not success:
        raise ValueError("OpenCV could not encode annotated PNG")
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_bytes(encoded.tobytes())
    os.replace(temporary, destination)
    return width, height


def update_evidence_manifest(run_root: Path, entry: JsonDict) -> None:
    manifest_path = run_root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("run evidence manifest root must be a JSON object")
    else:
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_run_evidence_manifest",
            "run_id": entry["run_id"],
            "captures": [],
            "latest_by_capture": {},
        }
    if str(manifest.get("run_id") or "") != str(entry.get("run_id") or ""):
        raise ValueError("run evidence manifest has the wrong run_id")
    captures = manifest.get("captures")
    if not isinstance(captures, list):
        captures = []
    captures.append(deepcopy_json(entry))
    manifest["captures"] = captures
    as_dict(manifest.setdefault("latest_by_capture", {}))[str(entry["capture_id"])] = deepcopy_json(entry)
    manifest["updated_at_utc"] = utc_now_text()
    write_json_atomic(manifest_path, manifest)


def save_capture_evidence(params: JsonDict, record: JsonDict, *, memory: JsonDict | None = None) -> JsonDict:
    run_id = required_text(record, "run_id")
    capture_id = required_text(record, "capture_id")
    revision = int(record.get("revision") or 0)
    if revision <= 0:
        raise ValueError("capture evidence revision must be positive")
    source = Path(required_text(record, "image_path"))
    if not source.is_absolute():
        source = Path.cwd() / source
    if not source.is_file():
        raise FileNotFoundError(f"accepted capture image was not found at {source}")

    evidence_root = default_evidence_root(params)
    run_root = evidence_root / safe_path_component(run_id)
    final_folder = run_root / "captures" / safe_path_component(capture_id) / f"revision_{revision:03d}"
    final_folder.parent.mkdir(parents=True, exist_ok=True)
    if final_folder.exists():
        raise FileExistsError(f"capture evidence folder already exists: {final_folder}")
    staging = Path(tempfile.mkdtemp(prefix=f".{final_folder.name}.", dir=str(final_folder.parent)))
    try:
        raw_path = staging / "raw_image.bmp"
        annotated_path = staging / "annotated_image.png"
        review_path = staging / "review.json"
        checkpoint_path = staging / "checkpoint.json"
        source_hash = sha256_file(source)
        copy_file_atomic(source, raw_path)
        raw_hash = sha256_file(raw_path)
        if raw_hash != source_hash:
            raise ValueError(f"accepted capture hash mismatch: source {source_hash}, saved {raw_hash}")
        session = as_dict(record.get("session"))
        overlay = as_dict(session.get("overlay_snapshot")) or fallback_overlay_snapshot(session)
        annotated_width, annotated_height = render_annotated_image(source, overlay, annotated_path)
        final_raw = final_folder / raw_path.name
        final_annotated = final_folder / annotated_path.name
        final_review = final_folder / review_path.name
        metadata = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_accepted_capture_evidence",
            "operational_use": True,
            "run_id": run_id,
            "capture_id": capture_id,
            "capture_contract": capture_contract_payload(capture_id),
            "revision": revision,
            "recorded_at_utc": record.get("recorded_at_utc"),
            "source_image_path": machine_path_text(source),
            "saved_raw_image_path": machine_path_text(final_raw),
            "saved_annotated_image_path": machine_path_text(final_annotated),
            "saved_review_path": machine_path_text(final_review),
            "source_image_sha256": source_hash,
            "saved_raw_image_sha256": raw_hash,
            "annotated_image_sha256": sha256_file(annotated_path),
            "image_dimensions_px": {"image_width_px": annotated_width, "image_height_px": annotated_height},
            "machine_positions_before_grab_um": deepcopy_json(record.get("machine_positions_before_grab_um")),
            "machine_positions_after_grab_um": deepcopy_json(record.get("machine_positions_after_grab_um")),
            "camera_settings": deepcopy_json(record.get("camera_settings")),
            "roles_in_raw_image_pixels": selected_role_records(session),
            "camera_center_prediction": deepcopy_json(record.get("camera_center_prediction")),
            "overlay_snapshot": deepcopy_json(overlay),
            "review_session": deepcopy_json(session),
        }
        checkpoint_sha256 = ""
        if memory is not None:
            checkpoint = {
                "schema_version": SCHEMA_VERSION,
                "record_type": "cleanroom_completed_capture_checkpoint",
                "run_id": run_id,
                "capture_id": capture_id,
                "revision": revision,
                "source_image_sha256": source_hash,
                "capture_contract": capture_contract_payload(capture_id),
                "completed": True,
                "memory_snapshot": deepcopy_json(memory),
            }
            write_json_atomic(checkpoint_path, checkpoint)
            checkpoint_sha256 = sha256_file(checkpoint_path)
            metadata["checkpoint_path"] = machine_path_text(final_folder / checkpoint_path.name)
            metadata["checkpoint_sha256"] = checkpoint_sha256
        write_json_atomic(review_path, metadata)
        publish_directory_atomic(staging, final_folder)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    manifest_entry = {
        "run_id": run_id,
        "capture_id": capture_id,
        "capture_contract": capture_contract_payload(capture_id),
        "revision": revision,
        "recorded_at_utc": record.get("recorded_at_utc"),
        "folder": machine_path_text(final_folder),
        "raw_image": machine_path_text(final_folder / "raw_image.bmp"),
        "annotated_image": machine_path_text(final_folder / "annotated_image.png"),
        "review": machine_path_text(final_folder / "review.json"),
        "checkpoint": machine_path_text(final_folder / "checkpoint.json") if memory is not None else "",
        "checkpoint_sha256": checkpoint_sha256,
    }
    warnings = []
    try:
        update_evidence_manifest(run_root, manifest_entry)
    except Exception as exc:
        warnings.append(f"run manifest update failed: {exc}")
    return {
        "record_folder": machine_path_text(final_folder),
        "saved_raw_image_path": manifest_entry["raw_image"],
        "saved_annotated_image_path": manifest_entry["annotated_image"],
        "saved_review_path": manifest_entry["review"],
        "saved_checkpoint_path": manifest_entry["checkpoint"],
        "source_image_sha256": source_hash,
        "saved_raw_image_sha256": raw_hash,
        "warnings": warnings,
    }


def require_completed_final_transitions(memory: JsonDict, run: JsonDict) -> JsonDict:
    """Return a replayable, fully read-back-verified copy of final moves."""

    transitions = as_dict(memory.get("transitions"))
    completed: JsonDict = {}
    for transition_id in FINAL_PLACEMENT_TRANSITION_ORDER:
        transition = as_dict(transitions.get(transition_id))
        if not transition:
            raise ValueError(f"final transition {transition_id} has not been planned")
        require_entity_run_id(transition, run, f"final transition {transition_id}")
        if str(transition.get("status") or "") != "complete":
            raise ValueError(f"final transition {transition_id} is not complete")
        planned = transition.get("planned_moves")
        applied = transition.get("applied_moves")
        if not isinstance(planned, list) or not planned:
            raise ValueError(f"final transition {transition_id} has no planned moves")
        if not isinstance(applied, list) or len(applied) != len(planned):
            raise ValueError(
                f"final transition {transition_id} has {len(applied) if isinstance(applied, list) else 0} "
                f"read-back records for {len(planned)} planned moves"
            )
        for move_index, (planned_item, applied_item) in enumerate(zip(planned, applied), start=1):
            planned_move = as_dict(planned_item)
            applied_move = as_dict(applied_item)
            stage = required_text(planned_move, "stage")
            if required_text(applied_move, "stage") != stage:
                raise ValueError(
                    f"final transition {transition_id} move {move_index} read-back stage does not match {stage}"
                )
            expected_target = finite_float(
                planned_move.get("target_um"), f"{transition_id}.planned_moves[{move_index}].target_um"
            )
            recorded_expected = finite_float(
                applied_move.get("expected_target_um"),
                f"{transition_id}.applied_moves[{move_index}].expected_target_um",
            )
            observed_target = finite_float(
                applied_move.get("observed_target_um"),
                f"{transition_id}.applied_moves[{move_index}].observed_target_um",
            )
            if abs(recorded_expected - expected_target) > 1e-6:
                raise ValueError(
                    f"final transition {transition_id} move {move_index} recorded target does not match its plan"
                )
            if abs(observed_target - expected_target) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
                raise ValueError(
                    f"final transition {transition_id} move {move_index} read-back is outside "
                    f"{APPLIED_MOVE_POSITION_TOLERANCE_UM:.6f} um tolerance"
                )
            post_positions = normalize_machine_positions(as_dict(applied_move.get("post_move_positions_um")))
            require_complete_machine_pose(
                post_positions, f"{transition_id}.applied_moves[{move_index}].post_move_positions_um"
            )
        completed[transition_id] = deepcopy_json(transition)
    return completed


def validate_final_inspection_completion_binding(
    params: JsonDict,
    inspection: JsonDict,
    completion_positions: JsonDict,
) -> None:
    """Fail if the accepted final frame or its machine pose changed afterward."""

    image_path = Path(required_text(params, "image_path"))
    if not image_path.is_absolute():
        image_path = Path.cwd() / image_path
    if not image_path.is_file():
        raise FileNotFoundError(f"final inspection image was not found at {image_path}")
    accepted_path = Path(required_text(inspection, "source_image_path"))
    if not accepted_path.is_absolute():
        accepted_path = Path.cwd() / accepted_path
    if os.path.normcase(str(image_path.resolve())) != os.path.normcase(str(accepted_path.resolve())):
        raise ValueError("run completion image path does not match the accepted final inspection image")
    accepted_hash = required_text(inspection, "source_image_sha256")
    current_hash = sha256_file(image_path)
    if current_hash != accepted_hash:
        raise ValueError("final inspection image changed after operator acceptance")

    accepted_positions = normalize_machine_positions(as_dict(inspection.get("machine_positions_um")))
    require_complete_machine_pose(accepted_positions, "final_inspection.machine_positions_um")
    require_complete_machine_pose(completion_positions, "completion.machine_positions_um")
    for stage in ("camera", "tower_1", "tower_2"):
        for axis in MACHINE_AXES:
            accepted = axis_value(accepted_positions, stage, axis)
            current = axis_value(completion_positions, stage, axis)
            if abs(current - accepted) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
                raise ValueError(
                    f"{stage}.{axis} moved {current - accepted:.6f} um after the accepted final image; "
                    "take and accept a fresh final inspection"
                )
    accepted_zoom = axis_value(accepted_positions, "zoom", "zoom_um")
    current_zoom = axis_value(completion_positions, "zoom", "zoom_um")
    if abs(current_zoom - accepted_zoom) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
        raise ValueError(
            f"zoom.zoom_um moved {current_zoom - accepted_zoom:.6f} um after the accepted final image; "
            "take and accept a fresh final inspection"
        )


def final_evidence_manifest_entry(metadata: JsonDict, final_folder: Path) -> JsonDict:
    return {
        "run_id": required_text(metadata, "run_id"),
        "recorded_at_utc": metadata.get("recorded_at_utc"),
        "completed_at_utc": metadata.get("completed_at_utc"),
        "folder": machine_path_text(final_folder),
        "final_image": machine_path_text(final_folder / "final_image.bmp"),
        "final_record": machine_path_text(final_folder / "final_placement.json"),
        "checkpoint": machine_path_text(final_folder / "checkpoint.json"),
        "final_image_sha256": required_text(metadata, "saved_final_image_sha256"),
        "checkpoint_sha256": required_text(metadata, "checkpoint_sha256"),
        "final_transition_ids": deepcopy_json(metadata.get("final_transition_ids")),
    }


def update_final_evidence_manifest(run_root: Path, entry: JsonDict) -> None:
    manifest_path = run_root / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("run evidence manifest root must be a JSON object")
    else:
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_run_evidence_manifest",
            "run_id": entry["run_id"],
            "captures": [],
            "latest_by_capture": {},
        }
    if exact_integer(manifest.get("schema_version"), "run manifest schema_version") != SCHEMA_VERSION:
        raise ValueError("run evidence manifest has an unsupported schema version")
    if str(manifest.get("record_type") or "") != "cleanroom_run_evidence_manifest":
        raise ValueError("run evidence manifest has the wrong record type")
    if str(manifest.get("run_id") or "") != str(entry.get("run_id") or ""):
        raise ValueError("run evidence manifest has the wrong run_id")
    manifest.setdefault("captures", [])
    manifest.setdefault("latest_by_capture", {})
    manifest["final_placement"] = deepcopy_json(entry)
    manifest["completed_at_utc"] = entry.get("completed_at_utc")
    manifest["updated_at_utc"] = utc_now_text()
    write_json_atomic(manifest_path, manifest)


def load_existing_final_placement_evidence(
    final_folder: Path,
    *,
    run_id: str,
    source_image_sha256: str,
) -> tuple[JsonDict, JsonDict]:
    final_image = final_folder / "final_image.bmp"
    final_record = final_folder / "final_placement.json"
    checkpoint_path = final_folder / "checkpoint.json"
    for path in (final_image, final_record, checkpoint_path):
        if not path.is_file():
            raise ValueError(f"existing final evidence folder is incomplete: missing {path.name}")
    metadata = json.loads(final_record.read_text(encoding="utf-8"))
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
    if not isinstance(metadata, dict) or not isinstance(checkpoint, dict):
        raise ValueError("existing final evidence JSON root must be an object")
    if str(metadata.get("record_type") or "") != "cleanroom_run_final_placement":
        raise ValueError("existing final placement record has the wrong record type")
    if str(checkpoint.get("record_type") or "") != "cleanroom_completed_run_checkpoint":
        raise ValueError("existing final checkpoint has the wrong record type")
    if str(metadata.get("run_id") or "") != run_id or str(checkpoint.get("run_id") or "") != run_id:
        raise ValueError("existing final evidence belongs to a different run")
    if checkpoint.get("completed") is not True:
        raise ValueError("existing final checkpoint is not marked complete")
    saved_image_sha256 = sha256_file(final_image)
    checkpoint_sha256 = sha256_file(checkpoint_path)
    if saved_image_sha256 != source_image_sha256:
        raise ValueError("existing final image does not match the accepted final inspection")
    if required_text(metadata, "source_image_sha256") != source_image_sha256:
        raise ValueError("existing final record source-image hash does not match")
    if required_text(metadata, "saved_final_image_sha256") != saved_image_sha256:
        raise ValueError("existing final record image hash does not match its saved image")
    if required_text(metadata, "checkpoint_sha256") != checkpoint_sha256:
        raise ValueError("existing final record checkpoint hash does not match its checkpoint")
    if required_text(checkpoint, "source_image_sha256") != source_image_sha256:
        raise ValueError("existing final checkpoint source-image hash does not match")
    response = {
        "record_folder": machine_path_text(final_folder),
        "saved_final_image_path": machine_path_text(final_image),
        "saved_final_record_path": machine_path_text(final_record),
        "saved_checkpoint_path": machine_path_text(checkpoint_path),
        "source_image_sha256": source_image_sha256,
        "saved_final_image_sha256": saved_image_sha256,
        "checkpoint_sha256": checkpoint_sha256,
        "completed_at_utc": required_text(metadata, "completed_at_utc"),
        "final_transition_ids": deepcopy_json(metadata.get("final_transition_ids")),
        "warnings": [],
        "reused_existing_evidence": True,
    }
    return metadata, response


def save_final_placement_evidence(
    params: JsonDict,
    memory: JsonDict,
    *,
    completion_positions: JsonDict,
    final_transitions: JsonDict,
) -> JsonDict:
    """Atomically bind final moves, final image, pose, and completed memory."""

    run = as_dict(memory.get("active_run"))
    run_id = required_text(run, "run_id")
    if str(run.get("status") or "") != "completed":
        raise ValueError("final evidence requires a completed active-run snapshot")
    completed_at = required_text(run, "completed_at_utc")
    inspection = as_dict(memory.get("final_inspection"))
    diagnostics = as_dict(memory.get("final_placement_diagnostics"))
    require_entity_run_id(inspection, run, "final inspection")
    require_entity_run_id(diagnostics, run, "final placement diagnostics")
    source_image = Path(required_text(inspection, "source_image_path"))
    if not source_image.is_absolute():
        source_image = Path.cwd() / source_image
    if not source_image.is_file():
        raise FileNotFoundError(f"accepted final inspection image was not found at {source_image}")
    source_image_sha256 = sha256_file(source_image)
    if source_image_sha256 != required_text(inspection, "source_image_sha256"):
        raise ValueError("accepted final inspection image hash changed before evidence save")

    evidence_root = default_evidence_root(params)
    run_root = evidence_root / safe_path_component(run_id)
    final_folder = run_root / "final_placement"
    final_folder.parent.mkdir(parents=True, exist_ok=True)
    if final_folder.exists():
        metadata, response = load_existing_final_placement_evidence(
            final_folder,
            run_id=run_id,
            source_image_sha256=source_image_sha256,
        )
        update_final_evidence_manifest(run_root, final_evidence_manifest_entry(metadata, final_folder))
        return response

    staging = Path(tempfile.mkdtemp(prefix=".final_placement.", dir=str(final_folder.parent)))
    try:
        image_path = staging / "final_image.bmp"
        record_path = staging / "final_placement.json"
        checkpoint_path = staging / "checkpoint.json"
        copy_file_atomic(source_image, image_path)
        saved_image_sha256 = sha256_file(image_path)
        if saved_image_sha256 != source_image_sha256:
            raise ValueError("saved final image hash does not match its accepted source")
        checkpoint = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_completed_run_checkpoint",
            "run_id": run_id,
            "completed": True,
            "completed_at_utc": completed_at,
            "source_image_sha256": source_image_sha256,
            "final_transition_ids": list(FINAL_PLACEMENT_TRANSITION_ORDER),
            "final_transitions": deepcopy_json(final_transitions),
            "memory_snapshot": deepcopy_json(memory),
        }
        write_json_atomic(checkpoint_path, checkpoint)
        checkpoint_sha256 = sha256_file(checkpoint_path)
        final_image_path = final_folder / image_path.name
        final_record_path = final_folder / record_path.name
        final_checkpoint_path = final_folder / checkpoint_path.name
        metadata = {
            "schema_version": SCHEMA_VERSION,
            "record_type": "cleanroom_run_final_placement",
            "operational_use": True,
            "run_id": run_id,
            "recorded_at_utc": inspection.get("reviewed_at_utc"),
            "completed_at_utc": completed_at,
            "source_image_path": machine_path_text(source_image),
            "source_image_sha256": source_image_sha256,
            "saved_final_image_path": machine_path_text(final_image_path),
            "saved_final_image_sha256": saved_image_sha256,
            "saved_final_record_path": machine_path_text(final_record_path),
            "checkpoint_path": machine_path_text(final_checkpoint_path),
            "checkpoint_sha256": checkpoint_sha256,
            "machine_positions_at_final_image_um": deepcopy_json(inspection.get("machine_positions_um")),
            "machine_positions_um": deepcopy_json(completion_positions),
            "camera_pose_um": deepcopy_json(inspection.get("camera_pose_um")),
            "final_inspection_settings": deepcopy_json(
                diagnostics.get("final_inspection_settings")
            ),
            "final_transition_order": list(FINAL_PLACEMENT_TRANSITION_ORDER),
            "final_transition_ids": list(FINAL_PLACEMENT_TRANSITION_ORDER),
            "final_transitions": deepcopy_json(final_transitions),
            "final_diagnostics": deepcopy_json(diagnostics),
            "active_run": deepcopy_json(run),
        }
        write_json_atomic(record_path, metadata)
        publish_directory_atomic(staging, final_folder)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    update_final_evidence_manifest(run_root, final_evidence_manifest_entry(metadata, final_folder))
    return {
        "record_folder": machine_path_text(final_folder),
        "saved_final_image_path": machine_path_text(final_folder / "final_image.bmp"),
        "saved_final_record_path": machine_path_text(final_folder / "final_placement.json"),
        "saved_checkpoint_path": machine_path_text(final_folder / "checkpoint.json"),
        "source_image_sha256": source_image_sha256,
        "saved_final_image_sha256": saved_image_sha256,
        "checkpoint_sha256": checkpoint_sha256,
        "completed_at_utc": completed_at,
        "final_transition_ids": list(FINAL_PLACEMENT_TRANSITION_ORDER),
        "warnings": [],
        "reused_existing_evidence": False,
    }


def _evidence_member_path(run_root: Path, value: Any, fallback: Path) -> Path:
    text = str(value or "").strip()
    path = Path(text) if text else fallback
    if not path.is_absolute():
        path = run_root / path
    if not path.exists() and fallback.exists():
        path = fallback
    return path


def load_compatible_run_evidence(run_directory: str) -> JsonDict:
    """Validate one schema-3 evidence run without mutating workflow state."""

    run_root = Path(run_directory)
    manifest_path = run_root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"run manifest was not found at {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("run manifest must be a JSON object")
    if exact_integer(manifest.get("schema_version"), "run manifest schema_version") != SCHEMA_VERSION:
        raise ValueError(
            f"run evidence schema {manifest.get('schema_version')} is incompatible with "
            f"schema {SCHEMA_VERSION}; no converter is supported"
        )
    if str(manifest.get("record_type") or "") != "cleanroom_run_evidence_manifest":
        raise ValueError("run manifest has the wrong record_type")
    run_id = required_text(manifest, "run_id")
    latest = as_dict(manifest.get("latest_by_capture"))
    captures: JsonDict = {}
    for capture_id, entry_raw in latest.items():
        if capture_id not in CAPTURE_SPECS:
            raise ValueError(f"run contains unknown capture {capture_id}")
        entry = as_dict(entry_raw)
        expected_contract = capture_contract_payload(capture_id)
        if as_dict(entry.get("capture_contract")) != expected_contract:
            raise ValueError(f"capture {capture_id} has an incompatible capture contract")
        revision = int(entry.get("revision") or 0)
        if revision <= 0:
            raise ValueError(f"capture {capture_id} has an invalid revision")
        raw_path = _evidence_member_path(
            run_root,
            entry.get("raw_image"),
            run_root / "captures" / capture_id / f"revision_{revision:03d}" / "raw_image.bmp",
        )
        review_path = _evidence_member_path(
            run_root,
            entry.get("review"),
            raw_path.with_name("review.json"),
        )
        if not raw_path.is_file() or not review_path.is_file():
            raise FileNotFoundError(f"capture {capture_id} evidence is incomplete")
        review = json.loads(review_path.read_text(encoding="utf-8"))
        if not isinstance(review, dict):
            raise ValueError(f"capture {capture_id} review must be a JSON object")
        if (
            exact_integer(review.get("schema_version"), "review schema_version") != SCHEMA_VERSION
            or str(review.get("record_type") or "") != "cleanroom_accepted_capture_evidence"
            or review.get("operational_use") is not True
            or str(review.get("run_id") or "") != run_id
            or str(review.get("capture_id") or "") != capture_id
            or int(review.get("revision") or 0) != revision
            or as_dict(review.get("capture_contract")) != expected_contract
        ):
            raise ValueError(f"capture {capture_id} review identity/contract is incompatible")
        raw_hash = sha256_file(raw_path)
        if raw_hash != required_text(review, "saved_raw_image_sha256"):
            raise ValueError(f"capture {capture_id} raw-image SHA-256 mismatch")
        checkpoint_path = _evidence_member_path(
            run_root,
            entry.get("checkpoint") or review.get("checkpoint_path"),
            review_path.with_name("checkpoint.json"),
        )
        checkpoint: JsonDict = {}
        if checkpoint_path.is_file():
            expected_checkpoint_hash = str(
                entry.get("checkpoint_sha256") or review.get("checkpoint_sha256") or ""
            )
            if not expected_checkpoint_hash or sha256_file(checkpoint_path) != expected_checkpoint_hash:
                raise ValueError(f"capture {capture_id} checkpoint SHA-256 mismatch")
            loaded_checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            if not isinstance(loaded_checkpoint, dict):
                raise ValueError(f"capture {capture_id} checkpoint must be a JSON object")
            checkpoint = loaded_checkpoint
            if (
                exact_integer(checkpoint.get("schema_version"), "checkpoint schema_version") != SCHEMA_VERSION
                or str(checkpoint.get("record_type") or "")
                != "cleanroom_completed_capture_checkpoint"
                or checkpoint.get("completed") is not True
                or str(checkpoint.get("run_id") or "") != run_id
                or str(checkpoint.get("capture_id") or "") != capture_id
                or int(checkpoint.get("revision") or 0) != revision
                or str(checkpoint.get("source_image_sha256") or "") != raw_hash
            ):
                raise ValueError(f"capture {capture_id} checkpoint identity is invalid")
        captures[capture_id] = {
            "capture_id": capture_id,
            "revision": revision,
            "target": expected_contract["target"],
            "view": expected_contract["view"],
            "raw_image_path": machine_path_text(raw_path),
            "raw_image_sha256": raw_hash,
            "review_path": machine_path_text(review_path),
            "checkpoint_path": machine_path_text(checkpoint_path) if checkpoint else "",
            "checkpoint_sha256": str(entry.get("checkpoint_sha256") or ""),
            "review": review,
            "checkpoint": checkpoint,
        }
    if not captures:
        raise ValueError("run contains no compatible accepted captures")
    return {
        "run_id": run_id,
        "run_directory": machine_path_text(run_root),
        "manifest_path": machine_path_text(manifest_path),
        "manifest": manifest,
        "captures": captures,
    }


def invalidate_downstream_for_capture(memory: JsonDict, capture_id: str) -> None:
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    target = str(spec.get("target") or "")
    order = CAPTURE_ORDER_BY_TARGET.get(target, [])
    if capture_id not in order:
        return
    current_and_downstream_captures = set(order[order.index(capture_id) :])
    downstream_captures = set(order[order.index(capture_id) + 1 :])
    for downstream in downstream_captures:
        as_dict(memory.get("capture_records")).pop(downstream, None)
    camera_plans = as_dict(memory.get("camera_centering_plans"))
    for destination_capture_id, plan in list(camera_plans.items()):
        source_capture_ids = {
            str(item)
            for item in (
                as_dict(plan).get("source_capture_ids")
                or [as_dict(plan).get("source_capture_id")]
            )
            if item
        }
        if not source_capture_ids.isdisjoint(current_and_downstream_captures):
            camera_plans.pop(destination_capture_id, None)
    transitions = as_dict(memory.get("transitions"))
    for transition_id, transition_spec in TRANSITION_SPECS.items():
        if transition_spec.get("target") == target and any(
            source in current_and_downstream_captures
            for source in source_capture_ids_for_transition(transition_spec)
        ):
            transitions.pop(transition_id, None)
    # Remove only anchor candidates that depend on the re-recorded capture or
    # on a downstream capture being purged.  If a fine/refined candidate is
    # removed, the still-valid coarse candidate becomes active again.
    invalidate_anchor_candidates(
        as_dict(memory.get("y_position_tracking")),
        target,
        current_and_downstream_captures,
        Y_ANCHOR_PRECISION_ORDER,
        axis_group="y",
    )
    invalidate_anchor_candidates(
        as_dict(memory.get("xz_position_tracking")),
        target,
        current_and_downstream_captures,
        XZ_ANCHOR_PRECISION_ORDER,
        axis_group="xz",
    )
    workflow_status = as_dict(memory.get("workflow_status"))
    workflow_status.pop(target, None)


def anchor_source_capture_ids(anchor: JsonDict) -> set[str]:
    return {
        str(anchor.get(key) or "")
        for key in (
            "source_capture_id",
            "source_rectangle_capture_id",
            "source_reference_capture_id",
            "source_ball_capture_id",
            "source_side_capture_id",
        )
        if anchor.get(key)
    }


def inferred_anchor_precision(anchor: JsonDict, *, axis_group: str) -> str:
    precision = str(anchor.get("precision") or anchor.get("active_precision") or "")
    if precision:
        return precision
    if axis_group == "xz" and (anchor.get("source_reference_capture_id") or anchor.get("source_ball_capture_id")):
        return "fine"
    source_capture_id = str(anchor.get("source_capture_id") or "")
    if source_capture_id in (
        set(COARSE_XZ_ANCHOR_SOURCE_CAPTURE.values())
        | set(COARSE_Y_ANCHOR_SOURCE_CAPTURE.values())
    ):
        return "coarse"
    return "refined" if axis_group == "y" else "coarse"


def anchor_candidates(entry: JsonDict, precision_order: tuple[str, ...], *, axis_group: str) -> JsonDict:
    candidates = {
        str(precision): deepcopy_json(as_dict(anchor))
        for precision, anchor in as_dict(entry.get("anchors")).items()
        if str(precision) in precision_order and as_dict(anchor)
    }
    return candidates


def promote_anchor_candidates(
    tracking: JsonDict,
    target: str,
    candidates: JsonDict,
    precision_order: tuple[str, ...],
) -> None:
    available = [precision for precision in precision_order if as_dict(candidates.get(precision))]
    if not available:
        tracking.pop(target, None)
        return
    active_precision = available[-1]
    active = deepcopy_json(as_dict(candidates[active_precision]))
    active["precision"] = active_precision
    active["active_precision"] = active_precision
    active["available_precisions"] = available
    active["anchors"] = {precision: deepcopy_json(as_dict(candidates[precision])) for precision in available}
    tracking[target] = active


def set_anchor_candidate(
    tracking: JsonDict,
    target: str,
    precision: str,
    anchor: JsonDict,
    precision_order: tuple[str, ...],
    *,
    axis_group: str,
) -> None:
    if precision not in precision_order:
        raise ValueError(f"unsupported {axis_group} anchor precision {precision}")
    candidates = anchor_candidates(as_dict(tracking.get(target)), precision_order, axis_group=axis_group)
    candidate = deepcopy_json(anchor)
    candidate["precision"] = precision
    candidates[precision] = candidate
    promote_anchor_candidates(tracking, target, candidates, precision_order)


def invalidate_anchor_candidates(
    tracking: JsonDict,
    target: str,
    invalidated_capture_ids: set[str],
    precision_order: tuple[str, ...],
    *,
    axis_group: str,
) -> None:
    entry = as_dict(tracking.get(target))
    if not entry:
        return
    candidates = anchor_candidates(entry, precision_order, axis_group=axis_group)
    retained = {
        precision: anchor
        for precision, anchor in candidates.items()
        if anchor_source_capture_ids(as_dict(anchor)).isdisjoint(invalidated_capture_ids)
    }
    promote_anchor_candidates(tracking, target, retained, precision_order)


def make_y_anchor(memory: JsonDict, record: JsonDict, *, precision: str) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    rectangle_record = paired_record(memory, capture_id)
    session = combine_review_sessions(
        as_dict(rectangle_record.get("session")), as_dict(record.get("session"))
    )
    machine_positions = as_dict(record.get("machine_positions_um"))
    side = side_center_y_down_um(session, f"{target}_side_ball")
    scale_snapshot = measurement_scale_from_session(session)
    measured_machine_y_um = axis_value(machine_positions, tower, "machine_y_um")
    measured_side_y_down_um = finite_float(side["side_y_down_um"], "side_y_down_um")
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": precision,
        "coordinate_frame": "side_y_down_from_lasing_short_edge",
        "side_y_convention": SIDE_Y_CONVENTION,
        "source_capture_id": capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "source_rectangle_capture_id": rectangle_record.get("capture_id"),
        "source_rectangle_capture_revision": int(rectangle_record.get("revision") or 0),
        "source_image_sha256_by_capture": {
            str(rectangle_record.get("capture_id")): rectangle_record.get("source_image_sha256"),
            capture_id: record.get("source_image_sha256"),
        },
        "source_machine_y_um": measured_machine_y_um,
        "source_side_y_down_um": measured_side_y_down_um,
        # machine_y_um increases upward while side_y_down_um increases toward
        # the floor, so the machine coordinate at side_y_down=0 is their sum.
        "zero_machine_y_um": measured_machine_y_um + measured_side_y_down_um,
        "measurement_scale": deepcopy_json(scale_snapshot),
        "recorded_at_utc": utc_now_text(),
    }


def make_coarse_xz_anchor(memory: JsonDict, record: JsonDict) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    machine_positions = as_dict(record.get("machine_positions_um"))
    rectangle_record = paired_record(memory, capture_id)
    measurement = top_ball_relative_to_laser_same_capture(
        combine_review_sessions(
            as_dict(rectangle_record.get("session")), as_dict(record.get("session"))
        ),
        f"{target}_gross_ball",
    )
    measured_machine_x_um = axis_value(machine_positions, tower, "machine_x_um")
    measured_machine_z_um = axis_value(machine_positions, tower, "machine_z_um")
    top_frame = as_dict(measurement["top_line_frame"])
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": "coarse",
        "coordinate_frame": "top_laser_short_edge_machine_x_zero_and_run_scale_midheight",
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "source_capture_id": capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "source_rectangle_capture_id": rectangle_record.get("capture_id"),
        "source_rectangle_capture_revision": int(rectangle_record.get("revision") or 0),
        "source_image_sha256_by_capture": {
            str(rectangle_record.get("capture_id")): rectangle_record.get("source_image_sha256"),
            capture_id: record.get("source_image_sha256"),
        },
        "source_machine_x_um": measured_machine_x_um,
        "source_machine_z_um": measured_machine_z_um,
        "source_relative_x_um": finite_float(measurement["measured_machine_x_um"], "coarse measured x"),
        "source_relative_z_um": finite_float(measurement["measured_machine_z_um"], "coarse measured z"),
        "zero_machine_x_um": measured_machine_x_um - finite_float(measurement["measured_machine_x_um"], "coarse measured x"),
        "zero_machine_z_um": measured_machine_z_um - finite_float(measurement["measured_machine_z_um"], "coarse measured z"),
        "measurement_scale": deepcopy_json(
            measurement_scale_from_session(
                combine_review_sessions(
                    as_dict(rectangle_record.get("session")),
                    as_dict(record.get("session")),
                )
            )
        ),
        "top_scale_provenance": {
            "physical_reference_um": top_frame["physical_reference_um"],
            "pixel_length": top_frame["reference_span_px"],
            "measurement_scale_sha256": top_frame["measurement_scale_sha256"],
            "um_per_pixel": top_frame["um_per_pixel"],
        },
        "recorded_at_utc": utc_now_text(),
    }


def make_fine_xz_anchor(memory: JsonDict, record: JsonDict) -> JsonDict:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER[target]
    capture_id = str(record.get("capture_id") or "")
    reference_capture_id = XZ_ANCHOR_REFERENCE_CAPTURE[target]
    reference_record = recorded_capture(memory, reference_capture_id)
    machine_positions = as_dict(record.get("machine_positions_um"))
    measurement = top_ball_measurement(
        memory,
        reference_capture_id=reference_capture_id,
        ball_capture_id=capture_id,
        target=target,
    )
    measured_machine_x_um = axis_value(machine_positions, tower, "machine_x_um")
    measured_machine_z_um = axis_value(machine_positions, tower, "machine_z_um")
    relative_x_um = finite_float(measurement["measured_machine_x_um"], "fine measured x")
    relative_z_um = finite_float(measurement["measured_machine_z_um"], "fine measured z")
    return {
        "run_id": required_text(record, "run_id"),
        "target": target,
        "precision": "fine",
        "coordinate_frame": "fine_top_laser_short_edge_machine_x_zero_and_run_scale_midheight_machine_xz",
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "fine_xz_anchor_convention": FINE_XZ_ANCHOR_CONVENTION,
        "source_reference_capture_id": reference_capture_id,
        "source_reference_capture_revision": int(reference_record.get("revision") or 0),
        "source_ball_capture_id": capture_id,
        "source_ball_capture_revision": int(record.get("revision") or 0),
        "source_machine_x_um": measured_machine_x_um,
        "source_machine_z_um": measured_machine_z_um,
        "source_relative_x_um": relative_x_um,
        "source_relative_z_um": relative_z_um,
        "zero_machine_x_um": measured_machine_x_um - relative_x_um,
        "zero_machine_z_um": measured_machine_z_um - relative_z_um,
        "top_scale_provenance": {
            "source_capture_id": reference_capture_id,
            "source_revision": int(reference_record.get("revision") or 0),
            "source_roles": list(FINE_TOP_VIEW_LINE_ROLES),
            "physical_reference_um": as_dict(measurement["top_line_frame"])["physical_reference_um"],
            "pixel_length": as_dict(measurement["top_line_frame"])["reference_span_px"],
            "measurement_scale_sha256": as_dict(measurement["top_line_frame"])["measurement_scale_sha256"],
            "signed_axis": "laser_short_edge_intersections_define_machine_x_zero_and_bottom_to_top_machine_z",
            "um_per_pixel": as_dict(measurement["top_line_frame"])["um_per_pixel"],
        },
        "measurement_scale": deepcopy_json(measurement_scale_from_session(reference_record["session"])),
        "ball_center_policy": "top-view position only; the reviewed run-scale rectangle span supplies the fine X/Z scale",
        "recorded_at_utc": utc_now_text(),
    }


def update_position_anchors_after_capture(memory: JsonDict, capture_id: str, record: JsonDict) -> None:
    target = str(record.get("target") or "")
    tower = TARGET_TOWER.get(target)
    if not tower:
        return
    y_tracking = as_dict(memory.setdefault("y_position_tracking", {}))
    xz_tracking = as_dict(memory.setdefault("xz_position_tracking", {}))

    if COARSE_Y_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        set_anchor_candidate(
            y_tracking,
            target,
            "coarse",
            make_y_anchor(memory, record, precision="coarse"),
            Y_ANCHOR_PRECISION_ORDER,
            axis_group="y",
        )

    if COARSE_XZ_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        set_anchor_candidate(
            xz_tracking,
            target,
            "coarse",
            make_coarse_xz_anchor(memory, record),
            XZ_ANCHOR_PRECISION_ORDER,
            axis_group="xz",
        )

    if Y_ANCHOR_SOURCE_CAPTURE.get(target) == capture_id:
        set_anchor_candidate(
            y_tracking,
            target,
            "refined",
            make_y_anchor(memory, record, precision="refined"),
            Y_ANCHOR_PRECISION_ORDER,
            axis_group="y",
        )

    if XZ_ANCHOR_BALL_CAPTURE.get(target) == capture_id:
        reference_capture_id = XZ_ANCHOR_REFERENCE_CAPTURE[target]
        if as_dict(as_dict(memory.get("capture_records")).get(reference_capture_id)):
            set_anchor_candidate(
                xz_tracking,
                target,
                "fine",
                make_fine_xz_anchor(memory, record),
                XZ_ANCHOR_PRECISION_ORDER,
                axis_group="xz",
            )


def y_position_anchor(memory: JsonDict, target: str, *, required_precision: str | None = None) -> JsonDict:
    run = require_active_run(memory)
    anchor = as_dict(as_dict(memory.get("y_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded Y anchor; capture {COARSE_Y_ANCHOR_SOURCE_CAPTURE.get(target)} first"
        )
    precision = inferred_anchor_precision(anchor, axis_group="y")
    if required_precision and precision != required_precision:
        raise ValueError(f"{target} requires a {required_precision} Y anchor; active precision is {precision}")
    require_entity_run_id(anchor, run, f"{target} Y anchor")
    if str(anchor.get("side_y_convention") or "") != SIDE_Y_CONVENTION:
        raise ValueError(
            f"{target} Y anchor uses an incompatible side-Y convention; "
            "start a fresh run and repeat its side capture"
        )
    return anchor


def current_tracked_side_y_down_um(
    memory: JsonDict,
    target: str,
    current_positions: JsonDict,
    *,
    required_precision: str | None = None,
) -> float:
    anchor = y_position_anchor(memory, target, required_precision=required_precision)
    tower = TARGET_TOWER[target]
    current_raw_y = axis_value(current_positions, tower, "machine_y_um")
    zero_machine_y_um = finite_float(anchor["zero_machine_y_um"], f"{target}.y_anchor.zero_machine_y_um")
    # Inverse of the write-side sum: side_y_down_um = zero - current, since
    # machine_y_um increases upward and side_y_down_um increases downward.
    return zero_machine_y_um - current_raw_y


def xz_position_anchor(memory: JsonDict, target: str, *, required_precision: str | None = None) -> JsonDict:
    run = require_active_run(memory)
    anchor = as_dict(as_dict(memory.get("xz_position_tracking")).get(target))
    if not anchor:
        raise ValueError(
            f"{target} has no recorded X/Z anchor; capture {COARSE_XZ_ANCHOR_SOURCE_CAPTURE.get(target)} first"
        )
    precision = inferred_anchor_precision(anchor, axis_group="xz")
    if required_precision and precision != required_precision:
        raise ValueError(f"{target} requires a {required_precision} X/Z anchor; active precision is {precision}")
    require_entity_run_id(anchor, run, f"{target} X/Z anchor")
    if str(anchor.get("top_x_coordinate_convention") or "") != TOP_X_COORDINATE_CONVENTION:
        raise ValueError(
            f"{target} X/Z anchor uses an incompatible top-view Machine-X convention; "
            "start a fresh run and repeat its top capture"
        )
    if precision == "fine" and str(anchor.get("fine_xz_anchor_convention") or "") != FINE_XZ_ANCHOR_CONVENTION:
        raise ValueError(
            f"{target} fine X/Z anchor uses an incompatible fine top-view X/Z convention; "
            "start a fresh run and repeat its fine-top rectangle and ball captures"
        )
    return anchor


def current_tracked_xz_um(
    memory: JsonDict,
    target: str,
    current_positions: JsonDict,
    *,
    required_precision: str | None = None,
) -> tuple[float, float]:
    anchor = xz_position_anchor(memory, target, required_precision=required_precision)
    tower = TARGET_TOWER[target]
    current_raw_x = axis_value(current_positions, tower, "machine_x_um")
    current_raw_z = axis_value(current_positions, tower, "machine_z_um")
    zero_machine_x_um = finite_float(anchor["zero_machine_x_um"], f"{target}.xz_anchor.zero_machine_x_um")
    zero_machine_z_um = finite_float(anchor["zero_machine_z_um"], f"{target}.xz_anchor.zero_machine_z_um")
    return current_raw_x - zero_machine_x_um, current_raw_z - zero_machine_z_um


def recorded_capture(memory: JsonDict, capture_id: str) -> JsonDict:
    run = require_active_run(memory)
    record = as_dict(as_dict(memory.get("capture_records")).get(capture_id))
    if record:
        require_entity_run_id(record, run, f"capture {capture_id}")
        return record
    raise ValueError(f"reviewed capture {capture_id} is required")


def selected_items(session: JsonDict) -> list[JsonDict]:
    result: list[JsonDict] = []
    selected = as_dict(session.get("selected_recognition"))
    for key, value in selected.items():
        if isinstance(value, dict):
            item = deepcopy_json(value)
            item.setdefault("feature_role", key)
            result.append(item)
        elif isinstance(value, list):
            for raw in value:
                item = as_dict(raw)
                if item:
                    result.append(item)
    for raw in session.get("items") or []:
        item = as_dict(raw)
        if item:
            result.append(item)
    return result


def item_for_role(session: JsonDict, role: str) -> JsonDict:
    matches = [
        item
        for item in selected_items(session)
        if str(item.get("feature_role") or item.get("role") or "").strip() == role
    ]
    if len(matches) != 1:
        raise ValueError(f"review session must contain exactly one confirmed {role}; found {len(matches)}")
    return matches[0]


def circle_for_role(session: JsonDict, role: str) -> Circle:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "circle":
        raise ValueError(f"{role} must be a circle")
    shape = as_dict(item.get("shape"))
    return Circle(
        x=finite_float(shape.get("x"), f"{role}.shape.x"),
        y=finite_float(shape.get("y"), f"{role}.shape.y"),
        radius=positive_float(shape.get("radius"), f"{role}.shape.radius"),
    )


def line_for_role(session: JsonDict, role: str) -> Line:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "line":
        raise ValueError(f"{role} must be a line")
    shape = as_dict(item.get("shape"))
    return Line(
        x1=finite_float(shape.get("x1"), f"{role}.shape.x1"),
        y1=finite_float(shape.get("y1"), f"{role}.shape.y1"),
        x2=finite_float(shape.get("x2"), f"{role}.shape.x2"),
        y2=finite_float(shape.get("y2"), f"{role}.shape.y2"),
    )


def rectangle_for_role(session: JsonDict, role: str) -> Rectangle:
    item = item_for_role(session, role)
    if str(item.get("shape_kind") or "") != "rectangle":
        raise ValueError(f"{role} must be a rectangle")
    shape = as_dict(item.get("shape"))
    corners_raw = shape.get("corners")
    if isinstance(corners_raw, list) and len(corners_raw) >= 4:
        corners = tuple(
            (finite_float(as_dict(c).get("x"), f"{role}.corner.x"), finite_float(as_dict(c).get("y"), f"{role}.corner.y"))
            for c in corners_raw[:4]
        )
    else:
        x1 = finite_float(shape.get("x1"), f"{role}.shape.x1")
        y1 = finite_float(shape.get("y1"), f"{role}.shape.y1")
        x2 = finite_float(shape.get("x2"), f"{role}.shape.x2")
        y2 = finite_float(shape.get("y2"), f"{role}.shape.y2")
        corners = ((x1, y1), (x2, y1), (x2, y2), (x1, y2))
    return Rectangle(corners=corners)


def line_intersection(first: Line, second: Line, *, label: str) -> JsonDict:
    ax, ay = first.x2 - first.x1, first.y2 - first.y1
    bx, by = second.x2 - second.x1, second.y2 - second.y1
    denominator = ax * by - ay * bx
    scale = max(math.hypot(ax, ay) * math.hypot(bx, by), 1.0)
    if abs(denominator) <= 1e-6 * scale:
        raise ValueError(f"{label} lines are parallel or nearly parallel")
    dx, dy = second.x1 - first.x1, second.y1 - first.y1
    first_t = (dx * by - dy * bx) / denominator
    second_t = (dx * ay - dy * ax) / denominator
    point = {"x": first.x1 + first_t * ax, "y": first.y1 + first_t * ay}
    if not all(math.isfinite(float(value)) for value in point.values()):
        raise ValueError(f"{label} intersection is non-finite")
    return {"point": point, "first_t": first_t, "second_t": second_t}


def _line_far_endpoint(line: Line, point: JsonDict) -> tuple[float, float]:
    p = (finite_float(point.get("x"), "point.x"), finite_float(point.get("y"), "point.y"))
    endpoints = ((line.x1, line.y1), (line.x2, line.y2))
    return max(endpoints, key=lambda value: math.hypot(value[0] - p[0], value[1] - p[1]))


def top_reference_intersections(session: JsonDict, reference_role: str) -> JsonDict:
    """Return named rectangle/reference intersections without using endpoint order."""

    top = line_for_role(session, "laser_top_long_edge_topview")
    bottom = line_for_role(session, "laser_bottom_long_edge_topview")
    reference = line_for_role(session, reference_role)
    top_hit = line_intersection(reference, top, label=f"top/{reference_role}")
    bottom_hit = line_intersection(reference, bottom, label=f"bottom/{reference_role}")
    p_top = as_dict(top_hit["point"])
    p_bottom = as_dict(bottom_hit["point"])
    return {
        "top_line": top,
        "bottom_line": bottom,
        "P_top_px": deepcopy_json(p_top),
        "P_bottom_px": deepcopy_json(p_bottom),
        "midpoint_px": {
            "x": 0.5 * (float(p_top["x"]) + float(p_bottom["x"])),
            "y": 0.5 * (float(p_top["y"]) + float(p_bottom["y"])),
        },
    }


def top_line_frame(session: JsonDict) -> JsonDict:
    """Build the top-view Machine X/Z frame from three reviewed lines.

    Fine/zoomed captures use the actual laser short edge as Machine X zero.
    Coarse/non-zoomed captures use the separately named trench-left (laser)
    line. Its intersections with the labeled top and bottom long edges are
    separated by the run's top scale reference. Positive Machine Z is the
    named bottom-to-top direction. Positive Machine X is its clockwise
    image-plane normal, which is the verified +Align_X/image-right direction.
    Hough line endpoints are deliberately treated as undirected and cannot
    select a sign.
    """

    roles = confirmed_roles(session)
    if "laser_short_edge_topview" in roles:
        reference_role = "laser_short_edge_topview"
        reference_label = "laser short edge"
    elif "trench_left_laser_topview" in roles:
        reference_role = "trench_left_laser_topview"
        reference_label = "trench left (laser)"
    else:
        raise ValueError(
            "top-view frame requires either the fine laser-short-edge role or "
            "the coarse trench-left (laser) role"
        )
    intersections = top_reference_intersections(session, reference_role)
    top = intersections["top_line"]
    bottom = intersections["bottom_line"]
    p_top = as_dict(intersections["P_top_px"])
    p_bottom = as_dict(intersections["P_bottom_px"])

    z_dx = finite_float(p_top.get("x"), "P_top.x") - finite_float(p_bottom.get("x"), "P_bottom.x")
    z_dy = finite_float(p_top.get("y"), "P_top.y") - finite_float(p_bottom.get("y"), "P_bottom.y")
    span_px = math.hypot(z_dx, z_dy)
    physical_reference_um = measurement_scale_reference_um(
        session,
        TOP_VIEW_SCALE_REFERENCE_KEY,
    )
    if span_px < MIN_SIDE_CALIBRATION_LENGTH_PX:
        raise ValueError("top/bottom intersections do not define a usable top scale reference span")
    z_unit = (z_dx / span_px, z_dy / span_px)

    # In image coordinates (+x right, +y down), the clockwise normal of an
    # upward +Z vector is the verified positive Machine-X direction. The two
    # reviewed long edges validate that named frame, but their arbitrary
    # endpoint ordering never participates in its sign.
    x_unit = (-z_unit[1], z_unit[0])
    long_axis_alignments: list[float] = []
    for label_name, line_value in (("top", top), ("bottom", bottom)):
        dx = line_value.x2 - line_value.x1
        dy = line_value.y2 - line_value.y1
        length = math.hypot(dx, dy)
        if length < MIN_SIDE_CALIBRATION_LENGTH_PX:
            raise ValueError(f"{label_name} top-view long edge is too short")
        alignment = abs((dx / length) * x_unit[0] + (dy / length) * x_unit[1])
        if alignment < 0.8:
            raise ValueError(
                f"{label_name} top-view long edge is not aligned with canonical Machine X"
            )
        long_axis_alignments.append(alignment)

    origin = deepcopy_json(intersections["midpoint_px"])
    scale = physical_reference_um / span_px
    scale_snapshot = measurement_scale_from_session(session)
    return {
        "origin_px": origin,
        "center_px": deepcopy_json(origin),
        "P_top_px": deepcopy_json(p_top),
        "P_bottom_px": deepcopy_json(p_bottom),
        "machine_x_axis_image_unit": {"x": x_unit[0], "y": x_unit[1]},
        "machine_z_axis_image_unit": {"x": z_unit[0], "y": z_unit[1]},
        "reference_span_px": span_px,
        "short_edge_length_px": span_px,
        "um_per_pixel": scale,
        "physical_reference_um": physical_reference_um,
        "measurement_scale_sha256": scale_snapshot["sha256"],
        "reference_role": reference_role,
        "reference_label": reference_label,
        "reference_x_um": 0.0,
        "laser_short_edge_x_um": 0.0 if reference_role == "laser_short_edge_topview" else None,
        "trench_left_x_um": 0.0 if reference_role == "trench_left_laser_topview" else None,
        "top_edge_z_um": physical_reference_um / 2.0,
        "bottom_edge_z_um": -physical_reference_um / 2.0,
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "long_edge_axis_alignment": {
            "top": long_axis_alignments[0],
            "bottom": long_axis_alignments[1],
        },
        "endpoint_order_invariant": True,
        "source_roles": [*TOP_VIEW_LONG_EDGE_ROLES, reference_role],
        "coordinate_rule": (
            f"Machine X zero is the reviewed {reference_label} - TOP view line; positive Z is "
            "P_bottom to P_top; positive X is the clockwise image-plane normal of positive Z "
            "and matches increasing Align_X. Detected line endpoint order has no sign meaning."
        ),
    }


def side_geometry(session: JsonDict, ball_role: str = "") -> JsonDict:
    """Resolve active side geometry and parse legacy overhang evidence if present."""

    lasing = line_for_role(session, "laser_lasing_edge_sideview")
    air = line_for_role(session, "laser_air_edge_sideview")
    short = line_for_role(session, "laser_short_edge_sideview")
    lasing_hit = line_intersection(short, lasing, label="lasing/short")
    air_hit = line_intersection(short, air, label="air/short")
    p_lasing = as_dict(lasing_hit["point"])
    p_air = as_dict(air_hit["point"])
    if finite_float(p_lasing.get("y"), "P_lasing.y") >= finite_float(p_air.get("y"), "P_air.y"):
        raise ValueError("lasing edge must be above the air edge in image pixels")

    # The unsigned run calibration distance is between P_lasing_short and
    # P_air_short. Its signed coordinate axis must retain the verified machine
    # mapping P_air_short -> P_lasing_short; endpoint naming does not redefine
    # that shared side-Y sign.
    height_dx = finite_float(p_lasing["x"], "P_lasing.x") - finite_float(p_air["x"], "P_air.x")
    height_dy = finite_float(p_lasing["y"], "P_lasing.y") - finite_float(p_air["y"], "P_air.y")
    height_px = math.hypot(height_dx, height_dy)
    physical_reference_um = measurement_scale_reference_um(
        session,
        SIDE_VIEW_SCALE_REFERENCE_KEY,
    )
    if height_px < MIN_SIDE_CALIBRATION_LENGTH_PX:
        raise ValueError("the labeled side scale reference segment is too short")
    height_scale = physical_reference_um / height_px
    scale_snapshot = measurement_scale_from_session(session)
    down_unit = {"x": height_dx / height_px, "y": height_dy / height_px}

    lasing_far = _line_far_endpoint(lasing, p_lasing)
    air_far = _line_far_endpoint(air, p_air)
    rectangle_vectors = (
        (lasing_far[0] - float(p_lasing["x"]), lasing_far[1] - float(p_lasing["y"])),
        (air_far[0] - float(p_air["x"]), air_far[1] - float(p_air["y"])),
    )
    normalized = []
    for dx, dy in rectangle_vectors:
        length = math.hypot(dx, dy)
        if length < MIN_SIDE_CALIBRATION_LENGTH_PX:
            raise ValueError("a labeled side rectangle horizontal edge is too short")
        normalized.append((dx / length, dy / length))
    if normalized[0][0] * normalized[1][0] + normalized[0][1] * normalized[1][1] < 0.8:
        raise ValueError("lasing and air side-edge labels point in inconsistent directions")
    rectangle_inward = {
        "x": 0.5 * (normalized[0][0] + normalized[1][0]),
        "y": 0.5 * (normalized[0][1] + normalized[1][1]),
    }

    geometry: JsonDict = {
        "P_lasing_px": deepcopy_json(p_lasing),
        "P_air_px": deepcopy_json(p_air),
        "P_lasing_short_px": deepcopy_json(p_lasing),
        "P_air_short_px": deepcopy_json(p_air),
        "height_segment_px": height_px,
        "height_um": physical_reference_um,
        "height_um_per_pixel": height_scale,
        "um_per_pixel": height_scale,
        "side_y_down_image_unit": down_unit,
        "rectangle_inward_image_unit": rectangle_inward,
        "signed_um_per_pixel": height_scale * (1.0 if down_unit["y"] >= 0.0 else -1.0),
        "coordinate_rule": (
            "side_y_down zero is P_lasing_short; the run scale distance is P_lasing_short to "
            "P_air_short and supplies scale only; the verified signed side_y_down axis remains "
            "P_air_short to P_lasing_short and increasing Align_Y is physical up"
        ),
        "scale_provenance": {
            "source_capture_id": str(session.get("capture_id") or ""),
            "source_revision": int(session.get("revision") or 0),
            "source_roles": list(SIDE_VIEW_LINE_ROLES),
            "physical_reference_um": physical_reference_um,
            "measurement_scale_sha256": scale_snapshot["sha256"],
            "pixel_length": height_px,
            "signed_axis": SIDE_Y_CONVENTION,
            "um_per_pixel": height_scale,
        },
    }

    roles = {str(item.get("feature_role") or item.get("role") or "") for item in selected_items(session)}
    if "trench_left_edge_sideview" in roles:
        trench = line_for_role(session, "trench_left_edge_sideview")
        trench_hit = line_intersection(lasing, trench, label="lasing/trench-left")
        p_trench = as_dict(trench_hit["point"])
        # The entered overhang spans P(lasing intersect trench) to
        # P(lasing intersect short). Labels define the direction; do not infer
        # it from an air/trench intersection or raw image left/right ordering.
        overhang_dx = float(p_lasing["x"]) - float(p_trench["x"])
        overhang_dy = float(p_lasing["y"]) - float(p_trench["y"])
        overhang_px = math.hypot(overhang_dx, overhang_dy)
        if overhang_px < MIN_SIDE_CALIBRATION_LENGTH_PX:
            raise ValueError("the overhang calibration segment is too short")
        width = finite_float(session.get("image_width_px", 0.0), "image_width_px")
        height = finite_float(session.get("image_height_px", 0.0), "image_height_px")
        if width > 0.0 and height > 0.0:
            if overhang_px > 4.0 * math.hypot(width, height):
                raise ValueError("P_trench intersection is implausibly far from the reviewed image")
        overhang_um = positive_float(session.get("overhang_um", DEFAULT_OVERHANG_UM), "Overhang (um)")
        overhang_scale = overhang_um / overhang_px
        geometry.update(
            {
                "P_trench_px": deepcopy_json(p_trench),
                "P_lasing_trench_px": deepcopy_json(p_trench),
                "overhang_segment_px": overhang_px,
                "overhang_um": overhang_um,
                "overhang_um_per_pixel": overhang_scale,
                "overhang_image_unit": {
                    "x": overhang_dx / overhang_px,
                    "y": overhang_dy / overhang_px,
                },
                "overhang_scale_provenance": {
                    "source_capture_id": str(session.get("capture_id") or ""),
                    "source_revision": int(session.get("revision") or 0),
                    "source_roles": [
                        "laser_lasing_edge_sideview",
                        "laser_short_edge_sideview",
                        "trench_left_edge_sideview",
                    ],
                    "physical_reference_um": overhang_um,
                    "pixel_length": overhang_px,
                    "signed_axis": "P_lasing_trench_to_P_lasing_short_inspection_only",
                    "used_for_tower_motion": False,
                    "um_per_pixel": overhang_scale,
                },
            }
        )
    return geometry


def side_center_y_down_um(session: JsonDict, ball_role: str) -> JsonDict:
    """Measure the ball centre down from the lasing-edge/short-edge intersection.

    The zero is P_lasing_short. P_air_short remains the far end of the run's
    side calibration segment and supplies scale only; it is not an origin.
    """

    ball = circle_for_role(session, ball_role)
    geometry = side_geometry(session, ball_role)
    lasing = as_dict(geometry["P_lasing_px"])
    down = as_dict(geometry["side_y_down_image_unit"])
    projected_px = (
        (ball.x - float(lasing["x"])) * float(down["x"])
        + (ball.y - float(lasing["y"])) * float(down["y"])
    )
    y_um = projected_px * float(geometry["height_um_per_pixel"])
    return {
        "ball_center_y_px": ball.y,
        "side_y_down_um": y_um,
        "side_y_um": y_um,
        "um_per_pixel": geometry["um_per_pixel"],
        "signed_um_per_pixel": geometry["signed_um_per_pixel"],
        "origin_px": deepcopy_json(lasing),
        "origin_role": "P_lasing_short",
        "P_lasing_px": deepcopy_json(lasing),
        "P_air_px": deepcopy_json(geometry["P_air_px"]),
        "scale_provenance": deepcopy_json(geometry["scale_provenance"]),
    }


def rectangle_local_um_to_image_px(
    frame: JsonDict,
    machine_x_um: float,
    machine_z_um: float,
) -> tuple[float, float]:
    center = as_dict(frame["center_px"])
    x_axis = as_dict(frame["machine_x_axis_image_unit"])
    z_axis = as_dict(frame["machine_z_axis_image_unit"])
    scale = positive_float(frame["um_per_pixel"], "rectangle.um_per_pixel")
    dx_px = (
        machine_x_um / scale * finite_float(x_axis.get("x"), "rectangle.x_axis.x")
        + machine_z_um / scale * finite_float(z_axis.get("x"), "rectangle.z_axis.x")
    )
    dy_px = (
        machine_x_um / scale * finite_float(x_axis.get("y"), "rectangle.x_axis.y")
        + machine_z_um / scale * finite_float(z_axis.get("y"), "rectangle.z_axis.y")
    )
    return (
        finite_float(center.get("x"), "rectangle.center.x") + dx_px,
        finite_float(center.get("y"), "rectangle.center.y") + dy_px,
    )


def side_y_down_um_to_image_y_px(geometry: JsonDict, side_y_down_um: float) -> float:
    """Inverse of side_center_y_down_um; anchored on the same P_lasing_short zero."""

    lasing = as_dict(geometry.get("P_lasing_px"))
    down = as_dict(geometry.get("side_y_down_image_unit"))
    pixels = side_y_down_um / positive_float(
        geometry.get("height_um_per_pixel"), "side.height_um_per_pixel"
    )
    return finite_float(lasing.get("y"), "side.P_lasing.y") + pixels * finite_float(
        down.get("y"), "side.down_unit.y"
    )


def camera_center_prediction(
    capture_id: str,
    session: JsonDict,
    *,
    paired_top_session: JsonDict | None = None,
) -> JsonDict:
    """Predict the raw-image point to center before a zoom capture.

    The split coarse-side captures use their preceding top capture for X and
    their own labeled side view for Y to enter 3.1.1/7.1.1. Those intermediate
    side captures recenter on their own detected side ball for 3.1.2/7.1.2.
    Both balls' top captures center between the reviewed ball center and the
    rectangle short-edge center so both features remain visible through both
    zoom steps.
    """

    if capture_id not in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
        raise ValueError(f"capture {capture_id} is not a camera-centering source")
    spec = as_dict(CAPTURE_SPECS.get(capture_id))
    target = str(spec.get("target") or "")

    if capture_id in SIDE_RECENTER_CAMERA_CENTERING_SOURCE_IDS:
        side_ball_role = f"{target}_side_ball"
        side_ball = circle_for_role(session, side_ball_role)
        side = side_geometry(session, side_ball_role)
        short_scale = positive_float(side["height_um_per_pixel"], "side.height_um_per_pixel")
        p_lasing_short = as_dict(side["P_lasing_short_px"])
        p_air_short = as_dict(side["P_air_short_px"])
        short_edge_center = {
            "x": 0.5 * (
                finite_float(p_lasing_short.get("x"), "P_lasing_short.x")
                + finite_float(p_air_short.get("x"), "P_air_short.x")
            ),
            "y": 0.5 * (
                finite_float(p_lasing_short.get("y"), "P_lasing_short.y")
                + finite_float(p_air_short.get("y"), "P_air_short.y")
            ),
        }
        camera_center_target = {
            "x": 0.5 * (float(side_ball.x) + short_edge_center["x"]),
            "y": 0.5 * (float(side_ball.y) + short_edge_center["y"]),
        }
        return {
            "source_capture_id": capture_id,
            "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
            "target": target,
            "prediction_kind": "side_recenter",
            "side_prediction_px": {
                "x": camera_center_target["x"],
                "y": camera_center_target["y"],
                "radius": 18.0,
                "kind": "recenter_target",
                "label": "ball/short-edge midpoint in next camera frame (camera only)",
            },
            # Keep the established key for camera-plan compatibility. Its
            # value is the operator-requested framing target, not a claim that
            # the ball itself should be centered.
            "predicted_ball_center_px": deepcopy_json(camera_center_target),
            "camera_center_target_px": deepcopy_json(camera_center_target),
            "ball_center_px": {"x": float(side_ball.x), "y": float(side_ball.y)},
            "short_edge_center_px": deepcopy_json(short_edge_center),
            "camera_axis_scale_um_per_pixel": {
                "machine_x_um": float(short_scale),
                "machine_z_um": float(short_scale),
            },
            "pixel_source_rule": (
                "center the midpoint joining the accepted ball-center marker and the center of "
                "the accepted laser short edge; convert both image axes with the run's labeled side "
                "short-edge scale and never infer scale from the ball-center marker radius"
            ),
            "scale_provenance": {
                "machine_x_um": deepcopy_json(side["scale_provenance"]),
                "machine_z_um": deepcopy_json(side["scale_provenance"]),
            },
        }

    if capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
        if not paired_top_session:
            raise ValueError(
                f"capture {capture_id} requires its accepted paired coarse-top session"
            )
        ball_role = f"{target}_gross_ball"
        top_ball = circle_for_role(paired_top_session, ball_role)
        side_ball_role = f"{target}_side_ball"
        side_ball = circle_for_role(session, side_ball_role)
        side = side_geometry(session, side_ball_role)
        prediction_kind = "coarse_to_trench"
        top_frame = top_line_frame(paired_top_session)
        top_scale = positive_float(top_frame["um_per_pixel"], "paired_top_line_frame.um_per_pixel")
        wall_role = "trench_left_laser_topview" if target == "ball_1" else "trench_side_right"
        wall = line_for_role(paired_top_session, wall_role)
        side_offset_px = (DEFAULT_BALL_RADIUS_UM + TRENCH_SIDE_SURFACE_GAP_UM) / top_scale
        top_x_px = wall.x_mid + side_offset_px if target == "ball_1" else wall.x_mid - side_offset_px
        bottom_line = line_for_role(paired_top_session, "laser_bottom_long_edge_topview")
        top_y_px = bottom_line.y_mid
        target_side_y_down_um = coarse_trench_target_side_y_down_um(session)
        top_radius_px = top_ball.radius
        side_y_px = side_y_down_um_to_image_y_px(side, target_side_y_down_um)
        return {
            "source_capture_id": capture_id,
            "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
            "target": target,
            "prediction_kind": prediction_kind,
            "top_prediction_px": {
                "x": float(top_x_px),
                "y": float(top_y_px),
                "radius": float(top_radius_px),
                "kind": "recenter_target",
                "label": "predicted feature in next camera frame (camera only)",
            },
            "side_prediction_px": {
                "x": float(side_ball.x),
                "y": float(side_y_px),
                "radius": float(side_ball.radius),
                "kind": "recenter_target",
                "label": "predicted feature in next camera frame (camera only)",
            },
            "predicted_ball_center_px": {"x": float(top_x_px), "y": float(side_y_px)},
            "camera_axis_scale_um_per_pixel": {
                "machine_x_um": float(top_scale),
                # Use the positive side-ball scale magnitude. Its signed scale
                # describes physical trench depth, not raw Camera_Z image shift.
                "machine_z_um": positive_float(side["um_per_pixel"], "side.um_per_pixel"),
            },
            "pixel_source_rule": (
                "top prediction X combined with the laser bottom-line image Y; "
                "the ball center is aligned to that laser line, not a chip edge; "
                "the paired top image uses the run's laser short-edge scale and "
                "the side image uses the run's lasing-to-air scale"
            ),
            "scale_provenance": {
                "machine_x_um": {
                    "source_capture_id": COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[capture_id],
                    "source_roles": list(as_dict(top_frame).get("source_roles") or []),
                    "physical_reference_um": top_frame["physical_reference_um"],
                    "measurement_scale_sha256": top_frame["measurement_scale_sha256"],
                    "pixel_length": top_frame["reference_span_px"],
                    "um_per_pixel": top_scale,
                },
                "machine_z_um": deepcopy_json(side["scale_provenance"]),
            },
            "paired_top_capture_id": COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[capture_id],
            "separate_image_frames": True,
        }

    if capture_id not in TOP_VIEW_CAMERA_CENTERING_SOURCE_IDS:
        raise ValueError(f"capture {capture_id} has no camera-centering prediction policy")
    frame = top_line_frame(session)
    top_scale = positive_float(frame["um_per_pixel"], "top_line_frame.um_per_pixel")
    top_ball_role = f"{target}_top_ball"
    top_ball = circle_for_role(session, top_ball_role)
    short_edge_center = deepcopy_json(as_dict(frame["center_px"]))
    ball_center = {"x": float(top_ball.x), "y": float(top_ball.y)}
    camera_center_target = {
        "x": 0.5 * (ball_center["x"] + float(short_edge_center["x"])),
        "y": 0.5 * (ball_center["y"] + float(short_edge_center["y"])),
    }
    return {
        "source_capture_id": capture_id,
        "destination_capture_id": CAMERA_CENTERING_DESTINATION_BY_SOURCE[capture_id],
        "target": target,
        "prediction_kind": "top_ball_short_edge_midpoint",
        "top_prediction_px": {
            "x": camera_center_target["x"],
            "y": camera_center_target["y"],
            "radius": 18.0,
            "kind": "recenter_target",
            "label": f"{target.replace('_', ' ').title()} midpoint moves to image center",
        },
        "predicted_ball_center_px": deepcopy_json(camera_center_target),
        "camera_center_target_px": deepcopy_json(camera_center_target),
        "ball_center_px": ball_center,
        "short_edge_center_px": short_edge_center,
        "camera_axis_scale_um_per_pixel": {
            "machine_x_um": float(top_scale),
            "machine_z_um": float(top_scale),
        },
        "pixel_source_rule": (
            f"center the midpoint between the confirmed {top_ball_role} center and the "
            "P_top/P_bottom midpoint on the reviewed laser_short_edge_topview reference"
        ),
        "scale_provenance": {
            "source_capture_id": capture_id,
            "source_roles": [
                top_ball_role,
                *list(as_dict(frame).get("source_roles") or []),
            ],
            "physical_reference_um": frame["physical_reference_um"],
            "measurement_scale_sha256": frame["measurement_scale_sha256"],
            "pixel_length": frame["reference_span_px"],
            "um_per_pixel": top_scale,
        },
    }


def build_camera_centering_plan(record: JsonDict, memory: JsonDict) -> JsonDict:
    source_capture_id = str(record.get("capture_id") or "")
    destination_capture_id = CAMERA_CENTERING_DESTINATION_BY_SOURCE.get(source_capture_id)
    if not destination_capture_id:
        raise ValueError(f"capture {source_capture_id} does not produce a camera-centering plan")
    calculation_session = paired_session(memory, source_capture_id)
    paired_top_record: JsonDict = {}
    paired_top_provenance: list[JsonDict] = []
    if source_capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
        paired_top_record = recorded_capture(
            memory, COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[source_capture_id]
        )
        paired_top_provenance = pair_provenance(
            memory, COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[source_capture_id]
        )
    prediction = camera_center_prediction(
        source_capture_id,
        calculation_session,
        paired_top_session=(
            paired_session(memory, COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[source_capture_id])
            if paired_top_record
            else None
        ),
    )
    dimensions = as_dict(record.get("image_dimensions_px"))
    width_px = positive_float(dimensions.get("image_width_px"), "image_width_px")
    height_px = positive_float(dimensions.get("image_height_px"), "image_height_px")
    x_center_px = width_px / 2.0
    if paired_top_record:
        top_dimensions = as_dict(paired_top_record.get("image_dimensions_px"))
        x_center_px = positive_float(top_dimensions.get("image_width_px"), "paired top image_width_px") / 2.0
    image_center = {"x": x_center_px, "y": height_px / 2.0}
    predicted = as_dict(
        prediction.get("camera_center_target_px")
        or prediction["predicted_ball_center_px"]
    )
    scale = as_dict(prediction["camera_axis_scale_um_per_pixel"])
    predicted_x_px = finite_float(predicted.get("x"), "predicted_ball_center_px.x")
    predicted_y_px = finite_float(predicted.get("y"), "predicted_ball_center_px.y")
    scale_x = positive_float(scale.get("machine_x_um"), "camera scale X")
    scale_z = positive_float(scale.get("machine_z_um"), "camera scale Z")
    source_pose = normalize_machine_positions(as_dict(record.get("machine_positions_um")))
    source_camera_x_um = axis_value(source_pose, "camera", "machine_x_um")
    source_camera_z_um = axis_value(source_pose, "camera", "machine_z_um")

    # Camera motion shifts the observed image opposite to tower/object motion:
    # +Camera_X shifts the object left; +Camera_Z shifts it down.  Therefore X
    # uses (prediction-center), while Z uses (center-prediction).
    delta_camera_x_um = (predicted_x_px - image_center["x"]) * scale_x
    delta_camera_z_um = (image_center["y"] - predicted_y_px) * scale_z
    target_pose = {
        "machine_x_um": source_camera_x_um + delta_camera_x_um,
        "machine_z_um": source_camera_z_um + delta_camera_z_um,
    }
    source_pair_provenance = pair_provenance(memory, source_capture_id)
    plan: JsonDict = {
        "run_id": required_text(record, "run_id"),
        "source_capture_id": source_capture_id,
        "source_capture_revision": int(record.get("revision") or 0),
        "source_image_sha256": required_text(record, "source_image_sha256"),
        "source_capture_ids": [item["capture_id"] for item in source_pair_provenance],
        "source_capture_revisions": {
            str(item["capture_id"]): int(item["revision"])
            for item in source_pair_provenance
        },
        "source_image_sha256_by_capture": {
            str(item["capture_id"]): item["source_image_sha256"]
            for item in source_pair_provenance
        },
        "destination_capture_id": destination_capture_id,
        "target": record.get("target"),
        "calculated_at_utc": utc_now_text(),
        "prediction": deepcopy_json(prediction),
        "paired_top_source": paired_top_provenance or None,
        "preview_binding": {
            "source_image_sha256": required_text(record, "source_image_sha256"),
            "source_capture_id": source_capture_id,
            "source_capture_revision": int(record.get("revision") or 0),
            "source_camera_pose_um": deepcopy_json(
                as_dict(as_dict(record.get("machine_positions_um")).get("camera"))
            ),
            "source_zoom_um": axis_value(
                as_dict(record.get("machine_positions_um")), "zoom", "zoom_um"
            ),
            "accepted_roles": sorted(confirmed_roles(calculation_session)),
            "paired_camera_y_scale_registration_ignored": True,
        },
        "source_camera_pose_um": {
            "machine_x_um": source_camera_x_um,
            "machine_z_um": source_camera_z_um,
        },
        "image_center_px": image_center,
        "pixel_offset_prediction_minus_center_px": {
            "image_x_px": predicted_x_px - image_center["x"],
            "image_y_px": predicted_y_px - image_center["y"],
        },
        "camera_delta_um": {
            "machine_x_um": delta_camera_x_um,
            "machine_z_um": delta_camera_z_um,
        },
        "ball_center_px": deepcopy_json(prediction.get("ball_center_px")),
        "short_edge_center_px": deepcopy_json(prediction.get("short_edge_center_px")),
        "camera_center_target_px": deepcopy_json(predicted),
        "midpoint_framing_provenance": {
            "applied": prediction.get("prediction_kind")
            == "top_ball_short_edge_midpoint",
            "rule": prediction.get("pixel_source_rule"),
            "source_scale_provenance": deepcopy_json(prediction.get("scale_provenance")),
        },
        "target_camera_pose_um": target_pose,
        "camera_y_policy": "use the destination capture's stored or capture-specific Camera_Y",
        "zoom_policy": "move Camera_X/Camera_Z first, then apply the stored capture zoom",
        "paired_camera_y_scale_registration_policy": (
            "R/B raw pixels are combined directly because Camera X/Z and Zoom are preserved; "
            "independent Camera-Y autofocus scale differences are deliberately ignored"
        ),
    }
    preserve_through = CAMERA_CENTERING_PRESERVE_THROUGH.get(destination_capture_id)
    if preserve_through:
        plan["preserve_camera_pose_through_capture_id"] = preserve_through
        plan["preserve_camera_pose_policy"] = (
            "the follow-up capture preserves Camera_X/Camera_Z and Zoom, but applies its stored Camera_Y"
        )
    return plan


def coarse_to_trench_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    top_rectangle_capture_id = str(spec["coarse_top_rectangle_capture_id"])
    top_ball_capture_id = str(spec["coarse_top_ball_capture_id"])
    side_rectangle_capture_id = str(spec["coarse_side_rectangle_capture_id"])
    side_ball_capture_id = str(spec["coarse_side_ball_capture_id"])
    top_session = combine_review_sessions(
        as_dict(recorded_capture(memory, top_rectangle_capture_id).get("session")),
        as_dict(recorded_capture(memory, top_ball_capture_id).get("session")),
    )
    side_session = combine_review_sessions(
        as_dict(recorded_capture(memory, side_rectangle_capture_id).get("session")),
        as_dict(recorded_capture(memory, side_ball_capture_id).get("session")),
    )
    ball_role = f"{target}_gross_ball"
    side_ball_role = f"{target}_side_ball"
    ball = circle_for_role(top_session, ball_role)

    frame_for_z = top_line_frame(top_session)
    bottom_point = as_dict(frame_for_z["P_bottom_px"])
    bottom_delta = {
        "image_x_px": finite_float(bottom_point["x"], "P_bottom.x") - ball.x,
        "image_y_px": finite_float(bottom_point["y"], "P_bottom.y") - ball.y,
    }
    delta_z_um = finite_float(
        project_delta_to_rectangle_frame(bottom_delta, frame_for_z)["machine_z_um"],
        "ball_to_laser_bottom_line.machine_z_um",
    )

    side = side_geometry(side_session, side_ball_role)
    captured_side_y_um = finite_float(
        side_center_y_down_um(side_session, side_ball_role)["side_y_down_um"],
        "captured_side_y_down_um",
    )
    target_side_y_um = coarse_trench_target_side_y_down_um(side_session)

    coarse_top = top_ball_relative_to_laser_same_capture(top_session, ball_role)
    captured_relative_x_um = finite_float(coarse_top["measured_machine_x_um"], "coarse captured x")
    captured_relative_z_um = finite_float(coarse_top["measured_machine_z_um"], "coarse captured z")
    top_frame = as_dict(coarse_top["top_line_frame"])
    target_x = coarse_trench_target_x(top_session, target, top_frame)
    target_relative_x_um = finite_float(target_x["target_relative_x_um"], "coarse target x")
    target_relative_z_um = captured_relative_z_um + delta_z_um
    current_relative_x_um, current_relative_z_um = current_tracked_xz_um(
        memory, target, current_positions, required_precision="coarse"
    )
    current_side_y_um = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="coarse"
    )
    return {
        "machine_x_um": target_relative_x_um - current_relative_x_um,
        "machine_z_um": target_relative_z_um - current_relative_z_um,
        # machine_y increases upward while side_y_down increases downward.
        "machine_y_um": current_side_y_um - target_side_y_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "source_top_capture_ids": [top_rectangle_capture_id, top_ball_capture_id],
            "source_side_capture_ids": [side_rectangle_capture_id, side_ball_capture_id],
            "anchor_precision": "coarse",
            "top_um_per_pixel": top_frame["um_per_pixel"],
            "machine_z_target_rule": "ball center aligned to laser rectangle bottom line",
            "top_frame_um_per_pixel": top_frame["um_per_pixel"],
            "side_um_per_pixel": side["um_per_pixel"],
            "wall_role": target_x["wall_role"],
            "target_x_provenance": deepcopy_json(target_x),
            "side_y_rule": side["coordinate_rule"],
            "captured_side_y_down_um": captured_side_y_um,
            "captured_relative_x_um": captured_relative_x_um,
            "captured_relative_z_um": captured_relative_z_um,
            "current_tracked_side_y_down_um": current_side_y_um,
            "target_relative_x_um": target_relative_x_um,
            "target_relative_z_um": target_relative_z_um,
            "current_tracked_relative_x_um": current_relative_x_um,
            "current_tracked_relative_z_um": current_relative_z_um,
        },
    }


def rectangle_frame(
    rectangle: Rectangle,
    physical_reference_um: Any,
) -> JsonDict:
    corners = rectangle.corners
    if len(corners) != 4:
        raise ValueError("laser rectangle requires four corners")
    center_x = sum(point[0] for point in corners) / 4.0
    center_y = sum(point[1] for point in corners) / 4.0
    edges = []
    for index, start in enumerate(corners):
        end = corners[(index + 1) % 4]
        dx = end[0] - start[0]
        dy = end[1] - start[1]
        length = math.hypot(dx, dy)
        if length <= 0:
            raise ValueError("laser rectangle has a zero-length edge")
        edges.append((length, dx, dy, index))
    long_length, long_dx, long_dy, long_index = max(edges, key=lambda item: item[0])
    short_length = min(item[0] for item in edges)
    ux = long_dx / long_length
    uy = long_dy / long_length
    if ux < 0 or (abs(ux) < 1e-12 and uy > 0):
        ux = -ux
        uy = -uy
    zx = uy
    zy = -ux
    reference_um = positive_float(physical_reference_um, "rectangle physical_reference_um")
    scale = reference_um / short_length
    local = []
    for x, y in corners:
        dx = x - center_x
        dy = y - center_y
        local.append({"machine_x_um": (dx * ux + dy * uy) * scale, "machine_z_um": (dx * zx + dy * zy) * scale})
    return {
        "center_px": {"x": center_x, "y": center_y},
        "machine_x_axis_image_unit": {"x": ux, "y": uy},
        "machine_z_axis_image_unit": {"x": zx, "y": zy},
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "endpoint_order_invariant": True,
        "short_edge_length_px": short_length,
        "long_edge_length_px": long_length,
        "long_edge_index": long_index,
        "um_per_pixel": scale,
        "physical_reference_um": reference_um,
        "right_short_edge_x_um": max(point["machine_x_um"] for point in local),
        "top_edge_z_um": max(point["machine_z_um"] for point in local),
        "bottom_edge_z_um": min(point["machine_z_um"] for point in local),
        "coordinate_rule": (
            "positive Machine X is image-right along the undirected rectangle long axis; "
            "positive Machine Z is its image-up normal"
        ),
    }


def project_delta_to_rectangle_frame(delta_px: JsonDict, frame: JsonDict) -> JsonDict:
    dx = finite_float(delta_px.get("image_x_px"), "image_delta.image_x_px")
    dy = finite_float(delta_px.get("image_y_px"), "image_delta.image_y_px")
    x_axis = as_dict(frame["machine_x_axis_image_unit"])
    z_axis = as_dict(frame["machine_z_axis_image_unit"])
    scale = finite_float(frame["um_per_pixel"], "rectangle.um_per_pixel")
    return {
        "machine_x_um": (dx * finite_float(x_axis["x"], "x_axis.x") + dy * finite_float(x_axis["y"], "x_axis.y")) * scale,
        "machine_z_um": (dx * finite_float(z_axis["x"], "z_axis.x") + dy * finite_float(z_axis["y"], "z_axis.y")) * scale,
    }


def laser_short_edge_to_trench_right_measurement(session: JsonDict) -> JsonDict:
    """Convert the coarse trench span to the laser-short-edge/right-edge span."""

    frame = top_line_frame(session)
    if str(frame.get("reference_role") or "") != "trench_left_laser_topview":
        raise ValueError(
            "trench-span measurement requires the non-zoomed trench-left (laser) reference"
        )
    trench_left_midpoint = as_dict(frame["center_px"])
    trench_intersections = top_reference_intersections(session, "trench_side_right")
    trench_midpoint = as_dict(trench_intersections["midpoint_px"])
    raw_delta_px = {
        "image_x_px": finite_float(trench_midpoint.get("x"), "trench_right.midpoint.x")
        - finite_float(trench_left_midpoint.get("x"), "trench_left.midpoint.x"),
        "image_y_px": finite_float(trench_midpoint.get("y"), "trench_right.midpoint.y")
        - finite_float(trench_left_midpoint.get("y"), "trench_left.midpoint.y"),
    }
    projected = project_delta_to_rectangle_frame(raw_delta_px, frame)
    raw_trench_span_um = finite_float(
        projected["machine_x_um"],
        "trench-left to trench-right Machine-X distance",
    )
    if raw_trench_span_um <= 0.0:
        raise ValueError(
            "reviewed trench-right edge must be in positive Machine X from trench left"
        )
    placement_parameters = validate_placement_parameters_snapshot(
        session.get("placement_parameters") or placement_parameters_snapshot(),
        "trench-span placement_parameters",
    )
    laser_overhead_um = nonnegative_float(
        placement_parameters[LASER_OVERHEAD_KEY],
        LASER_OVERHEAD_KEY,
    )
    corrected_span_um = raw_trench_span_um - laser_overhead_um
    if corrected_span_um <= 0.0:
        raise ValueError(
            "laser overhead must be smaller than the measured trench-left to trench-right span"
        )
    scale = positive_float(frame["um_per_pixel"], "top frame um_per_pixel")
    x_axis = as_dict(frame["machine_x_axis_image_unit"])
    overhead_px = laser_overhead_um / scale
    laser_midpoint = {
        "x": finite_float(trench_left_midpoint.get("x"), "trench_left.midpoint.x")
        + overhead_px * finite_float(x_axis.get("x"), "top frame x_axis.x"),
        "y": finite_float(trench_left_midpoint.get("y"), "trench_left.midpoint.y")
        + overhead_px * finite_float(x_axis.get("y"), "top frame x_axis.y"),
    }
    corrected_delta_px = {
        "image_x_px": finite_float(trench_midpoint.get("x"), "trench_right.midpoint.x")
        - laser_midpoint["x"],
        "image_y_px": finite_float(trench_midpoint.get("y"), "trench_right.midpoint.y")
        - laser_midpoint["y"],
    }
    return {
        "trench_left_midpoint_px": deepcopy_json(trench_left_midpoint),
        "laser_short_edge_midpoint_px": deepcopy_json(laser_midpoint),
        "trench_right_midpoint_px": deepcopy_json(trench_midpoint),
        "raw_trench_image_delta_px": raw_delta_px,
        "corrected_laser_to_trench_right_image_delta_px": corrected_delta_px,
        "raw_trench_left_to_trench_right_um": raw_trench_span_um,
        LASER_OVERHEAD_KEY: laser_overhead_um,
        "laser_short_edge_to_trench_right_um": corrected_span_um,
        # Compatibility field retained for existing preview/result consumers;
        # its value is now explicitly the corrected laser-relative distance.
        "distance_machine_x_um": corrected_span_um,
        "residual_machine_z_um": finite_float(
            projected["machine_z_um"],
            "trench-left to trench-right Machine-Z residual",
        ),
        "um_per_pixel": scale,
        "physical_scale_reference_um": finite_float(
            frame["physical_reference_um"], "top frame physical_reference_um"
        ),
        "measurement_scale_sha256": str(frame["measurement_scale_sha256"]),
        "placement_parameters_sha256": str(placement_parameters["sha256"]),
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "measurement_rule": (
            "project the non-zoomed reviewed trench-left (laser) to trench-right displacement "
            "onto positive Machine X, then subtract the run's laser overhead to obtain the "
            "laser-short-edge to trench-right distance used for final placement"
        ),
    }


def final_targets_from_trench_span_um(
    trench_span_um: float,
    focal_length_ball_lens_um: float = DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
    laser_overhead_um: float = DEFAULT_LASER_OVERHEAD_UM,
) -> JsonDict:
    """Return laser-relative final targets from one raw trench-to-trench span."""

    raw_trench_span = positive_float(trench_span_um, "trench-left to trench-right span")
    focal_length_um = positive_float(
        focal_length_ball_lens_um,
        "focal length ball lens",
    )
    overhead_um = nonnegative_float(laser_overhead_um, "laser overhead")
    span = raw_trench_span - overhead_um
    if span <= 0.0:
        raise ValueError(
            "laser overhead must be smaller than the measured trench-left to trench-right span"
        )
    wall_to_ball_center_um = DEFAULT_BALL_RADIUS_UM + focal_length_um
    ball_1 = {
        "machine_x_um": wall_to_ball_center_um,
        "machine_y_um": 0.0,
        "machine_z_um": 0.0,
    }
    ball_2_x_um = span - wall_to_ball_center_um
    ball_surface_gap_um = (
        ball_2_x_um
        - finite_float(ball_1["machine_x_um"], "ball_1 final Machine X")
        - DEFAULT_BALL_DIAMETER_UM
    )
    if ball_surface_gap_um < 0.0:
        raise ValueError(
            "measured laser-short-edge to trench-right span is too small for two balls with "
            f"{focal_length_um:g} um side gaps"
        )
    return {
        "ball_1": ball_1,
        "ball_2": {
            "machine_x_um": ball_2_x_um,
            "machine_y_um": 0.0,
            "machine_z_um": 0.0,
        },
        "measured_trench_left_to_trench_right_um": raw_trench_span,
        LASER_OVERHEAD_KEY: overhead_um,
        "measured_laser_short_edge_to_trench_right_um": span,
        FOCAL_LENGTH_BALL_LENS_KEY: focal_length_um,
        "wall_to_ball_center_um": wall_to_ball_center_um,
        "target_ball_1_to_ball_2_surface_gap_um": ball_surface_gap_um,
    }


def final_trench_span_measurement(memory: JsonDict) -> JsonDict:
    record = recorded_capture(memory, FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID)
    measurement = laser_short_edge_to_trench_right_measurement(as_dict(record.get("session")))
    measurement.update(
        {
            "source_capture_id": FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID,
            "source_capture_revision": int(record.get("revision") or 0),
            "source_image_sha256": str(record.get("source_image_sha256") or ""),
        }
    )
    return measurement


def final_target_for(memory: JsonDict, target: str) -> JsonDict:
    run = require_active_run(memory)
    placement_parameters = validate_placement_parameters_snapshot(
        run.get("placement_parameters"),
        "active_run.placement_parameters",
    )
    focal_length_um = positive_float(
        placement_parameters[FOCAL_LENGTH_BALL_LENS_KEY],
        FOCAL_LENGTH_BALL_LENS_KEY,
    )
    laser_overhead_um = nonnegative_float(
        placement_parameters[LASER_OVERHEAD_KEY],
        LASER_OVERHEAD_KEY,
    )
    if target not in {"ball_1", "ball_2"}:
        raise ValueError("final-placement target must be ball_1 or ball_2")
    if target == "ball_1":
        result = {
            "machine_x_um": DEFAULT_BALL_RADIUS_UM + focal_length_um,
            "machine_y_um": 0.0,
            "machine_z_um": 0.0,
            FOCAL_LENGTH_BALL_LENS_KEY: focal_length_um,
            LASER_OVERHEAD_KEY: laser_overhead_um,
            "placement_parameters_sha256": placement_parameters["sha256"],
        }
        return result
    span = final_trench_span_measurement(memory)
    targets = final_targets_from_trench_span_um(
        span["raw_trench_left_to_trench_right_um"],
        focal_length_um,
        laser_overhead_um,
    )
    result = deepcopy_json(as_dict(targets["ball_2"]))
    result[FOCAL_LENGTH_BALL_LENS_KEY] = focal_length_um
    result[LASER_OVERHEAD_KEY] = laser_overhead_um
    result["placement_parameters_sha256"] = placement_parameters["sha256"]
    result["trench_span_measurement"] = span
    result["target_ball_1_to_ball_2_surface_gap_um"] = targets[
        "target_ball_1_to_ball_2_surface_gap_um"
    ]
    return result


def final_target_coordinates_um(memory: JsonDict) -> JsonDict:
    ball_1 = final_target_for(memory, "ball_1")
    ball_2 = final_target_for(memory, "ball_2")
    return {
        "ball_1": {axis: ball_1[axis] for axis in MACHINE_AXES},
        "ball_2": {axis: ball_2[axis] for axis in MACHINE_AXES},
    }


def coarse_trench_target_x(session: JsonDict, target: str, frame: JsonDict) -> JsonDict:
    """Resolve the coarse X target entirely in the canonical top-view frame."""

    if target not in TARGET_TOWER:
        raise ValueError(f"unsupported coarse-trench target {target}")
    wall_role = "trench_left_laser_topview" if target == "ball_1" else "trench_side_right"
    intersections = top_reference_intersections(session, wall_role)
    wall_midpoint = as_dict(intersections["midpoint_px"])
    origin = as_dict(frame["center_px"])
    wall_delta = {
        "image_x_px": finite_float(wall_midpoint.get("x"), f"{wall_role}.midpoint.x")
        - finite_float(origin.get("x"), "top frame origin.x"),
        "image_y_px": finite_float(wall_midpoint.get("y"), f"{wall_role}.midpoint.y")
        - finite_float(origin.get("y"), "top frame origin.y"),
    }
    wall_machine = project_delta_to_rectangle_frame(wall_delta, frame)
    wall_x_um = finite_float(wall_machine["machine_x_um"], f"{wall_role}.machine_x_um")
    center_offset_um = DEFAULT_BALL_RADIUS_UM + TRENCH_SIDE_SURFACE_GAP_UM
    signed_offset_um = center_offset_um if target == "ball_1" else -center_offset_um
    return {
        "wall_role": wall_role,
        "wall_midpoint_px": deepcopy_json(wall_midpoint),
        "wall_relative_x_um": wall_x_um,
        "wall_to_ball_center_x_um": signed_offset_um,
        "target_relative_x_um": wall_x_um + signed_offset_um,
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "target_rule": (
            "Ball 1 is one radius plus the coarse surface gap in +Machine X from the laser short edge; "
            "Ball 2 is the same distance in -Machine X from trench right"
        ),
    }


def top_ball_relative_to_laser_same_capture(session: JsonDict, ball_role: str) -> JsonDict:
    ball = circle_for_role(session, ball_role)
    frame = top_line_frame(session)
    center = as_dict(frame["center_px"])
    delta_px = {"image_x_px": ball.x - center["x"], "image_y_px": ball.y - center["y"]}
    measured = project_delta_to_rectangle_frame(delta_px, frame)
    return {
        "measured_machine_x_um": measured["machine_x_um"],
        "measured_machine_z_um": measured["machine_z_um"],
        "top_line_frame": frame,
    }


def rise_and_clear_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    refine_rectangle_capture_id = str(spec["refine_rectangle_capture_id"])
    refine_ball_capture_id = str(spec["refine_ball_capture_id"])
    refine_session = combine_review_sessions(
        as_dict(recorded_capture(memory, refine_rectangle_capture_id).get("session")),
        as_dict(recorded_capture(memory, refine_ball_capture_id).get("session")),
    )
    side_role = f"{target}_side_ball"
    side = side_center_y_down_um(refine_session, side_role)
    captured_side_y_um = finite_float(side["side_y_down_um"], "captured_side_y_down_um")
    target_side_y_um = rise_and_clear_target_side_y_down_um(refine_session)

    coarse_rectangle_capture_id = str(spec["coarse_rectangle_capture_id"])
    coarse_ball_capture_id = str(spec["coarse_ball_capture_id"])
    coarse_session = combine_review_sessions(
        as_dict(recorded_capture(memory, coarse_rectangle_capture_id).get("session")),
        as_dict(recorded_capture(memory, coarse_ball_capture_id).get("session")),
    )
    ball_role = f"{target}_gross_ball"
    top = top_ball_relative_to_laser_same_capture(coarse_session, ball_role)
    frame = as_dict(top["top_line_frame"])
    # Both coarse and fine anchors define X=0 at the left reference. Clear it
    # by one radius plus RISE_AND_CLEAR_X_CLEARANCE_UM extra
    # margin, rather than letting the ball edge sit exactly on the edge.
    target_x_um = -(DEFAULT_BALL_RADIUS_UM + RISE_AND_CLEAR_X_CLEARANCE_UM)
    if target == "ball_1":
        target_z_um = (
            finite_float(frame["top_edge_z_um"], "top_edge_z_um")
            + LASER_CLEARANCE_UM
            + DEFAULT_BALL_RADIUS_UM
        )
    else:
        target_z_um = (
            finite_float(frame["bottom_edge_z_um"], "bottom_edge_z_um")
            - LASER_CLEARANCE_UM
            - DEFAULT_BALL_RADIUS_UM
        )
    z_source = "coarse top three-line frame clearance"
    z_scale_provenance = deepcopy_json(frame)
    current_x_um, current_z_um = current_tracked_xz_um(
        memory, target, current_positions, required_precision="coarse"
    )
    current_side_y_um = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="refined"
    )
    machine_z_delta_um = target_z_um - current_z_um
    return {
        "machine_y_um": current_side_y_um - target_side_y_um,
        "machine_x_um": target_x_um - current_x_um,
        "machine_z_um": machine_z_delta_um,
        "target_side_y_down_um": target_side_y_um,
        "measurement": {
            "refine_capture_ids": [refine_rectangle_capture_id, refine_ball_capture_id],
            "coarse_capture_ids": [coarse_rectangle_capture_id, coarse_ball_capture_id],
            "xz_anchor_precision": "coarse",
            "y_anchor_precision": "refined",
            "captured_side_y_down_um": captured_side_y_um,
            "current_side_y_down_um": current_side_y_um,
            "current_laser_relative_x_um": current_x_um,
            "current_laser_relative_z_um": current_z_um,
            "target_laser_clear_x_um": target_x_um,
            "target_laser_clear_z_um": target_z_um,
            "machine_z_source": z_source,
            "machine_z_scale_provenance": z_scale_provenance,
            "pre_fine_surface_gap_um": LASER_CLEARANCE_UM,
            "ball_radius_used_as_physical_clearance_um": DEFAULT_BALL_RADIUS_UM,
        },
    }


def top_ball_measurement(memory: JsonDict, *, reference_capture_id: str, ball_capture_id: str, target: str) -> JsonDict:
    reference_record = recorded_capture(memory, reference_capture_id)
    ball_record = recorded_capture(memory, ball_capture_id)
    reference_session = as_dict(reference_record.get("session"))
    ball_session = as_dict(ball_record.get("session"))
    ball = circle_for_role(ball_session, f"{target}_top_ball")
    frame = top_line_frame(reference_session)
    center = as_dict(frame["center_px"])
    scale = finite_float(frame["um_per_pixel"], "rectangle.um_per_pixel")

    reference_pose = normalize_machine_positions(as_dict(reference_record.get("machine_positions_um")))
    ball_pose = normalize_machine_positions(as_dict(ball_record.get("machine_positions_um")))
    camera_compensation_px = {
        "image_x_px": (axis_value(ball_pose, "camera", "machine_x_um") - axis_value(reference_pose, "camera", "machine_x_um")) / scale,
        "image_y_px": -(axis_value(ball_pose, "camera", "machine_z_um") - axis_value(reference_pose, "camera", "machine_z_um")) / scale,
    }
    image_delta_px = {
        "image_x_px": ball.x - finite_float(center["x"], "rectangle.center.x"),
        "image_y_px": ball.y - finite_float(center["y"], "rectangle.center.y"),
    }
    compensated = deepcopy_json(image_delta_px)
    measured = project_delta_to_rectangle_frame(compensated, frame)
    return {
        "reference_capture_id": reference_capture_id,
        "ball_capture_id": ball_capture_id,
        "reference_center_px": deepcopy_json(center),
        "ball_center_px": {"x": ball.x, "y": ball.y},
        "image_delta_ball_minus_reference_px": image_delta_px,
        "camera_compensation_px_equivalent": camera_compensation_px,
        "image_delta_camera_compensated_px": compensated,
        "camera_compensation_applied": False,
        "paired_camera_y_scale_registration_ignored": True,
        "pairing_rule": "combine raw R/B pixels directly; Camera X/Z and Zoom are preserved",
        "top_line_frame": frame,
        "measured_machine_x_um": measured["machine_x_um"],
        "measured_machine_z_um": measured["machine_z_um"],
    }


def final_place_deltas(memory: JsonDict, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    target = str(spec["target"])
    target_detail = final_target_for(memory, target)
    desired = {axis: finite_float(target_detail[axis], f"{target} final {axis}") for axis in MACHINE_AXES}
    focal_length_um = positive_float(
        target_detail[FOCAL_LENGTH_BALL_LENS_KEY],
        FOCAL_LENGTH_BALL_LENS_KEY,
    )
    laser_overhead_um = nonnegative_float(
        target_detail[LASER_OVERHEAD_KEY],
        LASER_OVERHEAD_KEY,
    )
    run_scale = validate_measurement_scale_snapshot(
        as_dict(memory.get("active_run")).get("measurement_scale")
        or measurement_scale_snapshot(),
        "active_run.measurement_scale",
    )
    current_x, current_z = current_tracked_xz_um(
        memory, target, current_positions, required_precision="fine"
    )
    current_y = current_tracked_side_y_down_um(
        memory, target, current_positions, required_precision="refined"
    )
    requested_machine_z_delta_um = desired["machine_z_um"] - current_z
    return {
        "machine_x_um": desired["machine_x_um"] - current_x,
        "machine_z_um": requested_machine_z_delta_um,
        # side_y_down and raw machine Y have opposite signs.
        "machine_y_um": current_y - desired["machine_y_um"],
        "target_side_y_down_um": desired["machine_y_um"],
        "measurement": {
            "source": "position_anchors",
            "xz_anchor": deepcopy_json(xz_position_anchor(memory, target, required_precision="fine")),
            "y_anchor": deepcopy_json(y_position_anchor(memory, target, required_precision="refined")),
            "current_tracked_machine_x_um": current_x,
            "current_tracked_machine_z_um": current_z,
            "current_tracked_side_y_down_um": current_y,
            "requested_machine_z_delta_um": requested_machine_z_delta_um,
            "commanded_align_z_delta_um": requested_machine_z_delta_um,
            "fine_xz_anchor_convention": FINE_XZ_ANCHOR_CONVENTION,
            "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
            "side_y_convention": SIDE_Y_CONVENTION,
            "side_y_origin_role": "P_lasing_short",
            "side_y_scale_segment_um": run_scale[SIDE_VIEW_SCALE_REFERENCE_KEY],
            "measurement_scale_sha256": run_scale["sha256"],
            FOCAL_LENGTH_BALL_LENS_KEY: focal_length_um,
            LASER_OVERHEAD_KEY: laser_overhead_um,
            "placement_parameters_sha256": target_detail["placement_parameters_sha256"],
            "final_x_target_rule": (
                "Ball 1 center is laser-short-edge X zero plus ball radius plus the run's "
                "Focal length ball lens; Ball 2 center is the raw trench-left/right span minus "
                "Laser overhead, ball radius, and the same focal-length parameter"
            ),
            "trench_span_measurement": deepcopy_json(
                target_detail.get("trench_span_measurement")
            ),
            "side_y_origin_rule": (
                "final ball-centre Y=0 is the lasing-edge/short-edge intersection; the "
                "lasing-to-air segment supplies scale only and is not an origin"
            ),
        },
        "target_coordinates_um": deepcopy_json(desired),
        "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
    }


def review_final_inspection(params: JsonDict) -> JsonDict:
    """Present the fresh post-move final inspection frame and actual pose."""

    memory = load_memory(params)
    run = require_active_run(memory)
    diagnostics = as_dict(memory.get("final_placement_diagnostics"))
    require_entity_run_id(diagnostics, run, "final placement diagnostics")
    require_completed_final_transitions(memory, run)
    positions = required_machine_positions_payload(params)
    image_path = required_text(params, "image_path")
    source_image = Path(image_path)
    if not source_image.is_absolute():
        source_image = Path.cwd() / source_image
    if not source_image.is_file():
        raise FileNotFoundError(f"final inspection image was not found at {source_image}")
    source_image_sha256 = sha256_file(source_image)
    camera_pose = {
        **deepcopy_json(positions["camera"]),
        "zoom_um": finite_float(as_dict(positions["zoom"])["zoom_um"], "zoom.zoom_um"),
    }
    ui_result = open_final_inspection_ui(
        image_path=image_path,
        camera_pose_um=camera_pose,
    )
    if bool(ui_result.get("cancelled")):
        return {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "action": "cancelled",
            "status": "operator cancelled the final inspection; no final evidence was committed",
            "move_count": 0,
            "run_id": run["run_id"],
            "memory_updated": False,
        }
    reviewed_at = utc_now_text()
    inspection = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "cleanroom_final_inspection_review",
        "run_id": run["run_id"],
        "accepted": True,
        "reviewed_at_utc": reviewed_at,
        "source_image_path": machine_path_text(source_image),
        "source_image_sha256": source_image_sha256,
        "machine_positions_um": deepcopy_json(positions),
        "camera_pose_um": camera_pose,
        "final_transition_ids": list(FINAL_PLACEMENT_TRANSITION_ORDER),
    }
    memory["final_inspection"] = inspection
    run["final_inspection_reviewed_at_utc"] = reviewed_at
    memory["active_run"] = run
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "final_inspection_reviewed",
        "status": "final inspection image, hash, and fresh full-machine pose bound to the active run",
        "move_count": 0,
        "run_id": run["run_id"],
        "camera_pose_um": camera_pose,
        "source_image_sha256": source_image_sha256,
        "machine_positions_um": deepcopy_json(positions),
        "memory_updated": True,
        "final_evidence_pending_completion": True,
    }


def open_final_inspection_ui(*, image_path: str, camera_pose_um: JsonDict) -> JsonDict:
    runner = Path(__file__).with_name("cleanroom_review_ui.py")
    with temporary_directory(prefix="cleanroom_final_inspection_") as temp_dir:
        request_path = Path(temp_dir) / "request.json"
        result_path = Path(temp_dir) / "result.json"
        request_path.write_text(
            json.dumps(
                {
                    "mode": "final_inspection",
                    "image_path": image_path,
                    "camera_pose_um": camera_pose_um,
                }
            ),
            encoding="utf-8",
        )
        subprocess.run([sys.executable, str(runner), str(request_path), str(result_path)], check=True)
        if not result_path.is_file():
            raise ValueError("final-inspection UI exited without writing a result")
        return as_dict(json.loads(result_path.read_text(encoding="utf-8")))


def next_camera_center_move(params: JsonDict) -> JsonDict:
    destination_capture_id = required_text(params, "capture_id")
    expected_source = CAMERA_CENTERING_SOURCE_BY_DESTINATION.get(destination_capture_id)
    if not expected_source:
        raise ValueError(f"capture {destination_capture_id} does not use dynamic camera centering")
    current_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    plan = as_dict(as_dict(memory.get("camera_centering_plans")).get(destination_capture_id))
    if not plan:
        raise ValueError(
            f"camera-centering plan for {destination_capture_id} is missing; "
            f"submit and record {expected_source} first"
        )
    require_entity_run_id(plan, run, f"camera-centering plan for {destination_capture_id}")
    if str(plan.get("source_capture_id") or "") != expected_source:
        raise ValueError(f"camera-centering plan for {destination_capture_id} has the wrong source capture")
    source_record = recorded_capture(memory, expected_source)
    if int(plan.get("source_capture_revision") or 0) != int(source_record.get("revision") or 0):
        raise ValueError(f"camera-centering plan for {destination_capture_id} is stale")
    if str(plan.get("source_image_sha256") or "") != required_text(source_record, "source_image_sha256"):
        raise ValueError(f"camera-centering plan for {destination_capture_id} has a stale image binding")
    expected_source_pair = provenance_identity_by_capture(
        pair_provenance(memory, expected_source)
    )
    planned_source_pair = camera_plan_source_identity(plan)
    if planned_source_pair != expected_source_pair:
        raise ValueError(
            f"camera-centering plan for {destination_capture_id} has a stale R/B source binding"
        )
    if expected_source in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
        paired_capture_id = COARSE_TOP_CAPTURE_BY_SIDE_SOURCE[expected_source]
        expected_paired_top = provenance_identity_by_capture(
            pair_provenance(memory, paired_capture_id)
        )
        planned_paired_top = provenance_identity_by_capture(
            plan.get("paired_top_source")
        )
        if planned_paired_top != expected_paired_top:
            raise ValueError(
                f"camera-centering plan for {destination_capture_id} has a stale paired top binding"
            )
    target_pose = as_dict(plan.get("target_camera_pose_um"))
    target_camera_x_um = finite_float(target_pose.get("machine_x_um"), "target Camera_X")
    target_camera_z_um = finite_float(target_pose.get("machine_z_um"), "target Camera_Z")
    moves = [
        move_payload(
            stage="Camera_X",
            target_um=target_camera_x_um,
            current_um=axis_value(current_positions, "camera", "machine_x_um"),
            phase=f"camera_center_{destination_capture_id}",
            note=f"remembered {expected_source} camera-center prediction X to image center",
            metadata={"source_capture_id": expected_source, "source_revision": plan["source_capture_revision"]},
        ),
        move_payload(
            stage="Camera_Z",
            target_um=target_camera_z_um,
            current_um=axis_value(current_positions, "camera", "machine_z_um"),
            phase=f"camera_center_{destination_capture_id}",
            note=f"remembered {expected_source} camera-center prediction Y to image center",
            metadata={"source_capture_id": expected_source, "source_revision": plan["source_capture_revision"]},
        ),
    ]
    return flatten_moves(
        moves,
        action="camera_center_move_requested",
        status=(
            f"camera target for {destination_capture_id} loaded from remembered "
            f"{expected_source} revision {plan['source_capture_revision']} prediction"
        ),
        extra={
            "run_id": run["run_id"],
            "capture_id": destination_capture_id,
            "source_capture_id": expected_source,
            "source_capture_revision": int(plan["source_capture_revision"]),
            "target_camera_x_um": target_camera_x_um,
            "target_camera_z_um": target_camera_z_um,
            "camera_centering_plan": deepcopy_json(plan),
        },
    )


def next_transition_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    spec = as_dict(TRANSITION_SPECS.get(transition_id))
    if not spec:
        raise ValueError(f"unsupported transition_id {transition_id}")
    current_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    transitions = as_dict(memory.setdefault("transitions", {}))
    plan = as_dict(transitions.get(transition_id))
    if plan:
        require_entity_run_id(plan, run, f"transition {transition_id}")
    if not plan or str(plan.get("status") or "") not in {"pending", "complete"}:
        plan = build_transition_plan(memory, transition_id, spec, current_positions)
        transitions[transition_id] = plan
        memory["transitions"] = transitions
        persist_memory(memory, params)
    if str(plan.get("status") or "") == "complete":
        return flatten_moves(
            [],
            action="transition_complete",
            status=f"{transition_id} already complete",
            extra={"run_id": run["run_id"], "transition_id": transition_id},
        )
    return next_pending_plan_move(plan, transition_id)


def build_transition_plan(memory: JsonDict, transition_id: str, spec: JsonDict, current_positions: JsonDict) -> JsonDict:
    run = require_active_run(memory)
    target = str(spec["target"])
    tower = TARGET_TOWER[target]
    kind = str(spec["kind"])
    if kind == "coarse_to_trench":
        deltas = coarse_to_trench_deltas(memory, spec, current_positions)
        order = ("machine_x_um", "machine_z_um", "machine_y_um")
    elif kind == "rise_and_clear_laser":
        deltas = rise_and_clear_deltas(memory, spec, current_positions)
        order = ("machine_y_um", "machine_x_um", "machine_z_um")
    elif kind == "park_ball_1":
        if target != "ball_1":
            raise ValueError("park_ball_1 may only move Ball 1")
        recorded_capture(memory, str(spec["ball_capture_id"]))
        deltas = {
            "machine_y_um": BALL_1_PARK_DELTA_Y_UM,
            "machine_z_um": BALL_1_PARK_DELTA_Z_UM,
            "measurement": {
                "source_capture_id": spec["ball_capture_id"],
                "relative_align_y1_park_um": BALL_1_PARK_DELTA_Y_UM,
                "relative_align_z1_park_um": BALL_1_PARK_DELTA_Z_UM,
                "ball_1_x_park_motion": False,
            },
        }
        order = ("machine_y_um", "machine_z_um")
    elif kind == "final_place":
        require_workflow_ready(memory, target)
        deltas = final_place_deltas(memory, spec, current_positions)
        order = ("machine_x_um", "machine_z_um", "machine_y_um")
    else:
        raise ValueError(f"unsupported transition kind {kind}")
    moves = []
    for axis in order:
        if axis not in deltas:
            continue
        target_um = axis_value(current_positions, tower, axis) + finite_float(deltas[axis], f"{transition_id}.{axis}")
        metadata: JsonDict = {"transition_id": transition_id, "target": target, "axis": axis}
        moves.append(
            move_payload(
                stage=stage_for(tower, axis),
                target_um=target_um,
                current_um=axis_value(current_positions, tower, axis),
                phase=transition_id,
                note="vision-derived absolute target anchored at transition start",
                metadata=metadata,
            )
        )
    revisions = {
        capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
        for capture_id in source_capture_ids_for_transition(spec)
    }
    return {
        "run_id": run["run_id"],
        "transition_id": transition_id,
        "target": target,
        "kind": kind,
        "status": "pending",
        "next_index": 0,
        "created_at_utc": utc_now_text(),
        "anchor_machine_positions_um": deepcopy_json(current_positions),
        "source_capture_revisions": revisions,
        "deltas_um": {axis: deltas[axis] for axis in MACHINE_AXES if axis in deltas},
        "measurement": deepcopy_json(deltas.get("measurement")),
        "planned_moves": moves,
    }


def source_capture_ids_for_transition(spec: JsonDict) -> list[str]:
    return [
        str(spec[key])
        for key in (
            "coarse_rectangle_capture_id",
            "coarse_ball_capture_id",
            "coarse_top_rectangle_capture_id",
            "coarse_top_ball_capture_id",
            "coarse_side_rectangle_capture_id",
            "coarse_side_ball_capture_id",
            "refine_rectangle_capture_id",
            "refine_ball_capture_id",
            "laser_capture_id",
            "ball_capture_id",
            "trench_span_capture_id",
        )
        if spec.get(key)
    ]


def next_pending_plan_move(plan: JsonDict, transition_id: str) -> JsonDict:
    moves = list(plan.get("planned_moves") or [])
    next_index = int(plan.get("next_index") or 0)
    if next_index >= len(moves):
        plan["status"] = "complete"
        plan["completed_at_utc"] = utc_now_text()
        return flatten_moves(
            [],
            action="transition_complete",
            status=f"{transition_id} complete",
            extra={"run_id": plan.get("run_id"), "transition_id": transition_id},
        )
    move = as_dict(moves[next_index])
    return flatten_moves(
        [move],
        action="move_requested",
        status=f"{transition_id} move {next_index + 1} of {len(moves)} requested",
        extra={"run_id": plan.get("run_id"), "transition_id": transition_id, "move_index": next_index},
    )


def record_applied_move(params: JsonDict) -> JsonDict:
    transition_id = required_text(params, "transition_id")
    stage = required_text(params, "stage")
    post_positions = required_machine_positions_payload(params)
    memory = load_memory(params)
    run = require_active_run(memory)
    plan = as_dict(as_dict(memory.get("transitions")).get(transition_id))
    if not plan:
        raise ValueError(f"transition {transition_id} has no pending plan")
    require_entity_run_id(plan, run, f"transition {transition_id}")
    moves = list(plan.get("planned_moves") or [])
    index = int(plan.get("next_index") or 0)
    if index >= len(moves):
        plan["status"] = "complete"
    else:
        expected = as_dict(moves[index])
        if str(expected.get("stage") or "") != stage:
            raise ValueError(f"applied stage {stage} does not match expected {expected.get('stage')}")
        stage_axis = AXIS_FOR_STAGE.get(stage)
        if stage_axis is None:
            raise ValueError(f"applied stage {stage} is not a supported queried stage")
        stage_group, axis = stage_axis
        expected_target_um = finite_float(expected.get("target_um"), f"{transition_id}.{stage}.target_um")
        observed_target_um = axis_value(post_positions, stage_group, axis)
        target_error_um = observed_target_um - expected_target_um
        if abs(target_error_um) > APPLIED_MOVE_POSITION_TOLERANCE_UM:
            raise ValueError(
                f"applied stage {stage} queried {observed_target_um:.6f} um after move, "
                f"expected {expected_target_um:.6f} um within "
                f"{APPLIED_MOVE_POSITION_TOLERANCE_UM:.6f} um"
            )
        applied = plan.get("applied_moves")
        if not isinstance(applied, list):
            applied = []
        applied.append(
            {
                "run_id": run["run_id"],
                "stage": stage,
                "recorded_at_utc": utc_now_text(),
                "expected_target_um": expected_target_um,
                "observed_target_um": observed_target_um,
                "target_error_um": target_error_um,
                "position_tolerance_um": APPLIED_MOVE_POSITION_TOLERANCE_UM,
                "post_move_positions_um": post_positions,
            }
        )
        plan["applied_moves"] = applied
        plan["next_index"] = index + 1
        if plan["next_index"] >= len(moves):
            plan["status"] = "complete"
            plan["completed_at_utc"] = utc_now_text()
    as_dict(memory.setdefault("transitions", {}))[transition_id] = plan
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "move_recorded",
        "status": f"recorded {stage} for {transition_id}",
        "move_count": 0,
        "run_id": run["run_id"],
        "transition_id": transition_id,
        "complete": str(plan.get("status") or "") == "complete",
    }


def mark_workflow_ready(params: JsonDict) -> JsonDict:
    target = required_text(params, "target")
    if target not in TARGET_TOWER:
        raise ValueError("target must be ball_1 or ball_2")
    memory = load_memory(params)
    run = require_active_run(memory)
    required_captures = CAPTURE_ORDER_BY_TARGET[target]
    missing = []
    for capture_id in required_captures:
        try:
            recorded_capture(memory, capture_id)
        except ValueError:
            missing.append(capture_id)
    if missing:
        raise ValueError(f"{target} workflow cannot be ready; missing captures: {', '.join(missing)}")
    for capture_id in required_captures:
        recorded_capture(memory, capture_id)
    y_position_anchor(memory, target, required_precision="refined")
    xz_position_anchor(memory, target, required_precision="fine")
    workflow_status = as_dict(memory.setdefault("workflow_status", {}))
    workflow_status[target] = {
        "run_id": run["run_id"],
        "status": "ready_for_final",
        "updated_at_utc": utc_now_text(),
        "latest_capture_revisions": {
            capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
            for capture_id in required_captures
        },
    }
    persist_memory(memory, params)
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "workflow_ready_for_final",
        "status": f"{target} workflow is ready for final placement",
        "move_count": 0,
        "run_id": run["run_id"],
    }


def require_workflow_ready(memory: JsonDict, target: str) -> JsonDict:
    run = require_active_run(memory)
    status = as_dict(as_dict(memory.get("workflow_status")).get(target))
    require_entity_run_id(status, run, f"{target} workflow status")
    if str(status.get("status") or "") != "ready_for_final":
        raise ValueError(f"{target} is not ready for final placement")
    latest_revisions = as_dict(status.get("latest_capture_revisions"))
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]:
        record = recorded_capture(memory, capture_id)
        expected_revision = int(latest_revisions.get(capture_id) or 0)
        if expected_revision != int(record.get("revision") or 0):
            raise ValueError(
                f"{target} workflow-ready state is stale for {capture_id}; "
                "mark the workflow ready again after its latest accepted capture"
            )
    return status


def final_ball_to_laser(params: JsonDict) -> JsonDict:
    memory = load_memory(params)
    run = require_active_run(memory)
    require_completed_final_transitions(memory, run)
    current_positions = required_machine_positions_payload(params)
    compact = {}
    for target in ("ball_1", "ball_2"):
        require_workflow_ready(memory, target)
        current_x, current_z = current_tracked_xz_um(
            memory, target, current_positions, required_precision="fine"
        )
        current_y = current_tracked_side_y_down_um(
            memory, target, current_positions, required_precision="refined"
        )
        compact[target] = {
            "machine_x_um": current_x,
            "machine_y_um": current_y,
            "machine_z_um": current_z,
        }
    targets = final_target_coordinates_um(memory)
    trench_span = final_trench_span_measurement(memory)
    placement_parameters = validate_placement_parameters_snapshot(
        run.get("placement_parameters"),
        "active_run.placement_parameters",
    )
    focal_length_um = positive_float(
        placement_parameters[FOCAL_LENGTH_BALL_LENS_KEY],
        FOCAL_LENGTH_BALL_LENS_KEY,
    )
    laser_overhead_um = nonnegative_float(
        placement_parameters[LASER_OVERHEAD_KEY],
        LASER_OVERHEAD_KEY,
    )
    target_spacing = targets["ball_2"]["machine_x_um"] - targets["ball_1"]["machine_x_um"]
    target_ball_surface_gap = target_spacing - DEFAULT_BALL_DIAMETER_UM
    residuals = {
        target: {axis: compact[target][axis] - targets[target][axis] for axis in MACHINE_AXES}
        for target in ("ball_1", "ball_2")
    }
    spacing = compact["ball_2"]["machine_x_um"] - compact["ball_1"]["machine_x_um"]
    recorded_at = utc_now_text()
    run["final_placement_recorded_at_utc"] = recorded_at
    run["final_capture_revisions"] = {
        capture_id: int(recorded_capture(memory, capture_id).get("revision") or 0)
        for target in ("ball_1", "ball_2")
        for capture_id in CAPTURE_ORDER_BY_TARGET[target]
    }
    result = {
        "schema_version": SCHEMA_VERSION,
        "ok": True,
        "action": "final_ball_to_laser_recorded",
        "status": "final ball positions relative to laser rectangle computed",
        "move_count": 0,
        "run_id": run["run_id"],
        "recorded_at_utc": recorded_at,
        "target_coordinates_um": deepcopy_json(targets),
        "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
        "placement_parameters": deepcopy_json(placement_parameters),
        "laser_short_edge_to_trench_right_measurement": deepcopy_json(trench_span),
        "measured_coordinates_um": compact,
        "coordinate_residuals_um": residuals,
        "measured_center_spacing_um": spacing,
        "target_center_spacing_um": target_spacing,
        "spacing_residual_um": spacing - target_spacing,
        "surface_gap_model_um": {
            "laser_short_edge_to_ball_1_surface_gap_um": focal_length_um,
            "ball_2_surface_to_trench_right_gap_um": focal_length_um,
            "trench_left_to_laser_short_edge_overhead_um": laser_overhead_um,
            "ball_surface_to_trench_floor_gap_um": 50.0,
            "ball_1_to_ball_2_surface_gap_um": target_ball_surface_gap,
        },
        "final_inspection_camera_pose_um": deepcopy_json(FINAL_INSPECTION_CAMERA_POSE_UM),
        "final_inspection_settings": deepcopy_json(FINAL_INSPECTION_SETTINGS),
        "final_inspection_pose_provenance": deepcopy_json(FINAL_INSPECTION_POSE_PROVENANCE),
    }
    memory["active_run"] = run
    memory["final_placement_diagnostics"] = deepcopy_json(result)
    # Any earlier inspection/evidence belongs to an older final calculation.
    memory["final_inspection"] = {}
    memory["final_placement_evidence"] = {}
    persist_memory(memory, params)
    return result


def export_default_data(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(DEFAULT_CLEANROOM_DATA, indent=2, sort_keys=True), encoding="utf-8")


def measurement_plan_snapshot() -> JsonDict:
    """A read-only snapshot of this module's geometry contract for human/documentation
    use.  Always derived from the constants above; never hand-edit the output file."""
    return {
        "schema_version": SCHEMA_VERSION,
        "description": (
            "Cleanroom ball-to-laser measurement contract, generated from "
            "cleanroom_workflow.py. This file is a snapshot for reference only; "
            "the Python module is the single source of truth."
        ),
        "generated_at_utc": utc_now_text(),
        "canonical_axes": {
            "units": "um",
            "fine_top_xz_view": {
                "image_x_px": "machine_x_um (positive toward the laser rectangle's long-axis, image right)",
                "image_y_px": "negative machine_z_um",
                "coordinate_convention": TOP_X_COORDINATE_CONVENTION,
                "construction_rule": (
                    "positive Z is the named P_bottom-to-P_top direction; positive X is its "
                    "clockwise image-plane normal and matches increasing Align_X"
                ),
                "line_endpoint_rule": "detected line endpoints are undirected and cannot select an axis sign",
            },
            "side_y_view": {
                "side_y_down_um": "zero is P_lasing_short and final ball-centre Y=0 sits there; the calibration distance is P_lasing_short to P_air_short and supplies scale only; the verified signed axis remains P_air_short to P_lasing_short so the 2.2.1/6.2.1 tower move maps downward correctly",
                "machine_y_um": "increases upward (confirmed against the real machine); opposite physical direction from side_y_down_um",
            },
        },
        "final_targets_um": {
            "reference_feature": "reviewed fine/zoomed laser short edge - TOP view is Machine X zero",
            "final_x_target_convention": FINAL_X_TARGET_CONVENTION,
            "ball_1": {
                "machine_x_rule": (
                    "ball_radius_um + focal_length_ball_lens_um from laser short-edge X zero"
                ),
                "default_machine_x_um": (
                    DEFAULT_BALL_RADIUS_UM + DEFAULT_FOCAL_LENGTH_BALL_LENS_UM
                ),
                "machine_y_um": 0.0,
                "machine_z_um": 0.0,
            },
            "ball_2": {
                "machine_x_rule": (
                    "measured_trench_left_to_trench_right_um minus laser_overhead_um "
                    "minus ball_radius_um minus focal_length_ball_lens_um"
                ),
                "machine_y_um": 0.0,
                "machine_z_um": 0.0,
            },
            "side_surface_gap_parameter": FOCAL_LENGTH_BALL_LENS_KEY,
            "default_side_surface_gap_um": DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
            "laser_overhead_parameter": LASER_OVERHEAD_KEY,
            "default_laser_overhead_um": DEFAULT_LASER_OVERHEAD_UM,
            "trench_right_measurement_source_capture_id": FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID,
        },
        "final_inspection_camera_pose_um": deepcopy_json(FINAL_INSPECTION_CAMERA_POSE_UM),
        "final_inspection_settings": deepcopy_json(FINAL_INSPECTION_SETTINGS),
        "final_inspection_pose_provenance": deepcopy_json(FINAL_INSPECTION_POSE_PROVENANCE),
        "optical_optimization_settings": deepcopy_json(OPTICAL_OPTIMIZATION_SETTINGS),
        "optical_optimization_settings_policy": {
            "apply": "once after accepted setup UI and before the first optimizer operation",
            "settle_delay_ms": OPTICAL_POST_SETUP_SETTLE_DELAY_MS,
            "evaluation_entrypoint_uses_this_preset": False,
        },
        "final_surface_gaps_um": {
            "laser_short_edge_to_ball_1_surface_gap": FOCAL_LENGTH_BALL_LENS_KEY,
            "ball_2_surface_to_trench_right_gap": FOCAL_LENGTH_BALL_LENS_KEY,
            "trench_left_to_laser_short_edge_overhead": LASER_OVERHEAD_KEY,
            "default_focal_length_ball_lens_um": DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
            "default_laser_overhead_um": DEFAULT_LASER_OVERHEAD_UM,
            "ball_surface_to_trench_floor_gap_um": 50.0,
        },
        "position_anchor_policy": {
            "current_position_rule": "active anchor plus every fresh QueryStage change; manual and commanded moves are included once",
            "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
            "fine_xz_anchor_convention": FINE_XZ_ANCHOR_CONVENTION,
            "y_precision_order": list(Y_ANCHOR_PRECISION_ORDER),
            "xz_precision_order": list(XZ_ANCHOR_PRECISION_ORDER),
            "coarse_xz_sources": deepcopy_json(COARSE_XZ_ANCHOR_SOURCE_CAPTURE),
            "coarse_y_sources": deepcopy_json(COARSE_Y_ANCHOR_SOURCE_CAPTURE),
            "refined_y_sources": deepcopy_json(Y_ANCHOR_SOURCE_CAPTURE),
            "fine_xz_reference_sources": deepcopy_json(XZ_ANCHOR_REFERENCE_CAPTURE),
            "fine_xz_ball_sources": deepcopy_json(XZ_ANCHOR_BALL_CAPTURE),
            "final_trench_right_source": FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID,
            "final_required_precision": {"machine_y_um": "refined", "machine_x_um": "fine", "machine_z_um": "fine"},
        },
        "run_memory_policy": {
            "run_id": "machine-local YYYYMMDDTHHMMSS timestamp plus the normalized operator run name; used identically for the evidence folder and every operational record",
            "active_run_contract_version": ACTIVE_RUN_CONTRACT_VERSION,
            "capture_contract_version": CAPTURE_CONTRACT_VERSION,
            "overlay_snapshot_schema_version": OVERLAY_SNAPSHOT_SCHEMA_VERSION,
            "start_rule": "begin_run preserves calibrations only and clears all previous run-scoped state",
            "top_x_convention_rule": (
                "runs and X/Z anchors must carry the current top-X coordinate convention; old or missing "
                "conventions are rejected and require a fresh run"
            ),
            "fine_xz_anchor_convention_rule": (
                "runs, capture contracts, and fine X/Z anchors must carry the current top-view-only "
                "Machine X/Z convention; old, missing, or side-derived Z conventions require a fresh run"
            ),
            "final_x_target_convention_rule": (
                "runs and capture contracts must carry the current final-X target convention; "
                "Ball 1 uses the run's Focal length ball lens surface gap from the laser short "
                "edge; Ball 2 uses the same gap from trench right after Laser overhead is "
                "subtracted from the measured trench-left/right span"
            ),
            "legacy_rule": "older schemas are rejected; this root contract has no compatibility converter",
            "motion_rule": "every movement-producing command rejects missing, completed, or mismatched active runs",
            "standalone_procedure_rule": (
                "optimization and evaluation may append independent procedure evidence to either an active or "
                "completed current run; repeated procedures of the same type are retained"
            ),
            "revision_rule": "run identity supplements rather than replaces source-capture revision checks",
            "final_rule": "both workflow-ready snapshots must match the latest accepted active-run revisions before final placement",
            "calibration_rule": "calibrations carry no run_id and remain reusable across runs",
            "entry_rule": "each ball accepts its fresh arbitrary active-tower pose once per active run; a second entry request is rejected instead of reusing the daily offset",
            "measurement_scale_rule": (
                "Start Run asks once for the top laser short-edge and side lasing-to-air reference distances; "
                "the digest-bound values are locked for every capture, retake, revision, and ball in that run"
            ),
            "placement_parameters_rule": (
                "Start Run asks once for Focal length ball lens; the digest-bound value is locked "
                "for both final-placement calculations and previews in that run"
            ),
        },
        "measurement_scale_policy": {
            "schema_version": MEASUREMENT_SCALE_SCHEMA_VERSION,
            "defaults": measurement_scale_snapshot(),
            "ui": "the single Start Run dialog; no per-capture scale editor",
            "valid_values": "finite positive micrometres",
            "top_reference": "reviewed top-view laser short edge",
            "side_reference": "reviewed side-view lasing-to-air height",
            "dynamic_side_coordinates": {
                "air_edge_side_y_down_um": "-side_view_lasing_to_air_height_um",
                "coarse_target_side_y_down_um": "air edge minus coarse approach",
                "rise_target_side_y_down_um": "air edge minus rise clearance minus ball radius",
            },
            "independent_constants": [
                "ball_diameter_um",
                "trench_side_surface_gap_um",
            ],
        },
        "placement_parameters_policy": {
            "schema_version": PLACEMENT_PARAMETERS_SCHEMA_VERSION,
            "defaults": placement_parameters_snapshot(),
            "ui_labels": {
                FOCAL_LENGTH_BALL_LENS_KEY: "Focal length ball lens (um)",
                LASER_OVERHEAD_KEY: "Laser overhead (um)",
            },
            "ui": "the single Start Run dialog; no per-capture placement editor",
            "valid_values": {
                FOCAL_LENGTH_BALL_LENS_KEY: "finite positive micrometres",
                LASER_OVERHEAD_KEY: "finite nonnegative micrometres",
            },
            "final_target_rule": (
                "Ball 1 surface is this distance from the laser short edge; Ball 2 surface is "
                "this distance left of the dynamically measured trench-right edge after the "
                "trench-left/right span is reduced by Laser overhead"
            ),
        },
        "accepted_capture_evidence_policy": {
            "operational_use": True,
            "save_trigger": "final accepted Submit only; Retake creates no evidence",
            "relative_folder": "cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###",
            "files": ["raw_image.bmp", "annotated_image.png", "review.json", "checkpoint.json"],
            "manifest": "run-level manifest indexes historical and latest capture revisions",
            "failure_rule": "warn the operator after operational memory is committed; do not stop the workflow",
        },
        "capture_timing_policy": {
            "capture_settings_settle_delay_ms": CAPTURE_SETTINGS_SETTLE_DELAY_MS,
            "manual_position_settings_settle_delay_ms": MANUAL_POSITION_SETTINGS_SETTLE_DELAY_MS,
            "final_inspection_settings_settle_delay_ms": FINAL_INSPECTION_SETTINGS_SETTLE_DELAY_MS,
            "optical_post_setup_settle_delay_ms": OPTICAL_POST_SETUP_SETTLE_DELAY_MS,
            "delay_placement": "after settings are commanded for the initial capture; Retake and post-autofocus recapture preserve live settings",
            "autofocus_settle_delay_ms": 50,
            "scope": "active capture, autofocus, resume/load, manual-entry, and replay setting paths",
        },
        "camera_centering_policy": {
            "source_to_zoom_capture": deepcopy_json(CAMERA_CENTERING_DESTINATION_BY_SOURCE),
            "fine_top_lateral_pose_and_zoom_preserved_through": deepcopy_json(CAMERA_CENTERING_PRESERVE_THROUGH),
            "camera_y_by_capture_um": {
                capture_id: capture_camera_pose(DEFAULT_CLEANROOM_DATA, capture_id).get("machine_y_um")
                for capture_ids in CAPTURE_ORDER_BY_TARGET.values()
                for capture_id in capture_ids
            },
            "effective_zoom_by_capture_um": {
                capture_id: capture_settings(DEFAULT_CLEANROOM_DATA, capture_id).get("zoom_um")
                for capture_ids in CAPTURE_ORDER_BY_TARGET.values()
                for capture_id in capture_ids
            },
            "prediction_rule": (
                "2.1.2B/6.1.2B combine their paired R/B coarse-top X with paired R/B side Y to reach 3.1.1R/7.1.1R; "
                "3.1.1B/7.1.1B recenter the camera for 3.1.2R/7.1.2R; both balls' fine-top B sources use "
                "the midpoint between the reviewed ball center and rectangle short-edge center. "
                "Calculated recenter previews use a crosshair and direction arrow; zoom-only actions have text and no fabricated field-of-view marker."
            ),
            "target_rule": "absolute Camera_X/Camera_Z target is calculated and remembered when the source capture is accepted",
            "current_pose_rule": "fresh current pose is used only to report the pending absolute move delta; it never rebases the remembered target",
            "camera_y_rule": (
                "R captures may command their configured Camera-Y seed as part of the existing view setup. "
                "The paired B capture commands no setup pose and inherits live Camera X/Z, Zoom, and Camera Y. "
                "Only the mandatory fine-side and fine-top R/B IDs run Camera-Y autofocus."
            ),
            "zoom_rule": "R establishes the logical view Zoom; its paired B capture inherits it without a new Zoom command",
            "retake_rule": "The capture exposure and illumination preset is commanded only on the way into the first image; Retake, post-autofocus recapture, and autofocus-failure retake keep the lighting the operator currently has selected, record non-blocking readbacks, and move no camera, zoom, or tower axis",
        },
        "rb_capture_contract": {
            "capture_id_scheme": CAPTURE_ID_SCHEME,
            "capture_contract_version": CAPTURE_CONTRACT_VERSION,
            "naming_rule": "R records contain rectangle line roles only; B records contain exactly the matching ball role; no old combined capture ID is translated at runtime",
            "pair_pose_rule": "B inherits Camera X/Z and Zoom from R; Camera Y may differ after independent autofocus and no new pair-pose blocker is introduced",
            "measurement_rule": "calculations combine the accepted R lines with the accepted B ball center in raw pixel coordinates and bind both revisions and hashes",
            "autofocus_review_rule": (
                "3.1.2R/B, 4.1.3R, 4.1.4B, 7.1.2R/B, 8.1.3R, and 8.1.4B use the first frame only to review/edit the yellow scoring ROI, then automatically autofocus Camera_Y and review a fresh same-ID frame; all other captures bypass autofocus"
            ),
        },
        "physical_constants_um": {
            "ball_diameter_um": DEFAULT_BALL_DIAMETER_UM,
            "ball_radius_um": DEFAULT_BALL_RADIUS_UM,
            "trench_side_surface_gap_um": TRENCH_SIDE_SURFACE_GAP_UM,
            "coarse_approach_above_air_edge_um": COARSE_APPROACH_ABOVE_AIR_EDGE_UM,
            "rise_and_clear_surface_clearance_um": RISE_AND_CLEAR_SURFACE_CLEARANCE_UM,
            "laser_clearance_um": LASER_CLEARANCE_UM,
            "ball_1_park_delta_y_um": BALL_1_PARK_DELTA_Y_UM,
            "ball_1_park_delta_z_um": BALL_1_PARK_DELTA_Z_UM,
            "rise_and_clear_x_clearance_um": RISE_AND_CLEAR_X_CLEARANCE_UM,
            "entry_clearance_above_entry_target_um": ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
            "ball_2_entry_machine_y_bias_um": BALL_2_ENTRY_MACHINE_Y_BIAS_UM,
        },
        "motion_ordering_policy": {
            "principle": "raise to clearance Y before lateral X/Z motion; lower Y only after lateral motion is committed",
            "coarse_to_trench_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "rise_and_clear_laser_axis_order": ["machine_y_um", "machine_x_um", "machine_z_um"],
            "ball_1_park_axis_order": ["machine_y_um", "machine_z_um"],
            "ball_1_park_rule": "after 4.1.4B, command fresh relative Align_Y1 +1500 um then Align_Z1 +1500 um, with normal waits and readbacks; no Ball 1 X move and no Ball 2 park",
            "final_place_axis_order": ["machine_x_um", "machine_z_um", "machine_y_um"],
            "final_ball_order": [TRANSITION_SPECS[transition_id]["target"] for transition_id in FINAL_PLACEMENT_TRANSITION_ORDER],
            "combined_workflow_order": "Ball 1 entry, Ball 2 entry, Ball 1 R/B and park, Ball 2 R/B, Ball 2 final placement, Ball 1 final placement, final inspection, complete run",
            "entry_axis_order": ["machine_y_um", "machine_z_um", "machine_x_um", "machine_y_um"],
            "entry_move_rule": (
                "apply a Ball-2-only +400 um Machine-Y bias after the daily offset; raise Align_Y "
                "to the resulting entry target plus 20000 um; move offset-adjusted entry Z before "
                "entry X; then lower Align_Y to the biased entry Y by exactly 20000 um"
            ),
            "manual_calibration_approach_rule": (
                "1.0 and 5.0 first elevate the active tower to calibration Y plus 20000 um, "
                "then restore camera/Zoom and active-arm Z/X while elevated, and finally "
                "lower 15000 um to finish 5000 um above the canonical 1.1/5.1 Y"
            ),
        },
        "dispatch_commands": [
            "init",
            "begin_run",
            "require_active_run",
            "complete_run",
            "record_calibration",
            "require_calibration",
            "next_entry_move",
            "record_capture",
            "next_camera_center_move",
            "next_transition_move",
            "record_applied_move",
            "validate_stage_readback",
            "validate_safe_position_relative_move",
            "validate_setting_readbacks",
            "mark_workflow_ready",
            "final_ball_to_laser",
        ],
    }


def export_measurement_plan(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(measurement_plan_snapshot(), indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":  # pragma: no cover - local manual bridge.
    incoming = json.loads(sys.stdin.read() or "{}")
    print(json.dumps(dispatch(incoming), indent=2))
