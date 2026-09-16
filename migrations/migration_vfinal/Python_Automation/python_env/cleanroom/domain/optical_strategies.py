"""Serializable, model-free decision engines for optical alignment.

The engines request normalized offsets in the fixed ``(Z1, Y1, Z2, Y2)``
order.  Machine code remains responsible for translating those offsets into
absolute targets and for recording the actual stage readbacks.  Decisions use
only directly measured positive fluxes in natural-log ratio space.

The four compass directions below are the complete common/differential
*coordinate basis* for the transverse axes.  They are useful coordinates for
polling the four-dimensional space; they are not an assumption that the
waveguide coupling surface is Gaussian, separable, or aligned to those modes.
"""

from __future__ import annotations

import hashlib
import math
import statistics
from typing import Any


JsonDict = dict[str, Any]

IMPLEMENTATION_VERSION = 7
LEGACY_IMPLEMENTATION_VERSION = 6
ROBUST_ALGORITHM_IDS = ("robust_neighborhood", "robust_wide_neighborhood")
AXIS_LABELS = ("Z1", "Y1", "Z2", "Y2")
# This remains an exact power-of-two refinement and makes no claim about
# sub-0.25 um positioning capability.
STEP_SCHEDULE_UM = (2.0, 1.0, 0.5, 0.25)
FRAMES_PER_SAMPLE = 2
# Hard placement ceiling. A statistically flat run normally stops far below
# this (70 adaptive, 110 balanced/individual, or 152 wide placements before
# the finalist tournament); the ceiling prevents persistent noisy improvements
# from turning into an open-ended machine scan.
MAX_SAMPLES = 176
IMPROVEMENT_FLOOR = 1e-9
MAD_TO_SIGMA = 1.4826
SIGMA_MULTIPLIER = 3.0
MAX_REQUEST_COMPONENT = 4.0
MAX_COMPOSITE_COMPONENT = 1.0

COMPASS_MODE_BASIS: tuple[tuple[str, tuple[float, float, float, float]], ...] = (
    ("z_common", (1.0, 0.0, 1.0, 0.0)),
    ("z_differential", (1.0, 0.0, -1.0, 0.0)),
    ("y_common", (0.0, 1.0, 0.0, 1.0)),
    ("y_differential", (0.0, 1.0, 0.0, -1.0)),
)
INDIVIDUAL_BALL_MODE_BASIS: tuple[
    tuple[str, tuple[float, float, float, float]], ...
] = (
    ("ball1_z", (1.0, 0.0, 0.0, 0.0)),
    ("ball1_y", (0.0, 1.0, 0.0, 0.0)),
    ("ball2_z", (0.0, 0.0, 1.0, 0.0)),
    ("ball2_y", (0.0, 0.0, 0.0, 1.0)),
)

ALGORITHM_ORDER = (
    "robust_neighborhood",
    "robust_wide_neighborhood",
    "adaptive_paired_compass",
    "balanced_two_radius_compass",
    "wide_multiscale_compass",
    "individual_ball_compass",
)

_SPECS: dict[str, JsonDict] = {
    "robust_neighborhood": {
        "display_name": "Robust full-neighborhood search",
        "summary": (
            "Slower search across all four axes together, including diagonal and "
            "single-ball directions, before choosing where to move."
        ),
        "probe_summary": (
            "All 80 neighboring directions at one and two steps; revisit the "
            "centre after every eight probes"
        ),
        "decision_summary": (
            "Remeasure up to three candidates in both orders, confirm the winner, "
            "and require two unsuccessful full scans before halving the step. "
            "A successful move keeps the current step."
        ),
        "recommended": False,
    },
    "robust_wide_neighborhood": {
        "display_name": "Robust wide search with recovery",
        "summary": (
            "Most thorough option: wider four-axis coverage and a fresh coarse "
            "search before finishing fine adjustments."
        ),
        "probe_summary": (
            "All 80 neighboring directions at one through four steps at the "
            "2 um scale; one and two steps at finer scales"
        ),
        "decision_summary": (
            "Uses the same repeated candidate comparison and two-scan refinement "
            "rule, then checks the coarse neighborhood again before stopping. "
            "Initial and recovery probes extend up to 8 um per axis from the centre."
        ),
        "recommended": False,
    },
    "adaptive_paired_compass": {
        "display_name": "Adaptive paired compass",
        "summary": (
            "Polls the complete common/differential coordinate basis at one "
            "radius and selectively checks a second radius."
        ),
        "probe_summary": (
            "Paired +/-1 probes in all four modes; paired +/-2 probes in at "
            "most two evidence-selected modes"
        ),
        "decision_summary": (
            "Uses drift-corrected log-flux evidence and an independent "
            "candidate then centre confirmation."
        ),
        "recommended": True,
    },
    "balanced_two_radius_compass": {
        "display_name": "Balanced two-radius compass",
        "summary": (
            "Polls the complete common/differential coordinate basis at both "
            "one-step and two-step radii."
        ),
        "probe_summary": "Paired +/-1 and +/-2 probes in all four modes",
        "decision_summary": (
            "Uses drift-corrected log-flux evidence and an independent "
            "candidate then centre confirmation."
        ),
        "recommended": False,
    },
    "wide_multiscale_compass": {
        "display_name": "Wide multiscale compass (experimental)",
        "summary": (
            "Extends every common/differential mode through successive radii "
            "before refining, increasing capture range while measuring each "
            "intermediate step."
        ),
        "probe_summary": (
            "Paired probes at 1, 2, 3, and 4 step radii in all four modes"
        ),
        "decision_summary": (
            "Screens the best measured or composed candidate independently before "
            "accepting it, then reduces scale when the scan is flat."
        ),
        "recommended": False,
    },
    "individual_ball_compass": {
        "display_name": "Individual-ball compass (experimental)",
        "summary": (
            "Polls Z and Y on one ball at a time so a gain at one serial "
            "coupler is not hidden by simultaneous motion of the other."
        ),
        "probe_summary": "Paired +/-1 and +/-2 probes on each physical ball axis",
        "decision_summary": (
            "Uses the same drift correction and independent candidate and "
            "centre confirmation as the paired compass."
        ),
        "recommended": False,
    },
}


def algorithm_specs() -> tuple[JsonDict, ...]:
    """Return stable UI/contract metadata in display order."""

    return tuple(
        {
            "id": algorithm_id,
            "implementation_version": implementation_version(algorithm_id),
            "maximum_samples": max_samples(algorithm_id),
            **_SPECS[algorithm_id],
        }
        for algorithm_id in ALGORITHM_ORDER
    )


def require_algorithm_id(value: Any) -> str:
    algorithm_id = str(value or "").strip()
    if algorithm_id not in _SPECS:
        raise ValueError(f"algorithm_id must be one of: {', '.join(ALGORITHM_ORDER)}")
    return algorithm_id


def implementation_version(algorithm_id: str) -> int:
    """Keep unchanged compass sessions on their existing version."""
    return (IMPLEMENTATION_VERSION if require_algorithm_id(algorithm_id) in ROBUST_ALGORITHM_IDS
            else LEGACY_IMPLEMENTATION_VERSION)


def max_samples(algorithm_id: str) -> int:
    """The robust scans have explicit larger budgets; compass limits stay fixed."""
    algorithm_id = require_algorithm_id(algorithm_id)
    return {"robust_neighborhood": 2400, "robust_wide_neighborhood": 3600}.get(
        algorithm_id, MAX_SAMPLES
    )


def new_strategy_state(algorithm_id: str, seed: str) -> JsonDict:
    algorithm_id = require_algorithm_id(algorithm_id)
    if not str(seed):
        raise ValueError("strategy seed is required")
    state = {
        "implementation_version": implementation_version(algorithm_id),
        "algorithm_id": algorithm_id,
        "seed": str(seed),
        "step_index": 0,
        "block_serial": 0,
        "minimum_failures": 0,
    }
    if algorithm_id in ROBUST_ALGORITHM_IDS:
        from . import optical_robust
        optical_robust.initialize_state(state)
    return state


def validate_strategy_state(state: JsonDict) -> None:
    require_algorithm_id(state.get("algorithm_id"))
    if (
        _exact_integer(state.get("implementation_version"), "implementation_version")
        != implementation_version(str(state["algorithm_id"]))
    ):
        raise ValueError("strategy state uses an incompatible implementation version")
    step_index = _exact_integer(state.get("step_index"), "step_index")
    if not 0 <= step_index < len(STEP_SCHEDULE_UM):
        raise ValueError("strategy state has an invalid step index")
    if _exact_integer(state.get("block_serial"), "block_serial") < 0:
        raise ValueError("strategy state has an invalid block serial")
    if _exact_integer(state.get("minimum_failures"), "minimum_failures") < 0:
        raise ValueError("strategy state has an invalid minimum-step failure count")
    if not str(state.get("seed") or ""):
        raise ValueError("strategy state has no deterministic seed")
    if str(state["algorithm_id"]) in ROBUST_ALGORITHM_IDS:
        from . import optical_robust
        optical_robust.validate_state(state)


def current_step_um(state: JsonDict) -> float:
    validate_strategy_state(state)
    return float(STEP_SCHEDULE_UM[int(state["step_index"])])


def at_minimum_step(state: JsonDict) -> bool:
    return int(state.get("step_index") or 0) >= len(STEP_SCHEDULE_UM) - 1


def max_block_samples(state: JsonDict) -> int:
    """Return the complete worst-case placement count for one block."""

    algorithm_id = require_algorithm_id(state.get("algorithm_id"))
    if algorithm_id in ROBUST_ALGORITHM_IDS:
        from . import optical_robust
        return optical_robust.max_block_samples(state)
    # Four +/-1 pairs, three drift centres, a fresh candidate screen, an
    # independent candidate confirmation, and one following centre
    # confirmation. The adaptive strategy can add two +/-2 pairs, the balanced
    # and individual strategies add four, and the wide strategy adds every
    # pair at radii 2, 3, and 4.
    if algorithm_id == "adaptive_paired_compass":
        return 18
    if algorithm_id == "wide_multiscale_compass" and int(state.get("step_index") or 0) == 0:
        return 38
    return 22


def new_block(state: JsonDict) -> JsonDict:
    validate_strategy_state(state)
    state["block_serial"] = int(state.get("block_serial") or 0) + 1
    return {
        "algorithm_id": str(state["algorithm_id"]),
        "implementation_version": implementation_version(str(state["algorithm_id"])),
        "serial": int(state["block_serial"]),
        "kind": str(state["algorithm_id"]),
        "step_um": current_step_um(state),
        "step_index": int(state["step_index"]),
        "phase": "start",
        "request_counter": 0,
        "pending_request": None,
        "observations": [],
        "data": {},
        "recommendation": None,
    }


def classify_offset(offset: list[float] | tuple[float, ...]) -> str:
    values = tuple(float(value) for value in offset)
    if len(values) != 4 or not all(math.isfinite(value) for value in values):
        raise ValueError("probe offset must contain four finite values")
    indices = [index for index, value in enumerate(values) if abs(value) > 1e-12]
    if not indices:
        return "center"
    if len(indices) == 1:
        return "single_axis"
    if len(indices) == 2 and set(indices) == {0, 2}:
        return (
            "pure_z_common_pair"
            if values[0] * values[2] > 0.0
            else "pure_z_differential_pair"
        )
    if len(indices) == 2 and set(indices) == {1, 3}:
        return (
            "pure_y_common_pair"
            if values[1] * values[3] > 0.0
            else "pure_y_differential_pair"
        )
    if len(indices) == 2:
        return "mixed_two_axis"
    if len(indices) == 3:
        return "three_axis"
    return "four_axis"


def add_observation(block: JsonDict, observation: JsonDict) -> None:
    """Attach one measured result to the exact persisted pending request."""

    pending = block.get("pending_request")
    if not isinstance(pending, dict):
        raise ValueError("strategy block has no pending measurement request")
    if str(observation.get("request_id") or "") != str(pending.get("request_id") or ""):
        raise ValueError("measurement does not match the pending strategy request")
    requested_offset = [float(value) for value in observation.get("requested_offset", [])]
    if requested_offset != [float(value) for value in pending.get("offset", [])]:
        raise ValueError("measurement requested_offset does not match its strategy request")
    actual_offset = [float(value) for value in observation.get("actual_offset", [])]
    if len(actual_offset) != 4 or not all(math.isfinite(value) for value in actual_offset):
        raise ValueError("measurement actual_offset must contain four finite readback values")

    score = float(observation.get("score"))
    mad = float(observation.get("mad") or 0.0)
    censored_value = observation.get("low_flux_censored", False)
    if not isinstance(censored_value, bool):
        raise ValueError("strategy observation low_flux_censored must be boolean")
    low_flux_censored = bool(censored_value)
    if not math.isfinite(score):
        raise ValueError("strategy observation score must be finite")
    if low_flux_censored:
        if score > 0.0:
            raise ValueError("a low-flux-censored strategy score must be nonpositive")
        upper_value = observation.get("score_upper_bound_3sigma")
        if upper_value is None:
            raise ValueError(
                "a low-flux-censored observation requires a finite positive "
                "score_upper_bound_3sigma"
            )
        score_upper_bound = float(upper_value)
        if not math.isfinite(score_upper_bound) or score_upper_bound <= 0.0:
            raise ValueError(
                "a low-flux-censored observation requires a finite positive "
                "score_upper_bound_3sigma"
            )
    else:
        if score <= 0.0:
            raise ValueError(
                "an uncensored strategy observation score must be finite and positive"
            )
        score_upper_bound = None
    if not math.isfinite(mad) or mad < 0.0:
        raise ValueError("strategy observation MAD must be finite and nonnegative")
    standard_error_value = observation.get("standard_error")
    standard_error: float | None = None
    if standard_error_value is not None:
        standard_error = float(standard_error_value)
        if not math.isfinite(standard_error) or standard_error < 0.0:
            raise ValueError(
                "strategy observation standard_error must be finite and nonnegative"
            )

    owned = {
        "request_id": str(pending["request_id"]),
        "role": str(pending["role"]),
        "score": score,
        "mad": mad,
        "low_flux_censored": low_flux_censored,
        "requested_offset": requested_offset,
        "actual_offset": actual_offset,
        "movement_class": classify_offset(requested_offset),
        "observation_index": len(list(block.get("observations") or [])),
    }
    if standard_error is not None:
        owned["standard_error"] = standard_error
    if score_upper_bound is not None:
        owned["score_upper_bound_3sigma"] = score_upper_bound
    for key in ("mode_id", "radius", "sign", "source_request_id"):
        if key in pending:
            owned[key] = pending[key]
    for key in ("source_request_ids", "composition"):
        if key in pending:
            values = pending[key]
            if not isinstance(values, list) or not all(
                isinstance(value, str) and value for value in values
            ):
                raise ValueError(f"strategy request {key} must be a list of text values")
            owned[key] = list(values)
    block.setdefault("observations", []).append({**observation, **owned})
    block["pending_request"] = None


def next_instruction(state: JsonDict, block: JsonDict) -> JsonDict:
    """Return the next measurement request or completed recommendation."""

    validate_strategy_state(state)
    if str(block.get("algorithm_id")) != str(state["algorithm_id"]):
        raise ValueError("strategy block algorithm does not match strategy state")
    if (
        _exact_integer(
            block.get("implementation_version"), "block.implementation_version"
        )
        != implementation_version(str(state["algorithm_id"]))
    ):
        raise ValueError("strategy block uses an incompatible implementation version")
    if block.get("pending_request"):
        return {"kind": "measure", "request": dict(block["pending_request"])}
    if block.get("recommendation"):
        return {
            "kind": "recommendation",
            "recommendation": dict(block["recommendation"]),
        }
    if str(state["algorithm_id"]) in ROBUST_ALGORITHM_IDS:
        from . import optical_robust
        return optical_robust.next_instruction(state, block)
    return _advance_compass(state, block)


def commit_recommendation(state: JsonDict, recommendation: JsonDict) -> None:
    """Advance persistent state after the orchestration layer approves a result."""

    validate_strategy_state(state)
    if str(state["algorithm_id"]) in ROBUST_ALGORITHM_IDS:
        from . import optical_robust
        optical_robust.commit_recommendation(state, recommendation)
        return
    action = str(recommendation.get("action") or "")
    if action == "move":
        next_step_value = recommendation.get("next_step_um")
        if next_step_value is not None:
            if at_minimum_step(state):
                raise ValueError("move recommendation cannot refine below the minimum step")
            expected = float(STEP_SCHEDULE_UM[int(state["step_index"]) + 1])
            if float(next_step_value) != expected:
                raise ValueError("move recommendation requested an invalid next step")
            state["step_index"] = int(state["step_index"]) + 1
        state["minimum_failures"] = 0
        return
    if action == "refine":
        state["step_index"] = min(
            len(STEP_SCHEDULE_UM) - 1, int(state.get("step_index") or 0) + 1
        )
        state["minimum_failures"] = 0
        return
    if action == "repeat":
        state["minimum_failures"] = _exact_integer(
            recommendation.get("next_minimum_failures"), "next_minimum_failures"
        )
        return
    if action == "stop":
        state["minimum_failures"] = int(
            recommendation.get("next_minimum_failures")
            or state.get("minimum_failures")
            or 0
        )
        return
    raise ValueError(f"unsupported strategy recommendation {action!r}")


def budget_stop_recommendation(state: JsonDict, remaining_samples: int) -> JsonDict:
    return {
        "action": "stop",
        "reason": (
            f"remaining sample budget {int(remaining_samples)} is smaller than the "
            f"complete-block requirement {max_block_samples(state)}"
        ),
        "step_um": current_step_um(state),
        "gain": 0.0,
        "threshold": 0.0,
        "gain_space": "natural_log_ratio",
        "candidate_offset": None,
        "candidate_score": None,
        "next_minimum_failures": int(state.get("minimum_failures") or 0),
        "budget_exhausted": True,
    }


def _advance_compass(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase") or "start")
    data = block.setdefault("data", {})

    if phase == "start":
        mode_vectors = _mode_vectors(block)
        mode_order = _deterministic_mode_order(state, block)
        first_signs = {
            mode_id: _first_sign(state, block, mode_id, index)
            for index, mode_id in enumerate(mode_order)
        }
        data["mode_order"] = mode_order
        data["first_signs"] = first_signs
        data["radius1_plan"] = _probe_plan(
            mode_order, (1,), first_signs, mode_vectors
        )
        block["phase"] = "center_before"
        return _request(block, "center_before", [0.0] * 4)

    if phase == "center_before":
        _one(block, "center_before")
        block["phase"] = "radius1"

    if block["phase"] == "radius1":
        plan = list(data["radius1_plan"])
        completed = len(_observations(block, "radius1_probe"))
        if completed < len(plan):
            return _request_probe(block, "radius1_probe", dict(plan[completed]))
        block["phase"] = "center_mid"
        return _request(block, "center_mid", [0.0] * 4)

    if block["phase"] == "center_mid":
        _one(block, "center_mid")
        if "radius2_plan" not in data:
            if block["algorithm_id"] == "adaptive_paired_compass":
                selected_modes = _select_adaptive_modes(block)
            else:
                selected_modes = list(reversed(list(data["mode_order"])))
            data["radius2_modes"] = list(selected_modes)
            opposite_signs = {
                mode_id: -int(data["first_signs"][mode_id])
                for mode_id in selected_modes
            }
            outer_radii = (2,)
            if (
                block["algorithm_id"] == "wide_multiscale_compass"
                and int(block.get("step_index") or 0) == 0
            ):
                outer_radii = (2, 3, 4)
            data["radius2_plan"] = _probe_plan(
                list(selected_modes), outer_radii, opposite_signs, _mode_vectors(block)
            )
        block["phase"] = "radius2"

    if block["phase"] == "radius2":
        plan = list(data["radius2_plan"])
        completed = len(_observations(block, "radius2_probe"))
        if completed < len(plan):
            return _request_probe(block, "radius2_probe", dict(plan[completed]))
        block["phase"] = "center_after"
        return _request(block, "center_after", [0.0] * 4)

    if block["phase"] == "center_after":
        _one(block, "center_after")
        candidate = _propose_candidate(block)
        data["candidate_source_request_ids"] = list(candidate["source_request_ids"])
        data["candidate_composition"] = list(candidate["composition"])
        data["candidate_offset"] = list(candidate["offset"])
        data["candidate_improvement_eligible"] = bool(
            candidate.get("improvement_eligible", True)
        )
        source_request_ids = set(data["candidate_source_request_ids"])
        source_radii = [
            int(value.get("radius") or 0)
            for value in _observations(block, "radius1_probe", "radius2_probe")
            if str(value.get("request_id") or "") in source_request_ids
        ]
        data["candidate_max_source_radius"] = max(source_radii, default=0)
        data["maximum_probe_radius"] = max(
            (
                int(value.get("radius") or 0)
                for value in _observations(block, "radius1_probe", "radius2_probe")
            ),
            default=1,
        )
        block["phase"] = "candidate_screen"
        return _request(
            block,
            "candidate_screen",
            list(candidate["offset"]),
            source_request_ids=list(candidate["source_request_ids"]),
            composition=list(candidate["composition"]),
        )

    if block["phase"] == "candidate_screen":
        screen = _one(block, "candidate_screen")
        block["phase"] = "candidate_confirmation"
        return _request(
            block,
            "candidate_confirmation",
            list(data["candidate_offset"]),
            source_request_id=str(screen["request_id"]),
            source_request_ids=list(data["candidate_source_request_ids"]),
            composition=list(data["candidate_composition"]),
        )

    if block["phase"] == "candidate_confirmation":
        _one(block, "candidate_confirmation")
        block["phase"] = "center_confirmation"
        return _request(block, "center_confirmation", [0.0] * 4)

    if block["phase"] == "center_confirmation":
        _one(block, "center_confirmation")
        return _final_recommendation(state, block)

    raise ValueError(f"invalid compass phase {block.get('phase')!r}")


def _request_probe(block: JsonDict, role: str, entry: JsonDict) -> JsonDict:
    return _request(
        block,
        role,
        entry["offset"],
        mode_id=entry["mode_id"],
        radius=entry["radius"],
        sign=entry["sign"],
    )


def _request(block: JsonDict, role: str, offset: Any, **metadata: Any) -> JsonDict:
    values = [float(value) for value in offset]
    if len(values) != 4 or not all(math.isfinite(value) for value in values):
        raise ValueError("strategy requested an invalid four-dimensional offset")
    if any(abs(value) > MAX_REQUEST_COMPONENT + 1e-12 for value in values):
        raise ValueError(
            f"strategy requested a component outside +/-{MAX_REQUEST_COMPONENT:g} steps"
        )
    counter = int(block.get("request_counter") or 0) + 1
    block["request_counter"] = counter
    request = {
        "request_id": f"b{int(block['serial']):04d}-m{counter:03d}",
        "role": str(role),
        "offset": values,
        "movement_class": classify_offset(values),
        **metadata,
    }
    block["pending_request"] = request
    return {"kind": "measure", "request": dict(request)}


def _probe_plan(
    mode_order: list[str],
    radii: tuple[int, ...],
    first_signs: dict[str, int],
    mode_vectors: dict[str, tuple[float, float, float, float]],
) -> list[JsonDict]:
    result: list[JsonDict] = []
    for radius in radii:
        radius_order = mode_order if radius % 2 else list(reversed(mode_order))
        for mode_id in radius_order:
            first = int(first_signs[mode_id]) if radius % 2 else -int(first_signs[mode_id])
            for sign in (first, -first):
                vector = mode_vectors[mode_id]
                result.append(
                    {
                        "mode_id": mode_id,
                        "radius": int(radius),
                        "sign": int(sign),
                        "offset": [float(radius * sign * value) for value in vector],
                    }
                )
    return result


def _mode_basis(
    block: JsonDict,
) -> tuple[tuple[str, tuple[float, float, float, float]], ...]:
    if str(block.get("algorithm_id") or "") == "individual_ball_compass":
        return INDIVIDUAL_BALL_MODE_BASIS
    return COMPASS_MODE_BASIS


def _mode_vectors(
    block: JsonDict,
) -> dict[str, tuple[float, float, float, float]]:
    return {name: vector for name, vector in _mode_basis(block)}


def _mode_index(block: JsonDict) -> dict[str, int]:
    return {name: index for index, (name, _vector) in enumerate(_mode_basis(block))}


def _deterministic_mode_order(state: JsonDict, block: JsonDict) -> list[str]:
    material = (
        f"{state['seed']}|{state['algorithm_id']}|{int(block['serial'])}|mode-order"
    )
    return sorted(
        _mode_vectors(block),
        key=lambda mode_id: hashlib.sha256(
            f"{material}|{mode_id}".encode("utf-8")
        ).digest(),
    )


def _first_sign(
    state: JsonDict, block: JsonDict, mode_id: str, order_index: int
) -> int:
    material = (
        f"{state['seed']}|{state['algorithm_id']}|{int(block['serial'])}|"
        "first-sign"
    ).encode("utf-8")
    seed_bit = hashlib.sha256(material).digest()[0] & 1
    # Alternation counterbalances sign order within every four-pair poll while
    # the hash prevents one fixed mode from always being sampled first.
    return 1 if (seed_bit + order_index) % 2 == 0 else -1


def _select_adaptive_modes(block: JsonDict) -> list[str]:
    qualified: list[tuple[float, str]] = []
    mode_index = _mode_index(block)
    for mode_id, _vector in _mode_basis(block):
        values = [
            value
            for value in _observations(block, "radius1_probe")
            if value.get("mode_id") == mode_id
        ]
        if len(values) != 2:
            raise ValueError(f"adaptive poll lacks the +/-1 pair for {mode_id}")
        eligible = [value for value in values if not _is_low_flux_censored(value)]
        if not eligible:
            continue
        best = _select_from_candidates(block, eligible)
        gain, envelope = _gain_and_envelope(block, best)
        plus = next(value for value in values if int(value["sign"]) > 0)
        minus = next(value for value in values if int(value["sign"]) < 0)
        both_signs_detectable = not _is_low_flux_censored(
            plus
        ) and not _is_low_flux_censored(minus)
        contrast = 0.0
        contrast_envelope = math.inf
        if both_signs_detectable:
            plus_gain, _plus_envelope = _gain_and_envelope(block, plus)
            minus_gain, _minus_envelope = _gain_and_envelope(block, minus)
            contrast = abs(plus_gain - minus_gain)
            contrast_envelope = SIGMA_MULTIPLIER * math.sqrt(
                _log_standard_error(plus) ** 2
                + _log_standard_error(minus) ** 2
                + 2.0 * _empirical_sigma(block) ** 2
            )
        if gain > 0.0 and (gain > envelope or contrast > contrast_envelope):
            qualified.append((gain, mode_id))
    qualified.sort(key=lambda item: (-item[0], mode_index[item[1]]))
    selected = [mode_id for _gain, mode_id in qualified[:2]]
    # Radius two reverses the selected radius-one acquisition order as another
    # deterministic order counterbalance.
    mode_order = list(block["data"]["mode_order"])
    return [mode_id for mode_id in reversed(mode_order) if mode_id in selected]


def _select_provisional_candidate(block: JsonDict) -> JsonDict:
    candidates = [
        value
        for value in _observations(block, "radius1_probe", "radius2_probe")
        if not _is_low_flux_censored(value)
    ]
    if not candidates:
        raise ValueError("compass block has no detectable off-centre candidate")
    return _select_from_candidates(block, candidates)


def _propose_candidate(block: JsonDict) -> JsonDict:
    """Build one bounded, model-free candidate from supported modal polls.

    Each included component is itself a directly measured signed-radius point.
    Combining them does not assume separability: the resulting pose is screened
    and independently remeasured before it can be accepted. If no modal
    component clears its noise/drift envelope, the least-motion best measured
    point is screened instead.
    """

    supported: list[JsonDict] = []
    for mode_id, _vector in _mode_basis(block):
        values = [
            value
            for value in _observations(block, "radius1_probe", "radius2_probe")
            if value.get("mode_id") == mode_id
        ]
        if not values:
            raise ValueError(f"candidate proposal has no measured pair for {mode_id}")
        eligible = [value for value in values if not _is_low_flux_censored(value)]
        if not eligible:
            continue
        best = _select_from_candidates(block, eligible)
        gain, envelope = _gain_and_envelope(block, best)
        radius_one = [value for value in values if int(value.get("radius") or 0) == 1]
        plus = next(value for value in radius_one if int(value["sign"]) > 0)
        minus = next(value for value in radius_one if int(value["sign"]) < 0)
        both_signs_detectable = not _is_low_flux_censored(
            plus
        ) and not _is_low_flux_censored(minus)
        contrast = 0.0
        contrast_envelope = math.inf
        if both_signs_detectable:
            plus_gain, _plus_envelope = _gain_and_envelope(block, plus)
            minus_gain, _minus_envelope = _gain_and_envelope(block, minus)
            contrast = abs(plus_gain - minus_gain)
            contrast_envelope = SIGMA_MULTIPLIER * math.sqrt(
                _log_standard_error(plus) ** 2
                + _log_standard_error(minus) ** 2
                + 2.0 * _empirical_sigma(block) ** 2
            )
        if gain > envelope or contrast > contrast_envelope:
            supported.append(best)

    if not supported:
        eligible = [
            value
            for value in _observations(block, "radius1_probe", "radius2_probe")
            if not _is_low_flux_censored(value)
        ]
        if not eligible:
            censored_ids = [
                str(value["request_id"])
                for value in _observations(block, "radius1_probe", "radius2_probe")
                if _is_low_flux_censored(value)
            ]
            return {
                "offset": [0.0] * len(AXIS_LABELS),
                "source_request_ids": censored_ids,
                "composition": ["no_detectable_off_center_probe"],
                "improvement_eligible": False,
            }
        fallback = _select_from_candidates(block, eligible)
        return {
            "offset": list(fallback["requested_offset"]),
            "source_request_ids": [str(fallback["request_id"])],
            "composition": [str(fallback.get("mode_id") or "single_measured_probe")],
            "improvement_eligible": True,
        }

    if str(block.get("algorithm_id") or "") in {
        "individual_ball_compass",
        "wide_multiscale_compass",
    }:
        # Keep both experimental variants on directly measured coordinates.
        # For the single-ball engine this avoids assuming that separate ball
        # gains combine. For the wide engine it guarantees that an accepted
        # outer move was sampled rather than inferred across a narrow peak.
        best_measured = _select_from_candidates(block, supported)
        return {
            "offset": list(best_measured["requested_offset"]),
            "source_request_ids": [str(best_measured["request_id"])],
            "composition": [str(best_measured.get("mode_id") or "measured_mode")],
            "improvement_eligible": True,
        }

    combined = [
        sum(float(value["requested_offset"][axis]) for value in supported)
        for axis in range(len(AXIS_LABELS))
    ]
    maximum = max(abs(value) for value in combined)
    if maximum <= 1e-12:
        fallback = _select_from_candidates(block, supported)
        combined = list(fallback["requested_offset"])
        supported = [fallback]
    elif len(supported) > 1 and maximum > MAX_COMPOSITE_COMPONENT:
        # A simultaneous multi-mode proposal stays inside the one-step trust
        # box. Outer-radius measurements improve direction/scale evidence; they
        # do not justify a compound multi-step jump on several physical axes.
        scale = MAX_COMPOSITE_COMPONENT / maximum
        combined = [value * scale for value in combined]
    return {
        "offset": combined,
        "source_request_ids": [str(value["request_id"]) for value in supported],
        "composition": [str(value.get("mode_id") or "") for value in supported],
        "improvement_eligible": True,
    }


def _select_from_candidates(block: JsonDict, candidates: list[JsonDict]) -> JsonDict:
    if any(_is_low_flux_censored(value) for value in candidates):
        raise ValueError("low-flux-censored observations are not candidate eligible")
    evaluated = [
        (value, *_gain_and_envelope(block, value)) for value in candidates
    ]
    highest_gain = max(gain for _value, gain, _envelope in evaluated)
    highest_envelope = max(
        envelope
        for _value, gain, envelope in evaluated
        if abs(gain - highest_gain) <= 1e-15
    )
    tied = [
        value
        for value, gain, envelope in evaluated
        if highest_gain - gain <= max(highest_envelope, envelope)
    ]
    return min(tied, key=lambda value: _candidate_tie_key(block, value))


def _candidate_tie_key(block: JsonDict, observation: JsonDict) -> tuple[Any, ...]:
    step_um = float(block["step_um"])
    actual = [float(value) for value in observation["actual_offset"]]
    maximum_component_um = step_um * max(abs(value) for value in actual)
    euclidean_um = step_um * math.sqrt(sum(value * value for value in actual))
    requested = tuple(float(value) for value in observation["requested_offset"])
    mode_index = _mode_index(block)
    return (
        maximum_component_um,
        euclidean_um,
        int(observation.get("radius") or 0),
        mode_index.get(str(observation.get("mode_id") or ""), len(mode_index)),
        requested,
        str(observation["request_id"]),
    )


def _final_recommendation(state: JsonDict, block: JsonDict) -> JsonDict:
    source = _one(block, "candidate_screen")
    confirmation = _one(block, "candidate_confirmation")
    center_confirmation = _one(block, "center_confirmation")
    if list(source["requested_offset"]) != list(confirmation["requested_offset"]):
        raise ValueError("candidate confirmation changed the measured candidate offset")

    screen_gain, screen_envelope = _gain_and_envelope(block, source)
    confirmation_gain, confirmation_envelope = _gain_and_envelope(
        block, confirmation
    )
    candidate_improvement_eligible = bool(
        block["data"].get("candidate_improvement_eligible", True)
    )
    candidate_censored = _is_low_flux_censored(
        source
    ) or _is_low_flux_censored(confirmation)
    passed = (
        candidate_improvement_eligible
        and not candidate_censored
        and screen_gain > screen_envelope
        and confirmation_gain > confirmation_envelope
    )
    common = {
        "reason": (
            "independent candidate and following centre confirmation passed"
            if passed
            else "candidate did not independently clear the drift/noise envelope"
        ),
        "candidate_offset": list(confirmation["requested_offset"]),
        "candidate_actual_offset": list(confirmation["actual_offset"]),
        "candidate_score": float(confirmation["score"]),
        "baseline_score": float(center_confirmation["score"]),
        "gain": float(min(screen_gain, confirmation_gain)),
        "threshold": float(max(screen_envelope, confirmation_envelope)),
        "gain_space": "natural_log_ratio",
        "screen_gain_log_ratio": float(screen_gain),
        "screen_threshold_log_ratio": float(screen_envelope),
        "confirmation_gain_log_ratio": float(confirmation_gain),
        "confirmation_threshold_log_ratio": float(confirmation_envelope),
        "confirmation_required": True,
        "confirmation_passed": bool(passed),
        "candidate_improvement_eligible": candidate_improvement_eligible,
        "candidate_low_flux_censored": candidate_censored,
        "candidate_screen_score_upper_bound_3sigma": source.get(
            "score_upper_bound_3sigma"
        ),
        "candidate_confirmation_score_upper_bound_3sigma": confirmation.get(
            "score_upper_bound_3sigma"
        ),
        "candidate_source_request_ids": list(
            block["data"].get("candidate_source_request_ids") or []
        ),
        "candidate_composition": list(
            block["data"].get("candidate_composition") or []
        ),
        "candidate_max_source_radius": int(
            block["data"].get("candidate_max_source_radius") or 0
        ),
        "maximum_probe_radius": int(
            block["data"].get("maximum_probe_radius") or 1
        ),
        "empirical_sigma_log": float(_empirical_sigma(block)),
    }
    if passed:
        if (
            str(state.get("algorithm_id") or "") == "wide_multiscale_compass"
            and not at_minimum_step(state)
            and common["candidate_max_source_radius"] < common["maximum_probe_radius"]
        ):
            common["next_step_um"] = float(
                STEP_SCHEDULE_UM[int(state["step_index"]) + 1]
            )
            common["refine_after_move"] = True
            common["reason"] = (
                "independent candidate and following centre confirmation passed; "
                "the measured optimum was inside the scan boundary, so refine after moving"
            )
        return _recommend(block, action="move", **common)
    return _failure_recommendation(state, block, **common)


def _failure_recommendation(
    state: JsonDict, block: JsonDict, **common: Any
) -> JsonDict:
    if not at_minimum_step(state):
        return _recommend(
            block,
            action="refine",
            next_step_um=float(STEP_SCHEDULE_UM[int(state["step_index"]) + 1]),
            **common,
        )
    failures = int(state.get("minimum_failures") or 0) + 1
    if failures < 2:
        return _recommend(
            block, action="repeat", next_minimum_failures=failures, **common
        )
    return _recommend(
        block, action="stop", next_minimum_failures=failures, **common
    )


def _recommend(block: JsonDict, **values: Any) -> JsonDict:
    recommendation = {
        "step_um": float(block["step_um"]),
        "gain": float(values.pop("gain", 0.0)),
        "threshold": float(values.pop("threshold", 0.0)),
        **values,
    }
    block["recommendation"] = recommendation
    block["phase"] = "complete"
    return {"kind": "recommendation", "recommendation": dict(recommendation)}


def _gain_and_envelope(block: JsonDict, observation: JsonDict) -> tuple[float, float]:
    baseline_log, baseline_standard_error = _center_baseline(block, observation)
    gain = math.log(_comparison_score(observation)) - baseline_log
    empirical_sigma = _empirical_sigma(block)
    combined_sigma = math.sqrt(
        _log_standard_error(observation) ** 2
        + baseline_standard_error**2
        + empirical_sigma**2
    )
    return float(gain), float(max(IMPROVEMENT_FLOOR, SIGMA_MULTIPLIER * combined_sigma))


def _center_baseline(block: JsonDict, observation: JsonDict) -> tuple[float, float]:
    target_index = int(observation["observation_index"])
    centers = [
        value
        for value in list(block.get("observations") or [])
        if str(value.get("role") or "").startswith("center_")
    ]
    if not centers:
        raise ValueError("drift correction requires a measured centre")
    centers.sort(key=lambda value: int(value["observation_index"]))
    before = [value for value in centers if int(value["observation_index"]) <= target_index]
    after = [value for value in centers if int(value["observation_index"]) >= target_index]
    left = before[-1] if before else centers[0]
    right = after[0] if after else centers[-1]
    if _is_low_flux_censored(left) or _is_low_flux_censored(right):
        raise ValueError("drift-corrected comparison has a censored block centre")
    left_index = int(left["observation_index"])
    right_index = int(right["observation_index"])
    if left_index == right_index:
        return math.log(float(left["score"])), _log_standard_error(left)
    weight = (target_index - left_index) / float(right_index - left_index)
    baseline = (1.0 - weight) * math.log(float(left["score"])) + weight * math.log(
        float(right["score"])
    )
    standard_error = math.sqrt(
        ((1.0 - weight) * _log_standard_error(left)) ** 2
        + (weight * _log_standard_error(right)) ** 2
    )
    return float(baseline), float(standard_error)


def _log_standard_error(observation: JsonDict) -> float:
    score = _comparison_score(observation)
    if observation.get("standard_error") is not None:
        return float(observation["standard_error"]) / score
    return MAD_TO_SIGMA * float(observation.get("mad") or 0.0) / score


def _empirical_sigma(block: JsonDict) -> float:
    observations = list(block.get("observations") or [])
    components: list[float] = [IMPROVEMENT_FLOOR / SIGMA_MULTIPLIER]
    supplied = [
        _log_standard_error(value)
        for value in observations
        if not _is_low_flux_censored(value) and _log_standard_error(value) > 0.0
    ]
    if supplied:
        components.append(float(statistics.median(supplied)))

    primary_centers = {
        str(value.get("role")): value
        for value in observations
        if str(value.get("role")) in {"center_before", "center_mid", "center_after"}
    }
    if len(primary_centers) == 3:
        before = primary_centers["center_before"]
        middle = primary_centers["center_mid"]
        after = primary_centers["center_after"]
        before_index = int(before["observation_index"])
        middle_index = int(middle["observation_index"])
        after_index = int(after["observation_index"])
        fraction = (middle_index - before_index) / float(after_index - before_index)
        predicted_middle = (1.0 - fraction) * math.log(float(before["score"])) + fraction * math.log(
            float(after["score"])
        )
        components.append(abs(math.log(float(middle["score"])) - predicted_middle))

    repeated: dict[tuple[float, ...], list[JsonDict]] = {}
    for value in observations:
        if str(value.get("role")) not in {
            "radius1_probe",
            "radius2_probe",
            "candidate_screen",
            "candidate_confirmation",
        }:
            continue
        if _is_low_flux_censored(value):
            continue
        key = tuple(float(item) for item in value["requested_offset"])
        repeated.setdefault(key, []).append(value)
    for values in repeated.values():
        if len(values) < 2:
            continue
        gains = [
            math.log(float(value["score"])) - _center_baseline(block, value)[0]
            for value in values
        ]
        for left, right in zip(gains, gains[1:]):
            components.append(abs(right - left) / math.sqrt(2.0))
    return float(max(components))


def _is_low_flux_censored(observation: JsonDict) -> bool:
    return observation.get("low_flux_censored") is True


def _comparison_score(observation: JsonDict) -> float:
    """Return a positive value only for conservative comparison bookkeeping.

    A censored value is never candidate eligible.  Its three-sigma upper bound
    is used only to retain a finite diagnostic gain when a candidate repeat
    falls below detection; it is not reinterpreted as measured flux.
    """

    if _is_low_flux_censored(observation):
        upper = float(observation.get("score_upper_bound_3sigma"))
        if not math.isfinite(upper) or upper <= 0.0:
            raise ValueError("censored observation has no positive score upper bound")
        return upper
    score = float(observation["score"])
    if not math.isfinite(score) or score <= 0.0:
        raise ValueError("uncensored observation has no positive score")
    return score


def _observations(block: JsonDict, *roles: str) -> list[JsonDict]:
    allowed = set(roles)
    return [
        value
        for value in list(block.get("observations") or [])
        if not allowed or str(value.get("role")) in allowed
    ]


def _one(block: JsonDict, role: str) -> JsonDict:
    matches = _observations(block, role)
    if not matches:
        raise ValueError(f"strategy block has no {role!r} observation")
    return matches[-1]


def _exact_integer(value: Any, label: str) -> int:
    """Reject strings, fractions, booleans, and non-finite counters."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be an integer number")
    numeric = float(value)
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{label} must be an integer number")
    return int(numeric)


__all__ = [
    "ALGORITHM_ORDER",
    "AXIS_LABELS",
    "COMPASS_MODE_BASIS",
    "FRAMES_PER_SAMPLE",
    "INDIVIDUAL_BALL_MODE_BASIS",
    "IMPLEMENTATION_VERSION",
    "MAX_COMPOSITE_COMPONENT",
    "MAX_REQUEST_COMPONENT",
    "MAX_SAMPLES",
    "ROBUST_ALGORITHM_IDS",
    "STEP_SCHEDULE_UM",
    "add_observation",
    "algorithm_specs",
    "at_minimum_step",
    "budget_stop_recommendation",
    "classify_offset",
    "commit_recommendation",
    "current_step_um",
    "max_block_samples",
    "max_samples",
    "implementation_version",
    "new_block",
    "new_strategy_state",
    "next_instruction",
    "require_algorithm_id",
    "validate_strategy_state",
]
