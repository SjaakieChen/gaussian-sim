from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

import pytest
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "cleanroom code" / "python_env"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_strategies as strategies  # noqa: E402


def collect_block(
    state: dict[str, object],
    score=lambda offset: 1.0 - 0.01 * sum(value * value for value in offset),
) -> tuple[dict[str, object], dict[str, object]]:
    block = strategies.new_block(state)
    while True:
        instruction = strategies.next_instruction(state, block)
        if instruction["kind"] == "recommendation":
            return block, instruction["recommendation"]
        request = instruction["request"]
        strategies.add_observation(
            block,
            {
                "request_id": request["request_id"],
                "requested_offset": request["offset"],
                "actual_offset": request["offset"],
                "score": float(score(request["offset"])),
                "mad": 0.0,
            },
        )


def roles(block: dict[str, object]) -> Counter[str]:
    return Counter(value["role"] for value in block["observations"])


def test_registry_has_exact_seven_stable_ids_and_recommended_hybrid_only() -> None:
    specs = strategies.algorithm_specs()
    assert tuple(spec["id"] for spec in specs) == strategies.ALGORITHM_ORDER
    assert len(specs) == 7
    assert [spec["id"] for spec in specs if spec["recommended"]] == ["hybrid_pattern_quadratic"]
    assert strategies.STEP_SCHEDULE_UM == (1.0, 0.5, 0.25)


def test_full_grid_contains_exactly_80_off_centre_snake_probes() -> None:
    state = strategies.new_strategy_state("full_grid_81", "grid")
    block, recommendation = collect_block(state, score=lambda _offset: 1.0)
    probes = [value for value in block["observations"] if value["role"] == "grid_probe"]
    assert len(probes) == 80
    assert len({tuple(value["requested_offset"]) for value in probes}) == 80
    assert all(any(value["requested_offset"]) for value in probes)
    classes = Counter(value["movement_class"] for value in probes)
    assert classes == {
        "single_axis": 8,
        "pure_z_common_pair": 2,
        "pure_z_differential_pair": 2,
        "pure_y_common_pair": 2,
        "pure_y_differential_pair": 2,
        "mixed_two_axis": 16,
        "three_axis": 32,
        "four_axis": 16,
    }
    adjacent_changes = [
        sum(
            a != b
            for a, b in zip(
                left["requested_offset"], right["requested_offset"]
            )
        )
        for left, right in zip(probes, probes[1:])
    ]
    assert sum(change == 1 for change in adjacent_changes) >= 77
    assert recommendation["action"] == "refine"


def test_pattern_probe_composition_and_conditional_diagonal_fallback() -> None:
    eager = strategies.new_strategy_state("pattern_eager", "pattern")
    improving, _ = collect_block(eager, score=lambda o: 1.0 + 0.1 * sum(o))
    improving_roles = roles(improving)
    assert improving_roles["axial_probe"] == 8
    assert improving_roles["combined_gradient"] == 1
    assert improving_roles["diagonal_fallback"] == 0

    flat = strategies.new_strategy_state("pattern_eager", "pattern")
    fallback, _ = collect_block(flat, score=lambda _o: 1.0)
    fallback_roles = roles(fallback)
    assert fallback_roles["axial_probe"] == 8
    assert fallback_roles["diagonal_fallback"] == 8
    assert all(
        value["movement_class"] == "four_axis"
        for value in fallback["observations"]
        if value["role"] == "diagonal_fallback"
    )


def test_confidence_strategy_uses_minimum_step_candidate_centre_guard() -> None:
    state = strategies.new_strategy_state("pattern_confidence", "guard")
    state["step_index"] = len(strategies.STEP_SCHEDULE_UM) - 1
    block, recommendation = collect_block(state, score=lambda _o: 1.0)
    block_roles = roles(block)
    assert block_roles["minimum_guard_center"] == 1
    assert block_roles["minimum_guard_candidate"] == 1
    assert recommendation["action"] == "stop"


def test_hybrid_reviews_cheap_escalation_before_separate_16_corner_block() -> None:
    state = strategies.new_strategy_state("hybrid_pattern_quadratic", "hybrid")
    cheap, escalation = collect_block(state, score=lambda _o: 1.0)
    assert roles(cheap)["axial_probe"] == 8
    assert escalation["action"] == "escalate"
    strategies.commit_recommendation(state, escalation)
    quadratic, _ = collect_block(state, score=lambda _o: 1.0)
    assert quadratic["kind"] == "hybrid_quadratic"
    assert roles(quadratic)["quadratic_corner"] == 16
    assert all(
        value["movement_class"] == "four_axis"
        for value in quadratic["observations"]
        if value["role"] == "quadratic_corner"
    )


def test_spsa_has_three_deterministic_opposite_four_axis_pairs() -> None:
    state = strategies.new_strategy_state("spsa", "spsa")
    block, _ = collect_block(state, score=lambda o: 1.0 + 0.05 * sum(o))
    for index in range(3):
        plus = next(value for value in block["observations"] if value["role"] == f"spsa_plus_{index}")
        minus = next(value for value in block["observations"] if value["role"] == f"spsa_minus_{index}")
        assert plus["requested_offset"] == [
            -value for value in minus["requested_offset"]
        ]
        assert plus["movement_class"] == minus["movement_class"] == "four_axis"


def test_quadratic_and_bayesian_exact_seed_compositions() -> None:
    quadratic, _ = collect_block(strategies.new_strategy_state("quadratic_trust", "quad"))
    assert roles(quadratic)["axial_probe"] == 8
    assert roles(quadratic)["quadratic_corner"] == 16
    assert roles(quadratic)["quadratic_prediction"] == 1

    bayesian, _ = collect_block(strategies.new_strategy_state("bayesian_trust", "bayes"))
    assert roles(bayesian)["bayesian_axial_seed"] == 8
    assert roles(bayesian)["bayesian_acquisition"] == 8
    assert all(
        value["movement_class"] == "four_axis"
        for value in bayesian["observations"]
        if value["role"] == "bayesian_acquisition"
    )


@pytest.mark.parametrize("algorithm", ["spsa", "quadratic_trust", "bayesian_trust"])
def test_seeded_strategy_resume_is_json_deterministic(algorithm: str) -> None:
    state = strategies.new_strategy_state(algorithm, "resume-seed")
    block = strategies.new_block(state)
    # Stop immediately before each algorithm's seeded calculation: SPSA's
    # first direction, the quadratic candidate pool, or the first Bayesian
    # acquisition.
    measurements_before_seeded_decision = {
        "spsa": 1,
        "quadratic_trust": 26,
        "bayesian_trust": 9,
    }[algorithm]
    for _ in range(measurements_before_seeded_decision):
        request = strategies.next_instruction(state, block)["request"]
        strategies.add_observation(
            block,
            {
                "request_id": request["request_id"],
                "requested_offset": request["offset"],
                "actual_offset": request["offset"],
                "score": 1.0,
                "mad": 0.0,
            },
        )
    resumed_state = json.loads(json.dumps(state))
    resumed_block = json.loads(json.dumps(block))
    assert strategies.next_instruction(state, block) == strategies.next_instruction(resumed_state, resumed_block)


def test_budget_check_stops_before_starting_an_incomplete_block() -> None:
    state = strategies.new_strategy_state("full_grid_81", "budget")
    required = strategies.max_block_samples(state)
    recommendation = strategies.budget_stop_recommendation(state, required - 1)
    assert recommendation["action"] == "stop"
    assert recommendation["budget_exhausted"] is True
    assert str(required) in recommendation["reason"]


def test_current_observation_contract_requires_distinct_requested_and_actual_offsets() -> None:
    state = strategies.new_strategy_state("pattern_eager", "readbacks")
    block = strategies.new_block(state)
    request = strategies.next_instruction(state, block)["request"]
    with pytest.raises(ValueError, match="requested_offset"):
        strategies.add_observation(
            block,
            {
                "request_id": request["request_id"],
                "offset": request["offset"],
                "score": 1.0,
                "mad": 0.0,
            },
        )


def test_gradient_fit_uses_actual_readback_coordinates() -> None:
    expected = np.asarray([2.0, -3.0, 0.5, 4.0])
    observations = []
    for axis in range(4):
        for sign, scale in ((-1.0, 0.8), (1.0, 1.15)):
            actual = [0.0] * 4
            actual[axis] = sign * scale
            observations.append(
                {
                    "actual_offset": actual,
                    "score": 10.0 + float(np.dot(expected, actual)),
                }
            )
    fitted = strategies._gradient_from_observations(  # noqa: SLF001
        observations, 1.0, minimum_count=8
    )
    assert fitted == pytest.approx(expected)


def test_spsa_readback_estimator_reduces_to_benchmarked_exact_motion_formula() -> None:
    directions = (
        np.asarray([1.0, 1.0, -1.0, -1.0]),
        np.asarray([1.0, -1.0, 1.0, -1.0]),
        np.asarray([-1.0, 1.0, 1.0, -1.0]),
    )
    differences = (0.4, -0.2, 0.8)
    observations = []
    for index, (direction, difference) in enumerate(zip(directions, differences)):
        observations.extend(
            (
                {
                    "role": f"spsa_plus_{index}",
                    "actual_offset": direction.tolist(),
                    "score": 1.0 + difference,
                },
                {
                    "role": f"spsa_minus_{index}",
                    "actual_offset": (-direction).tolist(),
                    "score": 1.0,
                },
            )
        )
    block = {"step_um": 0.5, "observations": observations}
    measured = strategies._spsa_gradient_from_pairs(block)  # noqa: SLF001
    expected = sum(
        difference / (2.0 * 0.5) * direction
        for direction, difference in zip(directions, differences)
    ) / 3.0
    assert measured == pytest.approx(expected)


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        ([1, 0, 0, 0], "single_axis"),
        ([1, 0, 1, 0], "pure_z_common_pair"),
        ([1, 0, -1, 0], "pure_z_differential_pair"),
        ([0, 1, 0, 1], "pure_y_common_pair"),
        ([0, 1, 0, -1], "pure_y_differential_pair"),
        ([1, 1, 0, 0], "mixed_two_axis"),
        ([1, 1, 1, 0], "three_axis"),
        ([1, 1, 1, 1], "four_axis"),
    ],
)
def test_probe_classification_makes_single_and_pair_motion_explicit(offset: list[int], expected: str) -> None:
    assert strategies.classify_offset(offset) == expected


def test_all_strategies_complete_same_synthetic_hill_and_stop_at_point_25() -> None:
    widths = (2.0, 1.5, 2.2, 1.7)
    for algorithm in strategies.ALGORITHM_ORDER:
        state = strategies.new_strategy_state(algorithm, "shared-hill")
        pose = [1.2, -0.7, 0.8, -1.1]
        samples = 0
        for _decision in range(100):
            assert samples + strategies.max_block_samples(state) <= strategies.MAX_SAMPLES
            block, recommendation = collect_block(
                state,
                score=lambda offset, p=pose, step=strategies.current_step_um(state): math.exp(
                    -sum(((p[i] + step * offset[i]) / widths[i]) ** 2 for i in range(4))
                ),
            )
            samples += len(block["observations"])
            if recommendation["action"] == "move":
                pose = [
                    pose[i] + recommendation["step_um"] * recommendation["candidate_offset"][i]
                    for i in range(4)
                ]
            strategies.commit_recommendation(state, recommendation)
            if recommendation["action"] == "stop":
                break
        else:
            pytest.fail(f"{algorithm} did not stop")
        assert strategies.current_step_um(state) == 0.25
        assert samples <= strategies.MAX_SAMPLES
