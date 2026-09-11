"""Current optimizer-strategy parity for the universal template runtime."""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import pytest


STANDARD_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = STANDARD_ROOT.parent
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

import cleanroom_optical_strategies as strategies


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _collect_flat_block(algorithm_id: str) -> tuple[dict, dict]:
    state = strategies.new_strategy_state(algorithm_id, "template-parity")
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
                "score": 1.0,
                "mad": 0.0,
                "standard_error": 0.0,
            },
        )


def test_strategy_module_resolves_to_the_working_kernel() -> None:
    assert Path(strategies.__file__).resolve() == (
        PYTHON_ROOT / "cleanroom_optical_strategies.py"
    ).resolve()


def test_registry_exposes_only_the_two_current_v5_strategies() -> None:
    specs = strategies.algorithm_specs()
    assert strategies.IMPLEMENTATION_VERSION == 5
    assert strategies.FRAMES_PER_SAMPLE == 3
    assert strategies.ALGORITHM_ORDER == (
        "adaptive_paired_compass",
        "balanced_two_radius_compass",
    )
    assert tuple(value["id"] for value in specs) == strategies.ALGORITHM_ORDER
    assert [value["id"] for value in specs if value["recommended"]] == [
        "adaptive_paired_compass"
    ]
    assert all(value["implementation_version"] == 5 for value in specs)

    retired = (
        "pattern_bracketed_fast",
        "full_grid_81",
        "pattern_eager",
        "pattern_confidence",
        "hybrid_pattern_quadratic",
        "spsa",
        "quadratic_trust",
        "bayesian_trust",
    )
    for algorithm_id in retired:
        with pytest.raises(ValueError, match="algorithm_id must be one of"):
            strategies.require_algorithm_id(algorithm_id)


@pytest.mark.parametrize(
    ("algorithm_id", "radius2_count", "placement_count"),
    (
        ("adaptive_paired_compass", 0, 14),
        ("balanced_two_radius_compass", 8, 22),
    ),
)
def test_flat_blocks_are_paired_bounded_and_refine(
    algorithm_id: str, radius2_count: int, placement_count: int
) -> None:
    block, recommendation = _collect_flat_block(algorithm_id)
    observed = list(block["observations"])
    roles = Counter(value["role"] for value in observed)
    expected_modes = {name for name, _vector in strategies.COMPASS_MODE_BASIS}

    radius1 = [value for value in observed if value["role"] == "radius1_probe"]
    radius2 = [value for value in observed if value["role"] == "radius2_probe"]
    assert len(radius1) == 8
    assert {value["mode_id"] for value in radius1} == expected_modes
    for mode_id in expected_modes:
        signs = {
            int(value["sign"])
            for value in radius1
            if value["mode_id"] == mode_id
        }
        assert signs == {-1, 1}
    assert len(radius2) == radius2_count
    assert roles["center_before"] == roles["center_mid"] == 1
    assert roles["center_after"] == roles["center_confirmation"] == 1
    assert roles["candidate_screen"] == roles["candidate_confirmation"] == 1
    assert len(observed) == placement_count
    assert all(
        max(abs(float(component)) for component in value["requested_offset"])
        <= strategies.MAX_REQUEST_COMPONENT
        for value in radius1 + radius2
    )
    assert recommendation["action"] == "refine"
    assert recommendation["confirmation_required"] is True
    assert recommendation["confirmation_passed"] is False


@pytest.mark.parametrize("algorithm_id", strategies.ALGORITHM_ORDER)
def test_pending_request_resume_is_json_deterministic(algorithm_id: str) -> None:
    state = strategies.new_strategy_state(algorithm_id, "resume-parity")
    block = strategies.new_block(state)
    first = strategies.next_instruction(state, block)
    resumed_state = json.loads(json.dumps(state))
    resumed_block = json.loads(json.dumps(block))
    assert strategies.next_instruction(resumed_state, resumed_block) == first
    assert resumed_state == state
    assert resumed_block == block
