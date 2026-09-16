"""Repository-only regression for the shared 100-turn abort checkpoint."""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402
import cleanroom_optical_strategies as strategies  # noqa: E402


def sample() -> dict[str, object]:
    return {"purpose": "optimizer_measurement"}


def state_for(algorithm_id: str, turns: int) -> dict[str, object]:
    return {
        "status": "running",
        "phase": "optimizer",
        "selection": {"algorithm_id": algorithm_id},
        "samples": [sample() for _ in range(turns)],
        "review": None,
        "review_history": [],
        "active_block": None,
        "pending_recommendation": None,
    }


def timeout_result() -> dict[str, object]:
    return {
        "action": "continue",
        "resolution": "timeout",
        "timeout_ms": optical.ABORT_COUNTDOWN_MS,
    }


def validate_every_algorithm_gets_one_checkpoint() -> None:
    original_append_event = optical.append_event
    optical.append_event = lambda _state, _event: None
    try:
        for algorithm_id in strategies.ALGORITHM_ORDER:
            state = state_for(algorithm_id, 99)
            assert optical.optimizer_turn_count(state) == 99
            assert optical.schedule_optimizer_turn_abort_checkpoint(state) is False

            state["samples"].append(sample())
            assert optical.optimizer_turn_count(state) == 100
            assert optical.schedule_optimizer_turn_abort_checkpoint(state) is True
            review = state["review"]
            assert review["kind"] == "abort_countdown"
            assert review["trigger"] == "optimizer_turn_checkpoint"
            assert review["turn_threshold"] == 100

            state["review"] = None
            optical.handle_review(
                state,
                {"review_result": timeout_result()},
                review,
            )
            assert state["phase"] == "optimizer"
            assert state["pending_recommendation"] is None
            assert state["review_history"][-1]["operator_action"] == "continue"
            assert state["review_history"][-1][
                "optimizer_turn_checkpoint_satisfied"
            ] is True
            assert optical.optimizer_abort_turn_checkpoint_completed(state) is True

            state["samples"].extend(sample() for _ in range(25))
            assert optical.schedule_optimizer_turn_abort_checkpoint(state) is False
    finally:
        optical.append_event = original_append_event


def validate_checkpoint_coalesces_with_block_review() -> None:
    state = state_for("adaptive_paired_compass", 100)
    state["phase"] = "block_review"
    state["active_block"] = {"serial": 7}
    state["pending_recommendation"] = {"action": "move"}
    assert optical.schedule_optimizer_turn_abort_checkpoint(state) is True
    review = state["review"]

    approvals: list[str] = []
    original_append_event = optical.append_event
    original_apply_recommendation = optical.apply_recommendation
    optical.append_event = lambda _state, _event: None
    optical.apply_recommendation = lambda _state, *, approval_source: approvals.append(
        approval_source
    )
    try:
        state["review"] = None
        optical.handle_review(
            state,
            {"review_result": timeout_result()},
            review,
        )
    finally:
        optical.append_event = original_append_event
        optical.apply_recommendation = original_apply_recommendation
    assert approvals == ["100_turn_checkpoint_countdown_timeout"]
    assert state["review_history"][-1]["optimizer_turn_checkpoint_satisfied"] is True


def validate_nonoptimizer_samples_do_not_count() -> None:
    state = state_for("robust_neighborhood", 99)
    state["samples"].extend(
        [
            {"purpose": "finalist_measurement"},
            {"purpose": "final_endpoint_measurement"},
        ]
    )
    assert optical.optimizer_turn_count(state) == 99
    assert optical.schedule_optimizer_turn_abort_checkpoint(state) is False


def main() -> int:
    validate_every_algorithm_gets_one_checkpoint()
    validate_checkpoint_coalesces_with_block_review()
    validate_nonoptimizer_samples_do_not_count()
    print("Optical 100-turn abort checkpoint validation passed (no hardware motion).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
