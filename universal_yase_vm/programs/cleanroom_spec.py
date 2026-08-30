"""Snapshot of the active cleanroom constants used by the universal demo.

This module is intentionally independent from ``cleanroom code`` at runtime.
The source paths and meanings are recorded in ``SOURCE_PROVENANCE``.  It is a
workflow example for the universal API, not a replacement for machine
commissioning or the active cleanroom detector.
"""

from __future__ import annotations

SOURCE_PROVENANCE = {
    "source": "cleanroom code/python_env/cleanroom_workflow.py",
    "captured_on": "2026-08-26",
    "capture_id_scheme": "cleanroom_r_b_capture_ids_v2",
    "notes": "New R/B names only; no historical capture-ID mapping.",
}

BALL_RADIUS_UM = 250.0
LASER_TOP_HEIGHT_UM = 500.0
LASER_SIDE_HEIGHT_UM = 150.0
TRENCH_SIDE_SURFACE_GAP_UM = 150.0
AIR_EDGE_SIDE_Y_DOWN_UM = -150.0
COARSE_APPROACH_ABOVE_AIR_EDGE_UM = 50.0
COARSE_TARGET_SIDE_Y_DOWN_UM = -200.0
RISE_AND_CLEAR_SURFACE_CLEARANCE_UM = 700.0
RISE_TARGET_SIDE_Y_DOWN_UM = -1100.0
RISE_X_TARGET_UM = -300.0
LASER_CLEARANCE_UM = 100.0
BALL_1_PARK_DELTA_Z_UM = 500.0
ENTRY_CLEARANCE_UM = 20000.0
BALL_2_ENTRY_MACHINE_Y_BIAS_UM = 400.0
CAPTURE_SETTLE_MS = 200
FINAL_TARGETS_UM = {
    "ball_1": {"machine_x_um": 339.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
    "ball_2": {"machine_x_um": 989.0, "machine_y_um": 0.0, "machine_z_um": 0.0},
}
FINAL_INSPECTION_CAMERA_POSE_UM = {
    "Camera_X": -36967.5,
    "Camera_Y": -45371.25,
    "Camera_Z": -96066.75,
    "Zoom": 5000.0,
}
FINAL_INSPECTION_SETTINGS = {
    "cam_12_ExpTime": 24955.0,
    "Illu_Coax": 0.3,
    "Illu_1": 0.9,
    "Illu_2": 0.9,
}

STORED_POSITIONS = {
    "ball_1_calibration": {
        "Align_X1": -26622.991842,
        "Align_Y1": 11199.999301,
        "Align_Z1": 50397.838237,
    },
    "ball_1_entry": {
        "Align_X1": 4376.941408,
        "Align_Y1": 12699.999263,
        "Align_Z1": 14398.140471,
    },
    "ball_2_calibration": {
        "Align_X2": 35300.00183,
        "Align_Y2": 11599.981292,
        "Align_Z2": -34100.009371,
    },
    "ball_2_entry": {
        "Align_X2": 499.948286,
        "Align_Y2": 12599.939334,
        "Align_Z2": -14899.891906,
    },
}

CAPTURE_ORDER = {
    "ball_1": [
        "2.1.1R", "2.1.1B", "2.1.2R", "2.1.2B", "2.2.1",
        "3.1.1R", "3.1.1B", "3.1.2R", "3.1.2B",
        "4.1.1R", "4.1.1B", "4.1.2R", "4.1.2B", "4.1.3R", "4.1.4B",
    ],
    "ball_2": [
        "6.1.1R", "6.1.1B", "6.1.2R", "6.1.2B", "6.2.1",
        "7.1.1R", "7.1.1B", "7.1.2R", "7.1.2B",
        "8.1.1R", "8.1.1B", "8.1.2R", "8.1.2B", "8.1.3R", "8.1.4B",
    ],
}

CAPTURE_VIEW = {
    "2.1.1R": "coarse_top", "2.1.1B": "coarse_top",
    "2.1.2R": "coarse_side", "2.1.2B": "coarse_side", "2.2.1": "side_confirm",
    "3.1.1R": "side_zoom_intermediate", "3.1.1B": "side_zoom_intermediate",
    "3.1.2R": "side_zoom_refine", "3.1.2B": "side_zoom_refine",
    "4.1.1R": "top_ball_and_laser_confirm", "4.1.1B": "top_ball_and_laser_confirm",
    "4.1.2R": "top_half_zoom", "4.1.2B": "top_half_zoom",
    "4.1.3R": "fine_top_laser", "4.1.4B": "fine_top_ball",
    "6.1.1R": "coarse_top", "6.1.1B": "coarse_top",
    "6.1.2R": "coarse_side", "6.1.2B": "coarse_side", "6.2.1": "side_confirm",
    "7.1.1R": "side_zoom_intermediate", "7.1.1B": "side_zoom_intermediate",
    "7.1.2R": "side_zoom_refine", "7.1.2B": "side_zoom_refine",
    "8.1.1R": "top_ball_and_laser_confirm", "8.1.1B": "top_ball_and_laser_confirm",
    "8.1.2R": "top_half_zoom", "8.1.2B": "top_half_zoom",
    "8.1.3R": "fine_top_laser", "8.1.4B": "fine_top_ball",
}

CAMERA_POSE = {
    "coarse_top": {"Camera_X": -38997.0, "Camera_Y": -45495.75, "Camera_Z": -97694.25, "Zoom": 0.0},
    "coarse_side": {"Camera_X": -38997.0, "Camera_Y": -45495.75, "Camera_Z": -97694.25, "Zoom": 0.0},
    "side_confirm": {"Camera_X": -38997.0, "Camera_Y": -45996.0, "Camera_Z": -97694.0, "Zoom": 0.0},
    "side_zoom_intermediate": {"Camera_X": -38997.0, "Camera_Y": -47798.0, "Camera_Z": -97694.0, "Zoom": 2000.0},
    "side_zoom_refine": {"Camera_X": -38997.0, "Camera_Y": -47798.0, "Camera_Z": -97694.0, "Zoom": 4500.0},
    "top_ball_and_laser_confirm": {"Camera_X": -38997.0, "Camera_Y": -45095.0, "Camera_Z": -97694.0, "Zoom": 0.0},
    "top_half_zoom": {"Camera_X": -38997.0, "Camera_Y": -44997.0, "Camera_Z": -97694.0, "Zoom": 2000.0},
    "fine_top_laser": {"Camera_Y": -44997.0, "Zoom": 4000.0},
    "fine_top_ball": {"Camera_Y": -44997.0, "Zoom": 4000.0},
}

LIGHTING = {
    "coarse_top": (200000.0, 0.05, 0.0, 0.0),
    "coarse_side": (200000.0, 0.05, 0.0, 0.0),
    "side_confirm": (10990.0, 0.9, 0.9, 0.9),
    "side_zoom_intermediate": (100000.0, 0.2, 0.0, 0.0),
    "side_zoom_refine": (200000.0, 0.2, 0.0, 0.0),
    "top_ball_and_laser_confirm": (100000.0, 0.2, 0.0, 0.0),
    "top_half_zoom": (100000.0, 0.2, 0.0, 0.0),
    "fine_top_laser": (200000.0, 0.2, 0.0, 0.0),
    "fine_top_ball": (75005.0, 0.9, 0.0, 0.0),
}

ROLE_SPECS = {
    capture_id: ([] if not capture_id.endswith(("R", "B")) else (
        ["rectangle_lines"] if capture_id.endswith("R") else [
            ("ball_1" if capture_id[0] in "234" else "ball_2") + "_circle"
        ]
    ))
    for captures in CAPTURE_ORDER.values()
    for capture_id in captures
}

CAMERA_STAGE_NAMES = ("Camera_X", "Camera_Y", "Camera_Z", "Zoom")
ALIGN_STAGE_NAMES = ("Align_X1", "Align_Y1", "Align_Z1", "Align_X2", "Align_Y2", "Align_Z2")
ALL_STAGE_NAMES = CAMERA_STAGE_NAMES + ALIGN_STAGE_NAMES
