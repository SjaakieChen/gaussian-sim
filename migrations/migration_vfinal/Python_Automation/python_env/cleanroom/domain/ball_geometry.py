"""Ball geometry, measurement calibration and source/run binding calculations."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any
from cleanroom.domain.ball_optics import ball_lens_focal_length_um
from cleanroom.domain.contracts import (
    Circle,
    Line,
    Rectangle,
    as_dict,
    axis_value,
    exact_integer,
    finite_float,
    positive_float,
    nonnegative_float,
)
from cleanroom.configuration import (
    JsonDict,
    SCHEMA_VERSION,
    RUN_SCOPED_MEMORY_KEYS,
    DEFAULT_BALL_DIAMETER_UM,
    DEFAULT_BALL_RADIUS_UM,
    LASER_RECTANGLE_SHORT_EDGE_UM,
    LASER_RECTANGLE_SIDEVIEW_SHORT_EDGE_UM,
    MEASUREMENT_SCALE_SCHEMA_VERSION,
    TOP_VIEW_SCALE_REFERENCE_KEY,
    SIDE_VIEW_SCALE_REFERENCE_KEY,
    DEFAULT_MEASUREMENT_SCALE_REFERENCES_UM,
    PLACEMENT_PARAMETERS_SCHEMA_VERSION,
    BALL_DIAMETER_KEY,
    BALL_REFRACTIVE_INDEX_KEY,
    DEFAULT_BALL_REFRACTIVE_INDEX,
    BALL_FOCAL_LENGTH_FORMULA_KEY,
    BALL_FOCAL_LENGTH_FORMULA,
    BALL_FOCAL_LENGTH_ROUNDING_KEY,
    BALL_FOCAL_LENGTH_ROUNDING,
    LEGACY_BALL_DIAMETER_UM,
    BALL_2_COARSE_POLICY_KEY,
    BALL_2_COARSE_POLICY,
    BALL_2_COARSE_LEFT_SURFACE_GAP_KEY,
    BALL_2_COARSE_LEFT_SURFACE_GAP_UM,
    BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_KEY,
    BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_UM,
    FOCAL_LENGTH_BALL_LENS_KEY,
    DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
    LASER_OVERHEAD_KEY,
    DEFAULT_LASER_OVERHEAD_UM,
    TRENCH_SIDE_SURFACE_GAP_UM,
    RISE_AND_CLEAR_SURFACE_CLEARANCE_UM,
    DEFAULT_OVERHANG_UM,
    MIN_SIDE_CALIBRATION_LENGTH_PX,
    AIR_EDGE_SIDE_Y_DOWN_UM,
    LASER_CLEARANCE_UM,
    BALL_1_PARK_DELTA_Y_UM,
    BALL_1_PARK_DELTA_Z_UM,
    RISE_AND_CLEAR_X_CLEARANCE_UM,
    COARSE_APPROACH_ABOVE_AIR_EDGE_UM,
    COARSE_TRENCH_TARGET_SIDE_Y_DOWN_UM,
    RISE_AND_CLEAR_TARGET_SIDE_Y_DOWN_UM,
    ENTRY_CLEARANCE_ABOVE_ENTRY_TARGET_UM,
    BALL_2_ENTRY_MACHINE_Y_BIAS_UM,
    APPLIED_MOVE_POSITION_TOLERANCE_UM,
    CAPTURE_SETTINGS_SETTLE_DELAY_MS,
    MANUAL_POSITION_SETTINGS_SETTLE_DELAY_MS,
    FINAL_INSPECTION_SETTINGS_SETTLE_DELAY_MS,
    OPTICAL_POST_SETUP_SETTLE_DELAY_MS,
    TOP_VIEW_LONG_EDGE_ROLES,
    FINE_TOP_VIEW_LINE_ROLES,
    COARSE_TOP_VIEW_LINE_ROLES,
    TOP_VIEW_LINE_ROLES,
    SIDE_VIEW_LINE_ROLES,
    FINAL_TRENCH_RIGHT_SOURCE_CAPTURE_ID,
    FINAL_X_TARGET_CONVENTION,
    FINAL_INSPECTION_CAMERA_POSE_UM,
    FINAL_INSPECTION_SETTINGS,
    OPTICAL_OPTIMIZATION_SETTINGS,
    FINAL_INSPECTION_POSE_PROVENANCE,
    MACHINE_AXES,
    STAGE_FOR_AXIS,
    AXIS_FOR_STAGE,
    TARGET_TOWER,
    COARSE_XZ_ANCHOR_SOURCE_CAPTURE,
    COARSE_Y_ANCHOR_SOURCE_CAPTURE,
    Y_ANCHOR_SOURCE_CAPTURE,
    XZ_ANCHOR_REFERENCE_CAPTURE,
    XZ_ANCHOR_BALL_CAPTURE,
    Y_ANCHOR_PRECISION_ORDER,
    XZ_ANCHOR_PRECISION_ORDER,
    SIDE_Y_CONVENTION,
    FINE_XZ_ANCHOR_CONVENTION,
    TOP_X_COORDINATE_CONVENTION,
    CALIBRATION_BY_TARGET,
    ROLE_SPECS,
    CAPTURE_SPECS,
    CAPTURE_ORDER_BY_TARGET,
    MANDATORY_AUTOFOCUS_CAPTURE_IDS,
    WORKFLOW_AUTOFOCUS_CAPTURE_IDS,
    CAPTURE_FOCUS_POLICY,
    ALLOWED_AUTOFOCUS_ROI_SOURCES,
    CAPTURE_CONTRACT_VERSION,
    CAPTURE_ID_SCHEME,
    ACTIVE_RUN_CONTRACT_VERSION,
    OVERLAY_SNAPSHOT_SCHEMA_VERSION,
    CAMERA_CENTERING_DESTINATION_BY_SOURCE,
    SPLIT_COARSE_CAMERA_CENTERING_SOURCE_IDS,
    COARSE_TOP_CAPTURE_BY_SIDE_SOURCE,
    SIDE_RECENTER_CAMERA_CENTERING_SOURCE_IDS,
    TOP_VIEW_CAMERA_CENTERING_SOURCE_IDS,
    CAMERA_CENTERING_SOURCE_BY_DESTINATION,
    CAMERA_CENTERING_PRESERVE_THROUGH,
    TRANSITION_ORDER_BY_TARGET,
    TRANSITION_SPECS,
    FINAL_PLACEMENT_TRANSITION_ORDER,
    CAPTURE_LIGHTING_PRESETS,
    DEFAULT_CLEANROOM_DATA,
    _camera_settings,
    _regime_camera_settings,
    _camera_only_position,
)

def deepcopy_json(value: Any) -> Any:
    return copy.deepcopy(value)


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


def placement_parameters_snapshot(
    focal_length_ball_lens_um: Any = DEFAULT_FOCAL_LENGTH_BALL_LENS_UM,
    laser_overhead_um: Any = DEFAULT_LASER_OVERHEAD_UM,
    ball_diameter_um: Any = DEFAULT_BALL_DIAMETER_UM,
    *,
    ball_refractive_index: Any = DEFAULT_BALL_REFRACTIVE_INDEX,
) -> JsonDict:
    """Freeze a new run's calculated focal length and placement policy.

    The former first argument is accepted for existing callers, but new runs
    always calculate focal length from diameter and refractive index.
    """

    return _placement_parameters_snapshot(
        focal_length_ball_lens_um, laser_overhead_um,
        schema_version=PLACEMENT_PARAMETERS_SCHEMA_VERSION,
        diameter_um=ball_diameter_um,
        refractive_index=ball_refractive_index,
    )


def _validated_ball_diameter_um(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{BALL_DIAMETER_KEY} must be a positive number, not a boolean")
    return positive_float(value, BALL_DIAMETER_KEY)


def _placement_parameters_snapshot(
    focal_length_ball_lens_um: Any,
    laser_overhead_um: Any,
    *,
    schema_version: int,
    diameter_um: Any = LEGACY_BALL_DIAMETER_UM,
    refractive_index: Any = DEFAULT_BALL_REFRACTIVE_INDEX,
) -> JsonDict:
    # Keep schema 2's canonical bytes unchanged: no effective defaults or new
    # policy fields may be inserted into its historical hash input.

    if schema_version == 4:
        focal_length_ball_lens_um = ball_lens_focal_length_um(diameter_um, refractive_index)
    core = {
        "schema_version": schema_version,
        FOCAL_LENGTH_BALL_LENS_KEY: positive_float(
            focal_length_ball_lens_um,
            FOCAL_LENGTH_BALL_LENS_KEY,
        ),
        LASER_OVERHEAD_KEY: nonnegative_float(
            laser_overhead_um,
            LASER_OVERHEAD_KEY,
        ),
    }
    if schema_version in (3, 4):
        core.update({
            BALL_DIAMETER_KEY: _validated_ball_diameter_um(diameter_um),
            BALL_2_COARSE_POLICY_KEY: BALL_2_COARSE_POLICY,
            BALL_2_COARSE_LEFT_SURFACE_GAP_KEY: BALL_2_COARSE_LEFT_SURFACE_GAP_UM,
            BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_KEY: BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_UM,
        })
    if schema_version == 4:
        core.update({
            BALL_REFRACTIVE_INDEX_KEY: positive_float(refractive_index, BALL_REFRACTIVE_INDEX_KEY),
            FOCAL_LENGTH_BALL_LENS_KEY: focal_length_ball_lens_um,
            BALL_FOCAL_LENGTH_FORMULA_KEY: BALL_FOCAL_LENGTH_FORMULA,
            BALL_FOCAL_LENGTH_ROUNDING_KEY: BALL_FOCAL_LENGTH_ROUNDING,
        })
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
    if version not in (2, 3, 4):
        raise ValueError(
            f"{label}.schema_version must be 2, 3 or 4"
        )
    policy_fields = (
        BALL_DIAMETER_KEY, BALL_2_COARSE_POLICY_KEY,
        BALL_2_COARSE_LEFT_SURFACE_GAP_KEY, BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_KEY,
    )
    if version == 2 and any(key in raw for key in policy_fields):
        raise ValueError(f"{label} schema 2 cannot override its fixed diameter or coarse policy")
    optics_fields = (
        BALL_REFRACTIVE_INDEX_KEY, BALL_FOCAL_LENGTH_FORMULA_KEY, BALL_FOCAL_LENGTH_ROUNDING_KEY,
    )
    if version < 4 and any(key in raw for key in optics_fields):
        raise ValueError(f"{label} schema {version} cannot override its historical focal length policy")
    normalized = _placement_parameters_snapshot(
        raw.get(FOCAL_LENGTH_BALL_LENS_KEY),
        raw.get(LASER_OVERHEAD_KEY),
        schema_version=version,
        diameter_um=raw.get(BALL_DIAMETER_KEY),
        refractive_index=raw.get(BALL_REFRACTIVE_INDEX_KEY),
    )
    if version in (3, 4):
        for key in policy_fields[1:]:
            if raw.get(key) != normalized[key]:
                raise ValueError(f"{label}.{key} does not match the supported coarse policy")
    if version == 4:
        for key in optics_fields[1:]:
            if raw.get(key) != normalized[key]:
                raise ValueError(f"{label}.{key} does not match the supported focal length policy")
        exact_integer(raw.get(FOCAL_LENGTH_BALL_LENS_KEY), f"{label}.{FOCAL_LENGTH_BALL_LENS_KEY}")
    supplied_digest = str(raw.get("sha256") or "").strip().lower()
    if supplied_digest != normalized["sha256"]:
        raise ValueError(f"{label}.sha256 does not match its placement values")
    if version == 4 and raw[FOCAL_LENGTH_BALL_LENS_KEY] != normalized[FOCAL_LENGTH_BALL_LENS_KEY]:
        raise ValueError(f"{label}.{FOCAL_LENGTH_BALL_LENS_KEY} does not match diameter and refractive index")
    return normalized


def placement_parameters_from_session(session: JsonDict) -> JsonDict:
    """Read frozen values; evidence without a snapshot keeps schema 2 geometry."""

    raw = session.get("placement_parameters")
    if raw is None:
        return _placement_parameters_snapshot(
            DEFAULT_FOCAL_LENGTH_BALL_LENS_UM, DEFAULT_LASER_OVERHEAD_UM,
            schema_version=2,
        )
    return validate_placement_parameters_snapshot(raw, "session.placement_parameters")


def ball_diameter_um(session: JsonDict) -> float:
    parameters = placement_parameters_from_session(session)
    if parameters["schema_version"] == 2:
        return LEGACY_BALL_DIAMETER_UM
    return positive_float(parameters[BALL_DIAMETER_KEY], BALL_DIAMETER_KEY)


def ball_radius_um(session: JsonDict) -> float:
    return ball_diameter_um(session) / 2.0


def side_air_edge_y_down_um(session: JsonDict) -> float:
    return -measurement_scale_reference_um(session, SIDE_VIEW_SCALE_REFERENCE_KEY)


def coarse_trench_target_side_y_down_um(session: JsonDict) -> float:
    return side_air_edge_y_down_um(session) - COARSE_APPROACH_ABOVE_AIR_EDGE_UM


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
        canonical_prediction = placement_parameters_from_session(paired_top_session)["schema_version"] in (3, 4)
        if canonical_prediction:
            coarse_target = coarse_trench_target_x(paired_top_session, target, top_frame)
            target_x = finite_float(coarse_target["target_relative_x_um"], "coarse target X")
            target_z = finite_float(top_frame["bottom_edge_z_um"], "coarse target Z")
            origin = as_dict(top_frame["center_px"])
            x_axis = as_dict(top_frame["machine_x_axis_image_unit"])
            z_axis = as_dict(top_frame["machine_z_axis_image_unit"])
            # Invert the same canonical X/Z projection used by the tower plan.
            # Raw image-X offsets would disagree for tilted reviewed geometry.
            top_x_px = float(origin["x"]) + (
                target_x * float(x_axis["x"]) + target_z * float(z_axis["x"])
            ) / top_scale
            top_y_px = float(origin["y"]) + (
                target_x * float(x_axis["y"]) + target_z * float(z_axis["y"])
            ) / top_scale
        else:
            # Preserve the historical camera prediction for schema 2 evidence.
            wall_role = "trench_left_laser_topview" if target == "ball_1" else "trench_side_right"
            wall = line_for_role(paired_top_session, wall_role)
            side_offset_px = (LEGACY_BALL_DIAMETER_UM / 2.0 + TRENCH_SIDE_SURFACE_GAP_UM) / top_scale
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
                "convert the tower's canonical coarse target X and laser-bottom target Z "
                "back into the paired top image through its reviewed axes; combine with "
                "the side target from the run's lasing-to-air scale"
            ) if canonical_prediction else (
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
    placement_parameters = placement_parameters_from_session(session)
    laser_overhead_um = nonnegative_float(
        placement_parameters[LASER_OVERHEAD_KEY],
        LASER_OVERHEAD_KEY,
    )
    corrected_span_um = raw_trench_span_um - laser_overhead_um
    if corrected_span_um <= 0.0:
        # Use the same actionable fit diagnostic as the early/final placement
        # guard even when the overhead alone consumes the measured span.
        final_targets_from_trench_span_um(
            raw_trench_span_um,
            placement_parameters[FOCAL_LENGTH_BALL_LENS_KEY],
            laser_overhead_um,
            ball_diameter_um(session),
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
    ball_diameter_um: float = DEFAULT_BALL_DIAMETER_UM,
) -> JsonDict:
    """Return laser-relative final targets from one raw trench-to-trench span."""

    raw_trench_span = positive_float(trench_span_um, "trench-left to trench-right span")
    focal_length_um = positive_float(
        focal_length_ball_lens_um,
        "focal length ball lens",
    )
    overhead_um = nonnegative_float(laser_overhead_um, "laser overhead")
    diameter_um = _validated_ball_diameter_um(ball_diameter_um)
    span = raw_trench_span - overhead_um
    required_span = finite_float(2.0 * diameter_um + 2.0 * focal_length_um, "required final span")
    required_raw_span = finite_float(overhead_um + required_span, "required raw trench span")
    wall_to_ball_center_um = diameter_um / 2.0 + focal_length_um
    ball_1 = {
        "machine_x_um": wall_to_ball_center_um,
        "machine_y_um": 0.0,
        "machine_z_um": 0.0,
    }
    ball_2_x_um = span - wall_to_ball_center_um
    # Compare against the explicit raw-span threshold, avoiding cancellation
    # between separately computed centers at exact fractional contact.
    ball_surface_gap_um = raw_trench_span - required_raw_span
    if ball_surface_gap_um < 0.0:
        raise ValueError(
            "measured laser-short-edge to trench-right span is too small for two balls with "
            f"{focal_length_um:g} um side gaps: available {span:g} um, "
            f"required {required_span:g} um, "
            f"deficit {-ball_surface_gap_um:g} um "
            f"(raw trench {raw_trench_span:g} um, overhead {overhead_um:g} um, "
            f"ball diameter {diameter_um:g} um)"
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
        BALL_DIAMETER_KEY: diameter_um,
        "available_laser_to_trench_right_um": span,
        "required_laser_to_trench_right_um": required_span,
        "required_trench_left_to_trench_right_um": required_raw_span,
        "fit_deficit_um": max(0.0, -ball_surface_gap_um),
        "wall_to_ball_center_um": wall_to_ball_center_um,
        "target_ball_1_to_ball_2_surface_gap_um": ball_surface_gap_um,
    }


def coarse_trench_target_x(session: JsonDict, target: str, frame: JsonDict) -> JsonDict:
    """Resolve the coarse X target entirely in the canonical top-view frame."""

    if target not in TARGET_TOWER:
        raise ValueError(f"unsupported coarse-trench target {target}")
    parameters = placement_parameters_from_session(session)
    radius_um = ball_radius_um(session)
    left_policy = target == "ball_2" and parameters["schema_version"] in (3, 4)
    wall_role = "trench_left_laser_topview" if target == "ball_1" or left_policy else "trench_side_right"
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
    policy_diagnostics: JsonDict = {}
    if left_policy:
        right = as_dict(top_reference_intersections(session, "trench_side_right")["midpoint_px"])
        span = project_delta_to_rectangle_frame({
            "image_x_px": float(right["x"]) - float(wall_midpoint["x"]),
            "image_y_px": float(right["y"]) - float(wall_midpoint["y"]),
        }, frame)["machine_x_um"]
        span = positive_float(span, "coarse trench-left to trench-right span")
        preferred_gap = float(parameters[BALL_2_COARSE_LEFT_SURFACE_GAP_KEY])
        right_margin = float(parameters[BALL_2_COARSE_MIN_RIGHT_SURFACE_GAP_KEY])
        required_span = 2.0 * radius_um + right_margin
        available_gap = span - required_span
        if available_gap < 0.0:
            raise ValueError(
                "coarse Ball 2 trench span is too small: "
                f"available {span:g} um, required {required_span:g} um, "
                f"deficit {-available_gap:g} um to fit the ball and right-side clearance"
            )
        left_gap = min(preferred_gap, available_gap)
        signed_offset_um = left_gap + radius_um
        policy_diagnostics = {
            BALL_2_COARSE_POLICY_KEY: parameters[BALL_2_COARSE_POLICY_KEY],
            BALL_DIAMETER_KEY: 2.0 * radius_um,
            "measured_trench_left_to_trench_right_um": span,
            "preferred_left_surface_gap_um": preferred_gap,
            "left_surface_gap_um": left_gap,
            "right_surface_gap_um": span - left_gap - 2.0 * radius_um,
            "minimum_right_surface_gap_um": right_margin,
            "left_gap_clamped": left_gap < preferred_gap,
            "placement_parameters_sha256": parameters["sha256"],
        }
    else:
        center_offset_um = radius_um + TRENCH_SIDE_SURFACE_GAP_UM
        if target == "ball_1":
            center_offset_um += float(parameters[LASER_OVERHEAD_KEY])
        signed_offset_um = center_offset_um if target == "ball_1" else -center_offset_um
    return {
        "wall_role": wall_role,
        "wall_midpoint_px": deepcopy_json(wall_midpoint),
        "wall_relative_x_um": wall_x_um,
        "wall_to_ball_center_x_um": signed_offset_um,
        "target_relative_x_um": wall_x_um + signed_offset_um,
        "top_x_coordinate_convention": TOP_X_COORDINATE_CONVENTION,
        "target_rule": (
            "Ball 2 center is its run radius plus min(preferred left surface gap, "
            "trench span minus diameter minus minimum right surface gap) in +Machine X "
            "from trench left"
        ) if left_policy else (
            "Ball 1 is one radius plus the coarse surface gap plus the run's Laser overhead "
            "in +Machine X from trench left; legacy Ball 2 is one radius plus the coarse "
            "surface gap in -Machine X from trench right"
        ),
        **policy_diagnostics,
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
