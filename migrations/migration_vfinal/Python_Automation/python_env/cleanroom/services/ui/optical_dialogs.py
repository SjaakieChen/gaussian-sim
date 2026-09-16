"""Optical setup, progress, history layouts and native operator dialogs."""
from __future__ import annotations

import base64
import math
import statistics
from pathlib import Path
from typing import Any
from cleanroom.domain import optical_strategies as strategies
from cleanroom.domain.optical_contracts import (
    ABORT_COUNTDOWN_MS,
    ANALOG_FIELDS,
    EXPOSURE_NORMALIZATION_POLICY,
    FIXED_OPTIMIZER_COMMANDED_SETTINGS,
    LOW_FLUX_CENSOR_SIGMA,
    MIN_POSITIVE_SCORE,
    MIN_ROI_SIZE_PX,
    OPTIMIZER_AXIS_ORDER,
    OPTIMIZER_INITIAL_STEP_UM,
    OPTIMIZER_MIN_STEP_UM,
    PRIMARY_SCORE_ID,
    ROBUST_MAD_SCALE,
    ROI_BACKGROUND_BORDER_FRACTION,
    ROI_BACKGROUND_GUIDANCE,
    ROI_SOURCE_OPERATOR,
    ROI_SOURCE_SAVED_DEFAULT,
    SCORE_DEFINITION_VERSION,
    STAGE_TO_POSITION_FIELD,
    START_CHOICE_BEST,
    START_CHOICE_CURRENT,
    START_CHOICE_SAVED,
    selected_algorithm_id,
    state_samples,
    validated_optimizer_pose,
    validated_analog_readbacks,
    algorithm_display_name,
    as_dict,
    session_elapsed_seconds,
    required_text,
    exact_integer,
    finite_float,
    format_duration_seconds,
    format_optional,
    integer_roi,
    stage_pose,
    utc_now_text,
    parsed_utc_datetime,
)
from cleanroom.services.artifacts import read_gray

JsonDict = dict[str, Any]

CURRENT_PANEL_HALF_SPAN_STEPS = 1.5


CURRENT_CELL_HALF_SPAN_STEPS = 0.5


HISTORY_BALL1_CENTER_LIMIT_UM = 1.0


HISTORY_PANEL_HALF_SPAN_UM = 1.5


HISTORY_OUTER_SCALE = 3.0


HISTORY_MAJOR_TICK_UM = 0.5


HISTORY_OUTLIER_OFFSET_UM = 0.22


HISTORY_MARKER_HALF_STEP_FACTOR = 0.5


BALL1_CENTER_CELL_BORDER_COLOR = "#ff5fd7"


BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX = 2.0


BALL1_CENTER_CELL_BORDER_MAX_WIDTH_PX = 7.0


BALL1_CENTER_CELL_BORDER_PX_PER_UM = 2.0


def visualization_data(state: JsonDict) -> JsonDict:
    origin = as_dict(state.get("optimizer_origin_pose"))
    visits: list[JsonDict] = []
    for sequence, sample_value in enumerate(state_samples(state), start=1):
        sample = as_dict(sample_value)
        pose = as_dict(sample.get("measured_pose"))
        if not pose:
            continue
        meta = as_dict(sample.get("meta"))
        request = as_dict(meta.get("measurement_request"))
        raw_request_offset = request.get("offset")
        if raw_request_offset is None and str(sample.get("purpose") or "") in {
            "finalist_measurement",
            "final_endpoint_measurement",
        }:
            # Tournament and endpoint samples are absolute-pose measurements,
            # not strategy requests. Include them in terminal history at their
            # measured pose without pretending they had a relative command.
            request_offset = [0.0] * len(OPTIMIZER_AXIS_ORDER)
        else:
            request_offset = [float(value) for value in list(raw_request_offset or [])]
            if len(request_offset) != len(OPTIMIZER_AXIS_ORDER):
                raise ValueError("visualization request offset has the wrong dimension")
        step_um = float(meta.get("step_um") or OPTIMIZER_MIN_STEP_UM)
        offsets = {
            "z1_um": float(pose["Align_Z1"]) - float(origin["Align_Z1"]),
            "y1_um": float(pose["Align_Y1"]) - float(origin["Align_Y1"]),
            "z2_um": float(pose["Align_Z2"]) - float(origin["Align_Z2"]),
            "y2_um": float(pose["Align_Y2"]) - float(origin["Align_Y2"]),
        }
        request_coordinates = {
            "request_z1": request_offset[0],
            "request_y1": request_offset[1],
            "request_z2": request_offset[2],
            "request_y2": request_offset[3],
            "request_z1_um": request_offset[0] * step_um,
            "request_y1_um": request_offset[1] * step_um,
            "request_z2_um": request_offset[2] * step_um,
            "request_y2_um": request_offset[3] * step_um,
        }
        requested_target_pose = as_dict(meta.get("requested_target_pose"))
        block_center_pose = as_dict(meta.get("block_center_pose"))
        requested_targets = {
            "target_z1_um": float(requested_target_pose.get("Align_Z1", pose["Align_Z1"]))
            - float(origin["Align_Z1"]),
            "target_y1_um": float(requested_target_pose.get("Align_Y1", pose["Align_Y1"]))
            - float(origin["Align_Y1"]),
            "target_z2_um": float(requested_target_pose.get("Align_Z2", pose["Align_Z2"]))
            - float(origin["Align_Z2"]),
            "target_y2_um": float(requested_target_pose.get("Align_Y2", pose["Align_Y2"]))
            - float(origin["Align_Y2"]),
        }
        visits.append(
            {
                "sequence": sequence,
                "score": float(sample.get("grating_score") or 0.0),
                "mad": float(sample.get("grating_score_mad") or 0.0),
                "camera_exposure_min": sample.get("camera_exposure_min"),
                "camera_exposure_median": sample.get("camera_exposure_median"),
                "camera_exposure_max": sample.get("camera_exposure_max"),
                "exposure_normalization_factor_min": sample.get(
                    "exposure_normalization_factor_min"
                ),
                "exposure_normalization_factor_median": sample.get(
                    "exposure_normalization_factor_median"
                ),
                "exposure_normalization_factor_max": sample.get(
                    "exposure_normalization_factor_max"
                ),
                "role": str(request.get("role") or sample.get("purpose") or "sample"),
                "movement_class": str(
                    request.get("movement_class")
                    or strategies.classify_offset(list(request.get("offset") or [0, 0, 0, 0]))
                ),
                "block_serial": int(meta.get("block_serial") or 0),
                "block_kind": str(meta.get("block_kind") or ""),
                "step_um": step_um,
                "projected_x_um": 3.0 * offsets["z2_um"] + offsets["z1_um"],
                "projected_y_um": 3.0 * offsets["y2_um"] + offsets["y1_um"],
                "block_center_z1_um": float(
                    block_center_pose.get(
                        "Align_Z1",
                        float(pose["Align_Z1"])
                        - request_coordinates["request_z1_um"],
                    )
                )
                - float(origin["Align_Z1"]),
                "block_center_y1_um": float(
                    block_center_pose.get(
                        "Align_Y1",
                        float(pose["Align_Y1"])
                        - request_coordinates["request_y1_um"],
                    )
                )
                - float(origin["Align_Y1"]),
                "block_center_z2_um": float(
                    block_center_pose.get(
                        "Align_Z2",
                        float(pose["Align_Z2"])
                        - request_coordinates["request_z2_um"],
                    )
                )
                - float(origin["Align_Z2"]),
                "block_center_y2_um": float(
                    block_center_pose.get(
                        "Align_Y2",
                        float(pose["Align_Y2"])
                        - request_coordinates["request_y2_um"],
                    )
                )
                - float(origin["Align_Y2"]),
                **request_coordinates,
                **requested_targets,
                **offsets,
            }
        )
    active = as_dict(state.get("active_block"))
    current_serial = int(active.get("serial") or 0)
    if not current_serial and visits:
        current_serial = max(int(value["block_serial"]) for value in visits)
    current = [value for value in visits if int(value["block_serial"]) == current_serial]
    draw_cells = sorted(
        visits,
        key=lambda value: (-float(value["step_um"]), int(value["sequence"])),
    )
    counts: dict[str, int] = {}
    for visit in current:
        key = str(visit["movement_class"])
        counts[key] = counts.get(key, 0) + 1
    scores = [float(value["score"]) for value in visits]
    current_layout_values = current
    current_steps = {float(value["step_um"]) for value in current}
    if len(current_steps) > 1:
        latest_step = float(max(current, key=lambda value: int(value["sequence"]))["step_um"])
        current_layout_values = [
            value for value in current if abs(float(value["step_um"]) - latest_step) <= 1e-9
        ]
    current_layout = current_block_heatmap_layout(current_layout_values)
    history_layout = history_overlay_layout(draw_cells)
    confirmed_pose = as_dict(state.get("best_confirmed_pose"))
    confirmed_offsets: JsonDict | None = None
    if origin and all(
        stage in origin and stage in confirmed_pose for stage in OPTIMIZER_AXIS_ORDER
    ):
        confirmed_offsets = {
            "z1_um": float(confirmed_pose["Align_Z1"]) - float(origin["Align_Z1"]),
            "y1_um": float(confirmed_pose["Align_Y1"]) - float(origin["Align_Y1"]),
            "z2_um": float(confirmed_pose["Align_Z2"]) - float(origin["Align_Z2"]),
            "y2_um": float(confirmed_pose["Align_Y2"]) - float(origin["Align_Y2"]),
        }
    history_layout["accepted_trace"] = accepted_history_trace(
        draw_cells, confirmed_offsets
    )
    return {
        "coordinate_system": "machine_offsets_from_optical_start_um",
        "score_normalization": {
            "primary_score_id": PRIMARY_SCORE_ID,
            "policy": EXPOSURE_NORMALIZATION_POLICY,
            "reference_exposure": float(
                as_dict(as_dict(state.get("configuration")).get("commanded_camera_settings")).get(
                    "camera_exposure", FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"]
                )
            ),
            "interpretation": (
                "scores use each frame's fresh measured exposure; a half-exposure "
                "frame therefore receives an approximately 2x raw-signal normalization"
            ),
        },
        "exposure_control": as_dict(state.get("exposure_control")),
        "projection": {
            "horizontal": "3*Z2 + Z1",
            "vertical": "3*Y2 + Y1",
        },
        "heatmap_matrix": {
            "outer_horizontal": "Ball 2 Z2 requested offset from block center (um)",
            "outer_vertical": "Ball 2 Y2 requested offset from block center (um)",
            "panel_horizontal": "Ball 1 Z1 requested offset from block center (um)",
            "panel_vertical": "Ball 1 Y1 requested offset from block center (um)",
            "cell_color": PRIMARY_SCORE_ID,
            "interpretation": (
                "Ball 1 Z/Y heatmaps positioned on the continuous Ball 2 Z/Y plane; "
                "nearby Ball 2 positions are merged within half a block step"
            ),
        },
        "history_heatmap_matrix": {
            "outer_horizontal": "Ball 2 requested Z2 offset from optical start (um)",
            "outer_vertical": "Ball 2 requested Y2 offset from optical start (um)",
            "panel_horizontal": "Ball 1 commanded Z1 offset from block center (um)",
            "panel_vertical": "Ball 1 commanded Y1 offset from block center (um)",
            "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
            "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
            "cell_color": PRIMARY_SCORE_ID,
        },
        "visits": visits,
        "current_visits": current,
        "draw_cells": draw_cells,
        "current_layout": current_layout,
        "history_layout": history_layout,
        "movement_class_counts": counts,
        "score_low": min(scores) if scores else 0.0,
        "score_high": max(scores) if scores else 0.0,
        "recommendation": as_dict(state.get("pending_recommendation")),
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_name": algorithm_display_name(selected_algorithm_id(state)),
        "current_step_um": visualization_current_step_um(state),
        "sample_count": len(visits),
        "maximum_samples": as_dict(state.get("configuration")).get(
            "maximum_samples", strategies.max_samples(selected_algorithm_id(state))),
    }


def visualization_current_step_um(state: JsonDict) -> float:
    """Read a display step without requiring the active strategy implementation.

    Terminal UI replay is read-only and must remain able to render completed
    evidence from an earlier strategy implementation.
    """

    strategy_state = as_dict(state.get("strategy_state"))
    step_index = exact_integer(strategy_state.get("step_index"), "strategy step_index")
    configured = list(as_dict(state.get("configuration")).get("step_schedule_um") or [])
    schedule = [
        finite_float(value, "configured strategy step") for value in configured
    ] or list(strategies.STEP_SCHEDULE_UM)
    if not 0 <= step_index < len(schedule):
        raise ValueError("strategy step_index is outside its configured display schedule")
    step_um = float(schedule[step_index])
    if step_um <= 0.0:
        raise ValueError("configured strategy display step must be positive")
    return step_um


def nearest_optimizer_step_slot(coordinate_um: float, step_um: float) -> float:
    """Return the shared commanded grid slot for one optimizer step size."""

    coordinate = finite_float(coordinate_um, "optimizer slot coordinate")
    step = finite_float(step_um, "optimizer slot step")
    if step <= 0.0:
        raise ValueError("optimizer slot step must be positive")
    return round(step * round(coordinate / step), 12)


def accepted_history_trace(
    values: list[Any], confirmed_offsets: JsonDict | None = None
) -> list[JsonDict]:
    """Return the distinct accepted block centres that led to the final pose.

    Every probe remains available in the measured history.  This trace is the
    shorter optimizer route: one centre per block, with refinement/stop blocks
    at the same physical centre collapsed.  A repeated centre keeps its latest
    (and normally finest) panel representation.
    """

    first_by_block: dict[int, JsonDict] = {}
    for value in sorted(
        [as_dict(item) for item in values],
        key=lambda item: int(item.get("sequence") or 0),
    ):
        block_serial = int(value.get("block_serial") or 0)
        if block_serial > 0 and block_serial not in first_by_block:
            first_by_block[block_serial] = value

    def make_node(value: JsonDict) -> JsonDict:
        step_um = finite_float(value.get("step_um"), "accepted trace step_um")
        if step_um <= 0.0:
            raise ValueError("accepted trace step must be positive")
        z1_um = finite_float(
            value.get("block_center_z1_um"), "accepted trace centre Z1"
        )
        y1_um = finite_float(
            value.get("block_center_y1_um"), "accepted trace centre Y1"
        )
        z2_um = finite_float(
            value.get("block_center_z2_um"), "accepted trace centre Z2"
        )
        y2_um = finite_float(
            value.get("block_center_y2_um"), "accepted trace centre Y2"
        )
        return {
            "block_serial": int(value.get("block_serial") or 0),
            "sequence": int(value.get("sequence") or 0),
            "step_um": step_um,
            "z1_um": z1_um,
            "y1_um": y1_um,
            "z2_um": z2_um,
            "y2_um": y2_um,
            "display_x_um": HISTORY_OUTER_SCALE
            * nearest_optimizer_step_slot(z2_um, step_um),
            "display_y_um": HISTORY_OUTER_SCALE
            * nearest_optimizer_step_slot(y2_um, step_um),
            "is_final": False,
        }

    def same_centre(first: JsonDict, second: JsonDict) -> bool:
        return all(
            abs(float(first[key]) - float(second[key])) <= 1e-9
            for key in ("z1_um", "y1_um", "z2_um", "y2_um")
        )

    trace: list[JsonDict] = []
    for block_serial in sorted(first_by_block):
        node = make_node(first_by_block[block_serial])
        if trace and same_centre(trace[-1], node):
            trace[-1] = node
        else:
            trace.append(node)

    if confirmed_offsets:
        final_node = make_node(
            {
                "block_serial": int(trace[-1]["block_serial"]) if trace else 0,
                "sequence": int(trace[-1]["sequence"]) if trace else 0,
                "step_um": float(trace[-1]["step_um"])
                if trace
                else OPTIMIZER_MIN_STEP_UM,
                "block_center_z1_um": confirmed_offsets.get("z1_um"),
                "block_center_y1_um": confirmed_offsets.get("y1_um"),
                "block_center_z2_um": confirmed_offsets.get("z2_um"),
                "block_center_y2_um": confirmed_offsets.get("y2_um"),
            }
        )
        final_node["is_final"] = True
        if trace and same_centre(trace[-1], final_node):
            trace[-1]["is_final"] = True
        else:
            trace.append(final_node)

    for index, node in enumerate(trace, start=1):
        node["path_index"] = index
    return trace


def ball1_center_offsets_from_optical_start(values: list[JsonDict]) -> list[JsonDict]:
    """Return unique scan-block Ball-1 centres relative to the session origin."""

    offsets: list[JsonDict] = []
    seen: set[tuple[int, float, float]] = set()
    for value in sorted(values, key=lambda item: int(item.get("sequence") or 0)):
        block_serial = int(value.get("block_serial") or 0)
        z1_um = finite_float(
            value.get("block_center_z1_um"), "Ball 1 block-center Z1 offset"
        )
        y1_um = finite_float(
            value.get("block_center_y1_um"), "Ball 1 block-center Y1 offset"
        )
        key = (block_serial, round(z1_um, 12), round(y1_um, 12))
        if key in seen:
            continue
        seen.add(key)
        offsets.append(
            {
                "block_serial": block_serial,
                "z1_um": z1_um,
                "y1_um": y1_um,
            }
        )
    return offsets


def current_block_heatmap_layout(values: list[Any]) -> JsonDict:
    """Return a measured-only heatmap-of-heatmaps layout for one optimizer block."""

    visits = [as_dict(value) for value in values]
    if not visits:
        return {
            "coordinate_system": "requested_offsets_from_block_center_um",
            "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
            "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
            "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
            "merge_fraction": 0.5,
            "step_um": 0.0,
            "z2_axis": [],
            "y2_axis": [],
            "panels": [],
            "score_low": 0.0,
            "score_high": 0.0,
        }
    steps = [finite_float(value.get("step_um"), "visualization step_um") for value in visits]
    step_um = steps[0]
    if step_um <= 0.0 or any(abs(value - step_um) > 1e-9 for value in steps[1:]):
        raise ValueError("a current-block heatmap requires one positive step size")
    merge_limit_um = 0.5 * step_um
    cell_half_span_um = CURRENT_CELL_HALF_SPAN_STEPS * step_um
    largest_ball1_slot_um = max(
        abs(nearest_optimizer_step_slot(
            finite_float(visit.get(key), key), step_um))
        for visit in visits for key in ("request_z1_um", "request_y1_um")
    )
    panel_half_span_um = max(
        CURRENT_PANEL_HALF_SPAN_STEPS * step_um,
        largest_ball1_slot_um + cell_half_span_um,
    )
    outer_scale = max(3.0, 2.0 * panel_half_span_um / step_um)

    position_visits: dict[tuple[float, float], list[JsonDict]] = {}
    for visit in visits:
        key = (
            round(finite_float(visit.get("request_z2_um"), "request_z2_um"), 12),
            round(finite_float(visit.get("request_y2_um"), "request_y2_um"), 12),
        )
        position_visits.setdefault(key, []).append(visit)

    clusters: list[JsonDict] = []
    for (z2_um, y2_um), members in sorted(
        position_visits.items(), key=lambda item: (-item[0][1], item[0][0])
    ):
        candidates: list[tuple[float, int]] = []
        for index, cluster in enumerate(clusters):
            positions = list(cluster["positions"])
            z_values = [float(value["z2_um"]) for value in positions] + [z2_um]
            y_values = [float(value["y2_um"]) for value in positions] + [y2_um]
            if (
                max(z_values) - min(z_values) <= merge_limit_um + 1e-12
                and max(y_values) - min(y_values) <= merge_limit_um + 1e-12
            ):
                center_z = statistics.mean(float(value["z2_um"]) for value in positions)
                center_y = statistics.mean(float(value["y2_um"]) for value in positions)
                candidates.append((math.hypot(z2_um - center_z, y2_um - center_y), index))
        if candidates:
            _distance, selected = min(candidates)
            cluster = clusters[selected]
        else:
            cluster = {"positions": [], "visits": []}
            clusters.append(cluster)
        cluster["positions"].append({"z2_um": z2_um, "y2_um": y2_um})
        cluster["visits"].extend(members)

    panels: list[JsonDict] = []
    for cluster in clusters:
        positions = [as_dict(value) for value in list(cluster["positions"])]
        panel_visits = [as_dict(value) for value in list(cluster["visits"])]
        mean_z2_um = statistics.mean(float(value["z2_um"]) for value in positions)
        mean_y2_um = statistics.mean(float(value["y2_um"]) for value in positions)
        center_z2_um = nearest_optimizer_step_slot(mean_z2_um, step_um)
        center_y2_um = nearest_optimizer_step_slot(mean_y2_um, step_um)
        placement_rule = "nearest_ball2_step_slot"
        stacks: dict[tuple[float, float], list[JsonDict]] = {}
        for visit in panel_visits:
            z1_um = finite_float(visit.get("request_z1_um"), "request_z1_um")
            y1_um = finite_float(visit.get("request_y1_um"), "request_y1_um")
            key = (
                nearest_optimizer_step_slot(z1_um, step_um),
                nearest_optimizer_step_slot(y1_um, step_um),
            )
            stacks.setdefault(key, []).append(visit)
        points: list[JsonDict] = []
        for (z1_slot_um, y1_slot_um), stack_values in sorted(
            stacks.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            stack = sorted(
                [as_dict(value) for value in stack_values],
                key=lambda value: int(value.get("sequence") or 0),
            )
            latest = dict(stack[-1])
            center_members = [
                value
                for value in stack
                if abs(float(value.get("request_z1_um") or 0.0)) <= 1e-12
                and abs(float(value.get("request_y1_um") or 0.0)) <= 1e-12
            ]
            center_offsets = ball1_center_offsets_from_optical_start(center_members)
            points.append(
                {
                    **latest,
                    "panel_z1_um": z1_slot_um,
                    "panel_y1_um": y1_slot_um,
                    "display_x_um": outer_scale * center_z2_um + z1_slot_um,
                    "display_y_um": outer_scale * center_y2_um + y1_slot_um,
                    "z1_low_um": min(float(value["request_z1_um"]) for value in stack),
                    "z1_high_um": max(float(value["request_z1_um"]) for value in stack),
                    "y1_low_um": min(float(value["request_y1_um"]) for value in stack),
                    "y1_high_um": max(float(value["request_y1_um"]) for value in stack),
                    "stack_count": len(stack),
                    "stack": stack,
                    "is_ball1_block_center_cell": bool(center_members),
                    "ball1_center_block_serials": [
                        int(value["block_serial"]) for value in center_offsets
                    ],
                    "ball1_center_offsets_from_optical_start": center_offsets,
                    "ball1_center_distance_from_optical_start_um": (
                        math.hypot(
                            float(center_offsets[-1]["z1_um"]),
                            float(center_offsets[-1]["y1_um"]),
                        )
                        if center_offsets
                        else None
                    ),
                }
            )
        panels.append(
            {
                "center_z2_um": center_z2_um,
                "center_y2_um": center_y2_um,
                "mean_z2_um": mean_z2_um,
                "mean_y2_um": mean_y2_um,
                "placement_rule": placement_rule,
                "cell_placement_rule": "nearest_ball1_step_slot",
                "z2_low_um": min(float(value["z2_um"]) for value in positions),
                "z2_high_um": max(float(value["z2_um"]) for value in positions),
                "y2_low_um": min(float(value["y2_um"]) for value in positions),
                "y2_high_um": max(float(value["y2_um"]) for value in positions),
                "ball2_position_count": len(positions),
                "positions": positions,
                "points": points,
            }
        )
    panels.sort(key=lambda value: (-float(value["center_y2_um"]), float(value["center_z2_um"])))
    for panel in panels:
        center_x = outer_scale * float(panel["center_z2_um"])
        center_y = outer_scale * float(panel["center_y2_um"])
        panel["display_center_x_um"] = center_x
        panel["display_center_y_um"] = center_y
        panel["display_left_um"] = center_x - panel_half_span_um
        panel["display_right_um"] = center_x + panel_half_span_um
        panel["display_bottom_um"] = center_y - panel_half_span_um
        panel["display_top_um"] = center_y + panel_half_span_um

    scores = [float(value.get("score") or 0.0) for value in visits]
    z2_slots = sorted({float(panel["center_z2_um"]) for panel in panels})
    y2_slots = sorted({float(panel["center_y2_um"]) for panel in panels})
    return {
        "coordinate_system": "requested_offsets_from_block_center_um",
        "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
        "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
        "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
        "outer_horizontal": "Ball 2 Z2",
        "outer_vertical": "Ball 2 Y2",
        "panel_horizontal": "Ball 1 Z1",
        "panel_vertical": "Ball 1 Y1",
        "outer_scale": outer_scale,
        "panel_size_policy": "fit_ball1_slots_with_one_cell_per_step",
        "outer_spacing_policy": "adjacent_ball2_slots_have_nonoverlapping_panels",
        "panel_half_span_um": panel_half_span_um,
        "cell_half_span_um": cell_half_span_um,
        "z2_axis": [
            {"coordinate_um": value, "display_center_um": outer_scale * value}
            for value in z2_slots
        ],
        "y2_axis": [
            {"coordinate_um": value, "display_center_um": outer_scale * value}
            for value in y2_slots
        ],
        "merge_fraction": 0.5,
        "merge_limit_um": merge_limit_um,
        "step_um": step_um,
        "panels": panels,
        "score_low": min(scores),
        "score_high": max(scores),
    }


def history_overlay_layout(values: list[Any]) -> JsonDict:
    """Return persistent Ball-2 panels containing accumulated Ball-1 history."""

    visits = sorted(
        [as_dict(value) for value in values],
        key=lambda value: (-float(value.get("step_um") or 0.0), int(value.get("sequence") or 0)),
    )
    if not visits:
        return {
            "coordinate_system": "machine_offsets_from_optical_start_um",
            "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
            "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
            "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
            "outer_horizontal": "Ball 2 Z2 requested offset from optical start",
            "outer_vertical": "Ball 2 Y2 requested offset from optical start",
            "panel_horizontal": "Ball 1 Z1 commanded offset from block center",
            "panel_vertical": "Ball 1 Y1 commanded offset from block center",
            "ball1_center_limit_um": HISTORY_BALL1_CENTER_LIMIT_UM,
            "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
            "panel_size_policy": "three_by_three_cells_at_each_panel_step",
            "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
            "marker_half_step_factor": HISTORY_MARKER_HALF_STEP_FACTOR,
            "marker_size_policy": "half_step_coarse_first_fine_last",
            "score_scale": "robust_p10_p90_clipped",
            "score_data_low": 0.0,
            "score_data_high": 0.0,
            "z2_axis": [],
            "y2_axis": [],
            "z2_major_ticks": [],
            "y2_major_ticks": [],
            "panels": [],
            "points": [],
            "score_low": 0.0,
            "score_high": 0.0,
        }

    prepared: list[JsonDict] = []
    for visit in visits:
        step_um = finite_float(visit.get("step_um"), "history step_um")
        if step_um <= 0.0:
            raise ValueError("history visualization step must be positive")
        prepared.append(
            {
                **visit,
                "target_z1_um": finite_float(
                    visit.get("target_z1_um", float(visit.get("block_center_z1_um") or 0.0) + float(visit.get("request_z1_um") or 0.0)),
                    "history target_z1_um",
                ),
                "target_y1_um": finite_float(
                    visit.get("target_y1_um", float(visit.get("block_center_y1_um") or 0.0) + float(visit.get("request_y1_um") or 0.0)),
                    "history target_y1_um",
                ),
                "target_z2_um": finite_float(
                    visit.get("target_z2_um", float(visit.get("block_center_z2_um") or 0.0) + float(visit.get("request_z2_um") or 0.0)),
                    "history target_z2_um",
                ),
                "target_y2_um": finite_float(
                    visit.get("target_y2_um", float(visit.get("block_center_y2_um") or 0.0) + float(visit.get("request_y2_um") or 0.0)),
                    "history target_y2_um",
                ),
                "marker_half_um": HISTORY_MARKER_HALF_STEP_FACTOR * step_um,
            }
        )

    # Panel identity comes only from the commanded Ball-2 target and the pass
    # step.  Readback noise, adaptive exact coordinates, and block serials
    # remain evidence inside the shared slot; none of them can split a panel.
    panel_groups: dict[tuple[float, float, float], list[JsonDict]] = {}
    for visit in prepared:
        panel_step_um = float(visit["step_um"])
        key = (
            round(panel_step_um, 12),
            nearest_optimizer_step_slot(
                float(visit["target_z2_um"]), panel_step_um
            ),
            nearest_optimizer_step_slot(
                float(visit["target_y2_um"]), panel_step_um
            ),
        )
        panel_groups.setdefault(key, []).append(visit)

    z2_values = sorted({key[1] for key in panel_groups})
    y2_values = sorted({key[2] for key in panel_groups})
    # A one-step commanded Ball-2 move shifts a panel by one panel width.
    # Same-step panels therefore tile without overlap, while smaller-step
    # panels deliberately overlay the retained coarser history.
    z2_display = {value: HISTORY_OUTER_SCALE * value for value in z2_values}
    y2_display = {value: HISTORY_OUTER_SCALE * value for value in y2_values}

    panels: list[JsonDict] = []
    points: list[JsonDict] = []
    for (
        panel_step_um,
        ball2_slot_z2_um,
        ball2_slot_y2_um,
    ), panel_visits in panel_groups.items():
        panel_half_span_um = CURRENT_PANEL_HALF_SPAN_STEPS * panel_step_um
        center_limit_um = CURRENT_CELL_HALF_SPAN_STEPS * 2.0 * panel_step_um
        panel_id = (
            f"step={panel_step_um:.9f}:z2={ball2_slot_z2_um:+.9f}:"
            f"y2={ball2_slot_y2_um:+.9f}"
        )
        center_x = z2_display[ball2_slot_z2_um]
        center_y = y2_display[ball2_slot_y2_um]
        stacks: dict[tuple[float, float], list[JsonDict]] = {}
        for visit in panel_visits:
            request_z1_um = finite_float(
                visit.get(
                    "request_z1_um",
                    float(visit["target_z1_um"])
                    - float(visit.get("block_center_z1_um") or 0.0),
                ),
                "history commanded Ball 1 Z1 offset",
            )
            request_y1_um = finite_float(
                visit.get(
                    "request_y1_um",
                    float(visit["target_y1_um"])
                    - float(visit.get("block_center_y1_um") or 0.0),
                ),
                "history commanded Ball 1 Y1 offset",
            )
            key = (
                nearest_optimizer_step_slot(request_z1_um, panel_step_um),
                nearest_optimizer_step_slot(request_y1_um, panel_step_um),
            )
            stacks.setdefault(key, []).append(visit)

        panel_points: list[JsonDict] = []
        for (ball1_slot_z1_um, ball1_slot_y1_um), stack_values in sorted(
            stacks.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            stack = sorted(
                [as_dict(value) for value in stack_values],
                key=lambda value: int(value.get("sequence") or 0),
            )
            latest = dict(stack[-1])
            center_members = [
                value
                for value in stack
                if abs(float(value.get("request_z1_um") or 0.0)) <= 1e-12
                and abs(float(value.get("request_y1_um") or 0.0)) <= 1e-12
            ]
            center_offsets = ball1_center_offsets_from_optical_start(center_members)
            relative_z1_um = ball1_slot_z1_um
            relative_y1_um = ball1_slot_y1_um
            outlier = (
                abs(relative_z1_um) > center_limit_um + 1e-12
                or abs(relative_y1_um) > center_limit_um + 1e-12
            )
            marker_relative_z1_um = (
                math.copysign(
                    panel_half_span_um
                    + HISTORY_OUTLIER_OFFSET_UM * panel_step_um,
                    relative_z1_um,
                )
                if abs(relative_z1_um) > center_limit_um + 1e-12
                else relative_z1_um
            )
            marker_relative_y1_um = (
                math.copysign(
                    panel_half_span_um
                    + HISTORY_OUTLIER_OFFSET_UM * panel_step_um,
                    relative_y1_um,
                )
                if abs(relative_y1_um) > center_limit_um + 1e-12
                else relative_y1_um
            )
            edge_relative_z1_um = (
                math.copysign(panel_half_span_um, relative_z1_um)
                if abs(relative_z1_um) > center_limit_um + 1e-12
                else relative_z1_um
            )
            edge_relative_y1_um = (
                math.copysign(panel_half_span_um, relative_y1_um)
                if abs(relative_y1_um) > center_limit_um + 1e-12
                else relative_y1_um
            )
            point = {
                **latest,
                "panel_id": panel_id,
                "panel_z1_um": ball1_slot_z1_um,
                "panel_y1_um": ball1_slot_y1_um,
                "display_x_um": center_x + marker_relative_z1_um,
                "display_y_um": center_y + marker_relative_y1_um,
                "edge_x_um": center_x + edge_relative_z1_um,
                "edge_y_um": center_y + edge_relative_y1_um,
                "outlier": outlier,
                "stack_count": len(stack),
                "stack": stack,
                "is_ball1_block_center_cell": bool(center_members),
                "ball1_center_block_serials": [
                    int(value["block_serial"]) for value in center_offsets
                ],
                "ball1_center_offsets_from_optical_start": center_offsets,
                "ball1_center_distance_from_optical_start_um": (
                    math.hypot(
                        float(center_offsets[-1]["z1_um"]),
                        float(center_offsets[-1]["y1_um"]),
                    )
                    if center_offsets
                    else None
                ),
            }
            panel_points.append(point)
            points.append(point)

        panel_points.sort(
            key=lambda value: (
                -float(value.get("step_um") or 0.0),
                int(value.get("sequence") or 0),
            )
        )

        panels.append(
            {
                "panel_id": panel_id,
                "target_z2_um": ball2_slot_z2_um,
                "target_y2_um": ball2_slot_y2_um,
                "ball2_slot_z2_um": ball2_slot_z2_um,
                "ball2_slot_y2_um": ball2_slot_y2_um,
                "placement_rule": "nearest_commanded_ball2_step_slot",
                "cell_placement_rule": "nearest_commanded_ball1_step_slot",
                "step_um": panel_step_um,
                "panel_half_span_um": panel_half_span_um,
                "display_center_x_um": center_x,
                "display_center_y_um": center_y,
                "display_left_um": center_x - panel_half_span_um,
                "display_right_um": center_x + panel_half_span_um,
                "display_bottom_um": center_y - panel_half_span_um,
                "display_top_um": center_y + panel_half_span_um,
                "measured_z2_low_um": min(float(value["z2_um"]) for value in panel_visits),
                "measured_z2_high_um": max(float(value["z2_um"]) for value in panel_visits),
                "measured_y2_low_um": min(float(value["y2_um"]) for value in panel_visits),
                "measured_y2_high_um": max(float(value["y2_um"]) for value in panel_visits),
                "commanded_z2_low_um": min(
                    float(value["target_z2_um"]) for value in panel_visits
                ),
                "commanded_z2_high_um": max(
                    float(value["target_z2_um"]) for value in panel_visits
                ),
                "commanded_y2_low_um": min(
                    float(value["target_y2_um"]) for value in panel_visits
                ),
                "commanded_y2_high_um": max(
                    float(value["target_y2_um"]) for value in panel_visits
                ),
                "block_serials": sorted(
                    {int(value.get("block_serial") or 0) for value in panel_visits}
                ),
                "ball2_position_count": len(
                    {
                        (
                            round(float(value["target_z2_um"]), 9),
                            round(float(value["target_y2_um"]), 9),
                        )
                        for value in panel_visits
                    }
                ),
                "coarsest_step_um": panel_step_um,
                "visit_count": len(panel_visits),
                "points": panel_points,
            }
        )

    panels.sort(
        key=lambda value: (
            -float(value["target_y2_um"]),
            float(value["target_z2_um"]),
            -float(value["step_um"]),
        )
    )

    x_values = [
        value
        for panel in panels
        for value in (float(panel["display_left_um"]), float(panel["display_right_um"]))
    ] + [
        float(point["display_x_um"]) + direction * float(point["marker_half_um"])
        for point in points
        for direction in (-1.0, 1.0)
    ]
    y_values = [
        value
        for panel in panels
        for value in (float(panel["display_bottom_um"]), float(panel["display_top_um"]))
    ] + [
        float(point["display_y_um"]) + direction * float(point["marker_half_um"])
        for point in points
        for direction in (-1.0, 1.0)
    ]
    scores = [float(value.get("score") or 0.0) for value in prepared]
    contrast_low, contrast_high = robust_score_contrast(scores)
    return {
        "coordinate_system": "machine_offsets_from_optical_start_um",
        "ball1_center_cell_border_color": BALL1_CENTER_CELL_BORDER_COLOR,
        "ball1_center_cell_border_scale": "2_to_7_px_at_2_px_per_um",
        "ball1_center_cell_rule": "contains_exact_zero_ball1_request_from_block_center",
        "outer_horizontal": "Ball 2 Z2 requested offset from optical start",
        "outer_vertical": "Ball 2 Y2 requested offset from optical start",
        "panel_horizontal": "Ball 1 Z1 commanded offset from block center",
        "panel_vertical": "Ball 1 Y1 commanded offset from block center",
        "outer_layout": "shared_nearest_commanded_ball2_step_slots",
        "outer_scale": HISTORY_OUTER_SCALE,
        "ball1_center_limit_um": HISTORY_BALL1_CENTER_LIMIT_UM,
        "panel_half_span_um": HISTORY_PANEL_HALF_SPAN_UM,
        "panel_size_policy": "three_by_three_cells_at_each_panel_step",
        "panel_identity_policy": "commanded_ball2_target_nearest_step_slot",
        "outlier_offset_um": HISTORY_OUTLIER_OFFSET_UM,
        "marker_half_step_factor": HISTORY_MARKER_HALF_STEP_FACTOR,
        "marker_size_policy": "half_step_coarse_first_fine_last",
        "score_scale": "robust_p10_p90_clipped",
        "score_data_low": min(scores),
        "score_data_high": max(scores),
        "z2_axis": [
            {"coordinate_um": value, "display_center_um": z2_display[value]}
            for value in z2_values
        ],
        "y2_axis": [
            {"coordinate_um": value, "display_center_um": y2_display[value]}
            for value in y2_values
        ],
        "z2_major_ticks": history_major_ticks(z2_values),
        "y2_major_ticks": history_major_ticks(y2_values),
        "panels": panels,
        "points": points,
        "x_low_um": min(x_values),
        "x_high_um": max(x_values),
        "y_low_um": min(y_values),
        "y_high_um": max(y_values),
        "score_low": contrast_low,
        "score_high": contrast_high,
    }


def history_major_ticks(values: list[float]) -> list[JsonDict]:
    """Return uncluttered 0.5 um Ball-2 ticks around the measured extent."""

    if not values:
        return []
    first = math.floor(min(values) / HISTORY_MAJOR_TICK_UM)
    last = math.ceil(max(values) / HISTORY_MAJOR_TICK_UM)
    return [
        {
            "coordinate_um": index * HISTORY_MAJOR_TICK_UM,
            "display_center_um": HISTORY_OUTER_SCALE
            * index
            * HISTORY_MAJOR_TICK_UM,
        }
        for index in range(first, last + 1)
    ]


def history_zoom_tick_step(zoom_level: float) -> float:
    """Choose finer physical Ball-2 ticks as the coordinate scale expands."""

    if zoom_level >= 3.5:
        return 0.1
    if zoom_level >= 1.75:
        return 0.25
    return HISTORY_MAJOR_TICK_UM


def history_panel_layer_key(panel_value: Any) -> tuple[float, int, str]:
    """Order old/coarse panels behind new/fine panels."""

    panel = as_dict(panel_value)
    step_um = finite_float(panel.get("step_um"), "history panel step_um")
    sequences = [
        int(as_dict(point).get("sequence") or 0)
        for point in list(panel.get("points") or [])
    ]
    return (-step_um, max(sequences, default=0), str(panel.get("panel_id") or ""))


def robust_score_contrast(scores: list[float]) -> tuple[float, float]:
    """Use the central 80 percent so small typical score changes stay visible."""

    ordered = sorted(float(value) for value in scores)
    if not ordered:
        return 0.0, 0.0
    if len(ordered) < 5:
        return ordered[0], ordered[-1]

    def quantile(fraction: float) -> float:
        position = fraction * (len(ordered) - 1)
        lower = int(math.floor(position))
        upper = int(math.ceil(position))
        if lower == upper:
            return ordered[lower]
        mix = position - lower
        return ordered[lower] + mix * (ordered[upper] - ordered[lower])

    low = quantile(0.10)
    high = quantile(0.90)
    if high - low <= 1e-12:
        return ordered[0], ordered[-1]
    return low, high


def history_overlay_plot_data(state: JsonDict) -> JsonDict:
    data = visualization_data(state)
    return {
        "coordinate_system": data["coordinate_system"],
        "score_normalization": data["score_normalization"],
        "exposure_control": data["exposure_control"],
        "projection": data["projection"],
        "draw_cells": data["draw_cells"],
        "measured_cell_count": len(data["draw_cells"]),
        "score_low": data["score_low"],
        "score_high": data["score_high"],
    }


def full_history_plot_data(state: JsonDict) -> JsonDict:
    data = visualization_data(state)
    return {
        "coordinate_system": data["coordinate_system"],
        "score_normalization": data["score_normalization"],
        "exposure_control": data["exposure_control"],
        "visits": data["visits"],
        "visit_count": len(data["visits"]),
    }


def gradient_plot_data(state: JsonDict) -> JsonDict:
    """Compatibility name for callers that request the shared visual payload."""

    return visualization_data(state)


def review_state_summary(state: JsonDict) -> JsonDict:
    recommendation = as_dict(state.get("pending_recommendation"))
    block = as_dict(state.get("active_block"))
    return {
        "session_id": state.get("session_id"),
        "algorithm_id": selected_algorithm_id(state),
        "algorithm_name": algorithm_display_name(selected_algorithm_id(state)),
        "block_serial": block.get("serial"),
        "block_kind": block.get("kind"),
        "step_um": block.get("step_um"),
        "recommendation": recommendation,
        "best_observed_score": state.get("best_observed_score"),
        "best_confirmed_score": state.get("best_confirmed_score"),
        "sample_count": len(state_samples(state)),
        "maximum_samples": as_dict(state.get("configuration")).get(
            "maximum_samples", strategies.max_samples(selected_algorithm_id(state))),
        "exposure_control": as_dict(state.get("exposure_control")),
        "score_exposure_normalization_policy": EXPOSURE_NORMALIZATION_POLICY,
        "elapsed_seconds": session_elapsed_seconds(state),
        "terminal_status": state.get("status"),
        "terminal_reason": state.get("terminal_reason"),
        "duration_seconds": state.get("duration_seconds"),
    }


def run_ui(request: JsonDict) -> JsonDict:
    mode = str(request.get("mode") or "")
    if mode == "setup":
        return run_setup_ui(request)
    if mode == "review":
        return run_review_ui(request)
    if mode == "abort_countdown":
        return run_abort_countdown_ui(request)
    raise ValueError("unsupported optical-alignment UI mode")


def run_setup_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import messagebox, ttk

    gray = read_gray(Path(required_text(request, "image_path")))
    root = tk.Tk()
    root.title("Unified Cleanroom optical optimizer")
    root.geometry("1240x860")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"cancelled": True}

    display_width = min(880, int(gray.shape[1]))
    scale = display_width / float(gray.shape[1])
    display_height = max(1, round(gray.shape[0] * scale))
    import cv2

    display = cv2.resize(gray, (display_width, display_height), interpolation=cv2.INTER_AREA)
    ok, encoded = cv2.imencode(".png", display)
    if not ok:
        raise ValueError("could not encode the optical setup preview")
    photo = tk.PhotoImage(data=base64.b64encode(encoded.tobytes()))

    outer = ttk.Frame(root, padding=10)
    outer.pack(fill="both", expand=True)
    canvas = tk.Canvas(
        outer,
        width=display_width,
        height=display_height,
        bg="#11151d",
        highlightthickness=1,
    )
    canvas.grid(row=0, column=0, sticky="nsew")
    canvas.create_image(0, 0, image=photo, anchor="nw")
    panel_holder = ttk.Frame(outer, padding=(12, 0, 0, 0))
    panel_holder.grid(row=0, column=1, sticky="nsew")
    actions = ttk.Frame(panel_holder)
    actions.pack(side="bottom", fill="x")
    panel_scroll = ttk.Scrollbar(panel_holder, orient="vertical")
    panel_scroll.pack(side="right", fill="y")
    panel_canvas = tk.Canvas(panel_holder, width=320, highlightthickness=0,
                             yscrollcommand=panel_scroll.set)
    panel_canvas.pack(side="left", fill="both", expand=True)
    panel_scroll.configure(command=panel_canvas.yview)
    panel = ttk.Frame(panel_canvas)
    panel_window = panel_canvas.create_window((0, 0), window=panel, anchor="nw")
    panel.bind("<Configure>", lambda _event: panel_canvas.configure(
        scrollregion=panel_canvas.bbox("all")))
    panel_canvas.bind("<Configure>", lambda event: panel_canvas.itemconfigure(
        panel_window, width=event.width))
    outer.columnconfigure(0, weight=1)
    outer.rowconfigure(0, weight=1)

    ttk.Label(panel, text="1. Choose an optimization algorithm", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    specs = [as_dict(value) for value in list(request.get("algorithm_specs") or [])]
    display_to_id = {
        f"{spec['display_name']}{'  [recommended]' if spec.get('recommended') else ''}": str(spec["id"])
        for spec in specs
    }
    recommended_labels = [
        label
        for label, algorithm_id in display_to_id.items()
        if next(
            (
                bool(spec.get("recommended"))
                for spec in specs
                if str(spec.get("id") or "") == algorithm_id
            ),
            False,
        )
    ]
    if len(recommended_labels) != 1:
        raise ValueError("optimizer setup requires exactly one recommended algorithm")
    selected_label = tk.StringVar(value=recommended_labels[0])
    chooser = ttk.Combobox(
        panel,
        state="readonly",
        width=42,
        textvariable=selected_label,
        values=list(display_to_id),
    )
    chooser.pack(fill="x", pady=(4, 6))
    description = ttk.Label(panel, text="No algorithm selected.", justify="left", wraplength=310)
    description.pack(anchor="w", pady=(0, 10))
    ttk.Label(panel, text="2. Choose the optimization start", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    ttk.Label(
        panel,
        text=("Each optimization is a new run. Saved positions come from earlier "
              "optimization runs in the current named placement run."),
        justify="left", wraplength=310, foreground="#555555",
    ).pack(anchor="w", pady=(4, 4))
    saved_pre_position = as_dict(request.get("saved_pre_position"))
    saved_best_position = as_dict(request.get("saved_best_position"))
    current_start_pose = validated_optimizer_pose(
        as_dict(request.get("current_start_pose_um")),
        "current setup start",
    )
    current_live_readbacks = validated_analog_readbacks(
        as_dict(request.get("current_live_analog_readbacks")),
        "current setup analog readbacks",
    )
    start_choice = tk.StringVar(
        value=START_CHOICE_CURRENT if not saved_pre_position else ""
    )

    def compact_pose(pose: JsonDict) -> str:
        return "  ".join(
            f"{stage.removeprefix('Align_')} {float(pose[stage]):.3f}"
            for stage in OPTIMIZER_AXIS_ORDER
        )

    def compact_settings(settings: JsonDict) -> str:
        return (
            f"Exp {float(settings['camera_exposure']):g}  "
            f"Coax {float(settings['illu_coax']):g}  "
            f"I1 {float(settings['illu_1']):g}  I2 {float(settings['illu_2']):g}"
        )

    ttk.Radiobutton(
        panel,
        text="Use current manual light-in position",
        variable=start_choice,
        value=START_CHOICE_CURRENT,
    ).pack(anchor="w", pady=(4, 0))
    ttk.Label(
        panel,
        text=(f"Current: {compact_pose(current_start_pose)}\n{compact_settings(current_live_readbacks)}\n"
              "A fresh readback saves the starting position for the new optimization run."),
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", padx=(20, 0), pady=(0, 4))

    ttk.Radiobutton(
        panel,
        text="Use last run's starting position",
        variable=start_choice,
        value=START_CHOICE_SAVED,
        state="normal" if saved_pre_position else "disabled",
    ).pack(anchor="w", pady=(2, 0))
    if saved_pre_position:
        saved_pose = validated_optimizer_pose(
            as_dict(saved_pre_position.get("optimizer_axis_pose_um")),
            "saved setup pre-position",
        )
        ttk.Label(
            panel,
            text=(
                f"Committed {saved_pre_position.get('recorded_at_utc')}: "
                f"{compact_pose(saved_pose)}"
            ),
            justify="left",
            wraplength=310,
            foreground="#555555",
        ).pack(anchor="w", padx=(20, 0), pady=(0, 8))
    else:
        ttk.Label(
            panel,
            text=str(request.get("pre_position_unavailable_reason") or
                     "No starting position from an earlier optimization run is available."),
            justify="left",
            wraplength=310,
            foreground="#555555",
        ).pack(anchor="w", padx=(20, 0), pady=(0, 8))

    ttk.Radiobutton(
        panel,
        text="Use last successful run's best position",
        variable=start_choice,
        value=START_CHOICE_BEST,
        state="normal" if saved_best_position else "disabled",
    ).pack(anchor="w", pady=(2, 0))
    if saved_best_position:
        best_pose = validated_optimizer_pose(
            as_dict(saved_best_position.get("optimizer_axis_pose_um")), "saved best setup position"
        )
        best_machine = as_dict(saved_best_position.get("machine_positions_um"))
        best_x1 = finite_float(as_dict(best_machine.get("tower_1")).get("machine_x_um"), "saved best setup X1")
        best_x2 = finite_float(as_dict(best_machine.get("tower_2")).get("machine_x_um"), "saved best setup X2")
        best_text = (
            f"Verified endpoint {saved_best_position.get('recorded_at_utc')}: "
            f"X1 {best_x1:.3f}  X2 {best_x2:.3f}\n"
            f"{compact_pose(best_pose)}\n"
            f"Score {float(as_dict(saved_best_position.get('score')).get('value')):.6g}. "
            "Restores X1/Z1, then X2/Z2, then Y1/Y2. Move only stops there; starting optimization searches from that position. "
            "Camera and zoom stay at their current positions."
        )
    else:
        best_text = str(request.get("best_position_unavailable_reason") or
                        "No valid best position from a successful optimization run is available.")
    ttk.Label(
        panel, text=best_text, justify="left", wraplength=310, foreground="#555555"
    ).pack(anchor="w", padx=(20, 0), pady=(0, 8))

    ttk.Label(panel, text="3. Reuse or redraw the comparison ROI", font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
    sample_budget = ttk.Label(panel, justify="left", wraplength=310, foreground="#555555")
    sample_budget.pack(anchor="w", pady=(4, 0))
    ttk.Label(
        panel,
        text=(
            f"Fixed schedule: {', '.join(f'{value:g}' for value in request.get('step_schedule_um') or [])} um\n"
            f"{int(request.get('frames_per_sample') or 0)} fresh frames/sample\n"
            f"Motion objective: {request.get('primary_score_id')}\n"
            f"{ROI_BACKGROUND_GUIDANCE}\n"
            "Also recorded: raw ROI sum, dynamic background, saturation, and noise uncertainty\n"
            "Exposure starts from the current readback and halves only when saturation requires it.\n"
            "During optimization, X stays fixed. Multi-axis candidates are executed one allowed stage at a time."
        ),
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", pady=(4, 10))

    default_rois = as_dict(request.get("default_comparison_rois"))
    default_roi = as_dict(default_rois.get("grating_spot_roi"))
    default_box: tuple[float, float, float, float] | None = None
    if default_roi:
        default_box = tuple(
            float(default_roi[key]) for key in ("x1", "y1", "x2", "y2")
        )
    boxes: list[tuple[float, float, float, float]] = (
        [default_box] if default_box is not None else []
    )
    requested_default_source = str(request.get("default_comparison_roi_source") or "")
    roi_source = (
        requested_default_source
        if default_box is not None
        and requested_default_source == ROI_SOURCE_SAVED_DEFAULT
        else ROI_SOURCE_OPERATOR
    )
    drag_start: tuple[float, float] | None = None
    active_rectangle: int | None = None
    start_button: Any = None
    roi_status = tk.StringVar()

    def roi_text() -> str:
        if not boxes:
            return "No ROI selected. Draw one around the grating light."
        x1, y1, x2, y2 = boxes[0]
        prefix = (
            "Last run's ROI loaded"
            if roi_source == ROI_SOURCE_SAVED_DEFAULT
            else "Operator-drawn ROI"
        )
        return f"{prefix}: x {x1:.0f}-{x2:.0f}, y {y1:.0f}-{y2:.0f}"

    def draw_box(box: tuple[float, float, float, float], *, fixed: bool) -> None:
        canvas.delete("roi")
        x1, y1, x2, y2 = box
        canvas.create_rectangle(
            x1 * scale,
            y1 * scale,
            x2 * scale,
            y2 * scale,
            outline="#ffd400" if fixed else "#00ffff",
            width=2,
            tags="roi",
        )

    if default_box is not None:
        draw_box(default_box, fixed=True)
    roi_status.set(roi_text())
    ttk.Label(
        panel,
        textvariable=roi_status,
        justify="left",
        wraplength=310,
        foreground="#555555",
    ).pack(anchor="w", pady=(0, 4))

    def selected_algorithm() -> str:
        return display_to_id.get(selected_label.get(), "")

    def update_start_state(*_args: Any) -> None:
        roi_status.set(roi_text())
        if start_button is not None:
            choice = start_choice.get()
            start_button.configure(
                state=(
                    "normal"
                    if selected_algorithm()
                    and len(boxes) == 1
                    and valid_start_choice()
                    else "disabled"
                ),
                text=(
                    "Move to best position and optimize"
                    if choice == START_CHOICE_BEST
                    else "Restore last starting position and optimize"
                    if choice == START_CHOICE_SAVED
                    else "Use current position and optimize"
                ),
            )

    def selection_changed(*_args: Any) -> None:
        algorithm_id = selected_algorithm()
        spec = next((value for value in specs if value.get("id") == algorithm_id), {})
        sample_budget.configure(text=(
            f"{int(spec.get('maximum_samples', strategies.max_samples(algorithm_id)))} "
            "search sample ceiling; final comparison and endpoint frames follow."
        ) if spec else "")
        description.configure(
            text=(
                f"{spec.get('summary', '')}\n\nProbes: {spec.get('probe_summary', '')}\n"
                f"Decision: {spec.get('decision_summary', '')}"
            )
            if spec
            else "No algorithm selected."
        )
        update_start_state()

    def press(event: Any) -> None:
        nonlocal drag_start, active_rectangle, roi_source
        boxes.clear()
        canvas.delete("roi")
        roi_source = ROI_SOURCE_OPERATOR
        drag_start = (float(event.x), float(event.y))
        active_rectangle = canvas.create_rectangle(
            event.x,
            event.y,
            event.x,
            event.y,
            outline="#00ffff",
            width=2,
            tags="roi",
        )
        update_start_state()

    def drag(event: Any) -> None:
        if drag_start is not None and active_rectangle is not None:
            canvas.coords(active_rectangle, drag_start[0], drag_start[1], event.x, event.y)

    def release(event: Any) -> None:
        nonlocal drag_start, active_rectangle
        if drag_start is None:
            return
        x1, x2 = sorted((drag_start[0], float(event.x)))
        y1, y2 = sorted((drag_start[1], float(event.y)))
        drag_start = None
        active_rectangle = None
        if (x2 - x1) / scale >= MIN_ROI_SIZE_PX and (y2 - y1) / scale >= MIN_ROI_SIZE_PX:
            boxes[:] = [(x1 / scale, y1 / scale, x2 / scale, y2 / scale)]
        else:
            canvas.delete("roi")
        update_start_state()

    def reset() -> None:
        boxes.clear()
        canvas.delete("roi")
        update_start_state()

    def restore_default_roi() -> None:
        nonlocal roi_source
        if default_box is None:
            return
        boxes[:] = [default_box]
        roi_source = requested_default_source
        draw_box(default_box, fixed=True)
        update_start_state()

    def valid_start_choice() -> bool:
        return (
            start_choice.get() == START_CHOICE_CURRENT
            or (start_choice.get() == START_CHOICE_SAVED and bool(saved_pre_position))
            or (start_choice.get() == START_CHOICE_BEST and bool(saved_best_position))
        )

    def submit() -> None:
        if (
            not selected_algorithm()
            or len(boxes) != 1
            or not valid_start_choice()
        ):
            messagebox.showerror(
                "Selection required",
                "Choose an algorithm, choose the optimization start, and draw one valid grating ROI.",
            )
            return
        result.clear()
        result.update(
            {
                "cancelled": False,
                "algorithm_id": selected_algorithm(),
                "start_choice": start_choice.get(),
                "roi_source": roi_source,
                "rois": {
                    "grating_spot_roi": dict(zip(("x1", "y1", "x2", "y2"), boxes[0]))
                },
            }
        )
        root.destroy()

    def move_best_only() -> None:
        if not saved_best_position:
            return
        result.clear()
        result.update({"cancelled": False, "action": "move_best_only"})
        root.destroy()

    chooser.bind("<<ComboboxSelected>>", selection_changed)
    start_choice.trace_add("write", update_start_state)
    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    if default_box is not None:
        ttk.Button(
            actions,
            text="Reuse last run's ROI",
            command=restore_default_roi,
        ).pack(fill="x", pady=4)
    ttk.Button(actions, text="Clear ROI", command=reset).pack(fill="x", pady=4)
    start_button = ttk.Button(actions, text="Use current position and optimize", command=submit, state="disabled")
    start_button.pack(fill="x", pady=(12, 4))
    ttk.Button(actions, text="Move to best position only", command=move_best_only,
               state="normal" if saved_best_position else "disabled").pack(fill="x", pady=4)
    ttk.Label(actions, text="Move only needs no ROI and keeps current exposure and lights.",
              wraplength=310, justify="left").pack(fill="x", pady=(0, 4))
    ttk.Button(actions, text="Cancel", command=root.destroy).pack(fill="x", pady=4)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    selection_changed()
    root.mainloop()
    return result


def run_abort_countdown_ui(request: JsonDict) -> JsonDict:
    """Offer an orderly software abort at a motion-free block boundary."""

    import tkinter as tk
    from tkinter import ttk

    timeout_ms = exact_integer(request.get("timeout_ms"), "abort countdown timeout_ms")
    if timeout_ms != ABORT_COUNTDOWN_MS:
        raise ValueError("operator-abort popup timeout must be exactly three seconds")
    summary = as_dict(request.get("state_summary"))
    visual = as_dict(request.get("visualization"))
    review_context = as_dict(request.get("review_context"))
    recommendation = as_dict(summary.get("recommendation"))
    root = tk.Tk()
    root.title("Optical optimizer - orderly abort window")
    root.geometry(f"{min(1280, root.winfo_screenwidth() - 40)}x{min(900, root.winfo_screenheight() - 100)}")
    try:
        root.state("zoomed")
    except tk.TclError:
        pass
    root.lift()
    root.attributes("-topmost", True)
    result: JsonDict = {"action": "abort", "resolution": "window_close"}
    resolved = False
    countdown = tk.StringVar(value="Continuing automatically in 3.0 s")

    def finish(action: str, resolution: str) -> None:
        nonlocal resolved
        if resolved:
            return
        resolved = True
        result.clear()
        result.update({"action": action, "resolution": resolution})
        if action == "continue":
            result["timeout_ms"] = ABORT_COUNTDOWN_MS
        root.destroy()

    def update_countdown(remaining_ms: int) -> None:
        if resolved:
            return
        countdown.set(f"Continuing automatically in {remaining_ms / 1000.0:.1f} s")
        if remaining_ms <= 0:
            finish("continue", "timeout")
            return
        root.after(min(100, remaining_ms), lambda: update_countdown(max(0, remaining_ms - 100)))

    panel = ttk.Frame(root, padding=8)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(1, weight=1)
    header = ttk.Frame(panel)
    header.grid(row=0, column=0, sticky="ew")
    ttk.Label(
        header,
        text="Orderly optimizer abort window",
        font=("TkDefaultFont", 14, "bold"),
    ).pack(anchor="w")
    trigger = str(review_context.get("trigger") or "block_recommendation")
    if trigger == "optimizer_turn_checkpoint":
        review_description = (
            f"{int(review_context.get('turn_count') or 0)} optimizer turns completed "
            f"(checkpoint at {int(review_context.get('turn_threshold') or 0)}).\n"
            "Continue resumes the current algorithm from its persisted state. "
            "Abort restores the committed pre-position through the normal serial YASE path. "
            "This is not an emergency stop."
        )
    else:
        review_description = (
            f"Block {int(summary.get('block_serial') or 0)}: "
            f"{str(recommendation.get('action') or '').upper()}\n"
            "Abort restores the committed pre-position through the normal serial YASE path. "
            "This is not an emergency stop."
        )
    description = ttk.Label(
        header,
        text=review_description,
        justify="left",
        wraplength=800,
    )
    description.pack(anchor="w", pady=(4, 4))
    header.bind("<Configure>", lambda event: description.configure(wraplength=max(80, event.width - 8)))
    ttk.Label(header, textvariable=countdown).pack(anchor="w", pady=(0, 4))
    plots = ttk.Frame(panel)
    plots.grid(row=1, column=0, sticky="nsew", pady=(0, 6))
    plots.columnconfigure(0, weight=1, uniform="optimizer_plots")
    plots.rowconfigure(0, weight=1)
    nested_frame = ttk.LabelFrame(
        plots,
        text="Current scan",
        padding=2,
    )
    history_frame = ttk.LabelFrame(plots, text="Scan history", padding=2)
    plot_orientation = ""

    def arrange_plots(event: Any) -> None:
        nonlocal plot_orientation
        orientation = "horizontal" if event.width >= 1000 else "vertical"
        if orientation == plot_orientation:
            return
        plot_orientation = orientation
        side_by_side = orientation == "horizontal"
        plots.columnconfigure(1, weight=1 if side_by_side else 0,
                              uniform="optimizer_plots" if side_by_side else "")
        plots.rowconfigure(0, weight=1, uniform="optimizer_plots" if not side_by_side else "")
        plots.rowconfigure(1, weight=0 if side_by_side else 1,
                           uniform="optimizer_plots" if not side_by_side else "")
        nested_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 3) if side_by_side else 0,
                          pady=0 if side_by_side else (0, 3))
        history_frame.grid(row=0 if side_by_side else 1, column=1 if side_by_side else 0,
                           sticky="nsew", padx=(3, 0) if side_by_side else 0,
                           pady=0 if side_by_side else (3, 0))

    plots.bind("<Configure>", arrange_plots)
    nested_frame.grid(row=0, column=0, sticky="nsew")
    history_frame.grid(row=0, column=1, sticky="nsew")
    current_layout = as_dict(visual.get("current_layout")) or current_block_heatmap_layout(
        list(visual.get("current_visits") or [])
    )
    draw_current_heatmap_matrix(nested_frame, current_layout)
    history_layout = as_dict(visual.get("history_layout")) or history_overlay_layout(
        list(visual.get("draw_cells") or [])
    )
    draw_history_overlay(history_frame, history_layout)
    ttk.Button(
        panel,
        text="ABORT - restore pre-position",
        command=lambda: finish("abort", "operator"),
    ).grid(row=2, column=0, sticky="ew")
    root.protocol("WM_DELETE_WINDOW", lambda: finish("abort", "window_close"))
    root.bind("<Escape>", lambda _event: finish("abort", "escape"))
    root.after(0, lambda: update_countdown(ABORT_COUNTDOWN_MS))
    root.mainloop()
    return result


def run_review_ui(request: JsonDict) -> JsonDict:
    import tkinter as tk
    from tkinter import ttk

    summary = as_dict(request.get("state_summary"))
    visual = as_dict(request.get("visualization"))
    exposure_control = as_dict(summary.get("exposure_control"))
    initial_exposure = as_dict(summary.get("commanded_camera_settings")).get(
        "camera_exposure", as_dict(visual.get("score_normalization")).get(
            "reference_exposure", FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"]
        )
    )
    exposure_status = (
        f"exposure {float(exposure_control.get('current_commanded_exposure') or initial_exposure):.6g}"
        f" ({int(exposure_control.get('reduction_count') or 0)} reduction(s))"
    )
    final = str(request.get("kind") or "") == "final_history"
    root = tk.Tk()
    root.title("Optical optimizer - final history" if final else "Optical optimizer - block review")
    root.geometry(f"{min(1280, root.winfo_screenwidth() - 40)}x{min(900, root.winfo_screenheight() - 100)}")
    try:
        root.state("zoomed")
    except tk.TclError:
        pass
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    result: JsonDict = {"action": "close" if final else "cancel"}

    panel = ttk.Frame(root, padding=4)
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(1, weight=1)
    header = ttk.Frame(panel)
    header.grid(row=0, column=0, sticky="ew")
    header_labels = []
    algorithm_name = str(summary.get("algorithm_name") or "Optical optimizer")
    recommendation = as_dict(summary.get("recommendation"))
    if final:
        status_text = (
            f"{algorithm_name}  |  {str(summary.get('terminal_status') or 'complete').upper()}  |  "
            f"{summary.get('terminal_reason') or ''}  |  normalized score "
            f"{format_optional(summary.get('best_confirmed_score'))}  |  "
            f"{int(summary.get('sample_count') or 0)}/"
            f"{int(summary.get('maximum_samples') or 0)} samples  |  "
            f"duration {format_duration_seconds(summary.get('duration_seconds'))}  |  "
            f"{exposure_status}"
        )
        status_label = ttk.Label(
            header,
            text=status_text,
            font=("TkDefaultFont", 10, "bold"),
            justify="left", wraplength=800,
        )
        status_label.pack(anchor="w", pady=(0, 4))
        header_labels.append(status_label)
    else:
        algorithm_label = ttk.Label(
            header,
            text=algorithm_name,
            font=("TkDefaultFont", 13, "bold"),
            justify="left", wraplength=800,
        )
        algorithm_label.pack(anchor="w")
        header_labels.append(algorithm_label)
        status_text = (
            f"Block {int(summary.get('block_serial') or 0)} ({summary.get('block_kind')}) at "
            f"{float(summary.get('step_um') or 0):g} um\n"
            f"Recommendation: {str(recommendation.get('action') or '').upper()} - "
            f"{recommendation.get('reason') or ''}\n"
            f"Gain {float(recommendation.get('gain') or 0):.6g}; threshold "
            f"{float(recommendation.get('threshold') or 0):.6g}; confirmed best "
            f"{format_optional(summary.get('best_confirmed_score'))}\n"
            f"Elapsed {format_duration_seconds(summary.get('elapsed_seconds'))}  |  "
            f"{exposure_status}; scores are normalized by fresh measured exposure"
        )
        status_label = ttk.Label(header, text=status_text, justify="left", wraplength=800)
        status_label.pack(anchor="w", pady=(4, 8))
        header_labels.append(status_label)

    def wrap_headers(event: Any) -> None:
        for label in header_labels:
            label.configure(wraplength=max(80, event.width - 8))

    header.bind("<Configure>", wrap_headers)

    notebook = ttk.Notebook(panel)
    notebook.grid(row=1, column=0, sticky="nsew")
    current_tab = ttk.Frame(notebook)
    history_tab = ttk.Frame(notebook)
    slices_tab = ttk.Frame(notebook)
    score_tab = ttk.Frame(notebook)
    notebook.add(current_tab, text="Current nested 4D block")
    notebook.add(history_tab, text="Compact physical history")
    notebook.add(slices_tab, text="Measured Z/Y slices")
    notebook.add(score_tab, text="Score and four stages")

    current_layout = as_dict(visual.get("current_layout")) or current_block_heatmap_layout(
        list(visual.get("current_visits") or [])
    )
    history_layout = as_dict(visual.get("history_layout")) or history_overlay_layout(
        list(visual.get("draw_cells") or [])
    )
    draw_current_heatmap_matrix(current_tab, current_layout)
    draw_history_overlay(history_tab, history_layout)
    draw_slices(slices_tab, list(visual.get("visits") or []))
    draw_score_history(score_tab, list(visual.get("visits") or []))
    if final:
        notebook.select(history_tab)

    buttons = ttk.Frame(panel)
    buttons.grid(row=2, column=0, sticky="ew", pady=(8, 0))

    def choose(action: str) -> None:
        result["action"] = action
        root.destroy()

    if final:
        ttk.Button(buttons, text="Close final history", command=lambda: choose("close")).pack(side="right")
        root.protocol("WM_DELETE_WINDOW", lambda: choose("close"))
    else:
        label = str(recommendation.get("action") or "recommendation").replace("_", " ").title()
        ttk.Button(buttons, text=f"Approve: {label}", command=lambda: choose("approve")).pack(side="left", padx=4)
        ttk.Button(buttons, text="Finish at confirmed best", command=lambda: choose("finish")).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel and restore original", command=lambda: choose("cancel")).pack(side="right", padx=4)
        root.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
    root.mainloop()
    return result


def draw_current_heatmap_matrix(parent: Any, layout_value: Any) -> Any:
    import tkinter as tk
    from tkinter import ttk

    layout = as_dict(layout_value)
    panels = [as_dict(value) for value in list(layout.get("panels") or [])]
    z2_axis = [as_dict(value) for value in list(layout.get("z2_axis") or [])]
    y2_axis = [as_dict(value) for value in list(layout.get("y2_axis") or [])]
    canvas = tk.Canvas(
        parent, width=400, height=280, bg="#10141c", highlightthickness=0
    )
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    inspector = None
    inspector_text = None

    def show_details(detail: str) -> None:
        nonlocal inspector, inspector_text
        if inspector is None or not inspector.winfo_exists():
            inspector = tk.Toplevel(canvas)
            inspector.title("Current scan - measured cell details")
            inspector.transient(canvas.winfo_toplevel())
            inspector.geometry(
                f"{min(720, canvas.winfo_screenwidth() - 80)}x"
                f"{min(500, canvas.winfo_screenheight() - 120)}"
            )
            content = ttk.Frame(inspector, padding=10)
            content.pack(fill="both", expand=True)
            content.columnconfigure(0, weight=1)
            content.rowconfigure(1, weight=1)
            heading = ttk.Label(content, text="Exact coordinates and every measurement in this cell",
                                wraplength=640)
            heading.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
            content.bind("<Configure>", lambda event: heading.configure(
                wraplength=max(80, event.width - 20)))
            inspector_text = tk.Text(content, wrap="word", width=40, height=8,
                                     font=("TkDefaultFont", 10))
            inspector_text.grid(row=1, column=0, sticky="nsew")
            scrollbar = ttk.Scrollbar(content, orient="vertical", command=inspector_text.yview)
            scrollbar.grid(row=1, column=1, sticky="ns")
            inspector_text.configure(yscrollcommand=scrollbar.set)
            ttk.Button(content, text="Close details", command=inspector.destroy).grid(
                row=2, column=0, columnspan=2, sticky="e", pady=(8, 0))
        inspector_text.configure(state="normal")
        inspector_text.delete("1.0", "end")
        inspector_text.insert("1.0", detail)
        inspector_text.configure(state="disabled")
        inspector_text.yview_moveto(0)
        inspector.lift()

    def redraw(width: int = 1000, height: int = 680, *, clear: bool = False) -> None:
        if clear:
            canvas.delete("all")
        title_item = canvas.create_text(
            14,
            12,
            text="CURRENT NESTED 4D SCALAR FIELD",
            fill="#f3f6fb",
            anchor="nw",
            font=("TkDefaultFont", 10, "bold"),
            tags=("current_static",),
            width=max(40, width - 28),
        )
        intro_item = canvas.create_text(
            14,
            34,
            text=(
                "Outer panels: Ball 2 Z2/Y2. Inner cells: Ball 1 Z1/Y1. "
                "Color is normalized score; blanks are unmeasured."
            ),
            fill="#c6d0dd",
            anchor="nw",
            tags=("current_static",),
            width=max(40, width - 28),
        )
        hint_item = canvas.create_text(
            14,
            53,
            text=(
                "Nearest-step grid cells; click a cell for exact coordinates and all measurements."
            ),
            fill="#8f9bad",
            anchor="nw",
            tags=("current_static",),
            width=max(40, width - 28),
        )
        if not panels:
            canvas.create_text(width / 2, height / 2, text="No measured points", fill="#aaaaaa")
            return

        plot_left = min(110.0, width * 0.13)
        plot_top = min(135.0, height * 0.32)
        compact = height < 400
        if clear:
            if compact:
                canvas.itemconfigure(title_item, text="CURRENT SCAN - click a cell for all measurements")
                canvas.itemconfigure(intro_item, text="Nearest-step grid: Ball 2 Z2/Y2 panels; Ball 1 Z1/Y1 cells.")
                canvas.itemconfigure(hint_item, text="")
            canvas.coords(intro_item, 14, canvas.bbox(title_item)[3] + 4)
            canvas.coords(hint_item, 14, canvas.bbox(intro_item)[3] + 4)
            plot_top = max(100.0, canvas.bbox(hint_item)[3] + 53)
        plot_box = (plot_left, plot_top, max(plot_left + 1, width - 30.0),
                    max(plot_top + 1, height - (75.0 if compact else 120.0)))
        cell_half_span_um = float(layout.get("cell_half_span_um") or 0.0)
        x_values = [
            value
            for panel in panels
            for value in (
                float(panel["display_left_um"]),
                float(panel["display_right_um"]),
            )
        ] + [
            float(point["display_x_um"]) + direction * cell_half_span_um
            for panel in panels
            for point in list(panel.get("points") or [])
            for direction in (-1.0, 1.0)
        ]
        y_values = [
            value
            for panel in panels
            for value in (
                float(panel["display_bottom_um"]),
                float(panel["display_top_um"]),
            )
        ] + [
            float(point["display_y_um"]) + direction * cell_half_span_um
            for panel in panels
            for point in list(panel.get("points") or [])
            for direction in (-1.0, 1.0)
        ]
        transform, pixels_per_um = fitted_canvas_transform(
            min(x_values),
            max(x_values),
            min(y_values),
            max(y_values),
            plot_box,
            padding_factor=1.0,
        )
        plot_left, plot_top, plot_right, plot_bottom = plot_box
        canvas.create_rectangle(
            plot_left, plot_top, plot_right, plot_bottom, outline="#526070"
        )
        canvas.create_text(
            (plot_left + plot_right) / 2,
            plot_top - 53,
            text="Ball 2 Z2 offset (um)  ->",
            width=max(80, plot_right - plot_left),
            fill="#ef5350",
            font=("TkDefaultFont", 9, "bold"),
        )
        for value in z2_axis:
            x, _unused = transform(
                float(value["display_center_um"]), max(y_values)
            )
            canvas.create_text(
                x,
                plot_top - 4,
                text=f"{float(value['coordinate_um']):+.3f}",
                fill="#ef9a9a",
                anchor="sw",
                angle=90,
                font=("TkDefaultFont", 7),
            )
        for value in y2_axis:
            _unused, y = transform(
                min(x_values), float(value["display_center_um"])
            )
            canvas.create_text(
                plot_left - 5,
                y,
                text=f"{float(value['coordinate_um']):+.3f}",
                fill="#ce93d8",
                anchor="e",
                font=("TkDefaultFont", 7),
            )
        canvas.create_text(
            24,
            (plot_top + plot_bottom) / 2,
            text="Ball 2 Y2 offset (um)  ->",
            width=max(35, plot_bottom - plot_top),
            fill="#ab47bc",
            angle=90,
            font=("TkDefaultFont", 9, "bold"),
        )

        step_um = float(layout.get("step_um") or 0.0)
        low = float(layout.get("score_low") or 0.0)
        high = float(layout.get("score_high") or 0.0)
        hit_regions: list[tuple[tuple[float, float, float, float], str, str]] = []
        for panel in panels:
            left, top = transform(
                float(panel["display_left_um"]), float(panel["display_top_um"])
            )
            right, bottom = transform(
                float(panel["display_right_um"]), float(panel["display_bottom_um"])
            )
            canvas.create_rectangle(
                left,
                top,
                right,
                bottom,
                fill="#151c25",
                outline="",
                width=0,
            )
            outer_scale = float(layout.get("outer_scale") or 3.0)
            center_x_um = outer_scale * float(panel["center_z2_um"])
            center_y_um = outer_scale * float(panel["center_y2_um"])
            if right - left >= 62 and bottom - top >= 62:
                canvas.create_text(
                    (left + right) / 2,
                    bottom - 8,
                    text="Z1 ->",
                    fill="#ff8c42",
                    font=("TkDefaultFont", 7),
                )
                canvas.create_text(
                    left + 8,
                    (top + bottom) / 2,
                    text="Y1",
                    fill="#42a5f5",
                    angle=90,
                    font=("TkDefaultFont", 7),
                )
            for point_value in list(panel.get("points") or []):
                point = as_dict(point_value)
                x, y = transform(
                    float(point["display_x_um"]), float(point["display_y_um"])
                )
                size = (
                    float(layout.get("cell_half_span_um") or 0.0)
                    * pixels_per_um
                )
                color = heatmap_score_color(
                    float(point.get("score") or 0.0), low, high
                )
                canvas.create_rectangle(
                    x - size,
                    y - size,
                    x + size,
                    y + size,
                    fill=color,
                    outline=color,
                    width=0,
                )
                center_cell = bool(point.get("is_ball1_block_center_cell"))
                if center_cell:
                    draw_ball1_center_scaled_border(
                        canvas, x - size, y - size, x + size, y + size, point
                    )
                stack_count = int(point.get("stack_count") or 1)
                if stack_count > 1:
                    canvas.create_text(
                        x + size - 2,
                        y - size + 2,
                        text=str(stack_count),
                        fill="#ffffff",
                        anchor="ne",
                        font=("TkDefaultFont", 7, "bold"),
                    )
                hit_regions.append(
                    (
                        (x - size, y - size, x + size, y + size),
                        current_stack_detail(panel, point),
                        f"{stack_count} measurement{'s' if stack_count != 1 else ''}; "
                        f"score {float(point.get('score') or 0):.4g}. Click for details.",
                    )
                )
            inner_radius = max(1, round(float(layout["panel_half_span_um"]) / step_um - 0.5))
            for index in range(-inner_radius, inner_radius):
                fraction = index + 0.5
                x, _unused = transform(
                    center_x_um + fraction * step_um, center_y_um
                )
                canvas.create_line(x, top, x, bottom, fill="#34404e")
                _unused, y = transform(
                    center_x_um, center_y_um + fraction * step_um
                )
                canvas.create_line(left, y, right, y, fill="#34404e")
            canvas.create_rectangle(
                left,
                top,
                right,
                bottom,
                outline="#8795a8",
                width=2,
            )

        if compact:
            canvas.create_text(
                14, height - 65, anchor="nw", width=max(40, width - 28),
                text=(f"Normalized score {low:.4g} to {high:.4g}. "
                      "B1 border faces origin; stronger contrast means farther."),
                fill="#c6d0dd", font=("TkDefaultFont", 8),
            )
            for index, channels in enumerate(HEATMAP_SCORE_COLORS):
                color = "#" + "".join(f"{channel:02x}" for channel in channels)
                canvas.create_rectangle(14 + index * 17, height - 23,
                                        31 + index * 17, height - 15,
                                        fill=color, outline=color)
        else:
            draw_score_legend(canvas, 14.0, height - 108.0, low, high, title="NORMALIZED SCORE")
            canvas.create_text(
                190, height - 104, anchor="nw", width=max(40, width - 204),
                text="B1 center: the thick border faces the origin; stronger contrast means farther from it.",
                fill="#c6d0dd", font=("TkDefaultFont", 8),
            )

        hover_text = "Click a measured cell for all coordinates and measurements."
        hover = canvas.create_text(
            14,
            height - 35,
            text="" if compact else hover_text,
            fill="#c6d0dd",
            anchor="nw",
            width=max(40, width - 28),
            font=("TkDefaultFont", 8),
            tags=("current_hover",),
        )

        def on_motion(event: Any) -> None:
            text = hover_text
            for (x1, y1, x2, y2), _detail, summary in reversed(hit_regions):
                if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                    text = summary
                    break
            canvas.itemconfigure(hover, text=text)

        def on_click(event: Any) -> None:
            for (x1, y1, x2, y2), detail, _summary in reversed(hit_regions):
                if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                    show_details(detail)
                    break

        canvas.bind("<Motion>", on_motion)
        canvas.bind("<Button-1>", on_click)

    redraw()
    canvas.bind("<Configure>", lambda event: redraw(event.width, event.height, clear=True))
    return canvas


def history_canvas_geometry(layout_value: Any, width: float = 1000.0, height: float = 680.0) -> JsonDict:
    """Fit physical history into the available canvas, with room for its axes."""
    layout = as_dict(layout_value)
    x_low, x_high = float(layout['x_low_um']), float(layout['x_high_um'])
    y_low, y_high = float(layout['y_low_um']), float(layout['y_high_um'])
    plot_box = (62.0, 88.0, max(82.0, width - 16.0), max(108.0, height - 36.0))
    left, top, right, bottom = plot_box
    pixels_per_um = min(
        max(1.0, right - left - 24.0) / max(x_high - x_low, 0.2),
        max(1.0, bottom - top - 24.0) / max(y_high - y_low, 0.2),
    )
    return {'pixels_per_um': pixels_per_um, 'content_width': width, 'content_height': height,
            'plot_box': plot_box, 'center_x_um': (x_low + x_high) / 2.0,
            'center_y_um': (y_low + y_high) / 2.0}


def draw_history_overlay(parent: Any, layout_value: Any) -> None:
    """An actual-size viewport: fit all data, zoom at the pointer and pan freely."""
    import tkinter as tk
    from tkinter import ttk

    layout = as_dict(layout_value)
    panels = [as_dict(value) for value in list(layout.get('panels') or [])]
    accepted_trace = [as_dict(value) for value in list(layout.get('accepted_trace') or [])]
    toolbar = ttk.Frame(parent)
    toolbar.pack(fill='x', padx=5, pady=(4, 0))
    canvas = tk.Canvas(parent, width=640, height=420, bg='#10141c', highlightthickness=0, cursor='fleur')
    canvas.pack(fill='both', expand=True, padx=2, pady=2)
    ttk.Label(toolbar, text='History:').pack(side='left')
    zoom_status = ttk.Label(toolbar, text='Fit', width=8)
    hint = ttk.Label(parent, text='Wheel: zoom at pointer  |  drag: pan  |  click: inspect; repeat to cycle')
    hint.pack(fill='x', padx=5, pady=(0, 2), before=canvas)
    hint.bind('<Configure>', lambda event: hint.configure(wraplength=max(100, event.width - 10)))
    if not panels:
        def empty(event: Any) -> None:
            canvas.delete('all')
            canvas.create_text(event.width / 2, event.height / 2, text='No measured history', fill='#aaaaaa')
        canvas.bind('<Configure>', empty)
        return

    low, high = float(layout.get('score_low') or 0), float(layout.get('score_high') or 0)
    geometry = history_canvas_geometry(layout)
    view = {'width': 1000.0, 'height': 680.0, 'zoom': 1.0,
            'center_x_um': geometry['center_x_um'], 'center_y_um': geometry['center_y_um'], 'fitted': True}
    hit_regions: list[JsonDict] = []
    pinned: JsonDict = {'signature': (), 'index': 0}
    pan = {'active': False, 'x': 0.0, 'y': 0.0, 'travel': 0.0}
    plot_left, plot_top, plot_right, plot_bottom = geometry['plot_box']
    pixels_per_um = float(geometry['pixels_per_um'])
    hover = None

    def transform(x_um: float, y_um: float) -> tuple[float, float]:
        return ((plot_left + plot_right) / 2 + (x_um - view['center_x_um']) * pixels_per_um,
                (plot_top + plot_bottom) / 2 - (y_um - view['center_y_um']) * pixels_per_um)

    def inverse(x: float, y: float) -> tuple[float, float]:
        return (view['center_x_um'] + (x - (plot_left + plot_right) / 2) / pixels_per_um,
                view['center_y_um'] - (y - (plot_top + plot_bottom) / 2) / pixels_per_um)

    def inside(x: float, y: float) -> bool:
        return plot_left <= x <= plot_right and plot_top <= y <= plot_bottom

    def clear_history_popup() -> None:
        canvas.delete('history_popup')

    def hit_regions_at(x: float, y: float) -> list[JsonDict]:
        if not inside(x, y):
            return []
        return [r for r in reversed(hit_regions)
                if r['bounds'][0] <= x <= r['bounds'][2] and r['bounds'][1] <= y <= r['bounds'][3]]

    def redraw() -> None:
        nonlocal pixels_per_um, plot_left, plot_top, plot_right, plot_bottom, hover
        canvas.delete('all')
        hit_regions.clear()
        geometry = history_canvas_geometry(layout, view['width'], view['height'])
        plot_left, plot_top, plot_right, plot_bottom = geometry['plot_box']
        pixels_per_um = geometry['pixels_per_um'] * view['zoom']
        # Draw complete panel groups from back to front.  Coarse/old panels are
        # painted first; fine/new panels and their outlines remain on top.
        for panel in sorted(panels, key=history_panel_layer_key):
            coarse_panel = (
                float(panel.get("coarsest_step_um") or 0.0)
                >= OPTIMIZER_INITIAL_STEP_UM - 1e-12
            )
            for point in sorted(
                [as_dict(value) for value in list(panel.get("points") or [])],
                key=lambda value: int(value.get("sequence") or 0),
            ):
                x, y = transform(
                    float(point["display_x_um"]), float(point["display_y_um"])
                )
                if bool(point.get("outlier")):
                    edge_x, edge_y = transform(
                        float(point["edge_x_um"]), float(point["edge_y_um"])
                    )
                    canvas.create_line(
                        edge_x,
                        edge_y,
                        x,
                        y,
                        fill="#a9b6c7",
                        width=1,
                        dash=(2, 3),
                        tags=("history_zoom", "history_geometry"),
                    )
                size = float(point.get("marker_half_um") or 0.0) * pixels_per_um
                color = heatmap_score_color(float(point.get("score") or 0.0), low, high)
                canvas.create_rectangle(
                    x - size,
                    y - size,
                    x + size,
                    y + size,
                    fill=color,
                    outline=color,
                    width=0,
                    tags=("history_zoom", "history_geometry"),
                )
                center_cell = bool(point.get("is_ball1_block_center_cell"))
                if center_cell:
                    draw_ball1_center_scaled_border(
                        canvas,
                        x - size,
                        y - size,
                        x + size,
                        y + size,
                        point,
                        tags=("history_zoom", "history_geometry"),
                    )
                stack_count = int(point.get("stack_count") or 1)
                if stack_count > 1:
                    canvas.create_text(
                        x + size - 2,
                        y - size + 2,
                        text=str(stack_count),
                        fill="#ffffff",
                        anchor="ne",
                        font=("TkDefaultFont", 7, "bold"),
                        tags=("history_zoom", "history_geometry"),
                    )
                detail = history_stack_detail(panel, point)
                hit_regions.append(
                    {
                        "bounds": (x - size, y - size, x + size, y + size),
                        "detail": detail,
                        "panel": panel,
                        "point": point,
                    }
                )

            left, top = transform(
                float(panel["display_left_um"]), float(panel["display_top_um"])
            )
            right, bottom = transform(
                float(panel["display_right_um"]), float(panel["display_bottom_um"])
            )
            canvas.create_rectangle(
                left,
                top,
                right,
                bottom,
                fill="",
                outline="#3f4a58" if coarse_panel else "#29313b",
                width=1,
                dash=() if coarse_panel else (2, 5),
                tags=("history_zoom", "history_geometry", "history_panel"),
            )

        # Draw only the accepted optimiser centres, after every panel group, so the
        # concise route to the confirmed pose stays legible above measured cells.
        trace_points = [
            transform(float(node["display_x_um"]), float(node["display_y_um"]))
            for node in accepted_trace
        ]
        for (start_x, start_y), (end_x, end_y) in zip(
            trace_points, trace_points[1:]
        ):
            canvas.create_line(
                start_x,
                start_y,
                end_x,
                end_y,
                fill="#ff8a65",
                width=3,
                arrow=tk.LAST,
                arrowshape=(10, 12, 4),
                tags=("history_zoom", "history_trace"),
            )
        for (x, y), node in zip(trace_points, accepted_trace):
            radius = 4.0
            canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill="#ff8a65",
                outline="#10141c",
                width=1,
                tags=("history_zoom", "history_trace"),
            )
            if bool(node.get("is_final")):
                ring_radius = 8.0
                canvas.create_oval(
                    x - ring_radius,
                    y - ring_radius,
                    x + ring_radius,
                    y + ring_radius,
                    fill="",
                    outline="#ffffff",
                    width=2,
                    tags=("history_zoom", "history_trace"),
                )

        # The clipping border follows the visible canvas; it is never a data-sized cage.
        for mask in ((0, 0, view['width'], plot_top - 1),
                     (0, plot_bottom + 1, view['width'], view['height']),
                     (0, plot_top, plot_left - 1, plot_bottom),
                     (plot_right + 1, plot_top, view['width'], plot_bottom)):
            canvas.create_rectangle(*mask, fill='#10141c', outline='', tags=('history_viewport_mask',))
        canvas.create_rectangle(plot_left, plot_top, plot_right, plot_bottom,
                                outline='#526070', tags=('history_static', 'history_viewport'))
        # Keep legends inside the visible canvas, including the narrower countdown pane.
        legend_width = max(90.0, min(250.0, view['width'] * .38))
        legend_left = view['width'] - legend_width - 12
        canvas.create_text(12, 8, text='B1 centers: thick edge points toward start;\nstronger border = farther from start',
                           anchor='nw', width=max(80.0, legend_left - 24), fill='#c6d0dd', font=('TkDefaultFont', 8))
        canvas.create_text(legend_left, 8, text='NORMALIZED SCORE (P10-P90)', anchor='nw',
                           width=legend_width, fill='#f3f6fb', font=('TkDefaultFont', 8, 'bold'))
        bar_width = legend_width / len(HEATMAP_SCORE_COLORS)
        for index, channels in enumerate(HEATMAP_SCORE_COLORS):
            color = '#' + ''.join(f'{c:02x}' for c in channels)
            canvas.create_rectangle(legend_left + index * bar_width, 34,
                                    legend_left + (index + 1) * bar_width, 46, fill=color, outline=color)
        canvas.create_text(legend_left, 48, text=f'{low:.4g}', anchor='nw', fill='#aeb9c9', font=('TkDefaultFont', 8))
        canvas.create_text(view['width'] - 12, 48, text=f'{high:.4g}', anchor='ne', fill='#aeb9c9', font=('TkDefaultFont', 8))
        canvas.create_text((plot_left + plot_right) / 2, 67, text='Ball 2 Z2 (um)', fill='#ef9a9a',
                           font=('TkDefaultFont', 9, 'bold'), tags=('history_static',))
        canvas.create_text(12, (plot_top + plot_bottom) / 2, text='Ball 2 Y2 (um)', angle=90,
                           fill='#ce93d8', font=('TkDefaultFont', 9, 'bold'), tags=('history_static',))
        desired = 65.0 / (pixels_per_um * HISTORY_OUTER_SCALE)
        decade = 10 ** math.floor(math.log10(desired))
        tick_step = next(value * decade for value in (1, 2, 5, 10) if value * decade >= desired)
        left_world, top_world = inverse(plot_left, plot_top)
        right_world, bottom_world = inverse(plot_right, plot_bottom)
        def ticks(lower: float, upper: float):
            return [index * tick_step for index in range(math.ceil(lower / tick_step), math.floor(upper / tick_step) + 1)]
        for value in ticks(left_world / HISTORY_OUTER_SCALE, right_world / HISTORY_OUTER_SCALE):
            x, _ = transform(value * HISTORY_OUTER_SCALE, 0)
            canvas.create_text(x, plot_top - 4, text=f'{value:+g}', anchor='s', fill='#ef9a9a',
                               font=('TkDefaultFont', 8), tags=('history_axis_tick',))
        for value in ticks(bottom_world / HISTORY_OUTER_SCALE, top_world / HISTORY_OUTER_SCALE):
            _, y = transform(0, value * HISTORY_OUTER_SCALE)
            canvas.create_text(plot_left - 5, y, text=f'{value:+g}', anchor='e', fill='#ce93d8',
                               font=('TkDefaultFont', 8), tags=('history_axis_tick',))
        hover = canvas.create_text(plot_left, view['height'] - 8, text='', anchor='sw',
                                   width=max(80, plot_right - plot_left), fill='#f3f6fb',
                                   font=('TkDefaultFont', 8), tags=('history_static',))
        zoom_status.configure(text='Fit' if view['fitted'] else f"{view['zoom']:.0%}")

    def render_square_popup(region: JsonDict, x: float, y: float) -> None:
        clear_history_popup()
        point = as_dict(region['point'])
        width, height = min(330.0, view['width'] - 16), 106.0
        left = max(8.0, min(x + 14, view['width'] - width - 8))
        top = max(8.0, min(y + 16, view['height'] - height - 8))
        if top < y < top + height:
            top = max(8.0, y - height - 16)
        canvas.create_rectangle(left, top, left + width, top + height, fill='#151a22',
                                outline='#90a4ae', tags=('history_popup',))
        canvas.create_text(left + 10, top + 9, text=f"NORMALIZED SCORE  {float(point.get('score') or 0):.5g}",
                           anchor='nw', fill='#ffd740', font=('TkFixedFont', 10, 'bold'), tags=('history_popup',))
        canvas.create_text(left + 10, top + 32,
                           text=('Offsets from optimizer start (um)\n'
                                 f"Z1 {float(point.get('z1_um') or 0):+.4f}   Y1 {float(point.get('y1_um') or 0):+.4f}\n"
                                 f"Z2 {float(point.get('z2_um') or 0):+.4f}   Y2 {float(point.get('y2_um') or 0):+.4f}\n"
                                 'Click again to cycle overlapping measurements'),
                           anchor='nw', fill='#d7f3ff', width=width - 20,
                           font=('TkFixedFont', 9), tags=('history_popup',))

    def on_motion(event: Any) -> None:
        matches = hit_regions_at(float(event.x), float(event.y))
        count = int(as_dict(matches[0]['point']).get('stack_count') or 1) if matches else 0
        canvas.itemconfigure(hover, text=f'Click to inspect | {count} measured value(s)' if matches else '')

    def pan_start(event: Any) -> None:
        pan.update(active=True, x=float(event.x), y=float(event.y), travel=0.0)
        canvas.focus_set()

    def pan_move(event: Any) -> None:
        if not pan['active']:
            return
        dx, dy = float(event.x) - pan['x'], float(event.y) - pan['y']
        pan.update(x=float(event.x), y=float(event.y), travel=pan['travel'] + math.hypot(dx, dy))
        view['center_x_um'] -= dx / pixels_per_um
        view['center_y_um'] += dy / pixels_per_um
        view['fitted'] = False
        pinned.update(signature=(), index=0)
        redraw()

    def pan_stop(event: Any) -> None:
        active = pan['active']
        pan['active'] = False
        if not active or pan['travel'] > 4.0:
            return
        matches = hit_regions_at(float(event.x), float(event.y))
        if not matches:
            clear_history_popup()
            pinned.update(signature=(), index=0)
            return
        signature = tuple(r['detail'] for r in matches)
        index = (int(pinned['index']) + 1) % len(matches) if signature == pinned['signature'] else 0
        pinned.update(signature=signature, index=index)
        render_square_popup(matches[index], float(event.x), float(event.y))

    def apply_zoom(multiplier: float, focus: tuple[float, float] | None = None) -> None:
        focus_x, focus_y = focus or ((plot_left + plot_right) / 2, (plot_top + plot_bottom) / 2)
        world_x, world_y = inverse(focus_x, focus_y)
        requested = min(64.0, max(.1, view['zoom'] * multiplier))
        new_scale = pixels_per_um * requested / view['zoom']
        view.update(zoom=requested, fitted=False,
                    center_x_um=world_x - (focus_x - (plot_left + plot_right) / 2) / new_scale,
                    center_y_um=world_y + (focus_y - (plot_top + plot_bottom) / 2) / new_scale)
        pinned.update(signature=(), index=0)
        redraw()

    def reset_zoom(event: Any = None) -> None:
        geometry = history_canvas_geometry(layout, view['width'], view['height'])
        view.update(zoom=1.0, fitted=True, center_x_um=geometry['center_x_um'], center_y_um=geometry['center_y_um'])
        pinned.update(signature=(), index=0)
        redraw()

    def zoom_wheel(event: Any) -> str:
        delta = float(getattr(event, 'delta', 0))
        if delta:
            apply_zoom(1.2 ** (delta / 120.0), (float(event.x), float(event.y)))
        return 'break'

    def resize(event: Any) -> None:
        view.update(width=float(event.width), height=float(event.height))
        redraw()

    canvas.bind('<Configure>', resize)
    canvas.bind('<Motion>', on_motion)
    canvas.bind('<ButtonPress-1>', pan_start)
    canvas.bind('<B1-Motion>', pan_move)
    canvas.bind('<ButtonRelease-1>', pan_stop)
    canvas.bind('<MouseWheel>', zoom_wheel)
    canvas.bind('<Home>', reset_zoom)
    canvas.bind('<Escape>', lambda _event: clear_history_popup())
    ttk.Button(toolbar, text='-', width=3, command=lambda: apply_zoom(1 / 1.2)).pack(side='left', padx=(6, 2))
    ttk.Button(toolbar, text='Fit', width=5, command=reset_zoom).pack(side='left', padx=2)
    ttk.Button(toolbar, text='+', width=3, command=lambda: apply_zoom(1.2)).pack(side='left', padx=2)
    zoom_status.pack(side='left', padx=(6, 0))
    redraw()


def fitted_canvas_transform(
    x_low: float,
    x_high: float,
    y_low: float,
    y_high: float,
    plot_box: tuple[float, float, float, float],
    *,
    padding_factor: float = 1.08,
) -> tuple[Any, float]:
    """Fit measured data to a canvas while preserving projected aspect ratio."""

    plot_left, plot_top, plot_right, plot_bottom = plot_box
    x_center = 0.5 * (x_low + x_high)
    y_center = 0.5 * (y_low + y_high)
    x_span = max(x_high - x_low, 0.2)
    y_span = max(y_high - y_low, 0.2)
    if padding_factor < 1.0:
        raise ValueError("canvas padding factor cannot be less than one")
    pixels_per_um = min(
        (plot_right - plot_left) / (padding_factor * x_span),
        (plot_bottom - plot_top) / (padding_factor * y_span),
    )
    canvas_center_x = 0.5 * (plot_left + plot_right)
    canvas_center_y = 0.5 * (plot_top + plot_bottom)

    def transform(x_um: float, y_um: float) -> tuple[float, float]:
        return (
            canvas_center_x + (float(x_um) - x_center) * pixels_per_um,
            canvas_center_y - (float(y_um) - y_center) * pixels_per_um,
        )

    return transform, pixels_per_um


def draw_score_legend(
    canvas: Any,
    left: float,
    top: float,
    low: float,
    high: float,
    *,
    title: str = "EXPOSURE-NORMALIZED SCORE",
) -> None:
    canvas.create_text(
        left,
        top,
        text=title,
        fill="#f3f6fb",
        anchor="nw",
        font=("TkDefaultFont", 8, "bold"),
    )
    bar_top = top + 20.0
    bar_bottom = bar_top + 22.0
    width = 17.0
    for index, color_value in enumerate(HEATMAP_SCORE_COLORS):
        color = "#" + "".join(f"{channel:02x}" for channel in color_value)
        canvas.create_rectangle(
            left + index * width,
            bar_top,
            left + (index + 1) * width,
            bar_bottom,
            fill=color,
            outline=color,
        )
    canvas.create_text(
        left,
        bar_bottom + 5,
        text=f"low {low:.5g}",
        fill="#aeb9c9",
        anchor="nw",
    )
    canvas.create_text(
        left + len(HEATMAP_SCORE_COLORS) * width,
        bar_bottom + 5,
        text=f"high {high:.5g}",
        fill="#aeb9c9",
        anchor="ne",
    )


def draw_ball1_center_cell_legend(
    canvas: Any,
    left: float,
    top: float,
    *,
    tags: tuple[str, ...] = (),
) -> None:
    """Explain the directional scaled border identifying a scan block's origin."""

    size = 16.0
    legend_point = {
        "ball1_center_distance_from_optical_start_um": math.sqrt(2.0),
        "ball1_center_offsets_from_optical_start": [
            {"block_serial": 0, "z1_um": 1.0, "y1_um": -1.0}
        ]
    }
    canvas.create_rectangle(
        left,
        top,
        left + size,
        top + size,
        fill="",
        outline="#394554",
        width=0,
        tags=tags,
    )
    draw_ball1_center_scaled_border(
        canvas,
        left,
        top,
        left + size,
        top + size,
        legend_point,
        tags=tags,
    )
    canvas.create_text(
        left + size + 8.0,
        top + size / 2.0,
        text="B1 center: thick border side faces origin; more contrast = farther",
        fill="#f3f6fb",
        anchor="w",
        font=("TkDefaultFont", 8, "bold"),
        tags=tags,
    )


def ball1_origin_canvas_direction(point: JsonDict) -> tuple[float, float] | None:
    offsets = [
        as_dict(value)
        for value in list(point.get("ball1_center_offsets_from_optical_start") or [])
    ]
    if not offsets:
        return None
    latest = offsets[-1]
    center_z1_um = float(latest.get("z1_um") or 0.0)
    center_y1_um = float(latest.get("y1_um") or 0.0)
    magnitude = math.hypot(center_z1_um, center_y1_um)
    if magnitude <= 1e-12:
        return None
    # Canvas Y grows downward. From the displaced centre, the original Ball-1
    # position therefore lies at canvas vector (-DZ1, +DY1).
    return (-center_z1_um / magnitude, center_y1_um / magnitude)


def ball1_center_border_width(point: JsonDict) -> float:
    distance_value = point.get("ball1_center_distance_from_optical_start_um")
    if distance_value is None:
        offsets = [
            as_dict(value)
            for value in list(
                point.get("ball1_center_offsets_from_optical_start") or []
            )
        ]
        latest = offsets[-1] if offsets else {}
        distance_value = math.hypot(
            float(latest.get("z1_um") or 0.0),
            float(latest.get("y1_um") or 0.0),
        )
    distance_um = float(distance_value)
    return min(
        BALL1_CENTER_CELL_BORDER_MAX_WIDTH_PX,
        BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX
        + BALL1_CENTER_CELL_BORDER_PX_PER_UM * max(0.0, distance_um),
    )


def draw_ball1_center_scaled_border(
    canvas: Any,
    left: float,
    top: float,
    right: float,
    bottom: float,
    point: JsonDict,
    *,
    tags: tuple[str, ...] = (),
) -> None:
    """Draw only a magenta border, direction- and distance-scaled to origin."""

    direction = ball1_origin_canvas_direction(point)
    maximum_width = ball1_center_border_width(point)
    if direction is None:
        canvas.create_rectangle(
            left,
            top,
            right,
            bottom,
            fill="",
            outline=BALL1_CENTER_CELL_BORDER_COLOR,
            width=maximum_width,
            tags=tags,
        )
        return

    segment_count = 10
    perimeter: list[tuple[float, float]] = []
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((left + (right - left) * fraction, top))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((right, top + (bottom - top) * fraction))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((right - (right - left) * fraction, bottom))
    for index in range(segment_count):
        fraction = index / segment_count
        perimeter.append((left, bottom - (bottom - top) * fraction))
    perimeter.append(perimeter[0])

    center_x = (left + right) / 2.0
    center_y = (top + bottom) / 2.0
    half_width = max((right - left) / 2.0, 1e-12)
    half_height = max((bottom - top) / 2.0, 1e-12)
    for start, end in zip(perimeter, perimeter[1:]):
        middle_x = ((start[0] + end[0]) / 2.0 - center_x) / half_width
        middle_y = ((start[1] + end[1]) / 2.0 - center_y) / half_height
        radius = max(math.hypot(middle_x, middle_y), 1e-12)
        alignment = (
            middle_x * direction[0] + middle_y * direction[1]
        ) / radius
        toward_origin = 0.5 * (alignment + 1.0)
        width = BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX + toward_origin * (
            maximum_width - BALL1_CENTER_CELL_BORDER_MIN_WIDTH_PX
        )
        canvas.create_line(
            *start,
            *end,
            fill=BALL1_CENTER_CELL_BORDER_COLOR,
            width=width,
            tags=tags,
        )


def format_coordinate_range(low_value: Any, high_value: Any) -> str:
    low = float(low_value or 0.0)
    high = float(high_value or 0.0)
    if abs(high - low) <= 1e-12:
        return f"{low:+.3f}"
    return f"{low:+.3f}..{high:+.3f}"


def visualization_visit_detail(visit: JsonDict) -> str:
    exposure_min = visit.get("camera_exposure_min")
    exposure_max = visit.get("camera_exposure_max")
    factor_min = visit.get("exposure_normalization_factor_min")
    factor_max = visit.get("exposure_normalization_factor_max")
    exposure_detail = ""
    if exposure_min is not None and exposure_max is not None:
        exposure_text = (
            f"{float(exposure_min):.6g}"
            if abs(float(exposure_max) - float(exposure_min)) <= 1e-12
            else f"{float(exposure_min):.6g}..{float(exposure_max):.6g}"
        )
        factor_text = ""
        if factor_min is not None and factor_max is not None:
            factor_text = (
                f" | raw-signal normalization x{float(factor_min):.4g}"
                if abs(float(factor_max) - float(factor_min)) <= 1e-12
                else (
                    " | raw-signal normalization "
                    f"x{float(factor_min):.4g}..x{float(factor_max):.4g}"
                )
            )
        exposure_detail = f" | exposure {exposure_text}{factor_text}"
    return (
        f"#{int(visit.get('sequence') or 0)} block "
        f"{int(visit.get('block_serial') or 0)} at "
        f"{float(visit.get('step_um') or 0):g} um | {visit.get('role')} | "
        f"exposure-normalized score {float(visit.get('score') or 0):.6g}"
        f"{exposure_detail}\n"
        f"Measured from optical start: Z1 {float(visit.get('z1_um') or 0):+.3f}, "
        f"Y1 {float(visit.get('y1_um') or 0):+.3f}, "
        f"Z2 {float(visit.get('z2_um') or 0):+.3f}, "
        f"Y2 {float(visit.get('y2_um') or 0):+.3f} um"
    )


def ball1_center_offset_detail(point: JsonDict) -> str:
    offsets = [
        as_dict(value)
        for value in list(point.get("ball1_center_offsets_from_optical_start") or [])
    ]
    if not offsets:
        return ""
    details = ["Ball 1 scan center offset(s) from original optical start:"]
    details.extend(
        f"block {int(value.get('block_serial') or 0)}: ΔZ1 "
        f"{float(value.get('z1_um') or 0):+.3f} um, ΔY1 "
        f"{float(value.get('y1_um') or 0):+.3f} um"
        for value in offsets
    )
    return "\n".join(details)


def current_stack_detail(panel: JsonDict, point: JsonDict) -> str:
    stack = [as_dict(value) for value in list(point.get("stack") or [])]
    center_note = ""
    if bool(point.get("is_ball1_block_center_cell")):
        serials = ", ".join(
            str(value) for value in list(point.get("ball1_center_block_serials") or [])
        )
        center_note = f" BALL 1 BLOCK-CENTER CELL (block {serials});"
    header = (
        f"Ball 2 Z2 {format_coordinate_range(panel.get('z2_low_um'), panel.get('z2_high_um'))} um, "
        f"Y2 {format_coordinate_range(panel.get('y2_low_um'), panel.get('y2_high_um'))} um; "
        f"Ball 1 display cell Z1 {float(point.get('panel_z1_um') or 0):+.3f}, Y1 "
        f"{float(point.get('panel_y1_um') or 0):+.3f} um; exact requested Z1 "
        f"{format_coordinate_range(point.get('z1_low_um'), point.get('z1_high_um'))}, Y1 "
        f"{format_coordinate_range(point.get('y1_low_um'), point.get('y1_high_um'))} um;"
        f"{center_note} "
        f"{len(stack)} measured value{'s' if len(stack) != 1 else ''}."
    )
    details = [
        visualization_visit_detail(value).replace("\n", " | ") for value in stack
    ]
    center_detail = ball1_center_offset_detail(point)
    return "\n".join([header, *([center_detail] if center_detail else []), *details])


def history_stack_detail(panel: JsonDict, point: JsonDict) -> str:
    stack = [as_dict(value) for value in list(point.get("stack") or [])]
    center_note = ""
    if bool(point.get("is_ball1_block_center_cell")):
        serials = ", ".join(
            str(value) for value in list(point.get("ball1_center_block_serials") or [])
        )
        center_note = f" BALL 1 BLOCK-CENTER CELL (block {serials});"
    header = (
        f"Commanded Ball 2 slot Z2 {float(panel.get('target_z2_um') or 0):+.3f}, Y2 "
        f"{float(panel.get('target_y2_um') or 0):+.3f} um; commanded Ball 1 slot Z1 "
        f"{float(point.get('panel_z1_um') or 0):+.3f}, Y1 "
        f"{float(point.get('panel_y1_um') or 0):+.3f} um from block center;"
        f"{center_note} "
        f"{len(stack)} measured "
        f"value{'s' if len(stack) != 1 else ''}."
    )
    details = [
        visualization_visit_detail(value).replace("\n", " | ") for value in stack
    ]
    center_detail = ball1_center_offset_detail(point)
    return "\n".join([header, *([center_detail] if center_detail else []), *details])


def _draw_projected_map_legacy(parent: Any, values: list[Any], title: str) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    canvas = tk.Canvas(parent, width=1000, height=680, bg="#10141c", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    canvas.create_text(14, 12, text=title, fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 10, "bold"))
    canvas.create_text(
        14,
        34,
        text=(
            "4D scalar field: matrix columns/rows are Ball 2 (Z2/Y2); position inside "
            "each heatmap is Ball 1 (Z1/Y1); color is exposure-normalized grating score."
        ),
        fill="#c6d0dd",
        anchor="nw",
    )
    canvas.create_text(
        14,
        53,
        text=(
            "Rough overlay uses x = 3*Z2 + Z1 and y = 3*Y2 + Y1. "
            "Fine-step blocks overlay coarse blocks; blank space is unmeasured."
        ),
        fill="#8f9bad",
        anchor="nw",
    )
    if not visits:
        canvas.create_text(500, 340, text="No measured points", fill="#aaaaaa")
        return
    xs = [float(value.get("projected_x_um") or 0.0) for value in visits]
    ys = [float(value.get("projected_y_um") or 0.0) for value in visits]
    scores = [float(value.get("score") or 0.0) for value in visits]
    z1s = [float(value.get("z1_um") or 0.0) for value in visits]
    y1s = [float(value.get("y1_um") or 0.0) for value in visits]
    z2s = [float(value.get("z2_um") or 0.0) for value in visits]
    y2s = [float(value.get("y2_um") or 0.0) for value in visits]
    span_x = max(max(xs) - min(xs), 0.2)
    span_y = max(max(ys) - min(ys), 0.2)
    low, high = min(scores), max(scores)
    plot_left, plot_top, plot_right, plot_bottom = 105.0, 120.0, 825.0, 555.0
    canvas.create_rectangle(
        plot_left,
        plot_top,
        plot_right,
        plot_bottom,
        outline="#526070",
        width=1,
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        83,
        text=(
            "MATRIX COLUMNS  →  Ball 2 Z2 offset (um)  "
            f"[{min(z2s):+.3f}, {max(z2s):+.3f}]"
        ),
        fill="#ef5350",
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        24,
        (plot_top + plot_bottom) / 2,
        text=(
            "MATRIX ROWS  →  Ball 2 Y2 offset (um)  "
            f"[{min(y2s):+.3f}, {max(y2s):+.3f}]"
        ),
        fill="#ab47bc",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        (plot_left + plot_right) / 2,
        582,
        text=(
            "WITHIN EACH HEATMAP  →  Ball 1 Z1 offset (um)  "
            f"[{min(z1s):+.3f}, {max(z1s):+.3f}]"
        ),
        fill="#ff8c42",
        font=("TkDefaultFont", 9, "bold"),
    )
    canvas.create_text(
        852,
        (plot_top + plot_bottom) / 2,
        text=(
            "WITHIN EACH HEATMAP  →  Ball 1 Y1 offset (um)  "
            f"[{min(y1s):+.3f}, {max(y1s):+.3f}]"
        ),
        fill="#42a5f5",
        angle=90,
        font=("TkDefaultFont", 9, "bold"),
    )
    legend_left, legend_right = 880.0, 970.0
    legend_top, legend_bottom = 120.0, 145.0
    legend_width = (legend_right - legend_left) / len(HEATMAP_SCORE_COLORS)
    for index, color_value in enumerate(HEATMAP_SCORE_COLORS):
        color = "#" + "".join(f"{channel:02x}" for channel in color_value)
        canvas.create_rectangle(
            legend_left + index * legend_width,
            legend_top,
            legend_left + (index + 1) * legend_width,
            legend_bottom,
            fill=color,
            outline=color,
        )
    canvas.create_text(legend_left, 103, text="EXPOSURE-NORMALIZED SCORE", fill="#f3f6fb", anchor="nw", font=("TkDefaultFont", 8, "bold"))
    canvas.create_text(legend_left, 151, text=f"low {low:.4g}", fill="#aeb9c9", anchor="nw")
    canvas.create_text(legend_right, 151, text=f"high {high:.4g}", fill="#aeb9c9", anchor="ne")
    hit_regions: list[tuple[tuple[float, float, float, float], str]] = []
    for draw_index, visit in enumerate(visits, start=1):
        x = plot_left + (plot_right - plot_left) * (float(visit.get("projected_x_um") or 0.0) - min(xs)) / span_x
        y = plot_bottom - (plot_bottom - plot_top) * (float(visit.get("projected_y_um") or 0.0) - min(ys)) / span_y
        step = max(0.1, float(visit.get("step_um") or 0.1))
        size = max(4.0, min(22.0, 5.0 + 5.0 * math.log2(step / 0.1 + 1.0)))
        color = heatmap_score_color(float(visit.get("score") or 0.0), low, high)
        canvas.create_rectangle(x - size, y - size, x + size, y + size, fill=color, outline="#111111", width=1)
        detail = visualization_visit_detail(visit)
        hit_regions.append(((x - size, y - size, x + size, y + size), detail))
    hover = canvas.create_text(
        14,
        615,
        text="Hover a measured point for exact positions, exposure, normalization, and score.",
        fill="#c6d0dd",
        anchor="nw",
        width=960,
    )

    def on_motion(event: Any) -> None:
        text = "Hover a measured point for exact positions, exposure, normalization, and score."
        for (x1, y1, x2, y2), detail in reversed(hit_regions):
            if x1 <= event.x <= x2 and y1 <= event.y <= y2:
                text = detail
                break
        canvas.itemconfigure(hover, text=text)

    canvas.bind("<Motion>", on_motion)


def draw_slices(parent: Any, values: list[Any]) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    scores = [float(value.get("score") or 0.0) for value in visits]

    def draw_ball(canvas: Any, ball: int, width: float, height: float) -> None:
        canvas.delete("all")
        canvas.create_text(
            12, 8, text=f"BALL {ball} MEASURED Z/Y POSITIONS", fill="#f3f6fb",
            anchor="nw", width=max(40, width - 24), font=("TkDefaultFont", 9, "bold"),
        )
        if not visits:
            canvas.create_text(width / 2, height / 2, text="No measured points", fill="#aaaaaa")
            return
        canvas.create_text(
            12, 28,
            text=f"Point color: exposure-normalized score ({min(scores):.4g} to {max(scores):.4g})",
            fill="#aeb9c9", anchor="nw", width=max(40, width - 24), font=("TkDefaultFont", 8),
        )
        left, top, right, bottom = 82.0, 58.0, max(102.0, width - 24), max(78.0, height - 44)
        z_key, y_key = f"z{ball}_um", f"y{ball}_um"
        zs = [float(value.get(z_key) or 0.0) for value in visits]
        ys = [float(value.get(y_key) or 0.0) for value in visits]

        def bounds(series: list[float]) -> tuple[float, float]:
            center = (min(series) + max(series)) / 2
            half_span = max(max(series) - min(series), 0.2) * 0.55
            return center - half_span, center + half_span

        z_low, z_high = bounds(zs)
        y_low, y_high = bounds(ys)
        canvas.create_rectangle(left, top, right, bottom, outline="#526070", tags=("slice_frame",))
        for index in range(5):
            fraction = index / 4
            x, y = left + (right - left) * fraction, bottom - (bottom - top) * fraction
            canvas.create_line(x, top, x, bottom, fill="#25303d")
            canvas.create_line(left, y, right, y, fill="#25303d")
            canvas.create_text(x, bottom + 5, text=f"{z_low + (z_high - z_low) * fraction:.4g}",
                               anchor="n", fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("slice_tick",))
            canvas.create_text(left - 6, y, text=f"{y_low + (y_high - y_low) * fraction:.4g}",
                               anchor="e", fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("slice_tick",))
        for visit in visits:
            x = left + (right - left) * (float(visit.get(z_key) or 0.0) - z_low) / (z_high - z_low)
            y = bottom - (bottom - top) * (float(visit.get(y_key) or 0.0) - y_low) / (y_high - y_low)
            color = heatmap_score_color(float(visit.get("score") or 0.0), min(scores), max(scores))
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline="", tags=("slice_point",))
        canvas.create_text((left + right) / 2, height - 8, text=f"Machine Z{ball} offset (um)",
                           anchor="s", fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("slice_axis_label",))
        canvas.create_text(15, (top + bottom) / 2, text=f"Machine Y{ball} offset (um)",
                           fill="#aeb9c9", angle=90, font=("TkDefaultFont", 8), tags=("slice_axis_label",))

    for ball in (1, 2):
        canvas = tk.Canvas(parent, width=900, height=300, bg="#151a22", highlightthickness=0)
        canvas.pack(fill="both", expand=True, padx=5, pady=5)
        canvas.bind("<Configure>", lambda event, target=canvas, number=ball: draw_ball(
            target, number, float(event.width), float(event.height)
        ))
        draw_ball(canvas, ball, 900, 300)


def draw_score_history(parent: Any, values: list[Any]) -> None:
    import tkinter as tk

    visits = [as_dict(value) for value in values]
    canvas = tk.Canvas(parent, width=1000, height=650, bg="#10141c", highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=5, pady=5)
    axes = (("z1_um", "#ff8c42"), ("y1_um", "#42a5f5"), ("z2_um", "#ef5350"), ("y2_um", "#ab47bc"))

    def redraw(width: float = 1000, height: float = 650) -> None:
        canvas.delete("all")
        canvas.create_text(
            12, 8, text="EXPOSURE-NORMALIZED SCORE AND FOUR STAGE OFFSETS",
            fill="#f3f6fb", anchor="nw", width=max(40, width - 24), font=("TkDefaultFont", 10, "bold"),
        )
        if not visits:
            canvas.create_text(width / 2, height / 2, text="No measured points", fill="#aaaaaa")
            return
        exposures = [float(v["camera_exposure_median"]) for v in visits if v.get("camera_exposure_median") is not None]
        factors = [float(v["exposure_normalization_factor_median"]) for v in visits
                   if v.get("exposure_normalization_factor_median") is not None]

        def range_label(series: list[float]) -> str:
            return f"{min(series):.5g}" if min(series) == max(series) else f"{min(series):.5g} to {max(series):.5g}"

        exposure_text = f"Exposure readback: {range_label(exposures)}" if exposures else ""
        if factors:
            exposure_text += f"  |  Raw-signal normalization factor: {range_label(factors)}"
        canvas.create_text(12, 30, text=exposure_text, fill="#aeb9c9", anchor="nw",
                           width=max(40, width - 24), font=("TkDefaultFont", 8))
        left, right = 88.0, max(108.0, width - 24)
        upper_top = 72.0
        plot_height = max(24.0, (height - upper_top - 72.0 - 66.0) / 2)
        upper_bottom = upper_top + plot_height
        lower_top, lower_bottom = upper_bottom + 66.0, upper_bottom + 66.0 + plot_height
        score_values = [float(value.get("score") or 0.0) for value in visits]
        low, high = min(score_values), max(score_values)
        score_padding = max(high - low, abs(high) * 0.02, 1e-12) * 0.05
        score_low, score_high = low - score_padding, high + score_padding
        largest = max(0.1, *(abs(float(v.get(key) or 0.0)) for v in visits for key, _ in axes)) * 1.05
        count = max(1, len(visits) - 1)

        def frame(top: float, bottom: float, y_low: float, y_high: float, label: str, tag: str) -> None:
            canvas.create_rectangle(left, top, right, bottom, outline="#526070", tags=(tag,))
            for index in range(5):
                fraction = index / 4
                y = bottom - (bottom - top) * fraction
                canvas.create_line(left, y, right, y, fill="#25303d")
                canvas.create_text(left - 6, y, text=f"{y_low + (y_high - y_low) * fraction:.4g}",
                                   anchor="e", fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("history_aux_tick",))
            indices = sorted({round(index * (len(visits) - 1) / 4) for index in range(5)})
            for index in indices:
                x = left + (right - left) * index / count
                canvas.create_line(x, top, x, bottom, fill="#25303d")
                canvas.create_text(x, bottom + 5, text=str(index + 1), anchor="n",
                                   fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("history_aux_tick",))
            canvas.create_text(16, (top + bottom) / 2, text=label, angle=90,
                               fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("history_aux_axis_label",))
            canvas.create_text((left + right) / 2, bottom + 29, text="Measurement sequence", anchor="s",
                               fill="#aeb9c9", font=("TkDefaultFont", 8), tags=("history_aux_axis_label",))

        frame(upper_top, upper_bottom, score_low, score_high, "Normalized score", "score_frame")
        frame(lower_top, lower_bottom, -largest, largest, "Stage offset (um)", "stage_frame")

        def curve(series: list[float], color: str, top: float, bottom: float,
                  y_low: float, y_high: float, tag: str) -> None:
            points = [coordinate for index, value in enumerate(series) for coordinate in (
                left + (right - left) * index / count,
                bottom - (bottom - top) * (value - y_low) / (y_high - y_low),
            )]
            if len(series) > 1:
                canvas.create_line(*points, fill=color, width=2, tags=(tag,))
            else:
                x, y = points
                canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=color, outline="", tags=(tag,))

        curve(score_values, "#70d6a3", upper_top, upper_bottom, score_low, score_high, "score_curve")
        for index, (key, color) in enumerate(axes):
            curve([float(visit.get(key) or 0.0) for visit in visits], color,
                  lower_top, lower_bottom, -largest, largest, f"stage_curve_{key}")
            canvas.create_text(left + (right - left) * (index + 0.5) / 4, height - 12,
                               text=key.removesuffix("_um").upper(), fill=color, anchor="s",
                               font=("TkDefaultFont", 9, "bold"), tags=("stage_legend",))

    canvas.bind("<Configure>", lambda event: redraw(float(event.width), float(event.height)))
    redraw()


HEATMAP_SCORE_COLORS = (
    (68, 1, 84),
    (72, 40, 120),
    (62, 74, 137),
    (49, 104, 142),
    (38, 130, 142),
    (31, 158, 137),
    (53, 183, 121),
    (109, 205, 89),
    (181, 222, 43),
    (253, 231, 37),
)


def heatmap_score_color(score: float, low: float, high: float) -> str:
    span = float(high) - float(low)
    if span <= 1e-12:
        color = HEATMAP_SCORE_COLORS[len(HEATMAP_SCORE_COLORS) // 2]
        return "#" + "".join(f"{value:02x}" for value in color)
    position = max(0.0, min(1.0, (float(score) - float(low)) / span))
    scaled = position * (len(HEATMAP_SCORE_COLORS) - 1)
    index = min(len(HEATMAP_SCORE_COLORS) - 2, int(math.floor(scaled)))
    mix = scaled - index
    color = tuple(
        round(start + (end - start) * mix)
        for start, end in zip(HEATMAP_SCORE_COLORS[index], HEATMAP_SCORE_COLORS[index + 1])
    )
    return "#" + "".join(f"{value:02x}" for value in color)
