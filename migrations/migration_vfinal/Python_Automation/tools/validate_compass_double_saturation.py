"""Repository-only regression for Compass double-saturation rebasing."""

from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402
import cleanroom_optical_strategies as strategies  # noqa: E402


def snapshot(
    *, z1: float = 20.0, y1: float = 10.0, z2: float = 40.0, y2: float = 30.0
) -> dict[str, object]:
    return {
        "camera": {
            "machine_x_um": 1.0,
            "machine_y_um": 2.0,
            "machine_z_um": 3.0,
        },
        "tower_1": {
            "machine_x_um": 4.0,
            "machine_y_um": y1,
            "machine_z_um": z1,
        },
        "tower_2": {
            "machine_x_um": 5.0,
            "machine_y_um": y2,
            "machine_z_um": z2,
        },
        "zoom": {"zoom_um": 6000.0},
    }


def compass_probe_fixture(
    algorithm_id: str = "adaptive_paired_compass",
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    strategy_state = strategies.new_strategy_state(algorithm_id, "double-saturation-test")
    block = strategies.new_block(strategy_state)
    center_machine = snapshot()
    center_pose = optical.stage_pose(center_machine)
    block["center_pose"] = center_pose
    center_request = strategies.next_instruction(strategy_state, block)["request"]
    strategies.add_observation(
        block,
        {
            "request_id": center_request["request_id"],
            "requested_offset": center_request["offset"],
            "actual_offset": center_request["offset"],
            "score": 10.0,
            "mad": 0.0,
            "standard_error": 0.0,
            "pose": center_pose,
        },
    )
    probe_request = strategies.next_instruction(strategy_state, block)["request"]
    step = float(block["step_um"])
    probe_pose = {
        stage: float(center_pose[stage]) + step * float(probe_request["offset"][index])
        for index, stage in enumerate(optical.OPTIMIZER_AXIS_ORDER)
    }
    probe_machine = snapshot(
        z1=probe_pose["Align_Z1"],
        y1=probe_pose["Align_Y1"],
        z2=probe_pose["Align_Z2"],
        y2=probe_pose["Align_Y2"],
    )
    pending = {
        "kind": "sample",
        "purpose": "optimizer_measurement",
        "meta": {
            "measurement_request": probe_request,
            "requested_target_pose": probe_pose,
        },
        "frame_count": 0,
        "frames": [],
    }
    state = {
        "selection": {"algorithm_id": algorithm_id},
        "strategy_state": strategy_state,
        "active_block": block,
        "accepted_center_pose": center_pose,
        "accepted_center_score": 10.0,
        "best_confirmed_pose": center_pose,
        "best_confirmed_score": 10.0,
        "best_observed_pose": center_pose,
        "best_observed_score": 10.0,
        "last_machine_positions_um": probe_machine,
        "pre_position_committed": True,
        "pending_operation": pending,
        "pending_recommendation": None,
        "review": None,
        "queue": [],
        "samples": [],
        "compass_saturation_rebases": [],
        "compass_saturation_rebase_pending_confirmation": None,
        "exposure_control": optical.default_exposure_control(),
    }
    return state, pending, probe_machine


def validate_compass_double_saturation_rebase(algorithm_id: str) -> None:
    state, pending, probe_machine = compass_probe_fixture(algorithm_id)
    events: list[dict[str, object]] = []
    originals = {
        "append_event": optical.append_event,
        "persist_state": optical.persist_state,
        "retain_bounded_frame_snapshots": optical.retain_bounded_frame_snapshots,
        "sha256_file": optical.sha256_file,
    }
    optical.append_event = lambda _state, event: events.append(event)
    optical.persist_state = lambda _state, _params: None
    optical.retain_bounded_frame_snapshots = lambda *_args, **_kwargs: None
    optical.sha256_file = lambda _path: "0" * 64
    try:
        first = optical.record_rejected_optical_frame(
            state,
            {},
            pending,
            image_path=Path("unused.bmp"),
            actual_positions=probe_machine,
            analog={"camera_exposure": 10000.0},
            analysis={"saturated_pixel_count": 12},
            invalid_reasons=["saturated_roi_pixels"],
            setting_evidence={"mismatch_fields": []},
        )
        assert first["action"] == "set_exposure"
        assert first["target_exposure"] == 5000.0
        assert pending["same_position_compass_saturation_count"] == 1
        assert state["queue"][0] is pending

        state["pending_operation"] = state["queue"].pop(0)
        second = optical.record_rejected_optical_frame(
            state,
            {},
            pending,
            image_path=Path("unused.bmp"),
            actual_positions=probe_machine,
            analog={"camera_exposure": 5000.0},
            analysis={"saturated_pixel_count": 12},
            invalid_reasons=["saturated_roi_pixels"],
            setting_evidence={"mismatch_fields": []},
        )
        assert second["action"] == "frame_recorded"
        assert second["compass_saturation_rebased"] is True
        assert second["compass_saturation_count"] == 2
        assert state["exposure_control"]["reduction_count"] == 1
        rebase = state["compass_saturation_rebases"][-1]
        assert state["accepted_center_pose"] == optical.stage_pose(probe_machine)
        assert state["accepted_center_score"] is None
        assert state["active_block"] is None
        assert state["pending_operation"] is None
        assert state["phase"] == "optimizer"
        assert rebase["center_score"] is None
        assert rebase["score_interpretation"] == (
            "categorical_high_flux_rebase_only_no_numeric_score_invented"
        )
        assert events[-1]["record_type"] == "compass_double_saturation_rebase"

        # The next Compass instruction is a fresh centre capture at the rebased pose.
        optical.drive_optimizer(state)
        assert state["active_block"]["center_pose"] == optical.stage_pose(probe_machine)
        assert len(state["queue"]) == 1
        center_sample = state["queue"][0]
        center_request = center_sample["meta"]["measurement_request"]
        assert center_sample["kind"] == "sample"
        assert center_request["role"] == "center_before"
        assert center_request["offset"] == [0.0, 0.0, 0.0, 0.0]

        # A still-saturated centre remains on normal exposure recovery and cannot
        # continuously rebase to itself.
        state["pending_operation"] = center_sample
        state["queue"] = []
        assert optical.register_compass_probe_saturation(
            state, center_sample, actual_positions=probe_machine
        ) == 0
        target = optical.schedule_saturation_exposure_retry(
            state,
            center_sample,
            observed_exposure=5000.0,
            rejected_frame_index=3,
            saturated_pixel_count=10,
        )
        assert target == 2500.0
        assert state["queue"][0] is center_sample

        optical.confirm_compass_saturation_rebase(
            state,
            {
                "grating_score": 15.0,
                "low_flux_censored": False,
                "frame_count": optical.FRAMES_PER_SAMPLE,
            },
            optical.stage_pose(probe_machine),
        )
        assert state["accepted_center_score"] == 15.0
        assert state["best_confirmed_score"] == 15.0
        assert state["compass_saturation_rebase_pending_confirmation"] is None
        assert state["compass_saturation_rebases"][-1][
            "center_confirmation_status"
        ] == "confirmed"
    finally:
        for name, value in originals.items():
            setattr(optical, name, value)


def validate_robust_algorithm_is_unchanged() -> None:
    state, pending, probe_machine = compass_probe_fixture()
    state["selection"]["algorithm_id"] = "robust_neighborhood"
    assert optical.register_compass_probe_saturation(
        state, pending, actual_positions=probe_machine
    ) == 0
    assert "same_position_compass_saturation_count" not in pending


def validate_position_change_resets_the_count() -> None:
    state, pending, probe_machine = compass_probe_fixture()
    assert optical.register_compass_probe_saturation(
        state, pending, actual_positions=probe_machine
    ) == 1
    moved_machine = snapshot(
        z1=float(probe_machine["tower_1"]["machine_z_um"]) + 0.200001,
        y1=float(probe_machine["tower_1"]["machine_y_um"]),
        z2=float(probe_machine["tower_2"]["machine_z_um"]),
        y2=float(probe_machine["tower_2"]["machine_y_um"]),
    )
    assert optical.register_compass_probe_saturation(
        state, pending, actual_positions=moved_machine
    ) == 1


def main() -> int:
    for algorithm_id in strategies.ALGORITHM_ORDER:
        if algorithm_id not in strategies.ROBUST_ALGORITHM_IDS:
            validate_compass_double_saturation_rebase(algorithm_id)
    validate_robust_algorithm_is_unchanged()
    validate_position_change_resets_the_count()
    print("Compass double-saturation validation passed (repository only; no hardware motion).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
