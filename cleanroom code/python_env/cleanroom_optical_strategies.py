"""Pure, serializable decision engines for Cleanroom optical optimization.

The strategies in this module know nothing about TestMaster, YASE, cameras,
files, or absolute machine coordinates.  They request measurements at
normalized request offsets in the fixed ``(Z1, Y1, Z2, Y2)`` order and consume
scalar scores, per-sample MAD values, and normalized offsets derived from the
actual machine readbacks.  Request offsets identify the intended probe;
readback offsets are the only coordinates used in numerical fits and gradient
estimates.  This lets the same implementation run from the Cleanroom TMPython
bridge and from the offline Alignment Lab benchmark.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import statistics
from typing import Any

import numpy as np


JsonDict = dict[str, Any]

IMPLEMENTATION_VERSION = 2
AXIS_LABELS = ("Z1", "Y1", "Z2", "Y2")
# The machine-facing optimizer deliberately stops at 0.25 um.  This is an
# exact power-of-two refinement from the 1 um starting step and does not claim
# sub-0.25 um positioning capability.
STEP_SCHEDULE_UM = (1.0, 0.5, 0.25)
FRAMES_PER_SAMPLE = 2
MAX_SAMPLES = 1600
IMPROVEMENT_FLOOR = 1e-6
MAD_MULTIPLIER = 3.0

ALGORITHM_ORDER = (
    "full_grid_81",
    "pattern_eager",
    "pattern_confidence",
    "hybrid_pattern_quadratic",
    "spsa",
    "quadratic_trust",
    "bayesian_trust",
)

_SPECS: dict[str, JsonDict] = {
    "full_grid_81": {
        "display_name": "Complete 81-cell grid",
        "summary": "Measures every -step/0/+step combination in four dimensions.",
        "probe_summary": "8 single, 24 two-axis, 32 three-axis, and 16 four-axis probes",
        "decision_summary": "Move to the confirmed grid winner; halve after one failed grid; stop after one failed minimum-step grid.",
        "recommended": False,
    },
    "pattern_eager": {
        "display_name": "Pattern: eager halve/stop",
        "summary": "Uses single-axis slopes, a combined gradient move, and diagonal fallback.",
        "probe_summary": "8 single-axis probes, then combined and optional four-axis probes",
        "decision_summary": "Halve after one failed block and stop after one failed minimum-step block.",
        "recommended": False,
    },
    "pattern_confidence": {
        "display_name": "Pattern: confidence guarded",
        "summary": "Pattern search with targeted repeats for borderline decisions.",
        "probe_summary": "Pattern probes plus candidate/centre repeats and a minimum-step guard",
        "decision_summary": "Repeat only borderline evidence; stop only after the minimum-step guard fails.",
        "recommended": False,
    },
    "hybrid_pattern_quadratic": {
        "display_name": "Hybrid pattern then quadratic",
        "summary": "Makes cheap pattern moves first and buys a quadratic model only on doubt.",
        "probe_summary": "8 single-axis probes first; optional 16 four-axis corners and model candidate",
        "decision_summary": "Review escalation separately; halve or stop only after the quadratic fallback and guard fail.",
        "recommended": True,
    },
    "spsa": {
        "display_name": "SPSA paired gradient",
        "summary": "Estimates one gradient from three random opposite four-axis pairs.",
        "probe_summary": "3 opposite measurement pairs, all normally changing four coordinates",
        "decision_summary": "Halve after a failed proposal; stop after two failed minimum-step blocks.",
        "recommended": False,
    },
    "quadratic_trust": {
        "display_name": "Quadratic trust region",
        "summary": "Fits a full local quadratic to axial and corner measurements.",
        "probe_summary": "8 single-axis probes, 16 four-axis corners, and one model candidate",
        "decision_summary": "Halve after a failed model block; stop after two failed minimum-step blocks.",
        "recommended": False,
    },
    "bayesian_trust": {
        "display_name": "Bayesian trust region",
        "summary": "Uses a Gaussian-process upper-confidence model for adaptive sampling.",
        "probe_summary": "8 single-axis seeds followed by 8 adaptive, normally four-axis probes",
        "decision_summary": "Halve after a failed acquisition block; stop after two failed minimum-step blocks.",
        "recommended": False,
    },
}


def algorithm_specs() -> tuple[JsonDict, ...]:
    """Return stable UI/contract metadata in display order."""

    return tuple(
        {"id": algorithm_id, "implementation_version": IMPLEMENTATION_VERSION, **_SPECS[algorithm_id]}
        for algorithm_id in ALGORITHM_ORDER
    )


def require_algorithm_id(value: Any) -> str:
    algorithm_id = str(value or "").strip()
    if algorithm_id not in _SPECS:
        raise ValueError(
            f"algorithm_id must be one of: {', '.join(ALGORITHM_ORDER)}"
        )
    return algorithm_id


def new_strategy_state(algorithm_id: str, seed: str) -> JsonDict:
    algorithm_id = require_algorithm_id(algorithm_id)
    if not str(seed):
        raise ValueError("strategy seed is required")
    return {
        "implementation_version": IMPLEMENTATION_VERSION,
        "algorithm_id": algorithm_id,
        "seed": str(seed),
        "step_index": 0,
        "block_serial": 0,
        "minimum_failures": 0,
        "hybrid_stage": "cheap",
        "hybrid_carry": [],
    }


def validate_strategy_state(state: JsonDict) -> None:
    require_algorithm_id(state.get("algorithm_id"))
    if _exact_integer(state.get("implementation_version"), "implementation_version") != IMPLEMENTATION_VERSION:
        raise ValueError("strategy state uses an incompatible implementation version")
    step_index = _exact_integer(state.get("step_index"), "step_index")
    if not 0 <= step_index < len(STEP_SCHEDULE_UM):
        raise ValueError("strategy state has an invalid step index")
    block_serial = _exact_integer(state.get("block_serial"), "block_serial")
    if block_serial < 0:
        raise ValueError("strategy state has an invalid block serial")
    minimum_failures = _exact_integer(state.get("minimum_failures"), "minimum_failures")
    if minimum_failures < 0:
        raise ValueError("strategy state has an invalid minimum-step failure count")
    if str(state.get("hybrid_stage") or "") not in {"cheap", "quadratic"}:
        raise ValueError("strategy state has an invalid hybrid stage")
    if not isinstance(state.get("hybrid_carry"), list):
        raise ValueError("strategy state has malformed hybrid carry data")
    if not str(state.get("seed") or ""):
        raise ValueError("strategy state has no deterministic seed")


def current_step_um(state: JsonDict) -> float:
    validate_strategy_state(state)
    return float(STEP_SCHEDULE_UM[int(state["step_index"])])


def at_minimum_step(state: JsonDict) -> bool:
    return int(state.get("step_index") or 0) >= len(STEP_SCHEDULE_UM) - 1


def max_block_samples(state: JsonDict) -> int:
    """Return a conservative complete-block sample requirement."""

    algorithm_id = require_algorithm_id(state.get("algorithm_id"))
    if algorithm_id == "full_grid_81":
        return 83
    if algorithm_id in {"pattern_eager", "pattern_confidence"}:
        return 25
    if algorithm_id == "hybrid_pattern_quadratic":
        return 23 if state.get("hybrid_stage") == "quadratic" else 12
    if algorithm_id == "spsa":
        return 10
    if algorithm_id == "quadratic_trust":
        return 28
    if algorithm_id == "bayesian_trust":
        return 19
    raise AssertionError(algorithm_id)


def new_block(state: JsonDict) -> JsonDict:
    validate_strategy_state(state)
    state["block_serial"] = int(state.get("block_serial") or 0) + 1
    algorithm_id = str(state["algorithm_id"])
    kind = (
        f"hybrid_{state.get('hybrid_stage') or 'cheap'}"
        if algorithm_id == "hybrid_pattern_quadratic"
        else algorithm_id
    )
    return {
        "algorithm_id": algorithm_id,
        "implementation_version": IMPLEMENTATION_VERSION,
        "serial": int(state["block_serial"]),
        "kind": kind,
        "step_um": current_step_um(state),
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
    if not math.isfinite(score) or not math.isfinite(mad) or mad < 0.0:
        raise ValueError("strategy observation score and MAD must be finite")
    block.setdefault("observations", []).append(
        {
            **observation,
            # Request identity is owned by the strategy.  Copy it from the
            # persisted pending request so a caller cannot relabel a probe.
            "request_id": str(pending["request_id"]),
            "role": str(pending["role"]),
            "score": score,
            "mad": mad,
            "requested_offset": requested_offset,
            "actual_offset": actual_offset,
            "movement_class": classify_offset(requested_offset),
        }
    )
    block["pending_request"] = None


def next_instruction(state: JsonDict, block: JsonDict) -> JsonDict:
    """Return the next measurement request or the completed recommendation."""

    validate_strategy_state(state)
    if str(block.get("algorithm_id")) != str(state["algorithm_id"]):
        raise ValueError("strategy block algorithm does not match strategy state")
    if _exact_integer(block.get("implementation_version"), "block.implementation_version") != IMPLEMENTATION_VERSION:
        raise ValueError("strategy block uses an incompatible implementation version")
    if block.get("pending_request"):
        return {"kind": "measure", "request": dict(block["pending_request"])}
    if block.get("recommendation"):
        return {"kind": "recommendation", "recommendation": dict(block["recommendation"])}

    algorithm_id = str(state["algorithm_id"])
    if algorithm_id == "full_grid_81":
        return _advance_full_grid(state, block)
    if algorithm_id in {"pattern_eager", "pattern_confidence"}:
        return _advance_pattern(state, block)
    if algorithm_id == "hybrid_pattern_quadratic":
        return _advance_hybrid(state, block)
    if algorithm_id == "spsa":
        return _advance_spsa(state, block)
    if algorithm_id == "quadratic_trust":
        return _advance_quadratic(state, block)
    if algorithm_id == "bayesian_trust":
        return _advance_bayesian(state, block)
    raise AssertionError(algorithm_id)


def commit_recommendation(state: JsonDict, recommendation: JsonDict) -> None:
    """Advance persistent strategy state after operator approval."""

    validate_strategy_state(state)
    action = str(recommendation.get("action") or "")
    if action == "move":
        state["minimum_failures"] = 0
        state["hybrid_stage"] = "cheap"
        state["hybrid_carry"] = []
        return
    if action == "refine":
        state["step_index"] = min(
            len(STEP_SCHEDULE_UM) - 1, int(state.get("step_index") or 0) + 1
        )
        state["minimum_failures"] = 0
        state["hybrid_stage"] = "cheap"
        state["hybrid_carry"] = []
        return
    if action == "repeat":
        state["minimum_failures"] = int(
            recommendation.get("next_minimum_failures") or 0
        )
        state["hybrid_stage"] = "cheap"
        state["hybrid_carry"] = []
        return
    if action == "escalate":
        if state["algorithm_id"] != "hybrid_pattern_quadratic":
            raise ValueError("only the hybrid strategy may escalate")
        state["hybrid_stage"] = "quadratic"
        state["hybrid_carry"] = list(recommendation.get("carry_observations") or [])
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
        "candidate_offset": None,
        "candidate_score": None,
        "next_minimum_failures": int(state.get("minimum_failures") or 0),
        "budget_exhausted": True,
    }


def _request(block: JsonDict, role: str, offset: Any) -> JsonDict:
    values = [float(value) for value in offset]
    if len(values) != 4 or not all(math.isfinite(value) for value in values):
        raise ValueError("strategy requested an invalid four-dimensional offset")
    if any(abs(value) > 1.0000001 for value in values):
        raise ValueError("strategy requested a point outside its normalized trust region")
    counter = int(block.get("request_counter") or 0) + 1
    block["request_counter"] = counter
    request = {
        "request_id": f"b{int(block['serial']):04d}-m{counter:03d}",
        "role": role,
        "offset": values,
        "movement_class": classify_offset(values),
    }
    block["pending_request"] = request
    return {"kind": "measure", "request": dict(request)}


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


def _estimated_threshold(
    observations: list[JsonDict], before: JsonDict, after: JsonDict
) -> float:
    mads = [float(value.get("mad") or 0.0) for value in observations if float(value.get("mad") or 0.0) > 0.0]
    sample_noise = MAD_MULTIPLIER * float(statistics.median(mads)) if mads else 0.0
    center_drift = abs(float(after["score"]) - float(before["score"]))
    return max(IMPROVEMENT_FLOOR, sample_noise, center_drift)


def _candidate_score(candidate: JsonDict, confirmation: JsonDict) -> float:
    return 0.5 * (float(candidate["score"]) + float(confirmation["score"]))


def _best(values: list[JsonDict]) -> JsonDict:
    if not values:
        raise ValueError("strategy has no candidate observations")
    return max(values, key=lambda value: float(value["score"]))


def _move_recommendation(
    block: JsonDict,
    candidate: JsonDict,
    candidate_score: float,
    baseline: float,
    threshold: float,
    reason: str,
) -> JsonDict:
    return _recommend(
        block,
        action="move",
        reason=reason,
        candidate_offset=list(candidate["requested_offset"]),
        candidate_score=float(candidate_score),
        baseline_score=float(baseline),
        gain=float(candidate_score - baseline),
        threshold=float(threshold),
    )


def _failure_recommendation(
    state: JsonDict,
    block: JsonDict,
    *,
    reason: str,
    baseline: float,
    candidate: JsonDict | None,
    candidate_score: float,
    threshold: float,
) -> JsonDict:
    gain = float(candidate_score - baseline)
    common = {
        "reason": reason,
        "candidate_offset": list(candidate["requested_offset"]) if candidate else None,
        "candidate_score": float(candidate_score) if candidate else None,
        "baseline_score": float(baseline),
        "gain": gain,
        "threshold": float(threshold),
    }
    if not at_minimum_step(state):
        return _recommend(
            block,
            action="refine",
            next_step_um=float(STEP_SCHEDULE_UM[int(state["step_index"]) + 1]),
            **common,
        )

    if state["algorithm_id"] in {"spsa", "quadratic_trust", "bayesian_trust"}:
        failures = int(state.get("minimum_failures") or 0) + 1
        if failures < 2:
            return _recommend(
                block,
                action="repeat",
                next_minimum_failures=failures,
                **common,
            )
        return _recommend(
            block,
            action="stop",
            next_minimum_failures=failures,
            **common,
        )
    return _recommend(block, action="stop", **common)


def _axis_offsets() -> list[list[float]]:
    result: list[list[float]] = []
    for axis in range(4):
        for sign in (-1.0, 1.0):
            offset = [0.0] * 4
            offset[axis] = sign
            result.append(offset)
    return result


def _grid_offsets() -> list[list[float]]:
    # Reflected ternary order is a four-dimensional snake: consecutive cells
    # normally change just one coordinate.  Removing the centre leaves the 80
    # required off-centre probes while avoiding the large jumps produced by a
    # plain Cartesian-product ordering.
    rows: list[tuple[float, ...]] = [()]
    for _axis in range(4):
        expanded: list[tuple[float, ...]] = []
        for index, value in enumerate((-1.0, 0.0, 1.0)):
            tail = rows if index % 2 == 0 else list(reversed(rows))
            expanded.extend((value, *item) for item in tail)
        rows = expanded
    return [list(values) for values in rows if any(values)]


def _corner_offsets() -> list[list[float]]:
    return [
        [float(value) for value in signs]
        for signs in itertools.product((-1.0, 1.0), repeat=4)
    ]


HADAMARD_DIRECTIONS = (
    (1.0, 1.0, 1.0, 1.0),
    (1.0, -1.0, 1.0, -1.0),
    (1.0, 1.0, -1.0, -1.0),
    (1.0, -1.0, -1.0, 1.0),
)


def _gradient_from_observations(
    observations: list[JsonDict],
    step_um: float,
    *,
    minimum_count: int,
    minimum_axis_rank: int = 4,
) -> np.ndarray:
    """Fit a local linear gradient at the coordinates actually read back."""

    if len(observations) < minimum_count:
        raise ValueError(f"at least {minimum_count} observations are required")
    coordinates = np.asarray(
        [value["actual_offset"] for value in observations], dtype=float
    ) * float(step_um)
    scores = np.asarray([float(value["score"]) for value in observations], dtype=float)
    design = np.column_stack((np.ones(len(coordinates)), coordinates))
    coefficients, _residuals, rank, _singular = np.linalg.lstsq(
        design, scores, rcond=None
    )
    if int(rank) < 1 + minimum_axis_rank:
        raise ValueError(
            "actual readback probes do not provide the required independent directions"
        )
    return np.asarray(coefficients[1:], dtype=float)


def _normalized_gradient_offset(gradient: np.ndarray) -> list[float] | None:
    largest = float(np.max(np.abs(gradient)))
    if largest <= 1e-15:
        return None
    return [float(value) for value in gradient / largest]


def _spsa_gradient_from_pairs(block: JsonDict) -> np.ndarray:
    """Use measured opposite-pair displacements in the SPSA estimator.

    With exact motion, ``actual_plus - actual_minus == 2 * direction`` and
    this reduces component-for-component to the benchmarked SPSA formula.
    """

    step_um = float(block["step_um"])
    gradient = np.zeros(4, dtype=float)
    for index in range(3):
        plus = _one(block, f"spsa_plus_{index}")
        minus = _one(block, f"spsa_minus_{index}")
        displacement = np.asarray(plus["actual_offset"], dtype=float) - np.asarray(
            minus["actual_offset"], dtype=float
        )
        if np.any(np.abs(displacement) <= 1e-9):
            raise ValueError(
                "SPSA pair readbacks show no usable displacement on every requested axis"
            )
        gradient += (float(plus["score"]) - float(minus["score"])) / (
            step_um * displacement
        )
    return gradient / 3.0


def _advance_full_grid(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        block["phase"] = "grid"
        data["offsets"] = _grid_offsets()
        data["cursor"] = 0
        return _request(block, "center_before", [0.0] * 4)
    if phase == "grid":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            return _request(block, "grid_probe", offsets[cursor])
        block["phase"] = "evaluate"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        probes = _observations(block, "grid_probe")
        best = _best(probes)
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        data.update({"candidate": best, "baseline": baseline, "threshold": threshold})
        if float(best["score"]) > baseline + threshold:
            block["phase"] = "confirm"
            return _request(block, "candidate_confirmation", best["requested_offset"])
        return _failure_recommendation(
            state,
            block,
            reason="complete grid found no candidate above the drift/noise threshold",
            baseline=baseline,
            candidate=best,
            candidate_score=float(best["score"]),
            threshold=threshold,
        )
    if phase == "confirm":
        candidate = dict(data["candidate"])
        confirmation = _one(block, "candidate_confirmation")
        score = _candidate_score(candidate, confirmation)
        baseline, threshold = float(data["baseline"]), float(data["threshold"])
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "grid winner confirmed"
            )
        return _failure_recommendation(
            state,
            block,
            reason="grid winner failed its independent confirmation",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid full-grid phase {phase!r}")


def _advance_pattern(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        data.update({"offsets": _axis_offsets(), "cursor": 0, "fallback": []})
        block["phase"] = "axes"
        return _request(block, "center_before", [0.0] * 4)
    if phase == "axes":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            return _request(block, "axial_probe", offsets[cursor])
        gradient = _gradient_from_observations(
            _observations(block, "axial_probe"),
            float(block["step_um"]),
            minimum_count=8,
        )
        proposed = _normalized_gradient_offset(gradient)
        if proposed is not None:
            block["phase"] = "provisional_center"
            return _request(block, "combined_gradient", proposed)
        block["phase"] = "provisional_evaluate"
        return _request(block, "center_provisional", [0.0] * 4)
    if phase == "provisional_center":
        block["phase"] = "provisional_evaluate"
        return _request(block, "center_provisional", [0.0] * 4)
    if phase == "provisional_evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_provisional")
        candidates = _observations(block, "axial_probe", "combined_gradient")
        best = _best(candidates)
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold([before, *candidates, after], before, after)
        if float(best["score"]) <= baseline + threshold:
            fallback = [
                [sign * value for value in direction]
                for direction in HADAMARD_DIRECTIONS
                for sign in (-1.0, 1.0)
            ]
            data.update({"fallback": fallback, "cursor": 0})
            block["phase"] = "fallback"
            return _advance_pattern(state, block)
        block["phase"] = "evaluate"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "fallback":
        fallback = list(data["fallback"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(fallback):
            data["cursor"] = cursor + 1
            return _request(block, "diagonal_fallback", fallback[cursor])
        block["phase"] = "evaluate"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        candidates = _observations(block, "axial_probe", "combined_gradient", "diagonal_fallback")
        best = _best(candidates)
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        data.update(
            {
                "candidate": best,
                "baseline": baseline,
                "threshold": threshold,
                "above_baseline": float(best["score"]) > baseline,
            }
        )
        if bool(data["above_baseline"]):
            block["phase"] = "confirm"
            return _request(block, "candidate_confirmation", best["requested_offset"])
        return _pattern_failed(state, block, float(best["score"]))
    if phase == "confirm":
        candidate = dict(data["candidate"])
        confirmation = _one(block, "candidate_confirmation")
        score = _candidate_score(candidate, confirmation)
        if score > float(data["baseline"]) + float(data["threshold"]):
            return _move_recommendation(
                block,
                candidate,
                score,
                float(data["baseline"]),
                float(data["threshold"]),
                "pattern candidate confirmed",
            )
        data["candidate_score"] = score
        if (
            state["algorithm_id"] == "pattern_confidence"
            and float(candidate["score"]) > float(data["baseline"]) - float(data["threshold"])
        ):
            block["phase"] = "repeat_candidate"
            return _request(block, "borderline_center_repeat", [0.0] * 4)
        return _pattern_failed(state, block, score)
    if phase == "repeat_candidate":
        block["phase"] = "repeat_evaluate"
        return _request(
            block,
            "borderline_candidate_repeat",
            data["candidate"]["requested_offset"],
        )
    if phase == "repeat_evaluate":
        before = _one(block, "center_before")
        after = _one(block, "center_after")
        repeat_center = _one(block, "borderline_center_repeat")
        repeat_candidate = _one(block, "borderline_candidate_repeat")
        candidate = dict(data["candidate"])
        baseline = statistics.mean(
            [float(before["score"]), float(after["score"]), float(repeat_center["score"])]
        )
        score = statistics.mean([float(candidate["score"]), float(repeat_candidate["score"])])
        threshold = _estimated_threshold(list(block["observations"]), before, repeat_center)
        data.update({"baseline": baseline, "threshold": threshold, "candidate_score": score})
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "borderline pattern candidate confirmed by targeted repeats"
            )
        return _pattern_failed(state, block, score)
    if phase == "guard_candidate":
        block["phase"] = "guard_evaluate"
        return _request(
            block,
            "minimum_guard_candidate",
            data["candidate"]["requested_offset"],
        )
    if phase == "guard_evaluate":
        center = _one(block, "minimum_guard_center")
        candidate_repeat = _one(block, "minimum_guard_candidate")
        candidate = dict(data["candidate"])
        after = _one(block, "center_after")
        baseline = 0.5 * (float(after["score"]) + float(center["score"]))
        score = 0.5 * (float(candidate["score"]) + float(candidate_repeat["score"]))
        threshold = _estimated_threshold([after, candidate, center, candidate_repeat], after, center)
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "minimum-step pattern guard confirmed the candidate"
            )
        return _failure_recommendation(
            state,
            block,
            reason="minimum-step candidate/centre guard found no significant gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid pattern phase {phase!r}")


def _pattern_failed(state: JsonDict, block: JsonDict, candidate_score: float) -> JsonDict:
    data = block["data"]
    if state["algorithm_id"] == "pattern_confidence" and at_minimum_step(state):
        block["phase"] = "guard_candidate"
        return _request(block, "minimum_guard_center", [0.0] * 4)
    return _failure_recommendation(
        state,
        block,
        reason="pattern block found no confirmed gain",
        baseline=float(data["baseline"]),
        candidate=dict(data["candidate"]),
        candidate_score=float(candidate_score),
        threshold=float(data["threshold"]),
    )


def _advance_hybrid(state: JsonDict, block: JsonDict) -> JsonDict:
    if str(state.get("hybrid_stage") or "cheap") == "quadratic":
        return _advance_hybrid_quadratic(state, block)
    return _advance_hybrid_cheap(state, block)


def _advance_hybrid_cheap(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        data.update({"offsets": _axis_offsets(), "cursor": 0})
        block["phase"] = "axes"
        return _request(block, "center_before", [0.0] * 4)
    if phase == "axes":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            return _request(block, "axial_probe", offsets[cursor])
        proposed = _normalized_gradient_offset(
            _gradient_from_observations(
                _observations(block, "axial_probe"),
                float(block["step_um"]),
                minimum_count=8,
            )
        )
        if proposed is not None:
            block["phase"] = "center_after"
            return _request(block, "combined_gradient", proposed)
        block["phase"] = "evaluate"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "center_after":
        block["phase"] = "evaluate"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        candidates = _observations(block, "axial_probe", "combined_gradient")
        best = _best(candidates)
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        data.update({"candidate": best, "baseline": baseline, "threshold": threshold})
        block["phase"] = "confirm"
        return _request(block, "candidate_confirmation", best["requested_offset"])
    if phase == "confirm":
        candidate = dict(data["candidate"])
        confirmation = _one(block, "candidate_confirmation")
        score = _candidate_score(candidate, confirmation)
        baseline, threshold = float(data["baseline"]), float(data["threshold"])
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "cheap hybrid pattern move confirmed"
            )
        return _recommend(
            block,
            action="escalate",
            reason="cheap hybrid block was inconclusive; collect the quadratic corner design",
            candidate_offset=list(candidate["requested_offset"]),
            candidate_score=score,
            baseline_score=baseline,
            gain=score - baseline,
            threshold=threshold,
            carry_observations=list(block["observations"]),
        )
    raise ValueError(f"invalid hybrid cheap phase {phase!r}")


def _advance_hybrid_quadratic(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        data.update({"offsets": _corner_offsets(), "cursor": 0})
        block["phase"] = "corners"
        return _request(block, "model_center_before", [0.0] * 4)
    if phase == "corners":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            return _request(block, "quadratic_corner", offsets[cursor])
        block["phase"] = "predict"
        return _request(block, "model_center_after", [0.0] * 4)
    if phase == "predict":
        carry = [dict(value) for value in list(state.get("hybrid_carry") or [])]
        fit = [
            *[value for value in carry if value.get("role") in {"center_before", "axial_probe", "combined_gradient", "center_after"}],
            *list(block["observations"]),
        ]
        proposed = quadratic_proposal(
            [value["actual_offset"] for value in fit],
            [float(value["score"]) for value in fit],
            _rng(state, block, "hybrid_quadratic_pool"),
        )
        data["fit_observations"] = fit
        block["phase"] = "evaluate"
        return _request(block, "quadratic_prediction", proposed)
    if phase == "evaluate":
        before = _one(block, "model_center_before")
        after = _one(block, "model_center_after")
        carry_candidates = [
            value
            for value in list(state.get("hybrid_carry") or [])
            if value.get("role") in {"axial_probe", "combined_gradient"}
        ]
        candidates = [
            *carry_candidates,
            *_observations(block, "quadratic_corner", "quadratic_prediction"),
        ]
        best = _best(candidates)
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold([before, *candidates, after], before, after)
        data.update({"candidate": best, "baseline": baseline, "threshold": threshold})
        block["phase"] = "confirm"
        return _request(block, "candidate_confirmation", best["requested_offset"])
    if phase == "confirm":
        candidate = dict(data["candidate"])
        confirmation = _one(block, "candidate_confirmation")
        score = _candidate_score(candidate, confirmation)
        baseline, threshold = float(data["baseline"]), float(data["threshold"])
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "hybrid quadratic candidate confirmed"
            )
        data["candidate_score"] = score
        if at_minimum_step(state):
            block["phase"] = "guard_candidate"
            return _request(block, "minimum_guard_center", [0.0] * 4)
        return _failure_recommendation(
            state,
            block,
            reason="hybrid quadratic block found no confirmed gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    if phase == "guard_candidate":
        block["phase"] = "guard_evaluate"
        return _request(
            block,
            "minimum_guard_candidate",
            data["candidate"]["requested_offset"],
        )
    if phase == "guard_evaluate":
        candidate = dict(data["candidate"])
        center = _one(block, "minimum_guard_center")
        repeat = _one(block, "minimum_guard_candidate")
        after = _one(block, "model_center_after")
        baseline = 0.5 * (float(after["score"]) + float(center["score"]))
        score = 0.5 * (float(candidate["score"]) + float(repeat["score"]))
        threshold = _estimated_threshold([after, candidate, center, repeat], after, center)
        if score > baseline + threshold:
            return _move_recommendation(
                block, candidate, score, baseline, threshold, "hybrid minimum-step guard confirmed the candidate"
            )
        return _failure_recommendation(
            state,
            block,
            reason="hybrid quadratic block and minimum-step guard found no gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid hybrid quadratic phase {phase!r}")


def _advance_spsa(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        rng = _rng(state, block, "spsa_directions")
        directions = [rng.choice((-1.0, 1.0), size=4).tolist() for _ in range(3)]
        data.update({"directions": directions, "pair": 0, "sign": 1})
        block["phase"] = "pairs"
        return _request(block, "center_before", [0.0] * 4)
    if phase == "pairs":
        pair = int(data.get("pair") or 0)
        if pair < 3:
            direction = list(data["directions"][pair])
            sign = int(data.get("sign") or 1)
            if sign > 0:
                data["sign"] = -1
                return _request(block, f"spsa_plus_{pair}", direction)
            data["sign"] = 1
            data["pair"] = pair + 1
            return _request(block, f"spsa_minus_{pair}", [-value for value in direction])
        gradient = _spsa_gradient_from_pairs(block)
        proposed = _normalized_gradient_offset(gradient) or [0.0] * 4
        data["candidate_offset"] = proposed
        block["phase"] = "center_after"
        return _request(block, "spsa_candidate", proposed)
    if phase == "center_after":
        block["phase"] = "confirm"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "confirm":
        candidate = _one(block, "spsa_candidate")
        data["candidate"] = candidate
        block["phase"] = "evaluate"
        return _request(
            block, "candidate_confirmation", candidate["requested_offset"]
        )
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        candidate, confirmation = dict(data["candidate"]), _one(block, "candidate_confirmation")
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        score = _candidate_score(candidate, confirmation)
        if score > baseline + threshold:
            return _move_recommendation(block, candidate, score, baseline, threshold, "SPSA candidate confirmed")
        return _failure_recommendation(
            state,
            block,
            reason="SPSA update found no confirmed gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid SPSA phase {phase!r}")


def quadratic_features(points: np.ndarray) -> np.ndarray:
    rows: list[list[float]] = []
    for point in np.atleast_2d(points):
        row = [1.0]
        row.extend(float(value) for value in point)
        row.extend(float(value * value) for value in point)
        row.extend(
            float(point[first] * point[second])
            for first in range(4)
            for second in range(first + 1, 4)
        )
        rows.append(row)
    return np.asarray(rows, dtype=float)


def quadratic_proposal(
    offsets: list[Any], scores: list[float], rng: np.random.Generator
) -> list[float]:
    fit_offsets = np.asarray(offsets, dtype=float)
    fit_values = np.asarray(scores, dtype=float)
    features = quadratic_features(fit_offsets)
    ridge = 1e-7 * np.eye(features.shape[1])
    coefficients = np.linalg.solve(
        features.T @ features + ridge,
        features.T @ np.log(np.clip(fit_values, 1e-8, None)),
    )
    pool = np.vstack(
        [
            np.zeros((1, 4)),
            fit_offsets,
            rng.uniform(-1.0, 1.0, size=(2500, 4)),
        ]
    )
    prediction = quadratic_features(pool) @ coefficients
    return [float(value) for value in pool[int(np.argmax(prediction))]]


def _advance_quadratic(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        data.update({"offsets": [*_axis_offsets(), *_corner_offsets()], "cursor": 0})
        block["phase"] = "design"
        return _request(block, "center_before", [0.0] * 4)
    if phase == "design":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            role = "axial_probe" if cursor < 8 else "quadratic_corner"
            return _request(block, role, offsets[cursor])
        block["phase"] = "predict"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "predict":
        fit = list(block["observations"])
        proposed = quadratic_proposal(
            [value["actual_offset"] for value in fit],
            [float(value["score"]) for value in fit],
            _rng(state, block, "quadratic_pool"),
        )
        block["phase"] = "confirm"
        return _request(block, "quadratic_prediction", proposed)
    if phase == "confirm":
        candidates = _observations(block, "axial_probe", "quadratic_corner", "quadratic_prediction")
        best = _best(candidates)
        data["candidate"] = best
        block["phase"] = "evaluate"
        return _request(block, "candidate_confirmation", best["requested_offset"])
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        candidate, confirmation = dict(data["candidate"]), _one(block, "candidate_confirmation")
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        score = _candidate_score(candidate, confirmation)
        if score > baseline + threshold:
            return _move_recommendation(block, candidate, score, baseline, threshold, "quadratic trust-region candidate confirmed")
        return _failure_recommendation(
            state,
            block,
            reason="quadratic trust-region block found no confirmed gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid quadratic phase {phase!r}")


def _gp_ucb(
    train_x: np.ndarray,
    train_y: np.ndarray,
    candidates: np.ndarray,
    *,
    noise_variance: float,
) -> np.ndarray:
    length_scale = 0.85

    def kernel(first: np.ndarray, second: np.ndarray) -> np.ndarray:
        squared = np.sum((first[:, None, :] - second[None, :, :]) ** 2, axis=2)
        return np.exp(-0.5 * squared / (length_scale**2))

    center = float(np.mean(train_y))
    scale = max(float(np.std(train_y)), 1e-4)
    normalized_y = (train_y - center) / scale
    covariance = kernel(train_x, train_x)
    covariance += max(noise_variance / (scale**2), 1e-6) * np.eye(len(train_x))
    try:
        solved = np.linalg.solve(covariance, normalized_y)
        projection = np.linalg.solve(covariance, kernel(train_x, candidates))
    except np.linalg.LinAlgError:
        covariance += 1e-5 * np.eye(len(train_x))
        solved = np.linalg.solve(covariance, normalized_y)
        projection = np.linalg.solve(covariance, kernel(train_x, candidates))
    mean = center + scale * (kernel(candidates, train_x) @ solved)
    variance = np.maximum(
        1e-9,
        1.0 - np.sum(kernel(candidates, train_x) * projection.T, axis=1),
    )
    return mean + 1.6 * scale * np.sqrt(variance)


def _advance_bayesian(state: JsonDict, block: JsonDict) -> JsonDict:
    phase = str(block.get("phase"))
    data = block.setdefault("data", {})
    if phase == "start":
        data.update({"offsets": _axis_offsets(), "cursor": 0, "acquisition": 0})
        block["phase"] = "seeds"
        return _request(block, "center_before", [0.0] * 4)
    if phase == "seeds":
        offsets = list(data["offsets"])
        cursor = int(data.get("cursor") or 0)
        if cursor < len(offsets):
            data["cursor"] = cursor + 1
            return _request(block, "bayesian_axial_seed", offsets[cursor])
        block["phase"] = "acquire"
        return _advance_bayesian(state, block)
    if phase == "acquire":
        acquisition_index = int(data.get("acquisition") or 0)
        if acquisition_index < 8:
            used = [
                np.asarray(value["actual_offset"], dtype=float)
                for value in list(block["observations"])
            ]
            rng = _rng(state, block, f"bayesian_pool_{acquisition_index}")
            pool = np.vstack(
                [rng.uniform(-1.0, 1.0, size=(900, 4)), np.asarray(_corner_offsets())]
            )
            train_x = np.asarray(used, dtype=float)
            train_y = np.asarray([float(value["score"]) for value in list(block["observations"])])
            mads = [float(value.get("mad") or 0.0) for value in list(block["observations"])]
            noise = MAD_MULTIPLIER * float(np.median(mads)) if mads else 0.0
            acquisition = _gp_ucb(
                train_x,
                train_y,
                pool,
                noise_variance=max(noise**2, 1e-10),
            )
            selected: np.ndarray | None = None
            for index in np.argsort(acquisition)[::-1]:
                proposed = pool[int(index)]
                if all(np.linalg.norm(proposed - point) > 0.05 for point in used):
                    selected = proposed
                    break
            if selected is None:
                data["acquisition"] = 8
                return _advance_bayesian(state, block)
            data["acquisition"] = acquisition_index + 1
            return _request(
                block,
                "bayesian_acquisition",
                [float(value) for value in selected],
            )
        block["phase"] = "confirm"
        return _request(block, "center_after", [0.0] * 4)
    if phase == "confirm":
        candidates = _observations(block, "bayesian_axial_seed", "bayesian_acquisition")
        best = _best(candidates)
        data["candidate"] = best
        block["phase"] = "evaluate"
        return _request(block, "candidate_confirmation", best["requested_offset"])
    if phase == "evaluate":
        before, after = _one(block, "center_before"), _one(block, "center_after")
        candidate, confirmation = dict(data["candidate"]), _one(block, "candidate_confirmation")
        baseline = 0.5 * (float(before["score"]) + float(after["score"]))
        threshold = _estimated_threshold(list(block["observations"]), before, after)
        score = _candidate_score(candidate, confirmation)
        if score > baseline + threshold:
            return _move_recommendation(block, candidate, score, baseline, threshold, "Bayesian trust-region candidate confirmed")
        return _failure_recommendation(
            state,
            block,
            reason="Bayesian trust-region block found no confirmed gain",
            baseline=baseline,
            candidate=candidate,
            candidate_score=score,
            threshold=threshold,
        )
    raise ValueError(f"invalid Bayesian phase {phase!r}")


def _rng(state: JsonDict, block: JsonDict, purpose: str) -> np.random.Generator:
    material = (
        f"{state['seed']}|{state['algorithm_id']}|{int(block['serial'])}|{purpose}"
    ).encode("utf-8")
    seed = int.from_bytes(hashlib.sha256(material).digest()[:8], "big", signed=False)
    return np.random.default_rng(seed)


def _exact_integer(value: Any, label: str) -> int:
    """Reject strings, fractions, booleans, and non-finite version counters."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be an integer number")
    numeric = float(value)
    if not math.isfinite(numeric) or not numeric.is_integer():
        raise ValueError(f"{label} must be an integer number")
    return int(numeric)


__all__ = [
    "ALGORITHM_ORDER",
    "AXIS_LABELS",
    "FRAMES_PER_SAMPLE",
    "IMPLEMENTATION_VERSION",
    "MAX_SAMPLES",
    "STEP_SCHEDULE_UM",
    "add_observation",
    "algorithm_specs",
    "at_minimum_step",
    "budget_stop_recommendation",
    "classify_offset",
    "commit_recommendation",
    "current_step_um",
    "max_block_samples",
    "new_block",
    "new_strategy_state",
    "next_instruction",
    "quadratic_features",
    "quadratic_proposal",
    "require_algorithm_id",
    "validate_strategy_state",
]
