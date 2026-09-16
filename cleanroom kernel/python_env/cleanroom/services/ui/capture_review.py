"""Cleanroom capture review UI.

The UI never talks to the camera or stages. A retake request closes the UI and
returns ``{"action": "retake_requested"}``; YASE then loops back through
QueryStage, Grab, QueryStage, and IMAQWriteFile so the next reviewed image has
fresh machine coordinates.
"""

from __future__ import annotations

from cleanroom.services.paths import python_root

import hashlib
import importlib.util
import json
import math
import shutil
import struct
import subprocess
import sys
import tempfile
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable

from cleanroom.programs.ball_alignment import (
    CAMERA_CENTERING_DESTINATION_BY_SOURCE,
    CAPTURE_FOCUS_POLICY,
    CAPTURE_ORDER_BY_TARGET,
    CAPTURE_SPECS,
    FOCAL_LENGTH_BALL_LENS_KEY,
    LASER_OVERHEAD_KEY,
    OVERLAY_SNAPSHOT_SCHEMA_VERSION,
    ROLE_SPECS,
    capture_settings,
    circle_for_role,
    combine_review_sessions,
    confirmed_roles,
    camera_center_prediction,
    capture_camera_pose,
    load_cleanroom_data,
    laser_short_edge_to_trench_right_measurement,
    measurement_scale_snapshot,
    placement_parameters_snapshot,
    rise_and_clear_target_side_y_down_um,
    SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS,
    side_center_y_down_um,
    side_geometry,
    top_line_frame,
    validate_measurement_scale_snapshot,
    validate_placement_parameters_snapshot,
)
from cleanroom.domain.ball_geometry import ball_radius_um
from cleanroom.services.vision.rb import (
    CyanTrenchRightDetection,
    LabYellowCircle,
    LabYellowRectangle,
    detect_cyan_trench_right,
    detect_lab_target,
)


JsonDict = dict[str, Any]

DEFAULT_COLOR = "#808080"
CONFIRMED_COLOR = "#ffd23f"
DETECTED_COLOR = "#39c96b"
SELECTED_COLOR = "#ff2a6d"
PREVIEW_COLOR = "#27a4ff"
NEXT_POSITION_COLOR = "#ff4fd8"
CAMERA_TARGET_COLOR = "#2787ff"
LOADED_SEED_COLOR = "#2f7df6"
GEOMETRY_COLOR = "#ff3b30"
FIXED_SCALE_COLOR = "#00d4ff"
CYAN_SEGMENT_COLOR = "#00e5ff"
YELLOW_GEOMETRY_COLOR = "#ffe14a"
CANVAS_BG = "#111111"
ROI_COLORS = {"circle": "#00c8ff", "edges": "#ffd23f"}
MAX_VIEW_SCALE = 2.0
DETECTED_OVERLAY_WIDTH = 2
SELECTED_OVERLAY_WIDTH = 3
CONFIRMED_OVERLAY_WIDTH = 3
PROPOSAL_DASH = (4, 3)
NEXT_POSITION_OVERLAY_WIDTH = 4
DETECTION_HIT_WIDTH_PX = 12.0
SAVED_ROLE_PREFIX = "[saved] "
YELLOW_CONFIRMED_SOURCES = frozenset(
    {
        "operator_accepted_cyan_supported_yellow",
        "operator_accepted_independent_cyan_upper_right_proposal",
    }
)

SIDE_VIEW_CAPTURE_IDS = frozenset(
    capture_id
    for capture_id, spec in CAPTURE_SPECS.items()
    if "side" in str(spec.get("view") or "")
)
TOWER_MOVEMENT_PREVIEW_IDS = frozenset({"2.1.2B", "3.1.2B", "4.1.4B", "6.1.2B", "7.1.2B", "8.1.4B"})
CAMERA_MOVEMENT_PREVIEW_IDS = frozenset({"2.2.1", "3.1.1B", "4.1.1B", "4.1.2B", "6.2.1", "7.1.1B", "8.1.1B", "8.1.2B"})
MOVEMENT_PREVIEW_IDS = TOWER_MOVEMENT_PREVIEW_IDS | CAMERA_MOVEMENT_PREVIEW_IDS
NEXT_ZOOM_CAPTURE_BY_SOURCE = {
    "2.2.1": "3.1.1R",
    "3.1.1B": "3.1.2R",
    "3.1.2B": "4.1.1R",
    "4.1.1B": "4.1.2R",
    "4.1.2B": "4.1.3R",
    "6.2.1": "7.1.1R",
    "7.1.1B": "7.1.2R",
    "7.1.2B": "8.1.1R",
    "8.1.1B": "8.1.2R",
    "8.1.2B": "8.1.3R",
}
NEXT_CAPTURE_BY_SOURCE = {
    capture_id: capture_ids[index + 1]
    for capture_ids in CAPTURE_ORDER_BY_TARGET.values()
    for index, capture_id in enumerate(capture_ids[:-1])
}
DEMO_CAPTURE_ORDER = tuple(
    capture_id
    for target in ("ball_1", "ball_2")
    for capture_id in CAPTURE_ORDER_BY_TARGET[target]
)
DEMO_MOVE_LABELS = {
    capture_id: f"{str(spec['target']).replace('_', ' ').title()} {spec['view']} {spec['target_kind']} review"
    for capture_id, spec in CAPTURE_SPECS.items()
}
DEMO_MOVE_LABELS.update({
    "2.2.1": "Ball 1 wide side visual confirmation",
    "6.2.1": "Ball 2 wide side visual confirmation",
})

DETECTION_IMPORT_ERROR: str | None = None
try:
    # Load the deployed sibling by path. The repository also contains a
    # development module with the same basename; reusing that cached module
    # makes behavior depend on import order.
    _vision_module_name = "_cleanroom_active_vision_recognition_lab"
    _vision_module = sys.modules.get(_vision_module_name)
    if _vision_module is None:
        _vision_path = python_root() / "cleanroom" / "services" / "ui" / "vision_lab.py"
        _vision_spec = importlib.util.spec_from_file_location(_vision_module_name, _vision_path)
        if _vision_spec is None or _vision_spec.loader is None:
            raise ImportError(f"cannot load active Vision Lab from {_vision_path}")
        _vision_module = importlib.util.module_from_spec(_vision_spec)
        sys.modules[_vision_module_name] = _vision_module
        _vision_spec.loader.exec_module(_vision_module)

    DEFAULT_GEOMETRY_SENSITIVITY = _vision_module.DEFAULT_GEOMETRY_SENSITIVITY
    GEOMETRY_RECOGNIZER_NAMES = _vision_module.GEOMETRY_RECOGNIZER_NAMES
    RECOGNIZERS = _vision_module.RECOGNIZERS
    VisionROI = _vision_module.VisionROI
    clamp_geometry_sensitivity = _vision_module.clamp_geometry_sensitivity
    read_grayscale_image = _vision_module.read_grayscale_image
    recognize_cleanroom_defaults = _vision_module.recognize_cleanroom_defaults
    recognize_shapes = _vision_module.recognize_shapes
    vision_circle_to_dict = _vision_module.vision_circle_to_dict
    vision_line_to_dict = _vision_module.vision_line_to_dict
    vision_roi_to_dict = _vision_module.vision_roi_to_dict
except Exception as exc:  # pragma: no cover - depends on local CV stack.
    DETECTION_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
    DEFAULT_GEOMETRY_SENSITIVITY = 0.65
    GEOMETRY_RECOGNIZER_NAMES = ()
    RECOGNIZERS = ()
    VisionROI = None  # type: ignore[assignment]


DEMO_AUTOMATIC_ALGORITHM_LABEL = "Automatic (cleanroom defaults)"


ROLE_SHAPE_KIND = {
    "laser_top_long_edge_topview": "line",
    "laser_bottom_long_edge_topview": "line",
    "laser_short_edge_topview": "line",
    "trench_left_laser_topview": "line",
    "trench_side_right": "line",
    "laser_lasing_edge_sideview": "line",
    "laser_air_edge_sideview": "line",
    "laser_short_edge_sideview": "line",
}

ROLE_DISPLAY_LABELS = {
    "ball_1_gross_ball": "Ball 1 gross ball - TOP view",
    "ball_1_top_ball": "Ball 1 fine ball - TOP view",
    "ball_1_side_ball": "Ball 1 ball - SIDE view",
    "ball_2_gross_ball": "Ball 2 gross ball - TOP view",
    "ball_2_top_ball": "Ball 2 fine ball - TOP view",
    "ball_2_side_ball": "Ball 2 ball - SIDE view",
    "laser_top_long_edge_topview": "Laser top long edge - TOP view",
    "laser_bottom_long_edge_topview": "Laser bottom long edge - TOP view",
    "laser_short_edge_topview": "Laser short edge - TOP view (fine Machine X zero)",
    "trench_left_laser_topview": "Trench left (laser) - TOP view",
    "trench_side_right": "Trench right edge - TOP view",
    "laser_lasing_edge_sideview": "Laser lasing edge - SIDE view",
    "laser_air_edge_sideview": "Laser air edge - SIDE view",
    "laser_short_edge_sideview": "Laser short edge - SIDE view",
}


def autofocus_ball_role(capture_id: str) -> str | None:
    """Return the one operational ball role suitable for autofocus, if any."""

    roles = ROLE_SPECS.get(capture_id, [])
    for suffix in ("_top_ball", "_gross_ball", "_side_ball"):
        for role in roles:
            if role.endswith(suffix):
                return role
    return None


def autofocus_enabled(capture_id: str) -> bool:
    return bool(CAPTURE_FOCUS_POLICY.get(capture_id, {}).get("enabled"))


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def role_shape_kind(role: str) -> str:
    if role in ROLE_SHAPE_KIND:
        return ROLE_SHAPE_KIND[role]
    if "ball" in role:
        return "circle"
    raise ValueError(f"unknown role shape kind for {role}")


def role_display_label(role: str) -> str:
    return ROLE_DISPLAY_LABELS.get(role, role)


def role_selector_label(role: str, saved_roles: set[str] | frozenset[str]) -> str:
    label = role_display_label(role)
    return f"{SAVED_ROLE_PREFIX}{label}" if role in saved_roles else label


def strip_saved_role_prefix(label: str) -> str:
    value = str(label).strip()
    if value.startswith(SAVED_ROLE_PREFIX):
        return value[len(SAVED_ROLE_PREFIX) :].strip()
    return value


def role_short_label(role: str) -> str:
    label = role_display_label(role)
    return label.replace(" - ", "\n")


def demo_capture_label(capture_id: str) -> str:
    move_label = DEMO_MOVE_LABELS.get(capture_id, str(CAPTURE_SPECS.get(capture_id, {}).get("view") or "review"))
    return f"{capture_id} - {move_label}"


def settings_text(data: JsonDict, capture_id: str, request: JsonDict | None = None) -> str:
    settings = capture_settings(data, capture_id)
    request = request or {}
    # Retake skips the initial preset: the operator may have changed outputs.
    # Never borrow an earlier image's readbacks when switching demo captures.
    fields = {"exposure": "actual_exposure", "Illu_Coax": "actual_Illu_Coax",
              "Illu_1": "actual_Illu_1", "Illu_2": "actual_Illu_2", "zoom_um": "after_zoom_um"}
    observed = request.get("capture_id") == capture_id and any(
        request.get(field) is not None for field in fields.values()
    )
    if observed:
        settings = {key: request.get(field) if request.get(field) is not None else "unavailable"
                    for key, field in fields.items()}
    return (
        f"{'At capture' if observed else 'Preset'} · Exposure {settings.get('exposure')}  "
        f"Zoom {settings.get('zoom_um')}  "
        f"Lights {settings.get('Illu_Coax')}/{settings.get('Illu_1')}/{settings.get('Illu_2')}"
    )


def roi_kind_for_shape_kind(shape_kind: str) -> str:
    if shape_kind == "line":
        return "edges"
    if shape_kind == "circle":
        return "circle"
    raise ValueError(f"unsupported cleanroom shape kind: {shape_kind}")


def roi_kind_for_role(role: str) -> str:
    return roi_kind_for_shape_kind(role_shape_kind(role))


def role_count_status(capture_id: str, confirmed_roles: set[str]) -> str:
    required = ROLE_SPECS[capture_id]
    done = len([role for role in required if role in confirmed_roles])
    return f"roles set: {done}/{len(required)}"


def roi_count_status(capture_id: str, saved_roles: set[str]) -> str:
    required = ROLE_SPECS[capture_id]
    done = len([role for role in required if role in saved_roles])
    return f"ROIs saved: {done}/{len(required)}"


def circle_shape_from_center_drag(start: tuple[float, float], end: tuple[float, float]) -> JsonDict:
    radius = math.hypot(end[0] - start[0], end[1] - start[1])
    return {
        "x": float(start[0]),
        "y": float(start[1]),
        "radius": float(radius),
        "score": 1.0,
        "label": "hand-drawn circle",
    }


def circle_roi_from_center_drag(start: tuple[float, float], end: tuple[float, float]) -> JsonDict:
    radius = math.hypot(end[0] - start[0], end[1] - start[1])
    return {
        "kind": "circle",
        "x1": float(start[0] - radius),
        "y1": float(start[1] - radius),
        "x2": float(start[0] + radius),
        "y2": float(start[1] + radius),
        "orientation": "right",
    }


def line_shape_from_drag(start: tuple[float, float], end: tuple[float, float]) -> JsonDict:
    return {
        "x1": float(start[0]),
        "y1": float(start[1]),
        "x2": float(end[0]),
        "y2": float(end[1]),
        "score": 1.0,
        "label": "hand-drawn line",
    }


def box_roi_from_drag(kind: str, start: tuple[float, float], end: tuple[float, float]) -> JsonDict:
    left, right = sorted((float(start[0]), float(end[0])))
    top, bottom = sorted((float(start[1]), float(end[1])))
    return {"kind": kind, "x1": left, "y1": top, "x2": right, "y2": bottom, "orientation": "right"}


def roi_width_height(roi: JsonDict) -> tuple[float, float]:
    return abs(float(roi["x2"]) - float(roi["x1"])), abs(float(roi["y2"]) - float(roi["y1"]))


def roi_covers_full_image(roi: JsonDict, image_size: tuple[int, int]) -> bool:
    """Return True only when an ROI spans the complete captured image."""

    width, height = image_size
    if width <= 0 or height <= 0:
        return False
    left, right = sorted((float(roi["x1"]), float(roi["x2"])))
    top, bottom = sorted((float(roi["y1"]), float(roi["y2"])))
    return left <= 0.0 and top <= 0.0 and right >= float(width) and bottom >= float(height)


def selected_session_payload(
    capture_id: str,
    image_size: tuple[int, int],
    confirmed: dict[str, JsonDict],
) -> JsonDict:
    selected = {}
    for role, entry in confirmed.items():
        payload = {
            "feature_role": role,
            "shape_kind": entry["shape_kind"],
            "shape": entry["shape"],
            "source": entry.get("source", "user_drawn"),
        }
        if entry.get("roi"):
            payload["roi"] = entry["roi"]
        selected[role] = [payload]
    result = {
        "action": "submitted",
        "capture_id": capture_id,
        "image_width_px": image_size[0],
        "image_height_px": image_size[1],
        "confirmed_role_count": len(confirmed),
        "selected_recognition": selected,
    }
    return result


def accepted_yellow_role_entries(
    capture_id: str,
    yellow: LabYellowRectangle | LabYellowCircle | None,
) -> dict[str, JsonDict]:
    """Convert the visible yellow fit into operator-confirmable role shapes.

    Yellow is still only a proposal derived from cyan.  This function is used
    only after the operator explicitly clicks Accept Yellow; detector status or
    confidence never accepts a role automatically.

    A top-view yellow rectangle identifies the two long edges. Its actual right
    endpoint is named trench-left (laser) in non-zoomed captures and laser short
    edge in zoomed captures. It does not invent the separately reviewed
    trench-right wall required by ``6.1.1R``. A side-view rectangle identifies
    the lasing, air, and laser short edges. A yellow circle identifies the
    capture's single ball role.
    """

    required_roles = ROLE_SPECS.get(capture_id, [])
    source = "operator_accepted_cyan_supported_yellow"
    if isinstance(yellow, LabYellowCircle):
        circle_roles = [role for role in required_roles if role_shape_kind(role) == "circle"]
        if len(circle_roles) != 1:
            return {}
        center_x, center_y = yellow.center
        radius = float(yellow.radius_px)
        role = circle_roles[0]
        return {
            role: {
                "shape_kind": "circle",
                "shape": {
                    "x": float(center_x),
                    "y": float(center_y),
                    "radius": radius,
                    "score": 1.0,
                    "label": "operator-accepted yellow circle",
                },
                "source": source,
            }
        }

    if not isinstance(yellow, LabYellowRectangle):
        return {}
    left, top, right, bottom = (float(value) for value in yellow.bounds)
    left, right = sorted((left, right))
    top, bottom = sorted((top, bottom))
    if right <= left or bottom <= top:
        return {}

    view = str(CAPTURE_SPECS.get(capture_id, {}).get("view") or "")
    if "side" in view:
        shapes = {
            "laser_lasing_edge_sideview": {"x1": left, "y1": top, "x2": right, "y2": top},
            "laser_air_edge_sideview": {"x1": left, "y1": bottom, "x2": right, "y2": bottom},
            "laser_short_edge_sideview": {"x1": right, "y1": top, "x2": right, "y2": bottom},
        }
    else:
        short_edge_role = (
            "trench_left_laser_topview"
            if "trench_left_laser_topview" in required_roles
            else "laser_short_edge_topview"
        )
        shapes = {
            "laser_top_long_edge_topview": {"x1": left, "y1": top, "x2": right, "y2": top},
            "laser_bottom_long_edge_topview": {"x1": left, "y1": bottom, "x2": right, "y2": bottom},
            short_edge_role: {"x1": right, "y1": top, "x2": right, "y2": bottom},
        }
    return {
        role: {
            "shape_kind": "line",
            "shape": {**shape, "score": 1.0, "label": "operator-accepted yellow edge"},
            "source": source,
        }
        for role, shape in shapes.items()
        if role in required_roles
    }


def accepted_cyan_trench_right_entry(
    detection: CyanTrenchRightDetection | None,
) -> JsonDict | None:
    """Convert only an unambiguous independent cyan proposal into a role entry."""

    proposal = detection.proposal if detection is not None else None
    if detection is None or detection.status != "OK" or proposal is None:
        return None
    return {
        "shape_kind": "line",
        "shape": {
            "x1": float(proposal.x1),
            "y1": float(proposal.y1),
            "x2": float(proposal.x2),
            "y2": float(proposal.y2),
            "score": float(proposal.score),
            "label": "independent cyan trench right",
        },
        "source": "operator_accepted_independent_cyan_upper_right_proposal",
    }


def overlay_snapshot_payload(
    *,
    required_roles: list[str] | tuple[str, ...],
    defaults: dict[str, JsonDict],
    rois: list[JsonDict],
    detections: list[JsonDict],
    confirmed: dict[str, JsonDict],
    predictions: list[JsonDict],
    selected_detection_index: int | None,
    loaded_seeds: dict[str, JsonDict] | None = None,
) -> JsonDict:
    """Return the final visible overlays in unscaled raw-image coordinates."""

    def clone(value: Any) -> Any:
        return json.loads(json.dumps(value))

    default_items = []
    for role in required_roles:
        entry = defaults.get(role)
        if not entry:
            continue
        default_items.append(
            {
                "role": role,
                "label": role_short_label(role),
                "roi": clone(entry.get("roi")) if entry.get("roi") else None,
                "source": entry.get("source", "saved_role_roi"),
            }
        )
    detection_items = []
    for index, entry in enumerate(detections):
        detection_items.append(
            {
                "index": index,
                "label": f"auto {index + 1}",
                "selected": index == selected_detection_index,
                "shape_kind": entry.get("shape_kind"),
                "shape": clone(entry.get("shape") or {}),
                "roi": clone(entry.get("roi")) if entry.get("roi") else None,
                "source": entry.get("source", "roi_detection"),
            }
        )
    confirmed_items = []
    for role, entry in confirmed.items():
        confirmed_items.append(
            {
                "role": role,
                "label": role_short_label(role),
                "shape_kind": entry.get("shape_kind"),
                "shape": clone(entry.get("shape") or {}),
                "roi": clone(entry.get("roi")) if entry.get("roi") else None,
                "source": entry.get("source", "user_drawn"),
            }
        )
    return {
        "schema_version": OVERLAY_SNAPSHOT_SCHEMA_VERSION,
        "coordinate_frame": "raw_image_pixels_origin_top_left",
        "desktop_or_window_chrome_included": False,
        "colors": {
            "default": DEFAULT_COLOR,
            "confirmed": CONFIRMED_COLOR,
            "detected": DETECTED_COLOR,
            "selected": SELECTED_COLOR,
            "prediction": NEXT_POSITION_COLOR,
            "camera_target": CAMERA_TARGET_COLOR,
            "geometry": GEOMETRY_COLOR,
            "loaded_seed": LOADED_SEED_COLOR,
            "roi": clone(ROI_COLORS),
        },
        "defaults": default_items,
        "rois": clone(rois),
        "detections": detection_items,
        "confirmed": confirmed_items,
        "loaded_seeds": [
            {
                "role": role,
                "label": role_short_label(role),
                "shape_kind": entry.get("shape_kind"),
                "shape": clone(entry.get("shape") or {}),
                "roi": clone(entry.get("roi")) if entry.get("roi") else None,
                "source": "loaded_parent_seed",
            }
            for role, entry in (loaded_seeds or {}).items()
        ],
        "predictions": clone(predictions),
    }


def _next_indicator(view: str, label: str, x: float, y: float, radius: float) -> JsonDict:
    return {
        "view": view,
        "label": label,
        "x": float(x),
        "y": float(y),
        "radius": float(max(radius, 6.0)),
    }


def _rectangle_local_um_to_image_px(frame: JsonDict, machine_x_um: float, machine_z_um: float) -> tuple[float, float]:
    center = frame["center_px"]
    x_axis = frame["machine_x_axis_image_unit"]
    z_axis = frame["machine_z_axis_image_unit"]
    scale = float(frame["um_per_pixel"])
    dx_px = machine_x_um / scale * float(x_axis["x"]) + machine_z_um / scale * float(z_axis["x"])
    dy_px = machine_x_um / scale * float(x_axis["y"]) + machine_z_um / scale * float(z_axis["y"])
    return float(center["x"]) + dx_px, float(center["y"]) + dy_px


def _laser_frame_indicator(session: JsonDict, machine_x_um: float, machine_z_um: float, label: str) -> JsonDict:
    frame = top_line_frame(session)
    x_px, y_px = _rectangle_local_um_to_image_px(frame, machine_x_um, machine_z_um)
    radius_px = ball_radius_um(session) / float(frame["um_per_pixel"])
    # Physical outlines must retain their scale even below the marker-size minimum.
    return {**_next_indicator("TOP", label, x_px, y_px, radius_px),
            "radius": radius_px, "physical_outline": True}


def _camera_prediction_indicators(capture_id: str, session: JsonDict) -> list[JsonDict]:
    prediction = session.get("camera_center_prediction")
    if not isinstance(prediction, dict):
        prediction = camera_center_prediction(capture_id, session)
    indicators: list[JsonDict] = []
    ball = prediction.get("ball_center_px")
    edge = prediction.get("short_edge_center_px")
    target_point = prediction.get("camera_center_target_px")
    if isinstance(ball, dict) and isinstance(edge, dict) and isinstance(target_point, dict):
        target = str(prediction.get("target") or CAPTURE_SPECS[capture_id]["target"])
        ball_label = target.replace("_", " ").title()
        indicators.extend(
            [
                {
                    "kind": "geometry_point",
                    "view": "TOP",
                    "label": f"{ball_label} center",
                    "x": float(ball["x"]),
                    "y": float(ball["y"]),
                    "radius": 6.0,
                },
                {
                    "kind": "geometry_point",
                    "view": "TOP",
                    "label": "Rectangle short-edge center",
                    "x": float(edge["x"]),
                    "y": float(edge["y"]),
                    "radius": 6.0,
                },
                {
                    "kind": "geometry_line",
                    "view": "TOP",
                    "label": "",
                    "x1": float(ball["x"]),
                    "y1": float(ball["y"]),
                    "x2": float(edge["x"]),
                    "y2": float(edge["y"]),
                    "color": GEOMETRY_COLOR,
                    "width": 2,
                },
                {
                    "kind": "recenter_arrow",
                    "view": "TOP",
                    "label": "",
                    "x1": float(session.get("image_width_px") or 0.0) / 2.0,
                    "y1": float(session.get("image_height_px") or 0.0) / 2.0,
                    "x2": float(target_point["x"]),
                    "y2": float(target_point["y"]),
                },
                {
                    "kind": "recenter_target",
                    "view": "TOP",
                    "label": f"{ball_label} midpoint moves to image center",
                    "x": float(target_point["x"]),
                    "y": float(target_point["y"]),
                    "radius": 18.0,
                },
            ]
        )
        return indicators
    top = prediction.get("top_prediction_px")
    if isinstance(top, dict):
        item = _next_indicator("TOP", str(top["label"]), float(top["x"]), float(top["y"]), float(top["radius"]))
        item["kind"] = "recenter_target"
        indicators.append(item)
    side = prediction.get("side_prediction_px")
    if isinstance(side, dict):
        item = _next_indicator("SIDE", str(side["label"]), float(side["x"]), float(side["y"]), float(side["radius"]))
        item["kind"] = "recenter_target"
        indicators.append(item)
    return indicators


def midpoint_camera_preview(
    prediction: JsonDict,
    request: JsonDict,
    image_size: tuple[int, int],
) -> JsonDict:
    """Calculate the operator preview using the same verified camera signs."""

    if prediction.get("prediction_kind") not in {
        "top_ball_short_edge_midpoint",
        "ball_2_top_ball_short_edge_midpoint",
    }:
        return {}
    target = prediction.get("camera_center_target_px")
    scale = prediction.get("camera_axis_scale_um_per_pixel")
    if not isinstance(target, dict) or not isinstance(scale, dict):
        raise ValueError("midpoint preview is missing target pixels or scale")
    source_x = request.get("after_camera_machine_x_um", request.get("camera_machine_x_um"))
    source_z = request.get("after_camera_machine_z_um", request.get("camera_machine_z_um"))
    if source_x is None or source_z is None:
        raise ValueError("midpoint preview is missing Camera X/Z readbacks")
    width_px, height_px = image_size
    target_x_px = float(target["x"])
    target_y_px = float(target["y"])
    delta_x_um = (target_x_px - width_px / 2.0) * float(scale["machine_x_um"])
    delta_z_um = (height_px / 2.0 - target_y_px) * float(scale["machine_z_um"])
    return {
        "source_camera_pose_um": {
            "machine_x_um": float(source_x),
            "machine_z_um": float(source_z),
        },
        "camera_delta_um": {
            "machine_x_um": delta_x_um,
            "machine_z_um": delta_z_um,
        },
        "target_camera_pose_um": {
            "machine_x_um": float(source_x) + delta_x_um,
            "machine_z_um": float(source_z) + delta_z_um,
        },
        "camera_center_target_px": json.loads(json.dumps(target)),
        "sign_rule": "Camera X uses target-center; Camera Z uses center-target",
    }


def ball_2_midpoint_camera_preview(
    prediction: JsonDict,
    request: JsonDict,
    image_size: tuple[int, int],
) -> JsonDict:
    """Compatibility alias for older tests and archived callers."""

    return midpoint_camera_preview(prediction, request, image_size)


def _rise_side_image_indicator(session: JsonDict, target: str) -> JsonDict:
    side_ball_role = f"{target}_side_ball"
    side_ball = circle_for_role(session, side_ball_role)
    side = side_geometry(session, side_ball_role)
    measured = side_center_y_down_um(session, side_ball_role)
    target_side_y_down_um = rise_and_clear_target_side_y_down_um(session)
    delta_px = (
        target_side_y_down_um - float(measured["side_y_down_um"])
    ) / float(side["height_um_per_pixel"])
    down = side["side_y_down_image_unit"]
    return _next_indicator(
        "SIDE",
        "next SIDE tower position",
        side_ball.x + delta_px * float(down["x"]),
        side_ball.y + delta_px * float(down["y"]),
        side_ball.radius,
    )


def next_position_indicators(capture_id: str, session: JsonDict) -> list[JsonDict]:
    target = str(CAPTURE_SPECS[capture_id]["target"])
    if capture_id in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
        indicators = _camera_prediction_indicators(capture_id, session)
        if capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS:
            for item in indicators:
                item["kind"] = "ball_target"
                item["label"] = "next tower position"
        return indicators
    if capture_id in {"3.1.2B", "7.1.2B"}:
        return [_rise_side_image_indicator(session, target)]
    if capture_id in {"4.1.4B", "8.1.4B"}:
        target_coordinates = session.get("final_target_coordinates_um")
        if not isinstance(target_coordinates, dict):
            raise ValueError(f"capture {capture_id} requires calculated final target coordinates")
        desired = target_coordinates.get(target)
        if not isinstance(desired, dict):
            raise ValueError(f"capture {capture_id} has no calculated final target for {target}")
        reference_session = session.get("final_reference_session")
        if not isinstance(reference_session, dict):
            raise ValueError(f"capture {capture_id} requires its accepted fine-rectangle session")
        placement_parameters = validate_placement_parameters_snapshot(
            session.get("placement_parameters"),
            "preview placement_parameters",
        )
        if reference_session.get("placement_parameters") is not None:
            reference_parameters = validate_placement_parameters_snapshot(
                reference_session["placement_parameters"], "final reference placement_parameters",
            )
            if reference_parameters != placement_parameters:
                raise ValueError("final reference placement parameters do not match the preview")
        focal_length_um = float(placement_parameters[FOCAL_LENGTH_BALL_LENS_KEY])
        desired_x_um = float(desired["machine_x_um"])
        return [
            _laser_frame_indicator(
                reference_session,
                float(desired["machine_x_um"]),
                float(desired["machine_z_um"]),
                (
                    f"Final Ball 1 center X={desired_x_um:.1f} um; "
                    f"surface gap={focal_length_um:g} um from laser short edge"
                    if target == "ball_1"
                    else f"Final Ball 2 center X={desired_x_um:.1f} um; "
                    f"surface gap={focal_length_um:g} um left of trench right"
                ),
            )
        ]
    if capture_id in CAMERA_MOVEMENT_PREVIEW_IDS:
        # A Zoom/Camera_Y setpoint alone does not define a future field of view
        # in current-image pixels. Keep the exact operation in status text and
        # do not fabricate a centered crop/frame marker.
        return []
    return []


def measurement_scale_indicators(capture_id: str, session: JsonDict) -> list[JsonDict]:
    """Show every physical distance that converts image pixels to micrometres."""

    indicators: list[JsonDict] = []
    roles = confirmed_roles(session)
    top_reference_present = bool(
        {"laser_short_edge_topview", "trench_left_laser_topview"}.intersection(roles)
    )
    if {
        "laser_top_long_edge_topview",
        "laser_bottom_long_edge_topview",
    }.issubset(roles) and top_reference_present:
        frame = top_line_frame(session)
        bottom = frame["P_bottom_px"]
        top = frame["P_top_px"]
        indicators.append(
            {
                "kind": "geometry_line",
                "x1": float(bottom["x"]), "y1": float(bottom["y"]),
                "x2": float(top["x"]), "y2": float(top["y"]),
                "color": FIXED_SCALE_COLOR,
                "label": f"RUN scale: top rectangle short edge = {float(frame['physical_reference_um']):g} um",
                "label_dx": 8.0,
                "label_dy": -30.0,
                "label_anchor": "w",
                "scale_source": "locked_run_setting",
                "physical_distance_um": float(frame["physical_reference_um"]),
                "measurement_scale_sha256": frame["measurement_scale_sha256"],
            }
        )
        if "trench_side_right" in roles:
            trench_span = laser_short_edge_to_trench_right_measurement(session)
            trench_left_midpoint = trench_span["trench_left_midpoint_px"]
            laser_midpoint = trench_span["laser_short_edge_midpoint_px"]
            trench_midpoint = trench_span["trench_right_midpoint_px"]
            indicators.append(
                {
                    "kind": "geometry_line",
                    "x1": float(trench_left_midpoint["x"]),
                    "y1": float(trench_left_midpoint["y"]),
                    "x2": float(trench_midpoint["x"]),
                    "y2": float(trench_midpoint["y"]),
                    "color": FIXED_SCALE_COLOR,
                    "width": 2,
                    "line_offset_px": -8.0,
                    "label_dy": -13.0,
                    "label": (
                        "Trench left to trench right: "
                        f"{float(trench_span['raw_trench_left_to_trench_right_um']):.1f} um"
                    ),
                    "physical_distance_um": float(
                        trench_span["raw_trench_left_to_trench_right_um"]
                    ),
                    "measurement_kind": "trench_left_to_trench_right_machine_x",
                }
            )
            indicators.append(
                {
                    "kind": "geometry_line",
                    "x1": float(laser_midpoint["x"]),
                    "y1": float(laser_midpoint["y"]),
                    "x2": float(trench_midpoint["x"]),
                    "y2": float(trench_midpoint["y"]),
                    "color": GEOMETRY_COLOR,
                    "width": 4,
                    "line_offset_px": 8.0,
                    "label_dy": 13.0,
                    "label": (
                        "Laser short edge to trench right: "
                        f"{float(trench_span['distance_machine_x_um']):.1f} um "
                        f"({float(trench_span['raw_trench_left_to_trench_right_um']):.1f} "
                        f"- {float(trench_span[LASER_OVERHEAD_KEY]):.1f} overhead)"
                    ),
                    "physical_distance_um": float(
                        trench_span["distance_machine_x_um"]
                    ),
                    "measurement_scale_sha256": trench_span[
                        "measurement_scale_sha256"
                    ],
                    "measurement_kind": "laser_short_edge_to_trench_right_machine_x",
                }
            )
    side_role = autofocus_ball_role(capture_id)
    if set(("laser_lasing_edge_sideview", "laser_air_edge_sideview", "laser_short_edge_sideview")).issubset(roles):
        geometry = side_geometry(session, side_role or "")
        indicators.extend(CleanroomReviewApp.side_geometry_review_indicators(geometry))
    # The detected ball supplies a center, never a scale. Top view scales on the
    # run's reviewed laser rectangle short edge and the side view on the run's
    # reviewed lasing-to-air short edge; the ball diameter calibrates
    # nothing and must not be drawn or labelled as if it did.
    return indicators


def _score_from_shape(shape: Any) -> float:
    try:
        return float(shape.score)
    except Exception:
        return float(shape.get("score", 0.0)) if isinstance(shape, dict) else 0.0


def _roi_identity(roi: JsonDict | None) -> tuple[Any, ...] | None:
    if not isinstance(roi, dict):
        return None
    try:
        return (
            str(roi.get("kind") or ""),
            round(float(roi["x1"]), 6),
            round(float(roi["y1"]), 6),
            round(float(roi["x2"]), 6),
            round(float(roi["y2"]), 6),
            str(roi.get("orientation") or "right"),
        )
    except (KeyError, TypeError, ValueError):
        return None


def best_detection_index(
    items: list[JsonDict],
    role: str,
    *,
    preferred_roi: JsonDict | None = None,
) -> int | None:
    """Choose the highest-scoring compatible candidate for one role and ROI."""

    expected_kind = role_shape_kind(role)
    candidates = [(index, item) for index, item in enumerate(items) if item.get("shape_kind") == expected_kind]
    preferred_identity = _roi_identity(preferred_roi)
    if preferred_identity is not None:
        in_preferred_roi = [pair for pair in candidates if _roi_identity(pair[1].get("roi")) == preferred_identity]
        if in_preferred_roi:
            candidates = in_preferred_roi

    semantic_text = {
        "laser_lasing_edge_sideview": "laser lasing",
        "laser_air_edge_sideview": "laser air",
        "laser_short_edge_sideview": "laser short",
    }.get(role)
    if semantic_text:
        semantic_matches = [
            pair
            for pair in candidates
            if semantic_text
            in str(
                pair[1].get("shape", {}).get("label")
                if isinstance(pair[1].get("shape"), dict)
                else ""
            ).lower()
        ]
        if semantic_matches:
            candidates = semantic_matches
    if not candidates:
        return None

    def rank(pair: tuple[int, JsonDict]) -> tuple[float, int]:
        index, item = pair
        try:
            score = float(item.get("score", 0.0))
        except (TypeError, ValueError):
            score = float("-inf")
        if not math.isfinite(score):
            score = float("-inf")
        return score, -index

    return max(candidates, key=rank)[0]


def _shape_payload(shape_kind: str, shape: Any) -> JsonDict:
    if shape_kind not in {"circle", "line"}:
        raise ValueError(f"unsupported shape kind: {shape_kind}")
    if isinstance(shape, dict):
        return dict(shape)
    if shape_kind == "circle":
        return vision_circle_to_dict(shape)
    if shape_kind == "line":
        return vision_line_to_dict(shape)
    raise TypeError(f"unsupported {shape_kind} payload: {type(shape).__name__}")


def _shape_description(shape_kind: str, shape: JsonDict) -> str:
    if shape_kind == "circle":
        return f"({shape['x']:.1f}, {shape['y']:.1f}) r={shape['radius']:.1f}"
    if shape_kind == "line":
        return f"({shape['x1']:.1f}, {shape['y1']:.1f})-({shape['x2']:.1f}, {shape['y2']:.1f})"
    raise ValueError(f"unsupported shape kind: {shape_kind}")


def point_to_segment_distance(
    point: tuple[float, float],
    start: tuple[float, float],
    end: tuple[float, float],
) -> float:
    px, py = point
    x1, y1 = start
    x2, y2 = end
    dx = x2 - x1
    dy = y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq <= 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    nearest_x = x1 + t * dx
    nearest_y = y1 + t * dy
    return math.hypot(px - nearest_x, py - nearest_y)


def distance_to_shape_edge(shape_kind: str, shape: JsonDict, point: tuple[float, float]) -> float:
    px, py = point
    if shape_kind == "circle":
        return abs(math.hypot(px - float(shape["x"]), py - float(shape["y"])) - float(shape["radius"]))
    if shape_kind == "line":
        return point_to_segment_distance(
            point,
            (float(shape["x1"]), float(shape["y1"])),
            (float(shape["x2"]), float(shape["y2"])),
        )
    raise ValueError(f"unsupported shape kind: {shape_kind}")


class CleanroomReviewApp(tk.Tk):
    def __init__(
        self,
        request: JsonDict,
        *,
        role_setter_save_callback: Callable[[str, JsonDict], JsonDict] | None = None,
        role_setter_clear_callback: Callable[[str, list[str]], JsonDict] | None = None,
    ):
        super().__init__()
        self.request = request
        self.measurement_scale = validate_measurement_scale_snapshot(
            request.get("measurement_scale") or measurement_scale_snapshot(),
            "review request measurement_scale",
        )
        self.placement_parameters = validate_placement_parameters_snapshot(
            request.get("placement_parameters") or placement_parameters_snapshot(),
            "review request placement_parameters",
        )
        self.role_setter_save_callback = role_setter_save_callback
        self.role_setter_clear_callback = role_setter_clear_callback
        self.capture_id = str(request["capture_id"])
        self.image_path = Path(str(request["image_path"]))
        self.data = load_cleanroom_data(request)
        self.demo_mode = bool(request.get("demo_mode"))
        self.autofocus_setup_only = bool(request.get("autofocus_setup_only")) and not bool(request.get("role_setter_mode"))
        self.drawn_focus_roi = None
        self.role_setter_mode = bool(request.get("role_setter_mode"))
        self.role_setter_session_mode = bool(request.get("role_setter_session_mode"))
        self.role_setter_missing_only = bool(request.get("role_setter_missing_only"))
        self.role_setter_run_id = str(request.get("role_setter_run_id") or "")
        raw_capture_sources = request.get("role_setter_capture_sources")
        self.role_setter_capture_sources = (
            {
                str(capture_id): dict(source)
                for capture_id, source in raw_capture_sources.items()
                if str(capture_id) in CAPTURE_SPECS and isinstance(source, dict)
            }
            if isinstance(raw_capture_sources, dict)
            else {}
        )
        raw_demo_sources = request.get("demo_capture_sources")
        self.demo_capture_sources = (
            {
                str(capture_id): dict(source)
                for capture_id, source in raw_demo_sources.items()
                if str(capture_id) in CAPTURE_SPECS and isinstance(source, dict)
            }
            if isinstance(raw_demo_sources, dict)
            else {}
        )
        raw_demo_runs = request.get("demo_runs")
        self.demo_runs = (
            {
                str(run_id): dict(run)
                for run_id, run in raw_demo_runs.items()
                if str(run_id) and isinstance(run, dict)
            }
            if isinstance(raw_demo_runs, dict)
            else {}
        )
        self.demo_run_id = str(request.get("selected_demo_run_id") or "")
        if self.demo_run_id not in self.demo_runs and self.demo_runs:
            self.demo_run_id = next(iter(self.demo_runs))
        self.demo_run_display_by_key = {
            run_id: str(run.get("label") or run_id)
            for run_id, run in self.demo_runs.items()
        }
        self.demo_run_key_by_display = {
            label: run_id for run_id, label in self.demo_run_display_by_key.items()
        }
        self.demo_algorithm_display_to_name = {DEMO_AUTOMATIC_ALGORITHM_LABEL: ""}
        self.demo_algorithm_display_to_name.update(
            {
                recognizer.display_name: recognizer.name
                for recognizer in RECOGNIZERS
                if recognizer.name in GEOMETRY_RECOGNIZER_NAMES
            }
        )
        self.demo_algorithm_name_to_display = {
            name: label for label, name in self.demo_algorithm_display_to_name.items()
        }
        self.role_setter_capture_ids = [
            capture_id
            for capture_id in DEMO_CAPTURE_ORDER
            if capture_id in self.role_setter_capture_sources and ROLE_SPECS.get(capture_id)
        ]
        self.role_setter_saved_capture_ids: list[str] = []
        self.role_setter_dirty = False
        self.defaults = (
            self.data.get("role_defaults", {}).get("capture_defaults", {}).get(self.capture_id, {})
            if isinstance(self.data.get("role_defaults"), dict)
            else {}
        )
        self.required_roles = ROLE_SPECS[self.capture_id]
        self.has_required_roles = bool(self.required_roles)
        self.role_rois: dict[str, JsonDict] = {}
        if self.role_setter_mode and self.required_roles:
            for role in self.required_roles:
                entry = self.defaults.get(role)
                if isinstance(entry, dict) and isinstance(entry.get("roi"), dict):
                    self.role_rois[role] = json.loads(json.dumps(entry["roi"]))
        self.role_display_by_key = {role: role_display_label(role) for role in self.required_roles}
        self.base_role_key_by_display = {label: role for role, label in self.role_display_by_key.items()}
        self.role_key_by_display = {role_selector_label(role, set()): role for role in self.required_roles}
        self.role_display_values = [role_selector_label(role, set()) for role in self.required_roles]
        self.confirmed: dict[str, JsonDict] = {}
        self.paired_top_session = (
            json.loads(json.dumps(request.get("paired_top_session")))
            if isinstance(request.get("paired_top_session"), dict)
            else {}
        )
        self.paired_top_provenance = (
            json.loads(json.dumps(request.get("paired_top_provenance")))
            if isinstance(request.get("paired_top_provenance"), dict)
            else {}
        )
        self.paired_rectangle_session = (
            json.loads(json.dumps(request.get("paired_rectangle_session")))
            if isinstance(request.get("paired_rectangle_session"), dict)
            else {}
        )
        self.paired_rectangle_provenance = (
            json.loads(json.dumps(request.get("paired_rectangle_provenance")))
            if isinstance(request.get("paired_rectangle_provenance"), dict)
            else {}
        )
        self.final_reference_session = (
            json.loads(json.dumps(request.get("final_reference_session")))
            if isinstance(request.get("final_reference_session"), dict)
            else {}
        )
        self.final_reference_provenance = (
            json.loads(json.dumps(request.get("final_reference_provenance")))
            if isinstance(request.get("final_reference_provenance"), dict)
            else {}
        )
        self.final_target_coordinates_um = (
            json.loads(json.dumps(request.get("final_target_coordinates_um")))
            if isinstance(request.get("final_target_coordinates_um"), dict)
            else {}
        )
        self.final_trench_span_measurement = (
            json.loads(json.dumps(request.get("final_trench_span_measurement")))
            if isinstance(request.get("final_trench_span_measurement"), dict)
            else {}
        )
        self.loaded_seeds: dict[str, JsonDict] = {}
        retake_seeds_supplied = isinstance(request.get("retake_role_seeds"), dict)
        raw_loaded_seeds = request.get("retake_role_seeds")
        if isinstance(raw_loaded_seeds, dict):
            for role in self.required_roles:
                values = raw_loaded_seeds.get(role)
                item = values[0] if isinstance(values, list) and values else values
                if not isinstance(item, dict):
                    continue
                shape = item.get("shape")
                shape_kind = str(item.get("shape_kind") or "")
                if shape_kind == role_shape_kind(role) and isinstance(shape, dict):
                    preserved = {
                        "shape_kind": shape_kind,
                        "shape": json.loads(json.dumps(shape)),
                        "roi": json.loads(json.dumps(item.get("roi"))) if isinstance(item.get("roi"), dict) else None,
                        "source": (
                            "retake_preserved_seed"
                            if request.get("retake_role_seeds")
                            else "loaded_parent_seed"
                        ),
                    }
                    if retake_seeds_supplied:
                        self.confirmed[role] = {
                            **json.loads(json.dumps(preserved)),
                            "source": "retake_preserved_role",
                        }
                    else:
                        self.loaded_seeds[role] = preserved
        self.rois: list[Any] = []
        self.auto_items: list[JsonDict] = []
        self.selected_detection_index: int | None = None
        self.next_position_indicators: list[JsonDict] = []
        self.pending_submit_result: JsonDict | None = None
        self.preview_generation = 0
        self.pending_submit_generation: int | None = None
        self.primary_action_intent = ""
        self.primary_action_busy = False
        self.demo_image_dir = Path(str(request.get("demo_image_dir") or self.image_path.parent))
        requested_demo_ids = [
            str(capture_id)
            for capture_id in request.get("demo_capture_ids", [])
            if str(capture_id) in CAPTURE_SPECS
        ]
        self.demo_capture_ids = requested_demo_ids or [self.capture_id]
        if self.capture_id not in self.demo_capture_ids:
            self.demo_capture_ids.insert(0, self.capture_id)
        self.demo_capture_display_by_key = {
            capture_id: self.demo_capture_label(capture_id)
            for capture_id in self.demo_capture_ids
        }
        self.demo_review_cache: dict[str, JsonDict] = {}
        self.demo_child_processes: list[tuple[subprocess.Popen[Any], Path]] = []
        self.demo_capture_key_by_display = {label: capture_id for capture_id, label in self.demo_capture_display_by_key.items()}
        self.demo_source_var = tk.StringVar(value=self.demo_source_text(self.capture_id))
        self.capture_title_var = tk.StringVar(value=self.capture_id)
        self.settings_var = tk.StringVar(value=settings_text(self.data, self.capture_id, self.request))
        self.demo_move_var = tk.StringVar(value=DEMO_MOVE_LABELS.get(self.capture_id, "review capture"))
        self.result: JsonDict | None = None
        self.drag_start: tuple[float, float] | None = None
        self.pan_start_canvas: tuple[float, float] | None = None
        self.pan_start_origin: tuple[float, float] | None = None
        self.pan_moved = False
        self.last_mode = "roi"
        self.preview_items: list[int] = []
        self.scale = 1.0
        self.requested_scale: float | None = None
        self.origin = (0.0, 0.0)
        self.pan_offset = (0.0, 0.0)
        self.display_size = (0, 0)
        self.image_size = (0, 0)
        self.photo: tk.PhotoImage | None = None
        self.display_photo: tk.PhotoImage | None = None
        self.gray_image: Any = None
        self.rb_detection: Any = None
        self.rb_detection_error = ""
        self.rb_detection_source_sha256 = ""
        self.cyan_trench_right_detection: CyanTrenchRightDetection | None = None
        self.temp_files: list[Path] = []
        self.last_canvas_size: tuple[int, int] | None = None

        if self.autofocus_setup_only:
            self.title(f"Autofocus focus area {self.capture_id}")
        elif self.role_setter_session_mode:
            self.title(f"Cleanroom role setter {self.capture_id} | run {self.role_setter_run_id}")
        elif self.demo_mode:
            self.title(self.demo_window_title(self.capture_id))
        else:
            self.title(
                f"Cleanroom role setter {self.capture_id}"
                if self.role_setter_mode
                else f"Cleanroom review {self.capture_id}"
            )
        self.geometry("1240x820")
        self.protocol(
            "WM_DELETE_WINDOW",
            self.finish_role_setter_session if self.role_setter_session_mode else self.cancel,
        )
        self._build()
        self.load_image_once()
        self.refresh_rb_detection()
        self.update_status()
        self.render_image(force=True)
        if self.required_roles and not self.role_setter_mode and not self.autofocus_setup_only:
            self.after_idle(self.activate_saved_default_roi_for_current_role)
        if self.demo_mode:
            self.after(
                100,
                lambda: self.preview_next_position(
                    show_messages=False,
                    activate_submission=False,
                ),
            )

    def _build(self) -> None:
        style = ttk.Style(self)
        style.configure("Accept.TButton", foreground="#087f23")
        style.configure("Yellow.TButton", foreground="#9a6b00")
        style.configure("Retake.TButton", foreground="#0957c3")
        style.configure("Cancel.TButton", foreground="#b00020")
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(main, bg=CANVAS_BG, highlightthickness=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<ButtonPress-2>", self.on_pan_press)
        self.canvas.bind("<B2-Motion>", self.on_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self.on_pan_release)
        self.canvas.bind("<ButtonPress-3>", self.on_pan_press)
        self.canvas.bind("<B3-Motion>", self.on_pan_drag)
        self.canvas.bind("<ButtonRelease-3>", self.on_pan_release)
        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        self.canvas.bind("<Button-4>", lambda event: self.zoom_step(1, canvas_point=(event.x, event.y)))
        self.canvas.bind("<Button-5>", lambda event: self.zoom_step(-1, canvas_point=(event.x, event.y)))
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.bind("<Escape>", lambda _event: self.cancel_in_progress())

        side_outer = ttk.Frame(main, width=380)
        side_outer.pack(side="right", fill="y")
        side_outer.pack_propagate(False)
        side_scrollbar = ttk.Scrollbar(side_outer, orient="vertical")
        side_scrollbar.pack(side="right", fill="y")
        self.side_scroll_canvas = tk.Canvas(side_outer, highlightthickness=0, borderwidth=0)
        self.side_scroll_canvas.pack(side="left", fill="both", expand=True)
        self.side_scroll_canvas.configure(yscrollcommand=side_scrollbar.set)
        side_scrollbar.configure(command=self.side_scroll_canvas.yview)
        side = ttk.Frame(self.side_scroll_canvas, padding=8)
        self.side_scroll_window = self.side_scroll_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>", self.on_side_content_configure)
        self.side_scroll_canvas.bind("<Configure>", self.on_side_canvas_configure)

        if self.role_setter_session_mode:
            capture_frame = ttk.LabelFrame(
                side,
                text="Missing-default captures" if self.role_setter_missing_only else "Selected run captures",
                padding=6,
            )
            capture_frame.pack(fill="x", pady=(0, 8))
            ttk.Label(capture_frame, text=self.role_setter_run_id, wraplength=330).pack(anchor="w", pady=(0, 4))
            self.role_setter_capture_display_by_key = {
                capture_id: self.role_setter_capture_label(capture_id)
                for capture_id in self.role_setter_capture_ids
            }
            self.role_setter_capture_key_by_display = {
                label: capture_id for capture_id, label in self.role_setter_capture_display_by_key.items()
            }
            self.role_setter_capture_var = tk.StringVar(
                value=self.role_setter_capture_display_by_key[self.capture_id]
            )
            self.role_setter_capture_box = ttk.Combobox(
                capture_frame,
                textvariable=self.role_setter_capture_var,
                values=[
                    self.role_setter_capture_display_by_key[capture_id]
                    for capture_id in self.role_setter_capture_ids
                ],
                state="readonly",
            )
            self.role_setter_capture_box.pack(fill="x")
            self.role_setter_capture_box.bind("<<ComboboxSelected>>", self.on_role_setter_capture_selected)
        elif self.demo_mode:
            demo_frame = ttk.LabelFrame(side, text="Offline testing", padding=6)
            demo_frame.pack(fill="x", pady=(0, 8))
            tk.Label(
                demo_frame,
                text="NO MOTION - SAVED IMAGES ONLY",
                foreground="#b00020",
                anchor="w",
                font=("", 9, "bold"),
            ).pack(fill="x", pady=(0, 4))
            if self.demo_runs:
                ttk.Label(demo_frame, text="Run").pack(anchor="w")
                self.demo_run_var = tk.StringVar(
                    value=self.demo_run_display_by_key.get(self.demo_run_id, self.demo_run_id)
                )
                self.demo_run_box = ttk.Combobox(
                    demo_frame,
                    textvariable=self.demo_run_var,
                    values=[
                        self.demo_run_display_by_key[run_id]
                        for run_id in self.demo_runs
                    ],
                    state="readonly",
                )
                self.demo_run_box.pack(fill="x", pady=(0, 4))
                self.demo_run_box.bind("<<ComboboxSelected>>", self.on_demo_run_selected)
            ttk.Label(demo_frame, text="Capture").pack(anchor="w")
            self.demo_capture_var = tk.StringVar(value=self.demo_capture_display_by_key[self.capture_id])
            self.demo_capture_box = ttk.Combobox(
                demo_frame,
                textvariable=self.demo_capture_var,
                values=[self.demo_capture_display_by_key[capture_id] for capture_id in self.demo_capture_ids],
                state="readonly",
            )
            self.demo_capture_box.pack(fill="x", pady=(0, 4))
            self.demo_capture_box.bind("<<ComboboxSelected>>", self.on_demo_capture_selected)
            demo_buttons = ttk.Frame(demo_frame)
            demo_buttons.pack(fill="x")
            ttk.Button(demo_buttons, text="< Prev", command=self.previous_demo_capture).pack(side="left", fill="x", expand=True)
            ttk.Button(demo_buttons, text="Next >", command=self.next_demo_capture).pack(
                side="left", fill="x", expand=True, padx=(4, 0)
            )
            ttk.Label(demo_frame, text="ROI detection algorithm").pack(anchor="w", pady=(5, 0))
            self.demo_algorithm_var = tk.StringVar(value=DEMO_AUTOMATIC_ALGORITHM_LABEL)
            self.demo_algorithm_box = ttk.Combobox(
                demo_frame,
                textvariable=self.demo_algorithm_var,
                values=list(self.demo_algorithm_display_to_name),
                state="readonly",
            )
            self.demo_algorithm_box.pack(fill="x", pady=(0, 4))
            self.demo_algorithm_box.bind("<<ComboboxSelected>>", self.on_demo_algorithm_selected)
            test_buttons = ttk.Frame(demo_frame)
            test_buttons.pack(fill="x")
            ttk.Button(
                test_buttons,
                text="Run ROI detection",
                command=self.rerun_demo_detection,
            ).pack(side="left", fill="x", expand=True)
            ttk.Button(
                test_buttons,
                text="Advanced lab",
                command=self.open_advanced_vision_lab,
            ).pack(side="left", fill="x", expand=True, padx=(4, 0))
            ttk.Label(demo_frame, textvariable=self.demo_move_var, wraplength=330).pack(
                anchor="w", pady=(5, 0)
            )
            self.demo_source_label = tk.Label(
                demo_frame,
                textvariable=self.demo_source_var,
                anchor="w",
                justify="left",
                wraplength=330,
            )
            self.demo_source_label.pack(fill="x", pady=(5, 0))
            self.refresh_demo_source_label()
    
        ttk.Label(side, textvariable=self.capture_title_var, font=("", 12, "bold")).pack(anchor="w")
        ttk.Label(side, textvariable=self.settings_var, wraplength=330).pack(anchor="w", pady=(2, 10))

        view_frame = ttk.LabelFrame(side, text="View", padding=6)
        view_frame.pack(fill="x", pady=(0, 6))
        ttk.Button(view_frame, text="-", width=3, command=self.zoom_out).pack(side="left")
        self.zoom_status_var = tk.StringVar(value="fit")
        ttk.Label(view_frame, textvariable=self.zoom_status_var, width=7, anchor="center").pack(side="left", padx=4)
        ttk.Button(view_frame, text="+", width=3, command=self.zoom_in).pack(side="left")
        ttk.Button(view_frame, text="Fit", command=self.zoom_fit).pack(side="left", padx=(6, 0))

        self.role_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="roi")
        self.shape_label_var = tk.StringVar()
        self.role_frame: ttk.LabelFrame | None = None
        self.mode_frame: ttk.LabelFrame | None = None
        self.default_actions_frame: ttk.LabelFrame | None = None
        self.radius_calibration_frame: ttk.Frame | None = None
        self.expected_radius_px_var: tk.StringVar | None = None
        if self.has_required_roles and not self.autofocus_setup_only:
            self.role_frame = ttk.LabelFrame(side, text="Role", padding=6)
            self.role_frame.pack(fill="x", pady=(0, 6))
            self.role_box = ttk.Combobox(self.role_frame, textvariable=self.role_var, values=self.role_display_values, state="readonly")
            self.role_box.pack(fill="x")
            self.role_box.bind("<<ComboboxSelected>>", self.on_role_changed)
            self.refresh_role_selector(preserve_role=self.required_roles[0])

            self.mode_frame = ttk.LabelFrame(side, text="Input mode", padding=6)
            self.mode_frame.pack(fill="x", pady=(0, 6))
            ttk.Radiobutton(self.mode_frame, text="Automatic ROI detection", value="roi", variable=self.mode_var, command=self.on_mode_changed).pack(anchor="w")
            if not self.role_setter_mode:
                ttk.Radiobutton(
                    self.mode_frame, text="Hand-draw shape", value="hand", variable=self.mode_var, command=self.on_mode_changed
                ).pack(anchor="w")
            ttk.Label(self.mode_frame, textvariable=self.shape_label_var, wraplength=330).pack(anchor="w", pady=(4, 0))
        else:
            self.shape_label_var.set("No drawn measurement is required; visually inspect the fresh image before submitting.")

        if not self.role_setter_mode:
            self.selection_actions_frame = ttk.LabelFrame(
                side, text="Focus rectangle" if self.autofocus_setup_only else "Review action", padding=6
            )
            self.selection_actions_frame.pack(fill="x", pady=(0, 6))
            self.selection_actions_frame.columnconfigure(0, weight=1)
            self.primary_action_button = ttk.Button(
                self.selection_actions_frame,
                text="Preview",
                command=self.on_primary_action,
                style="Yellow.TButton",
                state="disabled",
            )
            self.primary_action_button.grid(row=0, column=0, sticky="ew", pady=2)
            if self.autofocus_setup_only:
                ttk.Label(self.selection_actions_frame, textvariable=self.shape_label_var, wraplength=330).grid(
                    row=1, column=0, sticky="w", pady=(6, 4)
                )
                self.focus_proposal_button = ttk.Button(
                    self.selection_actions_frame, text="Use automatic proposal",
                    command=self.use_automatic_focus_roi, state="disabled",
                )
                self.focus_proposal_button.grid(row=2, column=0, sticky="ew", pady=2)
                self.skip_autofocus_button = ttk.Button(
                    self.selection_actions_frame, text="Skip autofocus — use current focus",
                    command=self.skip_autofocus,
                )
                self.skip_autofocus_button.grid(row=3, column=0, sticky="ew", pady=(8, 2))
            if self.has_required_roles and not self.autofocus_setup_only:
                self.accept_detection_button = ttk.Button(
                    self.selection_actions_frame,
                    text="Accept selected detection",
                    command=self.confirm_selected_detection,
                    style="Accept.TButton",
                    state="disabled",
                )
                self.accept_detection_button.grid(row=1, column=0, sticky="ew", pady=2)
            if self.has_required_roles and self.loaded_seeds and not self.autofocus_setup_only:
                self.loaded_seed_button = ttk.Button(
                    self.selection_actions_frame,
                    text="Confirm loaded blue seed for this role",
                    command=self.confirm_loaded_seed,
                    style="Accept.TButton",
                )
                self.loaded_seed_button.grid(row=2, column=0, sticky="ew", pady=2)
            self.selection_legend = ttk.Label(
                self.selection_actions_frame,
                text="Solid yellow = selected; dashed = proposal only.",
                wraplength=330,
            )
            if self.has_required_roles and not self.autofocus_setup_only:
                self.selection_legend.grid(row=3, column=0, sticky="w", pady=(4, 0))

        if self.has_required_roles and not self.autofocus_setup_only:
            self.default_actions_frame = ttk.LabelFrame(
                side,
                text="ROI authoring" if self.role_setter_mode else "Manual controls",
                padding=6,
            )
            self.default_actions_frame.pack(fill="x", pady=(0, 6))
            self.default_actions_frame.columnconfigure(0, weight=1)
            self.clear_selection_button = ttk.Button(
                self.default_actions_frame,
                text="Clear saved ROI for role" if self.role_setter_mode else "Clear selection",
                command=self.clear_role,
            )
            self.clear_selection_button.grid(row=0, column=0, sticky="ew", pady=2)
            self.clear_roi_detection_button = ttk.Button(
                self.default_actions_frame,
                text="Clear ROI work" if self.role_setter_mode else "Clear ROI detection",
                command=self.clear_rois_and_detections,
            )
            self.clear_roi_detection_button.grid(row=1, column=0, sticky="ew", pady=2)
            if self.role_setter_mode:
                self.radius_calibration_frame = ttk.Frame(self.default_actions_frame)
                self.radius_calibration_frame.pack(fill="x", pady=(6, 2))
                ttk.Label(
                    self.radius_calibration_frame,
                    text="Reviewed ball radius (px)",
                ).pack(anchor="w")
                radius_row = ttk.Frame(self.radius_calibration_frame)
                radius_row.pack(fill="x", pady=(2, 0))
                radius_row.columnconfigure(0, weight=1)
                self.expected_radius_px_var = tk.StringVar(value="")
                radius_entry = ttk.Entry(radius_row, textvariable=self.expected_radius_px_var, width=10)
                radius_entry.grid(row=0, column=0, sticky="ew", padx=(0, 4))
                radius_entry.bind("<Return>", self.apply_reviewed_circle_radius)
                radius_entry.bind("<KP_Enter>", self.apply_reviewed_circle_radius)
                ttk.Button(
                    radius_row,
                    text="Apply",
                    command=self.apply_reviewed_circle_radius,
                ).grid(row=0, column=1, sticky="e")
                self.refresh_reviewed_circle_radius_control()
        self.detected_frame = ttk.LabelFrame(
            side,
            text="Detected shapes (preview only)" if self.role_setter_mode else "ROI candidates - not selected",
            padding=4,
        )
        if self.has_required_roles and not self.autofocus_setup_only:
            self.detected_frame.pack(fill="both", expand=True, pady=(0, 6))
        self.detected_tree = ttk.Treeview(
            self.detected_frame,
            columns=("kind", "source", "shape", "score"),
            show="headings",
            height=7,
            selectmode="browse",
        )
        for column, width in (("kind", 70), ("source", 70), ("shape", 135), ("score", 45)):
            self.detected_tree.heading(column, text=column.title())
            self.detected_tree.column(column, width=width, anchor="w")
        self.detected_tree.pack(fill="both", expand=True)
        self.detected_tree.bind("<<TreeviewSelect>>", self.on_detection_selected)

        self.confirmed_frame = ttk.LabelFrame(
            side,
            text="Saved ROIs" if self.role_setter_mode else "Selected for execution",
            padding=4,
        )
        if self.has_required_roles and not self.autofocus_setup_only:
            self.confirmed_frame.pack(fill="both", expand=True, pady=(0, 6))
        self.confirmed_tree = ttk.Treeview(
            self.confirmed_frame,
            columns=("role", "shape", "source"),
            show="headings",
            height=7,
        )
        for column, width in (("role", 145), ("shape", 65), ("source", 100)):
            heading = "ROI" if self.role_setter_mode and column == "shape" else column.title()
            self.confirmed_tree.heading(column, text=heading)
            self.confirmed_tree.column(column, width=width, anchor="w")
        self.confirmed_tree.pack(fill="both", expand=True)

        self.status_var = tk.StringVar()
        ttk.Label(side, textvariable=self.status_var, wraplength=330).pack(anchor="w", pady=(0, 8))
        self.next_action_var = tk.StringVar(value=self.next_action_text())
        ttk.Label(side, textvariable=self.next_action_var, wraplength=330, foreground="#0957c3").pack(
            anchor="w", pady=(0, 8)
        )

        actions = ttk.Frame(side)
        self.actions_frame = actions
        actions.pack(fill="x")
        if self.role_setter_mode:
            submit_text = "Save this capture's ROIs" if self.role_setter_session_mode else "Save role ROIs"
            self.submit_button = ttk.Button(
                actions,
                text=submit_text,
                command=self.submit,
                style="Accept.TButton",
                state="normal" if self.required_roles else "disabled",
            )
            self.submit_button.pack(fill="x", pady=2)
        if self.role_setter_mode and self.required_roles:
            ttk.Button(
                actions,
                text="Save selected role ROI only",
                command=self.submit_selected_role,
            ).pack(fill="x", pady=2)
            ttk.Button(
                actions,
                text="Delete selected saved default",
                command=self.delete_selected_saved_default,
                style="Cancel.TButton",
            ).pack(fill="x", pady=2)
        if not self.role_setter_mode:
            ttk.Button(
                actions,
                text="Retake",
                command=self.retake,
                style="Retake.TButton",
            ).pack(fill="x", pady=2)
            if autofocus_enabled(self.capture_id):
                self.autofocus_retake_button = ttk.Button(
                    actions,
                    text="Retake and Autofocus",
                    command=lambda: self.autofocus_and_retake(force_dialog=True),
                    style="Yellow.TButton",
                    state="disabled",
                )
                self.autofocus_retake_button.pack(fill="x", pady=2)
            ttk.Separator(actions, orient="horizontal").pack(fill="x", pady=(10, 6))
        ttk.Button(
            actions,
            text="Finish" if self.role_setter_session_mode else "Cancel",
            command=self.finish_role_setter_session if self.role_setter_session_mode else self.cancel,
            style="Cancel.TButton",
        ).pack(fill="x", pady=2)
        self.bind_side_mousewheel(side_outer)

    def load_image_once(self) -> None:
        if self.photo is not None:
            return
        if not self.image_path.is_file():
            raise FileNotFoundError(f"image does not exist: {self.image_path}")
        if self.image_path.suffix.lower() == ".bmp":
            pgm_path, width, height = bmp_to_pgm(self.image_path)
            self.temp_files.append(pgm_path)
            self.photo = tk.PhotoImage(file=str(pgm_path))
            self.image_size = (width, height)
        else:
            self.photo = tk.PhotoImage(file=str(self.image_path))
            self.image_size = (self.photo.width(), self.photo.height())

    def load_gray_once(self) -> Any:
        if DETECTION_IMPORT_ERROR is not None:
            raise RuntimeError(f"ROI detection is unavailable: {DETECTION_IMPORT_ERROR}")
        if self.gray_image is None:
            self.gray_image = read_grayscale_image(self.image_path)
        return self.gray_image

    def refresh_rb_detection(self) -> None:
        """Recalculate independent cyan and cyan-supported yellow for this image."""

        self.clear_next_position_preview()
        self.rb_detection = None
        self.rb_detection_error = ""
        self.rb_detection_source_sha256 = ""
        self.cyan_trench_right_detection = None
        target_kind = str(CAPTURE_SPECS[self.capture_id].get("target_kind") or "")
        if target_kind not in {"rectangle", "ball"}:
            self.refresh_review_controls()
            return
        try:
            gray = self.load_gray_once()
            self.rb_detection = detect_lab_target(gray, self.capture_id)
            if "trench_side_right" in self.required_roles:
                self.cyan_trench_right_detection = detect_cyan_trench_right(
                    gray,
                    reference_rectangle=self.rb_detection.yellow,
                )
            self.rb_detection_source_sha256 = sha256_path(self.image_path)
        except Exception as exc:
            self.rb_detection_error = f"{type(exc).__name__}: {exc}"
        self.refresh_review_controls()

    def current_yellow_role_entries(self) -> dict[str, JsonDict]:
        """Return capture-wide Yellow/cyan proposals without touching ROI detections."""

        detection = self.__dict__.get("rb_detection")
        yellow = detection.yellow if detection is not None else None
        entries = accepted_yellow_role_entries(self.capture_id, yellow)
        if "trench_side_right" in self.required_roles:
            trench_entry = accepted_cyan_trench_right_entry(
                self.__dict__.get("cyan_trench_right_detection")
            )
            if trench_entry is not None:
                entries["trench_side_right"] = trench_entry
        return entries

    def yellow_fillable_roles(self) -> list[str]:
        return [
            role
            for role in self.current_yellow_role_entries()
            if role in self.required_roles and role not in self.confirmed
        ]

    def confirmed_selection_category(self) -> str:
        sources = {
            str(entry.get("source") or "")
            for role, entry in self.confirmed.items()
            if role in self.required_roles and isinstance(entry, dict)
        }
        if not sources:
            return ""
        if sources <= YELLOW_CONFIRMED_SOURCES:
            return "yellow"
        if sources == {"hand_drawn"}:
            return "hand_drawn"
        return "selection"

    def has_fresh_activated_preview(self) -> bool:
        pending = self.__dict__.get("pending_submit_result")
        if not isinstance(pending, dict):
            return False
        generation = self.__dict__.get("preview_generation")
        if self.__dict__.get("pending_submit_generation") != generation:
            return False
        binding = pending.get("preview_binding")
        return isinstance(binding, dict) and binding.get("preview_generation") == generation

    def primary_action_descriptor(self) -> tuple[str, str, bool]:
        """Return the single review action's label, intent, and enabled state."""

        if bool(self.__dict__.get("role_setter_mode", False)):
            return "", "", False
        if bool(self.__dict__.get("autofocus_setup_only", False)):
            seed, _source = self.autofocus_seed()
            return "Start autofocus with this rectangle", "autofocus", seed is not None
        if self.has_fresh_activated_preview():
            if not self.__dict__.get("required_roles", ()):
                return "Execute", "execute", True
            category = self.confirmed_selection_category()
            if category == "yellow":
                return "Accept Yellow + Execute", "execute", True
            if category == "hand_drawn":
                return "Hand-Drawn + Execute", "execute", True
            return "Selection + Execute", "execute", True
        if not self.__dict__.get("required_roles", ()):
            return "Preview", "preview_selection", True
        mode = self.mode_var.get() if hasattr(self, "mode_var") else "roi"
        category = self.confirmed_selection_category()
        if mode == "hand":
            if category in {"", "hand_drawn"}:
                return "Hand-Drawn + Preview", "preview_hand_drawn", True
            return "Selection + Preview", "preview_selection", True
        if self.yellow_fillable_roles():
            return "Accept Yellow + Preview", "accept_yellow_preview", True
        return "Selection + Preview", "preview_selection", True

    def refresh_mode_visibility(self) -> None:
        if bool(self.__dict__.get("role_setter_mode", False)) or not hasattr(self, "mode_var"):
            return
        has_roles = bool(self.__dict__.get("required_roles", ())) and not bool(self.__dict__.get("autofocus_setup_only", False))
        roi_mode = self.mode_var.get() == "roi"
        detection_button = self.__dict__.get("accept_detection_button")
        if detection_button is not None:
            if has_roles and roi_mode:
                detection_button.grid()
            else:
                detection_button.grid_remove()
        selection_legend = self.__dict__.get("selection_legend")
        if selection_legend is not None:
            if has_roles:
                selection_legend.grid()
            else:
                selection_legend.grid_remove()
        clear_roi_button = self.__dict__.get("clear_roi_detection_button")
        if clear_roi_button is not None:
            if has_roles and roi_mode:
                clear_roi_button.grid()
            else:
                clear_roi_button.grid_remove()
        role_frame = self.__dict__.get("role_frame")
        mode_frame = self.__dict__.get("mode_frame")
        default_actions = self.__dict__.get("default_actions_frame")
        detected_frame = self.__dict__.get("detected_frame")
        confirmed_frame = self.__dict__.get("confirmed_frame")
        if not has_roles:
            for frame in (role_frame, mode_frame, default_actions, detected_frame, confirmed_frame):
                if frame is not None and frame.winfo_manager():
                    frame.pack_forget()
            return
        actions_frame = self.__dict__.get("actions_frame")
        selection_actions = self.__dict__.get("selection_actions_frame")
        if confirmed_frame is not None and not confirmed_frame.winfo_manager():
            pack_options: JsonDict = {"fill": "both", "expand": True, "pady": (0, 6)}
            if actions_frame is not None:
                pack_options["before"] = actions_frame
            confirmed_frame.pack(**pack_options)
        if detected_frame is not None and roi_mode and not detected_frame.winfo_manager():
            pack_options = {"fill": "both", "expand": True, "pady": (0, 6)}
            if confirmed_frame is not None:
                pack_options["before"] = confirmed_frame
            detected_frame.pack(**pack_options)
        elif detected_frame is not None and not roi_mode and detected_frame.winfo_manager():
            detected_frame.pack_forget()
        if default_actions is not None and not default_actions.winfo_manager():
            pack_options = {"fill": "x", "pady": (0, 6)}
            if detected_frame is not None and detected_frame.winfo_manager():
                pack_options["before"] = detected_frame
            elif confirmed_frame is not None:
                pack_options["before"] = confirmed_frame
            default_actions.pack(**pack_options)
        if role_frame is not None and not role_frame.winfo_manager():
            pack_options = {"fill": "x", "pady": (0, 6)}
            if selection_actions is not None:
                pack_options["before"] = selection_actions
            role_frame.pack(**pack_options)
        if mode_frame is not None and not mode_frame.winfo_manager():
            pack_options = {"fill": "x", "pady": (0, 6)}
            if selection_actions is not None:
                pack_options["before"] = selection_actions
            mode_frame.pack(**pack_options)

    def refresh_review_controls(self) -> None:
        """Refresh all state-derived controls from one place."""

        self.refresh_mode_visibility()
        proposal_button = self.__dict__.get("focus_proposal_button")
        if proposal_button is not None:
            proposal_button.configure(state="normal" if self.drawn_focus_roi is not None
                                      and self.automatic_focus_roi() is not None else "disabled")
        autofocus_retake = self.__dict__.get("autofocus_retake_button")
        if autofocus_retake is not None:
            autofocus_retake.configure(
                state="normal"
            )
        primary = self.__dict__.get("primary_action_button")
        if primary is not None:
            label, intent, enabled = self.primary_action_descriptor()
            self.primary_action_intent = intent
            primary.configure(
                text=label,
                state="disabled" if self.__dict__.get("primary_action_busy", False) or not enabled else "normal",
            )
        detection_button = self.__dict__.get("accept_detection_button")
        if detection_button is not None:
            index = self.__dict__.get("selected_detection_index")
            auto_items = self.__dict__.get("auto_items", [])
            valid_index = isinstance(index, int) and 0 <= index < len(auto_items)
            detection_button.configure(
                state=(
                    "normal"
                    if self.__dict__.get("required_roles") and self.mode_var.get() == "roi" and valid_index
                    else "disabled"
                )
            )
        clear_selection = self.__dict__.get("clear_selection_button")
        if clear_selection is not None:
            if bool(self.__dict__.get("role_setter_mode", False)):
                selected = bool(self.__dict__.get("role_rois"))
            else:
                confirmed = self.__dict__.get("confirmed", {})
                role = self.current_role() if self.__dict__.get("required_roles") else ""
                yellow_group_exists = any(
                    isinstance(entry, dict)
                    and str(entry.get("source") or "") in YELLOW_CONFIRMED_SOURCES
                    for entry in confirmed.values()
                )
                selected = role in confirmed or (role not in confirmed and yellow_group_exists)
            clear_selection.configure(state="normal" if selected else "disabled")
        clear_roi = self.__dict__.get("clear_roi_detection_button")
        if clear_roi is not None:
            has_roi_work = bool(
                self.__dict__.get("rois")
                or self.__dict__.get("auto_items")
                or self.__dict__.get("selected_detection_index") is not None
            )
            clear_roi.configure(state="normal" if has_roi_work else "disabled")
        loaded_seed_button = self.__dict__.get("loaded_seed_button")
        if loaded_seed_button is not None:
            role = self.current_role() if self.required_roles else ""
            loaded_seed_button.configure(
                state="normal" if role in self.loaded_seeds and role not in self.confirmed else "disabled"
            )

    def on_primary_action(self) -> None:
        """Schedule one state-resolved action and ignore a rapid duplicate click."""

        if self.primary_action_busy:
            return
        _label, intent, enabled = self.primary_action_descriptor()
        if not enabled or not intent:
            return
        self.primary_action_busy = True
        self.primary_action_intent = intent
        self.primary_action_button.configure(state="disabled")
        self.after_idle(lambda selected_intent=intent: self.run_primary_action(selected_intent))

    def run_primary_action(self, intent: str) -> None:
        delayed_release = False
        try:
            if intent == "execute":
                self.submit()
            elif intent == "autofocus":
                self.autofocus_and_retake()
            elif intent == "accept_yellow_preview":
                self.accept_yellow()
            elif intent in {"preview_hand_drawn", "preview_selection"}:
                self.preview_next_position(show_messages=True, activate_submission=True)
        finally:
            if intent != "execute":
                try:
                    self.after(75, self.finish_primary_action)
                    delayed_release = True
                except (AttributeError, tk.TclError):
                    pass
            if not delayed_release:
                self.finish_primary_action()

    def finish_primary_action(self) -> None:
        """Re-enable the main action only after the rendered preview had a paint cycle."""

        self.primary_action_busy = False
        try:
            self.update_idletasks()
        except (AttributeError, tk.TclError):
            pass
        try:
            self.refresh_review_controls()
        except tk.TclError:
            pass

    def on_side_content_configure(self, _event: tk.Event) -> None:
        self.side_scroll_canvas.configure(scrollregion=self.side_scroll_canvas.bbox("all"))

    def on_side_canvas_configure(self, event: tk.Event) -> None:
        self.side_scroll_canvas.itemconfigure(self.side_scroll_window, width=max(1, event.width))
        self.side_scroll_canvas.configure(scrollregion=self.side_scroll_canvas.bbox("all"))

    def bind_side_mousewheel(self, widget: tk.Misc) -> None:
        widget.bind("<MouseWheel>", self.on_side_mouse_wheel, add="+")
        widget.bind("<Button-4>", lambda event: self.on_side_mouse_wheel(event, linux_units=-3), add="+")
        widget.bind("<Button-5>", lambda event: self.on_side_mouse_wheel(event, linux_units=3), add="+")
        for child in widget.winfo_children():
            self.bind_side_mousewheel(child)

    def on_side_mouse_wheel(self, event: tk.Event, linux_units: int | None = None) -> str:
        if linux_units is not None:
            units = linux_units
        else:
            delta = int(getattr(event, "delta", 0) or 0)
            units = -max(-3, min(3, delta // 120))
        if units:
            self.side_scroll_canvas.yview_scroll(units, "units")
        return "break"

    def refresh_role_selector(self, preserve_role: str | None = None) -> None:
        if not self.required_roles:
            if hasattr(self, "role_box"):
                self.role_box.configure(values=[])
            if hasattr(self, "role_var"):
                self.role_var.set("")
            return
        role = preserve_role
        if role is None and hasattr(self, "role_var"):
            role = self.current_role()
        if role not in self.required_roles:
            role = self.required_roles[0]
        saved_roles = set(self.role_rois) if self.role_setter_mode else set(self.confirmed)
        self.role_display_by_key = {item: role_display_label(item) for item in self.required_roles}
        self.base_role_key_by_display = {label: item for item, label in self.role_display_by_key.items()}
        self.role_key_by_display = {role_selector_label(item, saved_roles): item for item in self.required_roles}
        self.role_display_values = [role_selector_label(item, saved_roles) for item in self.required_roles]
        if hasattr(self, "role_box"):
            self.role_box.configure(values=self.role_display_values)
        if hasattr(self, "role_var"):
            self.role_var.set(role_selector_label(role, saved_roles))

    def next_action_text(self) -> str:
        if self.__dict__.get("autofocus_setup_only", False):
            return "Scan Camera Y or skip using the current focus. Then a fresh image opens for capture review."
        next_capture_id = NEXT_ZOOM_CAPTURE_BY_SOURCE.get(self.capture_id)
        parts: list[str] = []
        if self.capture_id in TOWER_MOVEMENT_PREVIEW_IDS:
            parts.append("tower move")
        if self.capture_id in CAMERA_MOVEMENT_PREVIEW_IDS:
            destination = NEXT_CAPTURE_BY_SOURCE.get(self.capture_id)
            try:
                camera_y = (
                    capture_camera_pose(self.data, destination).get("machine_y_um")
                    if destination
                    else None
                )
            except Exception:
                camera_y = None
            parts.append(
                f"camera move with Camera_Y {float(camera_y):g} um"
                if camera_y is not None
                else "camera move"
            )
        if next_capture_id:
            try:
                next_zoom = capture_settings(self.data, next_capture_id).get("zoom_um")
            except Exception:
                next_zoom = None
            parts.append(f"zoom to {float(next_zoom):g} um" if next_zoom is not None else "zoom")
        if not parts:
            return "Next step: no camera or tower movement preview is required."
        return "Next step: " + " and ".join(parts) + "."

    def image_path_for_demo_capture(self, capture_id: str) -> Path:
        source = self.demo_capture_sources.get(capture_id)
        if isinstance(source, dict) and source.get("image_path"):
            return Path(str(source["image_path"]))
        return self.demo_image_dir / f"{capture_id}.PNG"

    def demo_capture_label(self, capture_id: str) -> str:
        source = self.demo_capture_sources.get(capture_id, {})
        kind = str(source.get("source_kind") or "")
        suffix = {
            "run_evidence": "real run",
            "run_evidence_archive": "VISION-ONLY ARCHIVE",
            "manual_save": "manual save",
            "bundled_standard": "standard",
            "placeholder": "PLACEHOLDER",
        }.get(kind)
        base = demo_capture_label(capture_id)
        return f"{base} | {suffix}" if suffix else base

    def demo_source_text(self, capture_id: str) -> str:
        source = self.demo_capture_sources.get(capture_id, {})
        warning = str(source.get("warning") or "")
        if warning:
            return warning
        label = str(source.get("source_label") or "bundled local demo image")
        return f"Source: {label}"

    def demo_window_title(self, capture_id: str) -> str:
        source = self.demo_capture_sources.get(capture_id, {})
        suffix = " [PLACEHOLDER - UI PRACTICE ONLY]" if source.get("placeholder") else ""
        return f"Cleanroom review {capture_id} [OFFLINE TEST]{suffix}"

    def refresh_demo_source_label(self) -> None:
        self.demo_source_var.set(self.demo_source_text(self.capture_id))
        label = getattr(self, "demo_source_label", None)
        if label is not None:
            source = self.demo_capture_sources.get(self.capture_id, {})
            warning_source = source.get("placeholder") or source.get("source_kind") == "run_evidence_archive"
            label.configure(fg="#b00020" if warning_source else "#245f2a")

    def demo_cache_key(self, capture_id: str | None = None) -> str:
        return f"{self.demo_run_id}|{capture_id or self.capture_id}"

    def role_setter_capture_label(self, capture_id: str) -> str:
        source = self.role_setter_capture_sources[capture_id]
        revision = int(source.get("revision") or 0)
        recorded = str(source.get("recorded_at_utc") or "timestamp unavailable")
        return f"{capture_id} | revision {revision:03d} | {recorded}"

    def confirm_role_setter_change(self) -> bool:
        if not self.role_setter_dirty:
            return True
        answer = messagebox.askyesnocancel(
            "Unsaved ROI changes",
            f"Save the ROI changes for {self.capture_id} before continuing?",
        )
        if answer is None:
            return False
        if answer:
            self.submit()
            return not self.role_setter_dirty
        return True

    def on_role_setter_capture_selected(self, _event: tk.Event | None = None) -> None:
        display = self.role_setter_capture_var.get().strip()
        capture_id = self.role_setter_capture_key_by_display.get(display)
        if not capture_id or capture_id == self.capture_id:
            return
        if not self.confirm_role_setter_change():
            self.role_setter_capture_var.set(self.role_setter_capture_display_by_key[self.capture_id])
            return
        self.switch_role_setter_capture(capture_id)

    def switch_role_setter_capture(self, capture_id: str) -> None:
        source = self.role_setter_capture_sources.get(capture_id)
        if not isinstance(source, dict):
            messagebox.showerror("Capture unavailable", f"No validated raw image exists for {capture_id}.")
            return
        image_path = Path(str(source.get("image_path") or ""))
        if not image_path.is_file():
            messagebox.showerror("Capture unavailable", f"Missing validated raw image: {image_path}")
            return

        self.cancel_in_progress()
        self.capture_id = capture_id
        self.image_path = image_path
        self.drawn_focus_roi = None
        self.defaults = (
            self.data.get("role_defaults", {}).get("capture_defaults", {}).get(self.capture_id, {})
            if isinstance(self.data.get("role_defaults"), dict)
            else {}
        )
        self.required_roles = ROLE_SPECS[self.capture_id]
        self.has_required_roles = bool(self.required_roles)
        self.confirmed = {}
        self.role_rois = {}
        for role in self.required_roles:
            entry = self.defaults.get(role)
            if isinstance(entry, dict) and isinstance(entry.get("roi"), dict):
                self.role_rois[role] = json.loads(json.dumps(entry["roi"]))
        self.rois = []
        self.auto_items = []
        self.selected_detection_index = None
        self.next_position_indicators = []
        self.pending_submit_result = None
        self.role_setter_dirty = False
        self.photo = None
        self.display_photo = None
        self.gray_image = None
        self.rb_detection = None
        self.rb_detection_error = ""
        self.rb_detection_source_sha256 = ""
        self.cyan_trench_right_detection = None
        self.image_size = (0, 0)
        self.display_size = (0, 0)
        self.requested_scale = None
        self.origin = (0.0, 0.0)
        self.pan_offset = (0.0, 0.0)
        self.title(f"Cleanroom role setter {self.capture_id} | run {self.role_setter_run_id}")
        self.capture_title_var.set(self.capture_id)
        self.settings_var.set(settings_text(self.data, self.capture_id, self.request))
        self.submit_button.configure(text="Save this capture's ROIs")
        self.role_setter_capture_var.set(self.role_setter_capture_display_by_key[self.capture_id])
        self.refresh_role_selector(preserve_role=self.required_roles[0] if self.required_roles else None)
        self.populate_detection_tree()
        self.refresh_confirmed_tree()
        self.load_image_once()
        self.refresh_rb_detection()
        self.update_status()
        self.render_image(force=True)

    def finish_role_setter_session(self) -> None:
        if not self.confirm_role_setter_change():
            return
        self.result = {
            "action": "role_setter_finished",
            "run_id": self.role_setter_run_id,
            "saved_capture_ids": list(self.role_setter_saved_capture_ids),
        }
        self.destroy()

    def on_demo_run_selected(self, _event: tk.Event | None = None) -> None:
        run_id = self.demo_run_key_by_display.get(self.demo_run_var.get().strip())
        if run_id and run_id != self.demo_run_id:
            self.switch_demo_run(run_id)

    def switch_demo_run(self, run_id: str) -> None:
        run = self.demo_runs.get(run_id)
        if not isinstance(run, dict):
            messagebox.showerror("Saved run unavailable", f"Unknown saved run: {run_id}")
            return
        raw_sources = run.get("capture_sources")
        if not isinstance(raw_sources, dict):
            messagebox.showerror("Saved run unavailable", f"Run {run_id} has no validated images.")
            return
        sources = {
            str(capture_id): dict(source)
            for capture_id, source in raw_sources.items()
            if str(capture_id) in CAPTURE_SPECS and isinstance(source, dict)
        }
        capture_ids = [capture_id for capture_id in DEMO_CAPTURE_ORDER if capture_id in sources]
        if not capture_ids:
            messagebox.showerror("Saved run unavailable", f"Run {run_id} has no supported captures.")
            return
        if self.confirmed:
            self.demo_review_cache[self.demo_cache_key()] = json.loads(json.dumps(self.confirmed))
        self.demo_run_id = run_id
        self.demo_capture_sources = sources
        self.demo_capture_ids = capture_ids
        self.demo_capture_display_by_key = {
            capture_id: self.demo_capture_label(capture_id)
            for capture_id in self.demo_capture_ids
        }
        self.demo_capture_key_by_display = {
            label: capture_id for capture_id, label in self.demo_capture_display_by_key.items()
        }
        self.demo_run_var.set(self.demo_run_display_by_key.get(run_id, run_id))
        self.demo_capture_box.configure(
            values=[
                self.demo_capture_display_by_key[capture_id]
                for capture_id in self.demo_capture_ids
            ]
        )
        capture_id = self.capture_id if self.capture_id in self.demo_capture_ids else self.demo_capture_ids[0]
        self.switch_demo_capture(capture_id, auto_preview=False)

    def selected_demo_algorithm_name(self) -> str:
        if not getattr(self, "demo_mode", False) or not hasattr(self, "demo_algorithm_var"):
            return ""
        return self.demo_algorithm_display_to_name.get(self.demo_algorithm_var.get().strip(), "")

    def on_demo_algorithm_selected(self, _event: tk.Event | None = None) -> None:
        self.clear_next_position_preview()
        self.auto_items = []
        self.selected_detection_index = None
        self.populate_detection_tree()
        self.redraw_overlays()
        if self.rois:
            self.run_roi_detection()
        elif self.activate_saved_default_roi_for_current_role():
            return
        else:
            self.status_var.set("Algorithm selected. No saved default exists for this role; draw a feature ROI.")

    def rerun_demo_detection(self) -> None:
        if not self.required_roles:
            self.status_var.set("This visual-confirmation capture has no recognition role to test.")
            return
        self.run_roi_detection()

    def open_advanced_vision_lab(self) -> None:
        vision_lab_path = Path(str(self.request.get("vision_lab_path") or ""))
        session_root = Path(
            str(self.request.get("offline_session_dir") or self.image_path.parent)
        )
        if not vision_lab_path.is_file():
            messagebox.showerror("Advanced lab unavailable", "The vision-lab script was not supplied.")
            return
        session_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        stem = f"{stamp}_{self.demo_run_id or 'offline'}_{self.capture_id}"
        roi_path = session_root / f"{stem}_rois.json"
        result_path = session_root / f"{stem}_result.json"
        log_path = session_root / f"{stem}_advanced_lab.log"
        command = [
            sys.executable,
            str(vision_lab_path),
            "--image",
            str(self.image_path),
            "--capture-id",
            self.capture_id,
            "--roi-output",
            str(roi_path),
            "--result-output",
            str(result_path),
        ]
        try:
            with log_path.open("ab") as log_stream:
                process = subprocess.Popen(
                    command,
                    cwd=str(vision_lab_path.parent),
                    stdin=subprocess.DEVNULL,
                    stdout=log_stream,
                    stderr=subprocess.STDOUT,
                )
        except OSError as exc:
            messagebox.showerror("Advanced lab unavailable", str(exc))
            return
        self.status_var.set(f"Advanced vision lab opened for {self.capture_id} (process {process.pid}).")

    def switch_demo_capture(self, capture_id: str, *, auto_preview: bool = True) -> None:
        if capture_id not in CAPTURE_SPECS:
            messagebox.showerror("Demo capture unavailable", f"Unknown capture id: {capture_id}")
            return
        image_path = self.image_path_for_demo_capture(capture_id)
        if not image_path.is_file():
            messagebox.showerror("Demo image missing", f"Missing local demo image: {image_path}")
            return

        if self.confirmed:
            self.demo_review_cache[self.demo_cache_key()] = json.loads(json.dumps(self.confirmed))
        self.clear_next_position_preview()
        self.cancel_in_progress()
        self.capture_id = capture_id
        self.image_path = image_path
        self.drawn_focus_roi = None
        self.defaults = (
            self.data.get("role_defaults", {}).get("capture_defaults", {}).get(self.capture_id, {})
            if isinstance(self.data.get("role_defaults"), dict)
            else {}
        )
        self.required_roles = ROLE_SPECS[self.capture_id]
        self.has_required_roles = bool(self.required_roles)
        self.confirmed = json.loads(json.dumps(self.demo_review_cache.get(self.demo_cache_key(capture_id), {})))
        self.role_rois = {}
        self.rois = []
        self.auto_items = []
        self.selected_detection_index = None
        self.next_position_indicators = []
        self.pending_submit_result = None
        self.photo = None
        self.display_photo = None
        self.gray_image = None
        self.rb_detection = None
        self.rb_detection_error = ""
        self.rb_detection_source_sha256 = ""
        self.cyan_trench_right_detection = None
        self.image_size = (0, 0)
        self.display_size = (0, 0)
        self.requested_scale = None
        self.origin = (0.0, 0.0)
        self.pan_offset = (0.0, 0.0)
        self.title(self.demo_window_title(self.capture_id))
        self.capture_title_var.set(self.capture_id)
        self.settings_var.set(settings_text(self.data, self.capture_id, self.request))
        self.demo_move_var.set(DEMO_MOVE_LABELS.get(self.capture_id, "review capture"))
        self.refresh_demo_source_label()
        if hasattr(self, "demo_capture_var"):
            self.demo_capture_var.set(self.demo_capture_display_by_key.get(self.capture_id, demo_capture_label(self.capture_id)))
        self.refresh_role_selector(preserve_role=self.required_roles[0] if self.required_roles else None)
        self.populate_detection_tree()
        self.refresh_confirmed_tree()
        self.load_image_once()
        self.refresh_rb_detection()
        self.update_status()
        self.render_image(force=True)
        if self.required_roles:
            self.after_idle(self.activate_saved_default_roi_for_current_role)
        if auto_preview:
            self.after(
                50,
                lambda: self.preview_next_position(
                    show_messages=False,
                    activate_submission=False,
                ),
            )

    def current_demo_capture_index(self) -> int:
        try:
            return self.demo_capture_ids.index(self.capture_id)
        except ValueError:
            return 0

    def on_demo_capture_selected(self, _event: tk.Event | None = None) -> None:
        capture_id = self.demo_capture_key_by_display.get(self.demo_capture_var.get().strip())
        if capture_id:
            self.switch_demo_capture(capture_id)

    def previous_demo_capture(self) -> None:
        index = (self.current_demo_capture_index() - 1) % len(self.demo_capture_ids)
        self.switch_demo_capture(self.demo_capture_ids[index])

    def next_demo_capture(self) -> None:
        index = (self.current_demo_capture_index() + 1) % len(self.demo_capture_ids)
        self.switch_demo_capture(self.demo_capture_ids[index])

    def current_role(self) -> str:
        if not self.required_roles:
            return ""
        value = self.role_var.get().strip()
        if value in self.role_key_by_display:
            return self.role_key_by_display[value]
        stripped = strip_saved_role_prefix(value)
        return self.base_role_key_by_display.get(stripped, stripped)

    def current_shape_kind(self) -> str:
        return role_shape_kind(self.current_role())

    def current_roi_kind(self) -> str:
        return roi_kind_for_shape_kind(self.current_shape_kind())

    def saved_default_roi_for_role(self, role: str | None = None) -> JsonDict | None:
        """Return a copy of the canonical saved ROI for one capture role."""

        role_key = role or self.current_role()
        entry = self.defaults.get(role_key) if isinstance(self.defaults, dict) else None
        roi = entry.get("roi") if isinstance(entry, dict) else None
        return json.loads(json.dumps(roi)) if isinstance(roi, dict) else None

    def activate_saved_default_roi_for_current_role(self) -> bool:
        """Load and autorun the current role's saved ROI without confirming it."""

        if self.role_setter_mode or not self.required_roles or self.__dict__.get("autofocus_setup_only", False):
            return False
        role = self.current_role()
        payload = self.saved_default_roi_for_role(role)
        if payload is None:
            return False
        try:
            width, height = roi_width_height(payload)
            if width < 3.0 or height < 3.0:
                raise ValueError("saved ROI is too small")
            if roi_covers_full_image(payload, self.image_size):
                raise ValueError("saved ROI covers the full image")
            self.rois = [self.make_vision_roi(payload)]
        except Exception as exc:
            self.rois = []
            self.auto_items = []
            self.selected_detection_index = None
            self.populate_detection_tree()
            self.redraw_overlays()
            self.status_var.set(f"Saved default ROI for {role_display_label(role)} is invalid: {exc}")
            return False
        self.run_roi_detection(preferred_roi=payload)
        self.redraw_overlays()
        return True

    def on_role_changed(self, _event: tk.Event | None = None) -> None:
        if not self.required_roles:
            return
        self.clear_next_position_preview()
        self.cancel_in_progress()
        self.rois = []
        self.auto_items = []
        self.selected_detection_index = None
        self.update_status()
        self.populate_detection_tree()
        self.redraw_overlays()
        self.refresh_reviewed_circle_radius_control()
        if not self.role_setter_mode:
            self.activate_saved_default_roi_for_current_role()

    def refresh_reviewed_circle_radius_control(self) -> None:
        """Show the saved spoke-radius calibration only for a circle role."""

        frame = getattr(self, "radius_calibration_frame", None)
        variable = getattr(self, "expected_radius_px_var", None)
        if frame is None or variable is None or not getattr(self, "required_roles", ()):
            return
        role = self.current_role()
        if role_shape_kind(role) != "circle":
            frame.pack_forget()
            variable.set("")
            return
        frame.pack(fill="x", pady=(6, 2))
        roi = self.role_rois.get(role)
        radius = roi.get("expected_radius_px") if isinstance(roi, dict) else None
        variable.set("" if radius is None else f"{float(radius):.6g}")

    def apply_reviewed_circle_radius(self, _event: tk.Event | None = None) -> str:
        """Attach an explicit operator-reviewed radius to the current saved ROI."""

        variable = getattr(self, "expected_radius_px_var", None)
        if variable is None or not getattr(self, "role_setter_mode", False):
            return "break"
        role = self.current_role()
        if role_shape_kind(role) != "circle":
            self.status_var.set("A reviewed radius applies only to a ball circle role.")
            return "break"
        roi = self.role_rois.get(role)
        if not isinstance(roi, dict):
            self.status_var.set("Draw or load the circle ROI before entering its reviewed radius.")
            return "break"
        try:
            radius = float(variable.get())
        except (TypeError, ValueError):
            self.status_var.set("Reviewed ball radius must be a number in raw-image pixels.")
            return "break"
        if not math.isfinite(radius) or radius < 3.0:
            self.status_var.set("Reviewed ball radius must be finite and at least 3 pixels.")
            return "break"
        roi["expected_radius_px"] = radius
        self.role_setter_dirty = True
        self.rois = [self.make_vision_roi(roi)]
        if DETECTION_IMPORT_ERROR is None:
            self.run_roi_detection(preferred_roi=roi)
        self.refresh_confirmed_tree()
        self.redraw_overlays()
        self.status_var.set(
            f"Saved reviewed radius {radius:.3f} px for {role_display_label(role)}; "
            "save this capture's ROIs to persist it."
        )
        return "break"

    def on_mode_changed(self) -> None:
        new_mode = self.mode_var.get()
        # Tk calls this command even when an already-selected radio button is
        # clicked again. Preserve an in-progress drag unless the mode changed.
        if new_mode != self.last_mode:
            self.clear_next_position_preview()
            self.cancel_in_progress()
            self.last_mode = new_mode
        self.selected_detection_index = None
        self.update_status()
        self.populate_detection_tree()
        self.redraw_overlays()

    def rb_status_suffix(self) -> str:
        if self.rb_detection_error:
            return f" | cyan/yellow unavailable: {self.rb_detection_error}"
        if self.rb_detection is None:
            return ""
        yellow_state = "yellow shown" if self.rb_detection.yellow is not None else "manual autofocus ROI available"
        trench_state = ""
        if "trench_side_right" in self.required_roles:
            status = (
                self.cyan_trench_right_detection.status
                if self.cyan_trench_right_detection is not None
                else "MISSING"
            )
            trench_state = f"; independent cyan trench-right {status.lower()}"
        return f" | cyan/yellow {self.rb_detection.status}; {yellow_state}{trench_state}"

    def update_status(self) -> None:
        if bool(self.__dict__.get("autofocus_setup_only", False)):
            self.shape_label_var.set(
                "Drag from one corner to the opposite corner to replace the yellow focus rectangle. "
                "Keep the area inside the image and at least 8 pixels wide and high."
            )
            seed, source = self.autofocus_seed()
            self.status_var.set("No automatic focus area found. Draw a rectangle to start autofocus, or skip to use current focus."
                                if seed is None else "Your focus rectangle is ready."
                                if source == "operator_drawn_rectangle" else
                                "Automatic focus rectangle proposed. Keep it or drag a replacement.")
            self.refresh_confirmed_tree()
            self.refresh_review_controls()
            return
        if not self.required_roles:
            self.shape_label_var.set(
                "No drawn measurement is required. Click Preview, inspect the image, then use the same button to Execute."
            )
            self.status_var.set(f"{self.capture_id}: visual confirmation only")
            self.refresh_confirmed_tree()
            self.refresh_review_controls()
            return
        role = self.current_role()
        role_label = role_display_label(role)
        shape_kind = role_shape_kind(role)
        if self.role_setter_mode:
            roi_kind = roi_kind_for_shape_kind(shape_kind)
            self.shape_label_var.set(
                f"Draw a {roi_kind} ROI for {role_label}. The pink detection is a preview only; only the ROI is saved."
            )
            self.status_var.set(roi_count_status(self.capture_id, set(self.role_rois)) + self.rb_status_suffix())
            self.refresh_confirmed_tree()
            self.refresh_review_controls()
            return
        if self.mode_var.get() == "roi":
            roi_kind = roi_kind_for_shape_kind(shape_kind)
            if DETECTION_IMPORT_ERROR is None:
                self.shape_label_var.set(f"Draw a {roi_kind} ROI for {role_label}, then select and confirm a detected {shape_kind}.")
            else:
                self.shape_label_var.set(f"ROI detection is unavailable here; switch to hand-draw shape for {role_label}.")
        elif shape_kind == "circle":
            self.shape_label_var.set(f"Hand-draw {role_label}: press at the circle center, drag to the edge, release.")
        elif shape_kind == "line":
            self.shape_label_var.set(f"Hand-draw {role_label}: drag from one line endpoint to the other.")
        self.status_var.set(role_count_status(self.capture_id, set(self.confirmed)) + self.rb_status_suffix())
        self.refresh_confirmed_tree()
        self.refresh_review_controls()

    def refresh_confirmed_tree(self) -> None:
        self.confirmed_tree.delete(*self.confirmed_tree.get_children())
        if self.role_setter_mode:
            for role in self.required_roles:
                if role in self.role_rois:
                    roi = self.role_rois[role]
                    self.confirmed_tree.insert(
                        "",
                        "end",
                        values=(role_display_label(role), str(roi.get("kind") or ""), "saved ROI"),
                    )
            return
        for role in self.required_roles:
            if role in self.confirmed:
                entry = self.confirmed[role]
                self.confirmed_tree.insert(
                    "",
                    "end",
                    values=(role_display_label(role), entry["shape_kind"], entry.get("source", "")),
                )

    def on_canvas_configure(self, event: tk.Event) -> None:
        size = (int(event.width), int(event.height))
        if size != self.last_canvas_size:
            self.last_canvas_size = size
            self.render_image(force=True)

    def canvas_size(self) -> tuple[int, int]:
        width = max(1, self.canvas.winfo_width())
        height = max(1, self.canvas.winfo_height())
        if width <= 1 or height <= 1:
            self.update_idletasks()
            width = max(1, self.canvas.winfo_width())
            height = max(1, self.canvas.winfo_height())
        return width, height

    def fit_scale(self) -> float:
        if not self.photo:
            return 1.0
        width, height = self.canvas_size()
        return min(1.0, width / max(1, self.photo.width()), height / max(1, self.photo.height()))

    @staticmethod
    def display_photo_for_scale(source: tk.PhotoImage, requested_scale: float) -> tuple[tk.PhotoImage, float]:
        if requested_scale >= 1.0:
            zoom = max(1, int(round(requested_scale)))
            return source.zoom(zoom, zoom), float(zoom)
        subsample = max(1, int(math.ceil(1.0 / max(requested_scale, 1e-12))))
        return source.subsample(subsample, subsample), 1.0 / subsample

    @staticmethod
    def clamped_origin(
        origin: tuple[float, float],
        *,
        canvas_size: tuple[int, int],
        display_size: tuple[int, int],
    ) -> tuple[float, float]:
        canvas_width, canvas_height = canvas_size
        display_width, display_height = display_size
        if display_width <= canvas_width:
            ox = max(0.0, (canvas_width - display_width) / 2.0)
        else:
            ox = min(0.0, max(float(canvas_width - display_width), origin[0]))
        if display_height <= canvas_height:
            oy = max(0.0, (canvas_height - display_height) / 2.0)
        else:
            oy = min(0.0, max(float(canvas_height - display_height), origin[1]))
        return ox, oy

    def base_origin_for_display(self, display_size: tuple[int, int]) -> tuple[float, float]:
        canvas_width, canvas_height = self.canvas_size()
        display_width, display_height = display_size
        return (
            max(0.0, (canvas_width - display_width) / 2.0),
            max(0.0, (canvas_height - display_height) / 2.0),
        )

    def render_image(
        self,
        *,
        force: bool = False,
        anchor: tuple[tuple[float, float], tuple[float, float]] | None = None,
    ) -> None:
        if not self.photo:
            return
        if not force and self.canvas.find_withtag("image_layer"):
            self.redraw_overlays()
            return
        self.canvas.delete("image_layer")
        fit = self.fit_scale()
        requested = fit if self.requested_scale is None else max(fit, min(MAX_VIEW_SCALE, self.requested_scale))
        self.display_photo, self.scale = self.display_photo_for_scale(self.photo, requested)
        width = self.display_photo.width()
        height = self.display_photo.height()
        canvas_size = self.canvas_size()
        display_size = (width, height)
        base_x, base_y = self.base_origin_for_display(display_size)
        if anchor is None:
            raw_origin = (base_x + self.pan_offset[0], base_y + self.pan_offset[1])
        else:
            image_point, canvas_point = anchor
            raw_origin = (
                float(canvas_point[0]) - image_point[0] * self.scale,
                float(canvas_point[1]) - image_point[1] * self.scale,
            )
        self.origin = self.clamped_origin(raw_origin, canvas_size=canvas_size, display_size=display_size)
        self.pan_offset = (self.origin[0] - base_x, self.origin[1] - base_y)
        self.display_size = display_size
        self.canvas.create_image(self.origin[0], self.origin[1], anchor="nw", image=self.display_photo, tags=("image_layer",))
        self.redraw_overlays()
        self.zoom_status_var.set("fit" if self.requested_scale is None else f"{self.scale * 100:.0f}%")

    def image_to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return self.origin[0] + x * self.scale, self.origin[1] + y * self.scale

    def canvas_to_image(self, x: float, y: float) -> tuple[float, float]:
        image_x = (x - self.origin[0]) / max(self.scale, 1e-12)
        image_y = (y - self.origin[1]) / max(self.scale, 1e-12)
        if self.photo is not None:
            image_x = min(max(image_x, 0.0), float(max(self.photo.width() - 1, 0)))
            image_y = min(max(image_y, 0.0), float(max(self.photo.height() - 1, 0)))
        return image_x, image_y

    def zoom_levels(self) -> tuple[float, ...]:
        fit = self.fit_scale()
        levels = {fit, 1.0, MAX_VIEW_SCALE}
        levels.update(1.0 / value for value in (10, 8, 6, 5, 4, 3, 2))
        return tuple(sorted(level for level in levels if fit - 1e-9 <= level <= MAX_VIEW_SCALE + 1e-9))

    def zoom_step(self, direction: int, *, canvas_point: tuple[float, float] | None = None) -> None:
        if self.photo is None:
            return
        if canvas_point is None:
            canvas_width, canvas_height = self.canvas_size()
            canvas_point = (canvas_width / 2.0, canvas_height / 2.0)
        anchor_image = self.canvas_to_image(*canvas_point)
        levels = self.zoom_levels()
        current = self.scale if self.requested_scale is not None else self.fit_scale()
        current_index = min(range(len(levels)), key=lambda index: abs(levels[index] - current))
        next_index = max(0, min(len(levels) - 1, current_index + direction))
        self.requested_scale = levels[next_index]
        self.render_image(force=True, anchor=(anchor_image, canvas_point))

    def zoom_in(self) -> None:
        self.zoom_step(1)

    def zoom_out(self) -> None:
        self.zoom_step(-1)

    def zoom_fit(self) -> None:
        self.requested_scale = None
        self.pan_offset = (0.0, 0.0)
        self.render_image(force=True)

    def on_mouse_wheel(self, event: tk.Event) -> None:
        self.zoom_step(1 if event.delta > 0 else -1, canvas_point=(event.x, event.y))

    def on_pan_press(self, event: tk.Event) -> None:
        self.cancel_in_progress()
        self.pan_start_canvas = (float(event.x), float(event.y))
        self.pan_start_origin = self.origin
        self.pan_moved = False
        self.canvas.configure(cursor="fleur")

    def on_pan_drag(self, event: tk.Event) -> None:
        if self.pan_start_canvas is None or self.pan_start_origin is None:
            return
        dx = float(event.x) - self.pan_start_canvas[0]
        dy = float(event.y) - self.pan_start_canvas[1]
        if abs(dx) > 2.0 or abs(dy) > 2.0:
            self.pan_moved = True
        new_origin = (self.pan_start_origin[0] + dx, self.pan_start_origin[1] + dy)
        clamped = self.clamped_origin(
            new_origin,
            canvas_size=self.canvas_size(),
            display_size=self.display_size,
        )
        move_x = clamped[0] - self.origin[0]
        move_y = clamped[1] - self.origin[1]
        if move_x or move_y:
            self.origin = clamped
            base_x, base_y = self.base_origin_for_display(self.display_size)
            self.pan_offset = (self.origin[0] - base_x, self.origin[1] - base_y)
            self.canvas.move("image_layer", move_x, move_y)
            self.canvas.move("overlay", move_x, move_y)
            self.canvas.move("preview", move_x, move_y)

    def on_pan_release(self, _event: tk.Event) -> None:
        if not self.pan_moved:
            self.cancel_in_progress()
        self.pan_start_canvas = None
        self.pan_start_origin = None
        self.pan_moved = False
        self.canvas.configure(cursor="")

    def redraw_overlays(self) -> None:
        self.canvas.delete("overlay")
        if self.__dict__.get("autofocus_setup_only", False):
            seed, _source = self.autofocus_seed()
            if seed is not None:
                bounds = tuple(seed[key] for key in ("x1", "y1", "x2", "y2"))
                self.canvas.create_rectangle(
                    *self.image_to_canvas(*bounds[:2]), *self.image_to_canvas(*bounds[2:]),
                    outline=CONFIRMED_COLOR, width=3, tags=("overlay", "focus_roi"),
                )
            return
        self.draw_rb_cyan_yellow()
        self.draw_defaults()
        self.draw_loaded_seeds()
        self.draw_rois()
        self.draw_auto_items()
        self.draw_confirmed()
        self.draw_next_position_indicators()

    def draw_rb_cyan_yellow(self) -> None:
        result = self.rb_detection
        if result is None:
            return
        for contour in result.cyan_contours:
            if len(contour) < 2:
                continue
            canvas_points = [self.image_to_canvas(float(x), float(y)) for x, y in contour]
            if getattr(result, "target_kind", None) != "ball":
                canvas_points.append(canvas_points[0])
            flattened = [coordinate for point in canvas_points for coordinate in point]
            self.canvas.create_line(
                *flattened,
                fill=CYAN_SEGMENT_COLOR,
                dash=PROPOSAL_DASH,
                width=DETECTED_OVERLAY_WIDTH,
                tags=("overlay", "rb_cyan"),
            )
        yellow = result.yellow
        if isinstance(yellow, LabYellowRectangle):
            x1, y1, x2, y2 = yellow.bounds
            cx1, cy1 = self.image_to_canvas(x1, y1)
            cx2, cy2 = self.image_to_canvas(x2, y2)
            self.canvas.create_rectangle(
                cx1, cy1, cx2, cy2,
                outline=YELLOW_GEOMETRY_COLOR,
                dash=PROPOSAL_DASH,
                width=DETECTED_OVERLAY_WIDTH,
                tags=("overlay", "rb_yellow"),
            )
        elif isinstance(yellow, LabYellowCircle):
            cx, cy = self.image_to_canvas(*yellow.center)
            radius = float(yellow.radius_px) * self.scale
            self.canvas.create_oval(
                cx - radius, cy - radius, cx + radius, cy + radius,
                outline=YELLOW_GEOMETRY_COLOR,
                dash=PROPOSAL_DASH,
                width=DETECTED_OVERLAY_WIDTH,
                tags=("overlay", "rb_yellow"),
            )
        trench_detection = self.cyan_trench_right_detection
        trench = trench_detection.proposal if trench_detection is not None else None
        if trench is not None:
            x1, y1 = self.image_to_canvas(trench.x1, trench.y1)
            x2, y2 = self.image_to_canvas(trench.x2, trench.y2)
            self.canvas.create_line(
                x1,
                y1,
                x2,
                y2,
                fill=CYAN_SEGMENT_COLOR,
                dash=PROPOSAL_DASH,
                width=DETECTED_OVERLAY_WIDTH,
                tags=("overlay", "cyan_trench_right_proposal"),
            )
            self.canvas.create_text(
                x2 + 5,
                y2,
                text="cyan trench right",
                fill=CYAN_SEGMENT_COLOR,
                anchor="w",
                tags=("overlay", "cyan_trench_right_proposal"),
            )

    def draw_defaults(self) -> None:
        entries = (
            {role: {"roi": roi} for role, roi in self.role_rois.items()}
            if self.role_setter_mode
            else self.defaults
        )
        for role, entry in entries.items():
            if role not in self.required_roles:
                continue
            roi = entry.get("roi") if isinstance(entry, dict) else None
            if isinstance(roi, dict):
                self.draw_roi_payload(roi, DEFAULT_COLOR, dash=(4, 3), label=role_short_label(role))

    def draw_confirmed(self) -> None:
        for role, entry in self.confirmed.items():
            self.draw_shape(
                entry.get("shape_kind"),
                entry.get("shape", {}),
                CONFIRMED_COLOR,
                dash=None,
                label=role_short_label(role),
                width=CONFIRMED_OVERLAY_WIDTH,
            )

    def draw_loaded_seeds(self) -> None:
        for role, entry in self.loaded_seeds.items():
            if role in self.confirmed:
                continue
            self.draw_shape(
                entry.get("shape_kind"),
                entry.get("shape", {}),
                LOADED_SEED_COLOR,
                dash=(5, 3),
                label=f"loaded: {role_short_label(role)}",
            )

    def draw_rois(self) -> None:
        for roi in self.rois:
            payload = self.roi_payload(roi)
            color = ROI_COLORS.get(str(payload.get("kind") or ""), PREVIEW_COLOR)
            self.draw_roi_payload(payload, color, dash=PROPOSAL_DASH)

    def draw_roi_payload(
        self,
        payload: JsonDict,
        color: str,
        *,
        dash: tuple[int, int] | None = None,
        label: str | None = None,
    ) -> None:
        try:
            x1, y1 = self.image_to_canvas(float(payload["x1"]), float(payload["y1"]))
            x2, y2 = self.image_to_canvas(float(payload["x2"]), float(payload["y2"]))
            if payload.get("kind") == "circle":
                self.canvas.create_oval(x1, y1, x2, y2, outline=color, dash=dash, width=2, tags=("overlay",))
            else:
                self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, dash=dash, width=2, tags=("overlay",))
            if label:
                self.canvas.create_text(
                    (x1 + x2) / 2.0,
                    min(y1, y2) - 10,
                    text=label,
                    fill=color,
                    font=("", 8),
                    tags=("overlay",),
                )
        except Exception:
            return

    def draw_auto_items(self) -> None:
        for index, item in enumerate(self.auto_items):
            selected = index == self.selected_detection_index
            color = SELECTED_COLOR if selected else DETECTED_COLOR
            dash = PROPOSAL_DASH if selected else (2, 2)
            width = SELECTED_OVERLAY_WIDTH if selected else DETECTED_OVERLAY_WIDTH
            self.draw_shape(
                item["shape_kind"],
                item["shape"],
                color,
                dash=dash,
                label=f"auto {index + 1}",
                width=width,
            )
            self.draw_detection_hit_target(index, item)

    def draw_shape(
        self,
        kind: str,
        shape: JsonDict,
        color: str,
        dash: tuple[int, int] | None,
        label: str,
        *,
        width: int = 2,
    ) -> None:
        try:
            tags = ("overlay",)
            if kind == "circle":
                x, y = self.image_to_canvas(float(shape["x"]), float(shape["y"]))
                r = float(shape["radius"]) * self.scale
                self.canvas.create_oval(x - r, y - r, x + r, y + r, outline=color, dash=dash, width=width, tags=tags)
                self.canvas.create_text(x, y - r - 10, text=label, fill=color, font=("", 8), tags=tags)
            elif kind == "line":
                x1, y1 = self.image_to_canvas(float(shape["x1"]), float(shape["y1"]))
                x2, y2 = self.image_to_canvas(float(shape["x2"]), float(shape["y2"]))
                self.canvas.create_line(x1, y1, x2, y2, fill=color, dash=dash, width=width, tags=tags)
                self.canvas.create_text((x1 + x2) / 2.0, (y1 + y2) / 2.0 - 10, text=label, fill=color, font=("", 8), tags=tags)
        except Exception:
            return

    def draw_detection_hit_target(self, index: int, item: JsonDict) -> None:
        kind = str(item["shape_kind"])
        shape = item["shape"]
        tags = ("overlay", f"detection_hit_{index}")
        if kind == "circle":
            x, y = self.image_to_canvas(float(shape["x"]), float(shape["y"]))
            r = float(shape["radius"]) * self.scale
            pad = DETECTION_HIT_WIDTH_PX / 2.0
            self.canvas.create_oval(
                x - r - pad,
                y - r - pad,
                x + r + pad,
                y + r + pad,
                outline="",
                width=max(1, int(DETECTION_HIT_WIDTH_PX)),
                tags=tags,
            )
        elif kind == "line":
            x1, y1 = self.image_to_canvas(float(shape["x1"]), float(shape["y1"]))
            x2, y2 = self.image_to_canvas(float(shape["x2"]), float(shape["y2"]))
            self.canvas.create_line(x1, y1, x2, y2, fill="", width=max(1, int(DETECTION_HIT_WIDTH_PX)), tags=tags)

    def draw_next_position_indicators(self) -> None:
        for indicator in self.next_position_indicators:
            kind = str(indicator.get("kind") or "ball_target")
            if kind == "geometry_line":
                try:
                    x1, y1 = self.image_to_canvas(float(indicator["x1"]), float(indicator["y1"]))
                    x2, y2 = self.image_to_canvas(float(indicator["x2"]), float(indicator["y2"]))
                    color = str(indicator.get("color") or GEOMETRY_COLOR)
                    label = str(indicator.get("label") or "")
                    line_offset_px = float(indicator.get("line_offset_px") or 0.0)
                    line_dx = x2 - x1
                    line_dy = y2 - y1
                    line_length = math.hypot(line_dx, line_dy)
                    if line_offset_px and line_length > 1e-9:
                        normal_x = -line_dy / line_length
                        normal_y = line_dx / line_length
                        x1 += normal_x * line_offset_px
                        y1 += normal_y * line_offset_px
                        x2 += normal_x * line_offset_px
                        y2 += normal_y * line_offset_px
                    label_x = 0.5 * (x1 + x2) + float(indicator.get("label_dx") or 0.0)
                    label_y = 0.5 * (y1 + y2) + float(indicator.get("label_dy") or 0.0)
                    label_anchor = str(indicator.get("label_anchor") or "center")
                except Exception:
                    continue
                self.canvas.create_line(
                    x1, y1, x2, y2, fill=color,
                    width=max(1, int(indicator.get("width") or 4)),
                    tags=("overlay", "review_geometry"),
                )
                if label:
                    self.canvas.create_text(
                        label_x + 1, label_y + 1, text=label, fill=CANVAS_BG,
                        font=("", 9, "bold"), anchor=label_anchor,
                        tags=("overlay", "review_geometry"),
                    )
                    self.canvas.create_text(
                        label_x, label_y, text=label, fill=color,
                        font=("", 9, "bold"), anchor=label_anchor,
                        tags=("overlay", "review_geometry"),
                    )
                continue
            if kind == "recenter_arrow":
                try:
                    x1, y1 = self.image_to_canvas(float(indicator["x1"]), float(indicator["y1"]))
                    x2, y2 = self.image_to_canvas(float(indicator["x2"]), float(indicator["y2"]))
                except Exception:
                    continue
                self.canvas.create_line(
                    x1,
                    y1,
                    x2,
                    y2,
                    fill=CAMERA_TARGET_COLOR,
                    width=3,
                    arrow=tk.LAST,
                    arrowshape=(12, 14, 6),
                    tags=("overlay", "next_position"),
                )
                continue
            try:
                x, y = self.image_to_canvas(float(indicator["x"]), float(indicator["y"]))
                radius = float(indicator["radius"]) * self.scale
                if indicator.get("physical_outline") is not True:
                    radius = max(radius, 8.0)
                arm = max(12.0, radius * 0.35)
                label = str(indicator.get("label") or "next")
            except Exception:
                continue
            tags = ("overlay", "next_position")
            if kind == "geometry_point":
                dot = 5.0
                self.canvas.create_oval(
                    x - dot, y - dot, x + dot, y + dot,
                    outline=GEOMETRY_COLOR, fill=GEOMETRY_COLOR, width=2, tags=tags,
                )
                self.canvas.create_text(
                    x, y - 12, text=label, fill=GEOMETRY_COLOR,
                    font=("", 9, "bold"), tags=tags,
                )
                continue
            color = CAMERA_TARGET_COLOR if kind == "recenter_target" else NEXT_POSITION_COLOR
            if kind == "recenter_target":
                self.canvas.create_line(x - arm, y, x + arm, y, fill=color, width=3, tags=tags)
                self.canvas.create_line(x, y - arm, x, y + arm, fill=color, width=3, tags=tags)
                self.canvas.create_oval(
                    x - 3, y - 3, x + 3, y + 3,
                    outline=color, fill=color, tags=tags,
                )
                self.canvas.create_text(
                    x, y - arm - 12, text=label, fill=color,
                    font=("", 9, "bold"), tags=tags,
                )
                continue
            self.canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                outline=color,
                width=NEXT_POSITION_OVERLAY_WIDTH,
                tags=tags,
            )
            self.canvas.create_line(
                x - arm,
                y,
                x + arm,
                y,
                fill=color,
                width=NEXT_POSITION_OVERLAY_WIDTH,
                tags=tags,
            )
            self.canvas.create_line(
                x,
                y - arm,
                x,
                y + arm,
                fill=color,
                width=NEXT_POSITION_OVERLAY_WIDTH,
                tags=tags,
            )
            self.canvas.create_oval(
                x - 3,
                y - 3,
                x + 3,
                y + 3,
                outline=color,
                fill=color,
                tags=tags,
            )
            self.canvas.create_text(
                x,
                y - radius - 12,
                text=label,
                fill=color,
                font=("", 9, "bold"),
                tags=tags,
            )

    def clear_preview_items(self) -> None:
        for item in self.preview_items:
            self.canvas.delete(item)
        self.preview_items = []

    def clear_next_position_preview(self) -> None:
        self.preview_generation = int(self.__dict__.get("preview_generation", 0)) + 1
        self.next_position_indicators = []
        self.pending_submit_result = None
        self.pending_submit_generation = None
        if "submit_button" in self.__dict__:
            role_setter_session_mode = bool(
                self.__dict__.get("role_setter_session_mode", False)
            )
            text = (
                "Save this capture's ROIs"
                if role_setter_session_mode
                else "Save role ROIs"
            )
            self.submit_button.configure(
                text=text,
                state="normal" if self.__dict__.get("required_roles") else "disabled",
            )
        try:
            self.refresh_review_controls()
        except (AttributeError, tk.TclError):
            pass

    def cancel_in_progress(self) -> None:
        self.clear_preview_items()
        self.drag_start = None
        self.redraw_overlays()

    def on_press(self, event: tk.Event) -> None:
        if self.__dict__.get("autofocus_setup_only", False):
            self.clear_preview_items()
            x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
            self.drag_start = self.canvas_to_image(x, y)
            self.preview_items.append(self.canvas.create_rectangle(
                x, y, x, y, outline=PREVIEW_COLOR, width=2, tags=("preview",)))
            return
        if not self.required_roles:
            return
        self.clear_preview_items()
        canvas_x = self.canvas.canvasx(event.x)
        canvas_y = self.canvas.canvasy(event.y)
        image_point = self.canvas_to_image(canvas_x, canvas_y)
        clicked_detection = self.detection_index_at_image_point(image_point)
        if clicked_detection is not None:
            self.select_detection_index(clicked_detection)
            return
        self.drag_start = image_point
        self.preview_items.append(self.create_drag_preview(canvas_x, canvas_y, canvas_x, canvas_y))

    def on_drag(self, event: tk.Event) -> None:
        if self.drag_start is None or not self.preview_items:
            return
        canvas_x = self.canvas.canvasx(event.x)
        canvas_y = self.canvas.canvasy(event.y)
        start_x, start_y = self.image_to_canvas(*self.drag_start)
        if self.__dict__.get("autofocus_setup_only", False):
            self.canvas.coords(self.preview_items[0], start_x, start_y, canvas_x, canvas_y)
            return
        self.update_drag_preview(self.preview_items[0], start_x, start_y, canvas_x, canvas_y)

    def on_release(self, event: tk.Event) -> None:
        if self.drag_start is None:
            return
        start = self.drag_start
        end = self.canvas_to_image(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        self.drag_start = None
        self.clear_preview_items()
        if self.__dict__.get("autofocus_setup_only", False):
            self.set_drawn_focus_roi(start, end)
            return
        if math.hypot(end[0] - start[0], end[1] - start[1]) < 3.0:
            return
        if self.mode_var.get() == "roi":
            self.add_roi_from_drag(start, end)
            return
        self.confirm_hand_drag_shape(start, end)

    def create_drag_preview(self, x1: float, y1: float, x2: float, y2: float) -> int:
        if self.mode_var.get() == "roi":
            kind = self.current_roi_kind()
            color = ROI_COLORS.get(kind, PREVIEW_COLOR)
            if kind == "circle":
                return self.canvas.create_oval(x1, y1, x2, y2, outline=color, dash=(2, 2), width=2, tags=("preview",))
            return self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, dash=(2, 2), width=2, tags=("preview",))
        kind = self.current_shape_kind()
        if kind == "circle":
            return self.canvas.create_oval(x1, y1, x2, y2, outline=PREVIEW_COLOR, dash=(2, 2), width=2, tags=("preview",))
        return self.canvas.create_line(x1, y1, x2, y2, fill=PREVIEW_COLOR, dash=(2, 2), width=2, tags=("preview",))

    def update_drag_preview(self, item: int, start_x: float, start_y: float, x: float, y: float) -> None:
        if self.mode_var.get() == "roi" and self.current_roi_kind() == "circle":
            radius = math.hypot(x - start_x, y - start_y)
            self.canvas.coords(item, start_x - radius, start_y - radius, start_x + radius, start_y + radius)
        elif self.mode_var.get() == "hand" and self.current_shape_kind() == "circle":
            radius = math.hypot(x - start_x, y - start_y)
            self.canvas.coords(item, start_x - radius, start_y - radius, start_x + radius, start_y + radius)
        else:
            self.canvas.coords(item, start_x, start_y, x, y)

    def detection_index_at_image_point(self, image_point: tuple[float, float]) -> int | None:
        expected = self.current_shape_kind()
        threshold_image_px = DETECTION_HIT_WIDTH_PX / max(self.scale, 1e-12)
        candidates: list[tuple[float, int]] = []
        for index, item in enumerate(self.auto_items):
            if item["shape_kind"] != expected:
                continue
            try:
                distance = distance_to_shape_edge(item["shape_kind"], item["shape"], image_point)
            except Exception:
                continue
            if distance <= threshold_image_px:
                candidates.append((distance, index))
        if not candidates:
            return None
        return min(candidates, key=lambda pair: pair[0])[1]

    def select_detection_index(self, index: int) -> None:
        self.clear_next_position_preview()
        self.selected_detection_index = index
        item_id = str(index)
        if self.detected_tree.exists(item_id):
            self.detected_tree.selection_set(item_id)
            self.detected_tree.focus(item_id)
            self.detected_tree.see(item_id)
        self.refresh_review_controls()
        self.redraw_overlays()

    def add_roi_from_drag(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        if DETECTION_IMPORT_ERROR is not None and not self.role_setter_mode:
            messagebox.showerror("ROI detection unavailable", DETECTION_IMPORT_ERROR)
            self.update_status()
            return
        roi_kind = self.current_roi_kind()
        payload = circle_roi_from_center_drag(start, end) if roi_kind == "circle" else box_roi_from_drag(roi_kind, start, end)
        width, height = roi_width_height(payload)
        if width < 3.0 or height < 3.0:
            return
        if roi_covers_full_image(payload, self.image_size):
            messagebox.showwarning(
                "Feature-specific ROI required",
                "Full-image detection is disabled. Draw a smaller ROI around the feature.",
            )
            return
        self.clear_next_position_preview()
        if self.role_setter_mode:
            role = self.current_role()
            existing = self.role_rois.get(role)
            if (
                roi_kind == "circle"
                and isinstance(existing, dict)
                and existing.get("expected_radius_px") is not None
            ):
                payload["expected_radius_px"] = existing["expected_radius_px"]
            self.role_rois[role] = json.loads(json.dumps(payload))
            self.role_setter_dirty = True
            self.refresh_role_selector(preserve_role=role)
            self.refresh_reviewed_circle_radius_control()
            self.update_status()
        if DETECTION_IMPORT_ERROR is not None:
            self.rois = [payload]
            self.status_var.set("ROI saved for this role; detection preview is unavailable in this environment.")
            self.redraw_overlays()
            return
        self.rois = [self.make_vision_roi(payload)]
        self.run_roi_detection(preferred_roi=payload)
        self.redraw_overlays()

    def confirm_hand_drag_shape(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        role = self.current_role()
        kind = self.current_shape_kind()
        if kind == "circle":
            shape = circle_shape_from_center_drag(start, end)
            roi = circle_roi_from_center_drag(start, end)
        elif kind == "line":
            shape = line_shape_from_drag(start, end)
            margin = 10.0
            roi = {
                "kind": "edges",
                "x1": min(start[0], end[0]) - margin,
                "y1": min(start[1], end[1]) - margin,
                "x2": max(start[0], end[0]) + margin,
                "y2": max(start[1], end[1]) + margin,
                "orientation": "right",
            }
        else:
            return
        self.clear_next_position_preview()
        self.confirmed[role] = {"shape_kind": kind, "shape": shape, "roi": roi, "source": "hand_drawn"}
        remaining = [candidate for candidate in self.required_roles if candidate not in self.confirmed]
        next_role = remaining[0] if remaining else role
        self.refresh_role_selector(preserve_role=next_role)
        if next_role != role:
            self.on_role_changed()
            self.after_idle(self.open_role_dropdown)
            return
        self.update_status()
        self.redraw_overlays()

    def clear_role(self) -> None:
        role = self.current_role()
        if getattr(self, "role_setter_mode", False):
            self.role_rois.pop(role, None)
            self.role_setter_dirty = True
            self.rois = []
            self.auto_items = []
            self.selected_detection_index = None
            self.populate_detection_tree()
        else:
            selected = self.confirmed.get(role)
            selected_source = str(selected.get("source") or "") if isinstance(selected, dict) else ""
            yellow_roles = [
                candidate
                for candidate, entry in self.confirmed.items()
                if isinstance(entry, dict) and str(entry.get("source") or "") in YELLOW_CONFIRMED_SOURCES
            ]
            if yellow_roles and (role not in self.confirmed or selected_source in YELLOW_CONFIRMED_SOURCES):
                for candidate in yellow_roles:
                    self.confirmed.pop(candidate, None)
            else:
                self.confirmed.pop(role, None)
        self.clear_next_position_preview()
        self.refresh_role_selector(preserve_role=role)
        self.update_status()
        self.redraw_overlays()

    def clear_rois_and_detections(self) -> None:
        self.clear_next_position_preview()
        self.cancel_in_progress()
        if self.role_setter_mode:
            role = self.current_role()
            self.role_rois.pop(role, None)
            self.role_setter_dirty = True
            self.refresh_role_selector(preserve_role=role)
        self.rois = []
        self.auto_items = []
        self.selected_detection_index = None
        self.populate_detection_tree()
        self.update_status()
        self.redraw_overlays()

    def make_vision_roi(self, payload: JsonDict) -> Any:
        if VisionROI is None:
            raise RuntimeError("ROI detection is unavailable")
        roi_kind = str(payload.get("kind") or "").strip()
        if roi_kind not in ROI_COLORS:
            raise ValueError(f"unsupported cleanroom ROI kind: {roi_kind or '<missing>'}")
        return VisionROI(
            kind=roi_kind,
            x1=float(payload["x1"]),
            y1=float(payload["y1"]),
            x2=float(payload["x2"]),
            y2=float(payload["y2"]),
            orientation=str(payload.get("orientation") or "right"),
            expected_radius_px=(
                float(payload["expected_radius_px"])
                if payload.get("expected_radius_px") is not None
                else None
            ),
        ).normalized

    def roi_payload(self, roi: Any) -> JsonDict:
        if isinstance(roi, dict):
            return dict(roi)
        return vision_roi_to_dict(roi)

    def run_roi_detection(self, *, preferred_roi: JsonDict | None = None) -> None:
        self.clear_next_position_preview()
        if DETECTION_IMPORT_ERROR is not None:
            messagebox.showerror("ROI detection unavailable", DETECTION_IMPORT_ERROR)
            return
        if not self.rois:
            self.status_var.set("Draw a feature-specific ROI before running detection.")
            return
        for raw_roi in self.rois:
            roi = self.roi_payload(raw_roi)
            if roi_covers_full_image(roi, self.image_size):
                self.auto_items = []
                self.selected_detection_index = None
                self.populate_detection_tree()
                self.status_var.set("Full-image detection is disabled; draw a smaller feature-specific ROI.")
                messagebox.showwarning(
                    "Feature-specific ROI required",
                    "Full-image detection is disabled. Draw a smaller ROI around the feature.",
                )
                return
        # Never leave a candidate from the prior role or prior ROI selectable
        # if recognition of the new ROI fails.
        self.auto_items = []
        self.selected_detection_index = None
        self.populate_detection_tree()
        self.redraw_overlays()
        try:
            gray = self.load_gray_once()
            result = self.recognize_current_rois(gray)
        except Exception as exc:
            self.status_var.set(f"ROI detection failed: {exc}")
            messagebox.showerror("ROI detection failed", str(exc))
            return
        self.auto_items = self.auto_items_from_result(result)
        self.selected_detection_index = best_detection_index(
            self.auto_items,
            self.current_role(),
            preferred_roi=preferred_roi,
        )
        self.populate_detection_tree()
        if self.selected_detection_index is not None:
            self.select_detection_index(self.selected_detection_index)
            selected = self.auto_items[self.selected_detection_index]
            if self.role_setter_mode:
                self.status_var.set(
                    f"ROI saved. Pink shows the highest-scoring {selected['shape_kind']} preview for "
                    f"{role_display_label(self.current_role())}; the detection itself will not be saved."
                )
            else:
                self.status_var.set(
                    f"Auto-selected the highest-scoring {selected['shape_kind']} for "
                    f"{role_display_label(self.current_role())}; review it, then confirm."
                )
        else:
            self.status_var.set(
                f"{result.display_name}: {len(result.lines)} edge lines, "
                f"{len(result.circles)} circles inside {len(self.rois)} ROI(s)"
            )

    def recognize_current_rois(self, gray: Any) -> Any:
        rois = tuple(self.rois)
        testing_algorithm = self.selected_demo_algorithm_name()
        if testing_algorithm:
            return recognize_shapes(
                gray,
                testing_algorithm,
                rois,
                geometry_sensitivity=clamp_geometry_sensitivity(DEFAULT_GEOMETRY_SENSITIVITY),
                feature_role=self.current_role(),
            )
        return recognize_cleanroom_defaults(
            gray,
            rois,
            self.capture_id,
            geometry_sensitivity=clamp_geometry_sensitivity(DEFAULT_GEOMETRY_SENSITIVITY),
            feature_role=self.current_role(),
        )
    def auto_items_from_result(self, result: Any) -> list[JsonDict]:
        raw_items = (
            [("circle", shape) for shape in result.circles]
            + [("line", shape) for shape in result.lines]
        )
        items: list[JsonDict] = []
        for shape_kind, shape in raw_items:
            payload = _shape_payload(shape_kind, shape)
            roi = self.roi_for_shape(shape_kind, shape)
            items.append(
                {
                    "shape_kind": shape_kind,
                    "shape": payload,
                    "source": result.algorithm_name,
                    "roi": self.roi_payload(roi) if roi is not None else None,
                    "score": _score_from_shape(shape),
                    "description": _shape_description(shape_kind, payload),
                }
            )
        return items

    def roi_for_shape(self, shape_kind: str, shape: Any) -> Any | None:
        wanted = {"edges"} if shape_kind == "line" else {roi_kind_for_shape_kind(shape_kind)}
        if shape_kind == "circle":
            point_x = float(shape.x)
            point_y = float(shape.y)
        else:
            point_x = 0.5 * (float(shape.x1) + float(shape.x2))
            point_y = 0.5 * (float(shape.y1) + float(shape.y2))
        candidates = [roi for roi in self.rois if roi.kind in wanted]
        for roi in candidates:
            normalized = roi.normalized
            if normalized.kind == "circle":
                center_x = 0.5 * (normalized.x1 + normalized.x2)
                center_y = 0.5 * (normalized.y1 + normalized.y2)
                radius = 0.5 * max(normalized.width, normalized.height)
                if math.hypot(point_x - center_x, point_y - center_y) <= radius + 1.0:
                    return roi
            elif normalized.x1 - 1.0 <= point_x <= normalized.x2 + 1.0 and normalized.y1 - 1.0 <= point_y <= normalized.y2 + 1.0:
                return roi
        return candidates[-1] if candidates else None

    def populate_detection_tree(self) -> None:
        self.detected_tree.delete(*self.detected_tree.get_children())
        if not self.required_roles:
            return
        expected = self.current_shape_kind()
        for index, item in enumerate(self.auto_items):
            if item["shape_kind"] != expected:
                continue
            self.detected_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    item["shape_kind"],
                    "auto",
                    item["description"],
                    f"{float(item.get('score', 0.0)):.1f}",
                ),
            )

    def on_detection_selected(self, _event: tk.Event | None = None) -> None:
        self.clear_next_position_preview()
        selection = self.detected_tree.selection()
        self.selected_detection_index = int(selection[0]) if selection else None
        self.refresh_review_controls()
        self.redraw_overlays()

    def confirm_selected_detection(self) -> None:
        if self.role_setter_mode:
            self.status_var.set("Detection is preview-only in the role setter; only the ROI will be saved.")
            return
        if self.selected_detection_index is None:
            messagebox.showwarning("No detection selected", "Select a detected shape first.")
            return
        if self.selected_detection_index >= len(self.auto_items):
            messagebox.showwarning("No detection selected", "The selected detection is no longer available.")
            return
        role = self.current_role()
        expected = role_shape_kind(role)
        item = self.auto_items[self.selected_detection_index]
        if item["shape_kind"] != expected:
            messagebox.showerror("Role/shape mismatch", f"{role} expects a {expected}, but the detection is {item['shape_kind']}.")
            return
        self.confirmed[role] = {
            "shape_kind": item["shape_kind"],
            "shape": item["shape"],
            "roi": item.get("roi"),
            "source": item.get("source", "roi_detection"),
        }
        self.clear_next_position_preview()
        next_role = next(
            (
                candidate
                for candidate in self.required_roles[self.required_roles.index(role) + 1 :]
                if candidate not in self.confirmed
            ),
            role,
        )
        self.refresh_role_selector(preserve_role=next_role)
        if next_role != role:
            # Reuse the normal role-change path so the confirmed role's ROI and
            # candidates cannot leak into the next role.  That path also loads
            # and runs the next canonical default ROI automatically.
            self.on_role_changed()
            self.after_idle(self.open_role_dropdown)
            return
        self.update_status()
        self.redraw_overlays()

    def accept_yellow(self) -> None:
        """Fill only unconfirmed roles from fresh Yellow/cyan proposals, then preview."""

        if self.rb_detection_source_sha256 != sha256_path(self.image_path):
            self.clear_next_position_preview()
            messagebox.showwarning(
                "Detection is stale",
                "The image changed after detection. Retake or rerun detection before accepting Yellow.",
            )
            return

        entries = self.current_yellow_role_entries()
        if not entries:
            messagebox.showwarning(
                "No yellow detection",
                "No yellow detection is available for a role in this capture. Use the manual ROI controls instead.",
            )
            return
        self.clear_next_position_preview()
        accepted_roles = []
        for role, entry in entries.items():
            if role not in self.required_roles or role in self.confirmed:
                continue
            self.confirmed[role] = json.loads(json.dumps(entry))
            accepted_roles.append(role)
        remaining = [role for role in self.required_roles if role not in self.confirmed]
        self.refresh_role_selector(preserve_role=self.current_role())
        self.update_status()
        self.redraw_overlays()
        if accepted_roles:
            accepted_labels = ", ".join(role_display_label(role) for role in accepted_roles)
            suffix = (
                " Confirm the remaining role(s): "
                + ", ".join(role_display_label(role) for role in remaining)
                if remaining
                else " All required roles are now confirmed."
            )
            self.status_var.set(f"Accepted Yellow for {accepted_labels}.{suffix}")
        else:
            self.status_var.set("Yellow-derived roles were already confirmed; no manual role was overwritten.")
        self.preview_next_position(show_messages=True, activate_submission=True)

    def open_role_dropdown(self) -> None:
        """Open the readonly role selector after advancing to the next role."""

        self.role_box.focus_set()
        self.role_box.event_generate(
            "<Button-1>",
            x=max(1, self.role_box.winfo_width() - 6),
            y=max(1, self.role_box.winfo_height() // 2),
        )

    def confirm_loaded_seed(self) -> None:
        role = self.current_role()
        seed = self.loaded_seeds.get(role)
        if not seed:
            messagebox.showwarning("No loaded seed", f"No blue loaded seed exists for {role}.")
            return
        self.confirmed[role] = json.loads(json.dumps(seed))
        self.confirmed[role]["source"] = "operator_confirmed_loaded_parent_seed"
        self.clear_next_position_preview()
        self.refresh_role_selector(preserve_role=role)
        self.update_status()
        self.redraw_overlays()

    def preview_role_entries(self) -> tuple[dict[str, JsonDict], list[str], list[str]]:
        entries: dict[str, JsonDict] = {}
        defaulted: list[str] = []
        missing: list[str] = []
        for role in self.required_roles:
            confirmed = self.confirmed.get(role)
            if confirmed:
                entries[role] = confirmed
                continue
            default = self.defaults.get(role)
            expected_kind = role_shape_kind(role)
            if (
                isinstance(default, dict)
                and default.get("shape_kind") == expected_kind
                and isinstance(default.get("shape"), dict)
                and bool(default["shape"])
            ):
                entries[role] = {
                    "shape_kind": default["shape_kind"],
                    "shape": default["shape"],
                    "roi": default.get("roi"),
                    "source": default.get("source", "grey_default_preview"),
                }
                defaulted.append(role)
                continue
            loaded = self.loaded_seeds.get(role)
            if loaded:
                entries[role] = loaded
                defaulted.append(role)
                continue
            missing.append(role)
        return entries, defaulted, missing

    def selected_session(self, entries: dict[str, JsonDict]) -> JsonDict:
        session = selected_session_payload(
            self.capture_id,
            self.image_size,
            entries,
        )
        measurement_scale = self.__dict__.get("measurement_scale") or measurement_scale_snapshot()
        session["measurement_scale"] = json.loads(json.dumps(measurement_scale))
        placement_parameters = (
            self.__dict__.get("placement_parameters") or placement_parameters_snapshot()
        )
        session["placement_parameters"] = json.loads(json.dumps(placement_parameters))
        session["source_image_sha256"] = sha256_path(self.image_path)
        if self.paired_top_provenance:
            session["paired_top_provenance"] = json.loads(json.dumps(self.paired_top_provenance))
        session["preview_binding"] = {
            "source_image_sha256": session["source_image_sha256"],
            "capture_id": self.capture_id,
            "camera_and_zoom_readbacks": {
                key: value
                for key, value in self.request.items()
                if (
                    key.startswith("after_camera_")
                    or key == "after_zoom_um"
                    or key.startswith("camera_")
                    or key == "zoom_um"
                )
            },
            "accepted_roles": sorted(entries),
            "preview_generation": self.preview_generation,
            "measurement_scale_sha256": measurement_scale["sha256"],
            "placement_parameters_sha256": placement_parameters["sha256"],
        }
        if getattr(self, "final_reference_provenance", None):
            session["final_reference_provenance"] = json.loads(json.dumps(self.final_reference_provenance))
        if self.paired_rectangle_provenance:
            session["paired_rectangle_provenance"] = json.loads(json.dumps(self.paired_rectangle_provenance))
        return session

    @staticmethod
    def side_geometry_review_indicators(geometry: JsonDict) -> list[JsonDict]:
        points = []
        for key, label in (
            ("P_lasing_short_px", "P_lasing_short"),
            ("P_air_short_px", "P_air_short"),
        ):
            point = geometry.get(key)
            if not isinstance(point, dict):
                continue
            points.append(
                {
                    "kind": "geometry_point",
                    "x": float(point["x"]),
                    "y": float(point["y"]),
                    "radius": 5.0,
                    "label": label,
                }
            )
        lasing_short = geometry.get("P_lasing_short_px")
        air_short = geometry.get("P_air_short_px")
        if isinstance(lasing_short, dict) and isinstance(air_short, dict):
            run_height_um = float(geometry["height_um"])
            points.append(
                {
                    "kind": "geometry_line",
                    "x1": float(lasing_short["x"]),
                    "y1": float(lasing_short["y"]),
                    "x2": float(air_short["x"]),
                    "y2": float(air_short["y"]),
                    "color": FIXED_SCALE_COLOR,
                    "label": f"RUN scale: side lasing-to-air height = {run_height_um:g} um",
                    "label_dx": 14.0,
                    "label_dy": 0.0,
                    "label_anchor": "w",
                    "scale_source": "locked_run_setting",
                    "physical_distance_um": run_height_um,
                    "measurement_scale_sha256": geometry["scale_provenance"][
                        "measurement_scale_sha256"
                    ],
                }
            )
        return points

    def preview_next_position(
        self,
        *,
        show_messages: bool = True,
        activate_submission: bool = True,
    ) -> None:
        final_location = self.capture_id in {"4.1.4B", "8.1.4B"}
        display_name = "final placement location" if final_location else "preview"
        self.clear_next_position_preview()
        preview_generation = self.preview_generation
        entries, defaulted, missing = self.preview_role_entries()
        if missing:
            self.next_position_indicators = []
            self.redraw_overlays()
            text = f"Cannot show {display_name}; missing roles: " + ", ".join(missing)
            self.status_var.set(text)
            if show_messages:
                messagebox.showwarning(
                    "Final placement location unavailable" if final_location else "Preview unavailable",
                    text,
                )
            return
        try:
            session = self.selected_session(entries)
            calculation_session = (
                combine_review_sessions(self.paired_rectangle_session, session)
                if self.paired_rectangle_session
                else session
            )
            calculation_session["capture_id"] = self.capture_id
            if getattr(self, "final_reference_session", None):
                session["final_reference_session"] = json.loads(json.dumps(self.final_reference_session))
                calculation_session["final_reference_session"] = json.loads(json.dumps(self.final_reference_session))
            if getattr(self, "final_target_coordinates_um", None):
                session["final_target_coordinates_um"] = json.loads(
                    json.dumps(self.final_target_coordinates_um)
                )
                calculation_session["final_target_coordinates_um"] = json.loads(
                    json.dumps(self.final_target_coordinates_um)
                )
            if getattr(self, "final_trench_span_measurement", None):
                session["final_trench_span_measurement"] = json.loads(
                    json.dumps(self.final_trench_span_measurement)
                )
                calculation_session["final_trench_span_measurement"] = json.loads(
                    json.dumps(self.final_trench_span_measurement)
                )
            if self.capture_id in CAMERA_CENTERING_DESTINATION_BY_SOURCE:
                paired_top_session = (
                    self.paired_top_session
                    if self.capture_id in SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS
                    else None
                )
                session["camera_center_prediction"] = camera_center_prediction(
                    self.capture_id,
                    calculation_session,
                    paired_top_session=paired_top_session,
                )
                calculation_session["camera_center_prediction"] = session["camera_center_prediction"]
                midpoint_preview = midpoint_camera_preview(
                    session["camera_center_prediction"],
                    self.request,
                    self.image_size,
                )
                if midpoint_preview:
                    session["camera_center_preview"] = midpoint_preview
            indicators = measurement_scale_indicators(self.capture_id, calculation_session)
            if self.capture_id == "6.1.1R":
                trench_span = laser_short_edge_to_trench_right_measurement(
                    calculation_session
                )
                session["laser_short_edge_to_trench_right_measurement"] = json.loads(
                    json.dumps(trench_span)
                )
            if self.capture_id in MOVEMENT_PREVIEW_IDS:
                indicators.extend(next_position_indicators(self.capture_id, calculation_session))
        except Exception as exc:
            self.next_position_indicators = []
            self.redraw_overlays()
            text = f"Cannot show {display_name}: {exc}"
            self.status_var.set(text)
            if show_messages:
                messagebox.showwarning(
                    "Final placement location unavailable" if final_location else "Preview unavailable",
                    text,
                )
            return

        serialized_rois = []
        for roi in getattr(self, "rois", []):
            if isinstance(roi, dict):
                serialized_rois.append(dict(roi))
            else:
                serialized_rois.append(self.roi_payload(roi))
        session["next_position_indicators"] = json.loads(json.dumps(indicators))
        session["overlay_snapshot"] = overlay_snapshot_payload(
            required_roles=list(self.required_roles),
            defaults=getattr(self, "defaults", {}),
            rois=serialized_rois,
            detections=getattr(self, "auto_items", []),
            confirmed=self.confirmed,
            predictions=indicators,
            selected_detection_index=getattr(self, "selected_detection_index", None),
            loaded_seeds=self.loaded_seeds,
        )
        self.next_position_indicators = indicators

        all_roles_confirmed = not defaulted and all(
            role in self.confirmed for role in self.required_roles
        )
        if activate_submission and all_roles_confirmed:
            self.pending_submit_result = session
            self.pending_submit_generation = preview_generation
        self.redraw_overlays()
        self.refresh_review_controls()

        if defaulted:
            self.status_var.set(
                f"{'Final placement location' if final_location else 'Preview'} shown with {len(defaulted)} unconfirmed grey default/blue loaded seed role(s). "
                "Confirm every role, then use the main review button again to make a fresh preview."
            )
            return
        if not activate_submission:
            self.status_var.set(
                (
                    "Final placement location shown for orientation only. Use the main review button to make an executable preview."
                    if final_location
                    else "Calculated preview shown for orientation only. Use the main review button to make an executable preview."
                )
            )
            return
        if self.capture_id not in MOVEMENT_PREVIEW_IDS:
            trench_span = session.get("laser_short_edge_to_trench_right_measurement")
            if isinstance(trench_span, dict):
                self.status_var.set(
                    "Measured trench left to trench right: "
                    f"{float(trench_span['raw_trench_left_to_trench_right_um']):.1f} um; "
                    f"minus {float(trench_span[LASER_OVERHEAD_KEY]):.1f} um Laser overhead = "
                    f"{float(trench_span['distance_machine_x_um']):.1f} um from laser short edge "
                    "to trench right. "
                    "Review the red span overlay; Execute is enabled."
                )
                return
            self.status_var.set(
                "All required roles are confirmed. No movement preview is needed; Execute is enabled."
            )
            return
        midpoint_preview = session.get("camera_center_preview")
        prediction = session.get("camera_center_prediction")
        if isinstance(midpoint_preview, dict) and isinstance(prediction, dict):
            ball = prediction["ball_center_px"]
            edge = prediction["short_edge_center_px"]
            midpoint = prediction["camera_center_target_px"]
            target_pose = midpoint_preview["target_camera_pose_um"]
            next_capture_id = NEXT_ZOOM_CAPTURE_BY_SOURCE.get(self.capture_id)
            next_zoom = capture_settings(self.data, next_capture_id).get("zoom_um") if next_capture_id else None
            target_label = str(prediction.get("target") or "ball").replace("_", " ").title()
            self.status_var.set(
                f"{target_label} framing preview: "
                f"ball ({float(ball['x']):.1f}, {float(ball['y']):.1f}) px; "
                f"short edge ({float(edge['x']):.1f}, {float(edge['y']):.1f}) px; "
                f"midpoint ({float(midpoint['x']):.1f}, {float(midpoint['y']):.1f}) px; "
                f"Camera X {float(target_pose['machine_x_um']):.3f} um, "
                f"Camera Z {float(target_pose['machine_z_um']):.3f} um, "
                f"then Zoom {float(next_zoom):g} um."
            )
        else:
            self.status_var.set(
                (
                    "Final placement location shown from confirmed roles. Review the marker/geometry, then use the same button to Execute; "
                    if final_location
                    else "Preview activated from confirmed roles. Review it, then use the same button to Execute; "
                )
                + "blue is a calculated recenter target and red is measured geometry. "
                + self.next_action_text()
            )

    def submit_role_setter_roles(self, selected_roles: list[str]) -> None:
        selected_roles = list(dict.fromkeys(selected_roles))
        missing_rois = [role for role in selected_roles if role not in self.role_rois]
        if not selected_roles or missing_rois:
            messagebox.showerror(
                "Missing ROIs",
                "Draw an ROI for the selected role(s) first: " + ", ".join(missing_rois or selected_roles),
            )
            return
        result = {
            "action": "submitted",
            "capture_id": self.capture_id,
            "image_width_px": self.image_size[0],
            "image_height_px": self.image_size[1],
            "saved_roi_count": len(selected_roles),
            "selected_roles": list(selected_roles),
            "role_rois": {
                role: json.loads(json.dumps(self.role_rois[role]))
                for role in selected_roles
            },
        }
        self.result = result
        save_callback = getattr(self, "role_setter_save_callback", None)
        if save_callback is not None and getattr(self, "role_setter_session_mode", False):
            try:
                saved_defaults = save_callback(self.capture_id, result)
            except Exception as exc:
                messagebox.showerror("ROI save failed", f"Could not save {self.capture_id} ROI defaults: {exc}")
                return
            if not isinstance(saved_defaults, dict):
                messagebox.showerror("ROI save failed", "The role-default save callback returned invalid data.")
                return
            self.data["role_defaults"] = saved_defaults
            self.defaults = saved_defaults.get("capture_defaults", {}).get(self.capture_id, {})
            self.role_setter_dirty = False
            if self.capture_id not in self.role_setter_saved_capture_ids:
                self.role_setter_saved_capture_ids.append(self.capture_id)
            self.refresh_role_selector(preserve_role=self.current_role())
            self.status_var.set(
                f"Saved {len(selected_roles)} selected ROI default(s) for {self.capture_id}. "
                "Unselected canonical defaults were preserved."
            )
            self.redraw_overlays()
            return
        self.destroy()

    def submit_selected_role(self) -> None:
        self.submit_role_setter_roles([self.current_role()])

    def delete_selected_saved_default(self) -> None:
        role = self.current_role()
        if role not in self.defaults:
            messagebox.showinfo("No saved default", f"No canonical saved default exists for {role}.")
            return
        if not messagebox.askyesno(
            "Delete canonical default",
            f"Delete the saved canonical ROI default for {role}? This is separate from promotion.",
        ):
            return
        clear_callback = getattr(self, "role_setter_clear_callback", None)
        if clear_callback is not None and getattr(self, "role_setter_session_mode", False):
            try:
                saved_defaults = clear_callback(self.capture_id, [role])
            except Exception as exc:
                messagebox.showerror("Default clear failed", f"Could not clear {role}: {exc}")
                return
            self.data["role_defaults"] = saved_defaults
            self.defaults = saved_defaults.get("capture_defaults", {}).get(self.capture_id, {})
            self.role_rois.pop(role, None)
            self.role_setter_dirty = False
            self.refresh_role_selector(preserve_role=role)
            self.update_status()
            self.redraw_overlays()
            return
        self.result = {
            "action": "clear_roles",
            "capture_id": self.capture_id,
            "selected_roles": [role],
        }
        self.destroy()

    def submit(self) -> None:
        if getattr(self, "role_setter_mode", False):
            selected_roles = [role for role in self.required_roles if role in self.role_rois]
            if not selected_roles:
                messagebox.showerror("Missing ROIs", "Draw at least one ROI before saving.")
                return
            self.submit_role_setter_roles(selected_roles)
            return

        missing = [role for role in self.required_roles if role not in self.confirmed]
        if missing:
            messagebox.showerror("Missing roles", "Confirm these roles first: " + ", ".join(missing))
            return
        if self.pending_submit_result is None:
            if self.capture_id in {"4.1.4B", "8.1.4B"}:
                messagebox.showwarning(
                    "Final placement location required",
                    "Use the main review button after confirming all roles, review the result, then use it again to Execute.",
                )
            else:
                messagebox.showwarning(
                    "Preview required",
                    "Use the main review button to preview, review the displayed result, then use it again to Execute.",
                )
            return

        binding = self.pending_submit_result.get("preview_binding")
        bound_generation = (
            binding.get("preview_generation") if isinstance(binding, dict) else None
        )
        if (
            self.pending_submit_generation != self.preview_generation
            or bound_generation != self.preview_generation
        ):
            self.clear_next_position_preview()
            if self.capture_id in {"4.1.4B", "8.1.4B"}:
                messagebox.showwarning(
                    "Final placement location is stale",
                    "A role, ROI, detection, or related input changed. Use the main review button to preview again before Execute.",
                )
            else:
                messagebox.showwarning(
                    "Preview is stale",
                    "A role, ROI, detection, or related input changed after Preview. Use the main review button to preview again before Execute.",
                )
            return

        self.result = self.pending_submit_result
        self.destroy()

    def selected_autofocus_seed_roi(self) -> JsonDict | None:
        """Convert confirmed automatic or hand-drawn shapes into one focus ROI."""

        entries = [
            entry
            for role, entry in self.confirmed.items()
            if role in self.required_roles
            and isinstance(entry, dict)
            and str(entry.get("source") or "") not in YELLOW_CONFIRMED_SOURCES
            and isinstance(entry.get("shape"), dict)
        ]
        circles = [entry["shape"] for entry in entries if entry.get("shape_kind") == "circle"]
        if circles:
            circle = circles[0]
            return {
                "kind": "circle",
                "center_x": float(circle["x"]),
                "center_y": float(circle["y"]),
                "radius": float(circle["radius"]),
            }

        lines = [entry["shape"] for entry in entries if entry.get("shape_kind") == "line"]
        if not lines:
            return None
        margin = 10.0
        x_values = [float(shape[key]) for shape in lines for key in ("x1", "x2")]
        y_values = [float(shape[key]) for shape in lines for key in ("y1", "y2")]
        x1, y1 = min(x_values) - margin, min(y_values) - margin
        x2, y2 = max(x_values) + margin, max(y_values) + margin
        width, height = self.image_size
        if width > 0 and height > 0:
            x1, y1 = max(0.0, x1), max(0.0, y1)
            x2, y2 = min(float(width), x2), min(float(height), y2)
        return {"kind": "rectangle", "x1": x1, "y1": y1, "x2": x2, "y2": y2}

    def autofocus_seed(self) -> tuple[JsonDict | None, str]:
        drawn = self.__dict__.get("drawn_focus_roi")
        if drawn is not None:
            return drawn, "operator_drawn_rectangle"
        if self.__dict__.get("autofocus_setup_only", False):
            proposed = self.automatic_focus_roi()
            detection = self.__dict__.get("rb_detection")
            if proposed is not None and isinstance(detection.yellow, LabYellowCircle):
                return proposed, "operator_reviewed_yellow_rectangle"
            return proposed, "operator_reviewed_yellow" if proposed is not None else ""
        selected = self.selected_autofocus_seed_roi()
        if selected is not None:
            return selected, "operator_reviewed_selection"
        detection = self.__dict__.get("rb_detection")
        yellow = detection.yellow if detection is not None else None
        if isinstance(yellow, LabYellowRectangle):
            x1, y1, x2, y2 = yellow.bounds
            return {"kind": "rectangle", "x1": x1, "y1": y1, "x2": x2, "y2": y2}, "operator_reviewed_yellow"
        if isinstance(yellow, LabYellowCircle):
            x, y = yellow.center
            radius = float(yellow.radius_px)
            return {
                "kind": "circle",
                "center_x": x,
                "center_y": y,
                "radius": radius,
            }, "operator_reviewed_yellow"
        return None, ""

    def automatic_focus_roi(self) -> JsonDict | None:
        """Use one rectangle for focus setup, independently of capture roles."""
        detection = self.__dict__.get("rb_detection")
        yellow = detection.yellow if detection is not None else None
        if isinstance(yellow, LabYellowRectangle):
            x1, y1, x2, y2 = yellow.bounds
        elif isinstance(yellow, LabYellowCircle):
            x, y = yellow.center
            radius = float(yellow.radius_px)
            x1, y1, x2, y2 = x - radius, y - radius, x + radius, y + radius
        else:
            return None
        return {"kind": "rectangle", "x1": x1, "y1": y1, "x2": x2, "y2": y2}

    def use_automatic_focus_roi(self) -> None:
        if self.automatic_focus_roi() is None:
            return
        self.drawn_focus_roi = None
        self.cancel_in_progress()
        self.update_status()

    def autofocus_seed_roi(self) -> JsonDict | None:
        """Compatibility wrapper for callers that only need the ROI geometry."""

        return self.autofocus_seed()[0]

    def autofocus_and_retake(self, *, force_dialog: bool = False) -> None:
        if force_dialog or not self.__dict__.get("autofocus_setup_only", False):
            from cleanroom.programs.autofocus import run_autofocus_dialog_ui
            source_hash = sha256_path(self.image_path)
            dialog = run_autofocus_dialog_ui(
                str(self.image_path), roi=None, score=None, verdict=None, parent=self)
            if dialog.get("cancelled", True):
                return
            if dialog.get("decision") == "skip_autofocus":
                self.skip_autofocus()
                return
            if source_hash != sha256_path(self.image_path):
                messagebox.showwarning("Focus image changed", "Retake before drawing a focus ROI.", parent=self)
                return
            self.drawn_focus_roi = dialog["roi"]
        seed, roi_source = self.autofocus_seed()
        if seed is None:
            messagebox.showwarning(
                "Autofocus ROI unavailable",
                "Draw a focus rectangle on the image before starting autofocus."
                if self.__dict__.get("autofocus_setup_only", False) else
                "Use the yellow proposal, confirm an automatic detection, or hand-draw a shape before autofocus.",
            )
            return
        if (
            roi_source in {"operator_reviewed_yellow", "operator_reviewed_yellow_rectangle"}
            and self.rb_detection_source_sha256 != sha256_path(self.image_path)
        ):
            messagebox.showwarning(
                "Yellow focus ROI is stale",
                "The image changed after yellow detection. Retake before autofocus.",
            )
            return
        width, height = self.image_size
        kind = str(seed.get("kind") or "")
        if kind == "circle":
            radius = float(seed.get("radius") or 0.0)
            center_x = float(seed.get("center_x") or 0.0)
            center_y = float(seed.get("center_y") or 0.0)
            valid = (
                radius >= 4.0
                and center_x - radius >= 0.0
                and center_y - radius >= 0.0
                and center_x + radius <= width
                and center_y + radius <= height
            )
        else:
            x1, y1 = float(seed.get("x1") or 0.0), float(seed.get("y1") or 0.0)
            x2, y2 = float(seed.get("x2") or 0.0), float(seed.get("y2") or 0.0)
            valid = x1 >= 0.0 and y1 >= 0.0 and x2 <= width and y2 <= height and x2 - x1 >= 8.0 and y2 - y1 >= 8.0
        if not valid:
            messagebox.showerror("Autofocus ROI invalid", "The current focus ROI must be fully inside the image and large enough to score.")
            return
        self.result = {
            "action": "autofocus_requested",
            "capture_id": self.capture_id,
            "roi": json.loads(json.dumps(seed)),
            "roi_source": roi_source,
            "source_image_sha256": sha256_path(self.image_path),
            "memory_updated": False,
        }
        # Starting autofocus makes this review frame non-submittable. YASE now
        # owns Camera_Y motion and must loop to a fresh same-ID retake.
        self.destroy()

    def set_drawn_focus_roi(self, start: tuple[float, float], end: tuple[float, float]) -> None:
        width, height = self.image_size
        x1, x2 = sorted(max(0.0, min(float(width), x)) for x in (start[0], end[0]))
        y1, y2 = sorted(max(0.0, min(float(height), y)) for y in (start[1], end[1]))
        if x2 - x1 < 8.0 or y2 - y1 < 8.0:
            return
        self.drawn_focus_roi = {"kind": "rectangle", "x1": x1, "y1": y1, "x2": x2, "y2": y2}
        self.clear_next_position_preview()
        self.update_status()
        self.redraw_overlays()

    def skip_autofocus(self) -> None:
        """Accept the operator's current focus without requiring a scoring ROI."""
        self.result = {
            "action": "skip_autofocus",
            "cancelled": False,
            "capture_id": self.capture_id,
            "memory_updated": False,
            "retake_role_seeds": json.loads(json.dumps(self.confirmed)),
        }
        self.destroy()

    def retake(self) -> None:
        self.result = {
            "action": "retake_requested",
            "capture_id": self.capture_id,
            "memory_updated": False,
            "reason": "operator clicked Retake image",
            "retake_role_seeds": json.loads(json.dumps(self.confirmed)),
        }
        self.destroy()

    def cancel(self) -> None:
        self.result = {"action": "cancelled", "capture_id": self.capture_id, "cancelled": True}
        self.destroy()


def bmp_to_pgm(path: Path) -> tuple[Path, int, int]:
    data = path.read_bytes()
    if data[:2] != b"BM":
        raise ValueError("not a BMP file")
    pixel_offset = struct.unpack_from("<I", data, 10)[0]
    dib_size = struct.unpack_from("<I", data, 14)[0]
    if dib_size < 40:
        raise ValueError("unsupported BMP DIB header")
    width = struct.unpack_from("<i", data, 18)[0]
    height_signed = struct.unpack_from("<i", data, 22)[0]
    planes = struct.unpack_from("<H", data, 26)[0]
    bits = struct.unpack_from("<H", data, 28)[0]
    compression = struct.unpack_from("<I", data, 30)[0]
    if planes != 1 or compression != 0 or bits not in (8, 24, 32):
        raise ValueError("only uncompressed 8/24/32-bit BMP is supported")
    height = abs(height_signed)
    row_stride = ((width * bits + 31) // 32) * 4
    rows = []
    palette = []
    if bits == 8:
        palette_start = 14 + dib_size
        palette_count = max(0, (pixel_offset - palette_start) // 4)
        for index in range(palette_count):
            b, g, r, _a = data[palette_start + index * 4 : palette_start + index * 4 + 4]
            palette.append(int(0.299 * r + 0.587 * g + 0.114 * b))
    for row_index in range(height):
        source_row = row_index if height_signed < 0 else height - row_index - 1
        start = pixel_offset + source_row * row_stride
        row = data[start : start + row_stride]
        gray = bytearray()
        if bits == 8:
            for value in row[:width]:
                gray.append(palette[value] if value < len(palette) else value)
        elif bits == 24:
            for x in range(width):
                b, g, r = row[x * 3 : x * 3 + 3]
                gray.append(int(0.299 * r + 0.587 * g + 0.114 * b))
        else:
            for x in range(width):
                b, g, r, _a = row[x * 4 : x * 4 + 4]
                gray.append(int(0.299 * r + 0.587 * g + 0.114 * b))
        rows.append(bytes(gray))
    out = Path(tempfile.gettempdir()) / f"cleanroom_review_{path.stem}.pgm"
    out.write_bytes(f"P5\n{width} {height}\n255\n".encode("ascii") + b"".join(rows))
    return out, width, height


def run_from_files(request_path: Path, result_path: Path) -> None:
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if request.get("mode") == "final_inspection":
        result_path.write_text(json.dumps(run_final_inspection_ui(request), indent=2), encoding="utf-8")
        return
    app = CleanroomReviewApp(request)
    app.mainloop()
    result = app.result or {"action": "cancelled", "cancelled": True}
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")


def run_final_inspection_ui(request: JsonDict) -> JsonDict:
    root = tk.Tk()
    root.title("Cleanroom final placement inspection")
    root.geometry("1050x760")
    result: JsonDict = {"cancelled": True}
    image_path = Path(str(request.get("image_path") or ""))
    pgm_path, width, height = bmp_to_pgm(image_path)
    photo = tk.PhotoImage(file=str(pgm_path))
    scale = min(1.0, 760.0 / width, 650.0 / height)
    if scale < 1.0:
        divisor = max(1, int(math.ceil(1.0 / scale)))
        photo = photo.subsample(divisor, divisor)
    canvas = tk.Canvas(root, width=photo.width(), height=photo.height(), bg=CANVAS_BG)
    canvas.pack(side="left", fill="both", expand=True, padx=8, pady=8)
    canvas.create_image(0, 0, image=photo, anchor="nw")
    panel = ttk.Frame(root, padding=12)
    panel.pack(side="right", fill="y")
    ttk.Label(panel, text="Final inspection", font=("", 13, "bold")).pack(anchor="w", pady=(0, 8))
    raw_pose = request.get("camera_pose_um")
    if not isinstance(raw_pose, dict):
        raise ValueError("final inspection requires camera_pose_um")
    pose = raw_pose
    ttk.Label(
        panel,
        text=(
            f"Camera X: {float(pose['machine_x_um']):.3f} um\n"
            f"Camera Y: {float(pose['machine_y_um']):.3f} um\n"
            f"Camera Z: {float(pose['machine_z_um']):.3f} um\n"
            f"Zoom: {float(pose['zoom_um']):.3f} um"
        ),
        justify="left",
    ).pack(anchor="w", pady=(0, 12))

    def accept() -> None:
        result.clear()
        result.update({"cancelled": False, "action": "final_inspection_reviewed"})
        root.destroy()

    ttk.Button(panel, text="Close final inspection", command=accept).pack(fill="x")
    root.protocol("WM_DELETE_WINDOW", accept)
    root.mainloop()
    return result


if __name__ == "__main__":  # pragma: no cover - interactive UI boundary.
    if len(sys.argv) != 3:
        raise SystemExit("usage: cleanroom_review_ui.py REQUEST_JSON RESULT_JSON")
    run_from_files(Path(sys.argv[1]), Path(sys.argv[2]))
