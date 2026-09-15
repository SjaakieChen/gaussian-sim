"""Existing ball/capture settings and coordinate conventions; values are unchanged."""
from __future__ import annotations

import copy
from typing import Any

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


LASER_RECTANGLE_SHORT_EDGE_UM = 500.0


LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM = 150.0


MEASUREMENT_SCALE_SCHEMA_VERSION = 1


TOP_VIEW_SCALE_REFERENCE_KEY = "top_view_laser_short_edge_um"


SIDE_VIEW_SCALE_REFERENCE_KEY = "side_view_lasing_to_air_height_um"


DEFAULT_MEASUREMENT_SCALE_REFERENCES_UM = {
    TOP_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SHORT_EDGE_UM,
    SIDE_VIEW_SCALE_REFERENCE_KEY: LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
}


PLACEMENT_PARAMETERS_SCHEMA_VERSION = 4


BALL_DIAMETER_KEY = "ball_diameter_um"


BALL_REFRACTIVE_INDEX_KEY = "ball_refractive_index"
DEFAULT_BALL_REFRACTIVE_INDEX = 1.760
BALL_FOCAL_LENGTH_FORMULA_KEY = "ball_focal_length_formula"
BALL_FOCAL_LENGTH_FORMULA = "ball_lens_back_focal_length_in_air_v1"
BALL_FOCAL_LENGTH_ROUNDING_KEY = "ball_focal_length_rounding"
BALL_FOCAL_LENGTH_ROUNDING = "nearest_whole_um_half_up"


# Schema 2 evidence always describes the original 500 um balls and right-wall
# coarse parking, independently of the defaults chosen for a new run.
LEGACY_BALL_DIAMETER_UM = 500.0


BALL_2_COARSE_POLICY_KEY = "ball_2_coarse_policy"
BALL_2_COARSE_POLICY = "trench_left_gap_clamped_v1"
BALL_2_COARSE_LEFT_SURFACE_GAP_KEY = "ball_2_coarse_left_surface_gap_um"
BALL_2_COARSE_LEFT_SURFACE_GAP_UM = 678.0
BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_KEY = "ball_2_coarse_min_right_surface_gap_um"
BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_UM = 150.0


FOCAL_LENGTH_BALL_LENS_KEY = "focal_length_ball_lens_um"


DEFAULT_FOCAL_LENGTH_BALL_LENS_UM = 39.0


LASER_OVERHEAD_KEY = "laser_overhead_um"


DEFAULT_LASER_OVERHEAD_UM = 50.0


TRENCH_SIDE_SURFACE_GAP_UM = 150.0


RISE_AND_CLEAR_SURFACE_CLEARANCE_UM = 700.0


DEFAULT_OVERHANG_UM = 50.0


MIN_SIDE_CALIBRATION_LENGTH_PX = 3.0


AIR_EDGE_SIDE_Y_DOWN_UM = -LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM


LASER_CLEARANCE_UM = 100.0


BALL_1_PARK_DELTA_Y_UM = 1500.0


BALL_1_PARK_DELTA_Z_UM = 1500.0


RISE_AND_CLEAR_X_CLEARANCE_UM = 100.0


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


TOP_VIEW_LINE_ROLES = FINE_TOP_VIEW_LINE_ROLES


SIDE_VIEW_LINE_ROLES = (
    "laser_lasing_edge_sideview",
    "laser_air_edge_sideview",
    "laser_short_edge_sideview",
)


FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID = "6.1.1R"


FINAL_X_TARGET_CONVENTION = (
    "fine_laser_short_edge_ball1__trench_span_minus_overhead_ball2_v5"
)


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


OPTICAL_OPTIMIZATION_SETTINGS = {
    "exposure_source": "current_camera_readback",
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


COARSE_XZ_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.1.1B", "ball_2": "6.1.1B"}


COARSE_Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "2.1.2B", "ball_2": "6.1.2B"}


Y_ANCHOR_SOURCE_CAPTURE = {"ball_1": "3.1.2B", "ball_2": "7.1.2B"}


XZ_ANCHOR_REFERENCE_CAPTURE = {"ball_1": "4.1.3R", "ball_2": "8.1.3R"}


XZ_ANCHOR_BALL_CAPTURE = {"ball_1": "4.1.4B", "ball_2": "8.1.4B"}


Y_ANCHOR_PRECISION_ORDER = ("coarse", "refined")


XZ_ANCHOR_PRECISION_ORDER = ("coarse", "fine")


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
    {"operator_reviewed_yellow", "operator_reviewed_yellow_rectangle", "operator_reviewed_selection", "operator_drawn_rectangle"}
)


CAPTURE_CONTRACT_VERSION = 9


CAPTURE_ID_SCHEME = "cleanroom_r_b_capture_ids_v2"


ACTIVE_RUN_CONTRACT_VERSION = 6


OVERLAY_SNAPSHOT_SCHEMA_VERSION = 2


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
