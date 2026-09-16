"""Bounded, fully measured neighborhood searches for optical alignment.

This module decides which optical measurement to request. Motion, camera
operations and actual-pose recording remain owned by the existing workflow.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import statistics
from typing import Any


JsonDict = dict[str, Any]
ROBUST_ALGORITHM_IDS = ("robust_neighborhood", "robust_wide_neighborhood")
MAX_CANDIDATES = 3
PROBES_PER_CENTER = 8


def _core():
    # The registry dispatches here lazily; avoid a module-import cycle.
    from cleanroom.domain import optical_strategies
    return optical_strategies


def initialize_state(state: JsonDict) -> None:
    state.setdefault("robust_scale_failures", 0)
    state.setdefault("robust_recovery_used", False)
    state.setdefault("robust_recovery_active", False)


def validate_state(state: JsonDict) -> None:
    core = _core()
    failures = core._exact_integer(state.get("robust_scale_failures", 0), "robust_scale_failures")
    if not 0 <= failures <= 2:
        raise ValueError("robust strategy has an invalid scale failure count")
    for key in ("robust_recovery_used", "robust_recovery_active"):
        if not isinstance(state.get(key, False), bool):
            raise ValueError(f"{key} must be boolean")
    if state.get("robust_recovery_active"):
        if state.get("algorithm_id") != "robust_wide_neighborhood":
            raise ValueError("only the wide neighborhood has coarse recovery")
        if not state.get("robust_recovery_used") or int(state.get("step_index") or 0) != 0:
            raise ValueError("active robust recovery requires its coarse scale and used marker")


def _radii(state: JsonDict) -> tuple[int, ...]:
    if state.get("algorithm_id") == "robust_wide_neighborhood" and int(state.get("step_index") or 0) == 0:
        return (1, 2, 3, 4)
    return (1, 2)


def max_block_samples(state: JsonDict) -> int:
    probes = 80 * len(_radii(state))
    # Complete poll, one initial center and one after each eight probes;
    # three candidates checked twice with a center after every visit;
    # final screen/center/confirmation/center for each candidate if earlier
    # candidates fail their final revisits.
    return probes + 1 + probes // PROBES_PER_CENTER + 8 * MAX_CANDIDATES


def _poll_plan(state: JsonDict, block: JsonDict) -> list[JsonDict]:
    serial = int(block["serial"])
    # Canonical representatives of all forty opposite pairs in {-1,0,1}^4.
    pairs = [
        direction for direction in itertools.product((-1, 0, 1), repeat=4)
        if any(direction) and next(value for value in direction if value) > 0
    ]
    material = f"{state['seed']}|{state['algorithm_id']}|{(serial - 1) // 2}"
    pairs.sort(key=lambda direction: hashlib.sha256(f"{material}|{direction}".encode()).digest())
    if serial % 2 == 0:
        pairs.reverse()
    plan: list[JsonDict] = [{"role": "center_before", "offset": [0.0] * 4}]
    probe_count = 0
    for radius in _radii(state):
        radius_pairs = pairs if radius % 2 else list(reversed(pairs))
        for pair_index, direction in enumerate(radius_pairs):
            first = 1 if (serial + pair_index + radius) % 2 else -1
            for sign in (first, -first):
                plan.append({
                    "role": "radius1_probe" if radius == 1 else "radius2_probe",
                    "offset": [float(radius * sign * value) for value in direction],
                    "mode_id": "physical_" + "_".join(str(value) for value in direction),
                    "radius": radius,
                    "sign": sign,
                })
                probe_count += 1
                if probe_count % PROBES_PER_CENTER == 0:
                    plan.append({"role": f"center_poll_{probe_count:03d}", "offset": [0.0] * 4})
    return plan


def _observations(block: JsonDict, *roles: str) -> list[JsonDict]:
    allowed = set(roles)
    return [value for value in block["observations"] if not allowed or value["role"] in allowed]


def _gain(block: JsonDict, observation: JsonDict) -> float:
    core = _core()
    return math.log(core._comparison_score(observation)) - core._center_baseline(block, observation)[0]


def _center_sigma(block: JsonDict) -> float:
    core = _core()
    centers = [value for value in block["observations"]
               if str(value["role"]).startswith("center_") and not core._is_low_flux_censored(value)]
    components = [core.IMPROVEMENT_FLOOR / core.SIGMA_MULTIPLIER]
    supplied = [core._log_standard_error(value) for value in centers]
    if supplied:
        components.append(statistics.median(supplied))
    residuals = []
    for left, middle, right in zip(centers, centers[1:], centers[2:]):
        fraction = (middle["observation_index"] - left["observation_index"]) / (
            right["observation_index"] - left["observation_index"]
        )
        predicted = (1 - fraction) * math.log(left["score"]) + fraction * math.log(right["score"])
        residuals.append(abs(math.log(middle["score"]) - predicted))
    if residuals:
        components.append(core.MAD_TO_SIGMA * statistics.median(residuals))
    return float(max(components))


def _local_repeat_sigma(block: JsonDict, observation: JsonDict) -> float:
    core = _core()
    target = tuple(observation["requested_offset"])
    repeated = [value for value in block["observations"]
                if not str(value["role"]).startswith("center_")
                and tuple(value["requested_offset"]) == target
                and not core._is_low_flux_censored(value)]
    gains = [_gain(block, value) for value in repeated]
    return max((abs(right - left) / math.sqrt(2) for left, right in zip(gains, gains[1:])), default=0.0)


def _evidence(block: JsonDict, observation: JsonDict) -> tuple[float, float]:
    core = _core()
    baseline_error = core._center_baseline(block, observation)[1]
    empirical = max(_center_sigma(block), _local_repeat_sigma(block, observation))
    sigma = math.sqrt(core._log_standard_error(observation) ** 2 + baseline_error ** 2 + empirical ** 2)
    return _gain(block, observation), max(core.IMPROVEMENT_FLOOR, core.SIGMA_MULTIPLIER * sigma)


def _rank(block: JsonDict, evaluated: list[tuple[JsonDict, float, float]]) -> list[JsonDict]:
    """Rank credible improvements first, using the actual-motion tie break."""
    core = _core()
    remaining = list(evaluated)
    ranked = []
    while remaining:
        # A large error bar must not let a nearby, unimproved probe displace a
        # measured improvement from the bounded shortlist. Keep uncertain
        # candidates available to fill slots after all credible improvements.
        credible = [entry for entry in remaining if entry[1] > entry[2]]
        pool = credible or remaining
        highest = max(gain for _value, gain, _threshold in pool)
        threshold = max(bound for _value, gain, bound in pool if abs(gain - highest) <= 1e-15)
        tied = [value for value, gain, bound in pool if highest - gain <= max(threshold, bound)]
        selected = min(tied, key=lambda value: core._candidate_tie_key(block, value))
        ranked.append(selected)
        target = tuple(selected["requested_offset"])
        remaining = [entry for entry in remaining if tuple(entry[0]["requested_offset"]) != target]
    return ranked


def _candidate_plan(block: JsonDict) -> list[JsonDict]:
    candidates = block["data"]["robust_candidates"]
    plan = []
    for round_name, order in (("forward", candidates), ("reverse", list(reversed(candidates)))):
        for candidate in order:
            plan.extend([
                {"role": f"robust_candidate_{round_name}", "offset": candidate["requested_offset"],
                 "source_request_id": candidate["request_id"]},
                {"role": f"center_candidate_{round_name}_{candidate['request_id']}", "offset": [0.0] * 4},
            ])
    return plan


def _confirmed_candidates(block: JsonDict) -> list[JsonDict]:
    core = _core()
    evaluated = []
    for candidate in block["data"]["robust_candidates"]:
        repeats = [value for value in _observations(block, "robust_candidate_forward", "robust_candidate_reverse")
                   if value.get("source_request_id") == candidate["request_id"]]
        if len(repeats) != 2 or any(core._is_low_flux_censored(value) for value in repeats):
            continue
        evidence = [_evidence(block, value) for value in repeats]
        if all(gain > threshold for gain, threshold in evidence):
            evaluated.append((repeats[-1], min(gain for gain, _ in evidence), max(bound for _, bound in evidence)))
    return _rank(block, evaluated)


def _failure(state: JsonDict, block: JsonDict, **common: Any) -> JsonDict:
    core = _core()
    failures = int(state.get("robust_scale_failures", 0)) + 1
    minimum = core.at_minimum_step(state)
    extra = {"next_scale_failures": failures, "next_minimum_failures": failures if minimum else 0}
    if failures < 2:
        return core._recommend(block, action="repeat", **extra, **common)
    if state.get("robust_recovery_active"):
        return core._recommend(block, action="stop", coarse_recovery_exhausted=True, **extra, **common)
    if not minimum:
        extra.update(next_scale_failures=0, next_minimum_failures=0)
        return core._recommend(block, action="refine",
                               next_step_um=core.STEP_SCHEDULE_UM[int(state["step_index"]) + 1], **extra, **common)
    if state["algorithm_id"] == "robust_wide_neighborhood" and not state.get("robust_recovery_used", False):
        extra.update(next_scale_failures=0, next_minimum_failures=0)
        return core._recommend(block, action="repeat", next_step_um=core.STEP_SCHEDULE_UM[0],
                               recovery_started=True, **extra, **common)
    return core._recommend(block, action="stop", **extra, **common)


def _failed_common(block: JsonDict, reason: str) -> JsonDict:
    centers = [value for value in block["observations"] if str(value["role"]).startswith("center_")]
    return {
        "reason": reason, "candidate_offset": None, "candidate_actual_offset": None,
        "candidate_score": None, "baseline_score": centers[-1]["score"],
        "gain": 0.0, "threshold": 0.0, "gain_space": "natural_log_ratio",
        "confirmation_required": True, "confirmation_passed": False,
        "candidate_source_request_ids": [], "candidate_composition": [],
        "candidate_improvement_eligible": False, "candidate_low_flux_censored": False,
        "empirical_sigma_log": _center_sigma(block),
        "complete_neighborhood_poll": True,
    }


def _set_final_candidate(block: JsonDict, index: int) -> None:
    data = block["data"]
    winner = data["robust_confirmed_candidates"][index]
    data["robust_confirmed_index"] = index
    data["robust_winner"] = winner
    target = list(winner["requested_offset"])
    metadata = {"source_request_ids": [winner["source_request_id"]],
                "composition": ["directly_measured_neighborhood"]}
    data["robust_plan"] = [
        {"role": "candidate_screen", "offset": target, **metadata},
        {"role": "center_after_screen", "offset": [0.0] * 4},
        {"role": "candidate_confirmation", "offset": target, **metadata},
        {"role": "center_confirmation", "offset": [0.0] * 4},
    ]
    data["robust_plan_index"] = 0
    block["phase"] = "robust_final_confirmation"


def _finish(state: JsonDict, block: JsonDict) -> JsonDict:
    core = _core()
    source = core._one(block, "candidate_screen")
    confirmation = core._one(block, "candidate_confirmation")
    screen_gain, screen_threshold = _evidence(block, source)
    gain, threshold = _evidence(block, confirmation)
    censored = core._is_low_flux_censored(source) or core._is_low_flux_censored(confirmation)
    passed = not censored and screen_gain > screen_threshold and gain > threshold
    candidate = block["data"]["robust_winner"]
    common = {
        "reason": ("complete neighborhood and independent candidate revisits confirmed improvement" if passed
                   else "the final candidate revisit did not clear the drift/noise envelope"),
        "candidate_offset": list(confirmation["requested_offset"]),
        "candidate_actual_offset": list(confirmation["actual_offset"]),
        "candidate_score": float(confirmation["score"]),
        "baseline_score": float(core._one(block, "center_confirmation")["score"]),
        "gain": min(screen_gain, gain), "threshold": max(screen_threshold, threshold),
        "gain_space": "natural_log_ratio", "screen_gain_log_ratio": screen_gain,
        "screen_threshold_log_ratio": screen_threshold, "confirmation_gain_log_ratio": gain,
        "confirmation_threshold_log_ratio": threshold, "confirmation_required": True,
        "confirmation_passed": passed, "candidate_improvement_eligible": True,
        "candidate_low_flux_censored": censored,
        "candidate_source_request_ids": [candidate["source_request_id"]],
        "candidate_composition": ["directly_measured_neighborhood"],
        "candidate_screen_score_upper_bound_3sigma": source.get("score_upper_bound_3sigma"),
        "candidate_confirmation_score_upper_bound_3sigma": confirmation.get("score_upper_bound_3sigma"),
        "empirical_sigma_log": max(_center_sigma(block), _local_repeat_sigma(block, confirmation)),
        "complete_neighborhood_poll": True,
    }
    if passed:
        return core._recommend(block, action="move", **common)
    data = block["data"]
    data.setdefault("robust_final_candidate_failures", []).append({
        "source_request_id": candidate["source_request_id"],
        "screen_request_id": source["request_id"],
        "confirmation_request_id": confirmation["request_id"],
        **common,
    })
    next_index = int(data["robust_confirmed_index"]) + 1
    if next_index < len(data["robust_confirmed_candidates"]):
        _set_final_candidate(block, next_index)
        return next_instruction(state, block)
    return _failure(state, block, **common)


def next_instruction(state: JsonDict, block: JsonDict) -> JsonDict:
    core = _core()
    initialize_state(state)
    validate_state(state)
    if block.get("pending_request"):
        return {"kind": "measure", "request": dict(block["pending_request"])}
    if block.get("recommendation"):
        return {"kind": "recommendation", "recommendation": dict(block["recommendation"])}
    data = block.setdefault("data", {})
    if block.get("phase") == "start":
        data["robust_plan"] = _poll_plan(state, block)
        data["robust_plan_index"] = 0
        block["phase"] = "robust_poll"
    while True:
        plan = data["robust_plan"]
        index = int(data["robust_plan_index"])
        if index < len(plan):
            entry = dict(plan[index])
            data["robust_plan_index"] = index + 1
            role, offset = entry.pop("role"), entry.pop("offset")
            if role == "candidate_confirmation":
                entry["source_request_id"] = core._one(block, "candidate_screen")["request_id"]
            return core._request(block, role, offset, **entry)
        if block["phase"] == "robust_poll":
            eligible = [value for value in _observations(block, "radius1_probe", "radius2_probe")
                        if not core._is_low_flux_censored(value)]
            candidates = _rank(block, [(value, *_evidence(block, value)) for value in eligible])[:MAX_CANDIDATES]
            data["robust_candidates"] = candidates
            if not candidates:
                return _failure(state, block, **_failed_common(block, "complete neighborhood has no detectable off-center candidate"))
            data["robust_plan"] = _candidate_plan(block)
            block["phase"] = "robust_candidate_checks"
        elif block["phase"] == "robust_candidate_checks":
            confirmed = _confirmed_candidates(block)
            data["robust_confirmed_candidates"] = confirmed
            if not confirmed:
                return _failure(state, block, **_failed_common(block, "no candidate passed both independent neighborhood revisits"))
            _set_final_candidate(block, 0)
        elif block["phase"] == "robust_final_confirmation":
            return _finish(state, block)
        else:
            raise ValueError(f"invalid robust neighborhood phase {block.get('phase')!r}")
        data["robust_plan_index"] = 0


def commit_recommendation(state: JsonDict, recommendation: JsonDict) -> None:
    core = _core()
    initialize_state(state)
    validate_state(state)
    action = str(recommendation.get("action") or "")
    if action == "move":
        if recommendation.get("next_step_um") is not None:
            raise ValueError("a robust accepted move keeps its current step size")
        state.update(robust_scale_failures=0, minimum_failures=0, robust_recovery_active=False)
    elif action == "stop" and recommendation.get("budget_exhausted") is True:
        # The shared orchestration budget may stop before another complete
        # block starts; that is not another failed neighborhood search.
        return
    elif action in {"repeat", "refine", "stop"}:
        failures = core._exact_integer(recommendation.get("next_scale_failures"), "next_scale_failures")
        minimum_failures = core._exact_integer(recommendation.get("next_minimum_failures"), "next_minimum_failures")
        if recommendation.get("recovery_started") is True:
            if action != "repeat" or state["algorithm_id"] != "robust_wide_neighborhood" or state["robust_recovery_used"]:
                raise ValueError("invalid robust coarse recovery recommendation")
            if float(recommendation.get("next_step_um")) != core.STEP_SCHEDULE_UM[0]:
                raise ValueError("coarse recovery must restart at the initial step")
            state.update(step_index=0, robust_recovery_used=True, robust_recovery_active=True)
        elif action == "refine":
            expected_index = int(state["step_index"]) + 1
            if expected_index >= len(core.STEP_SCHEDULE_UM) or float(recommendation.get("next_step_um")) != core.STEP_SCHEDULE_UM[expected_index]:
                raise ValueError("invalid robust refinement step")
            state["step_index"] = expected_index
        elif recommendation.get("next_step_um") is not None:
            raise ValueError("only robust refinement or coarse recovery can change step")
        state.update(robust_scale_failures=failures, minimum_failures=minimum_failures)
    else:
        raise ValueError(f"unsupported robust recommendation {action!r}")
    validate_state(state)
