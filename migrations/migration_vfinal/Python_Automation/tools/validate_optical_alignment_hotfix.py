"""Repository-only regressions for the 2026-09-07 optical machine hotfix."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_alignment as optical  # noqa: E402
import cleanroom_optical_strategies as strategies  # noqa: E402
import cleanroom_workflow as workflow  # noqa: E402
from standard_cleanroom_virtual_machine import OfflineVirtualMachine  # noqa: E402
import standard_cleanroom_xseq_adapter as xseq_adapter  # noqa: E402


def collect_flat_strategy_block(
    algorithm_id: str,
    *,
    state: dict[str, object] | None = None,
    score_for_offset: object | None = None,
) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    state = state or strategies.new_strategy_state(algorithm_id, "hotfix-flat-block")
    block = strategies.new_block(state)
    while True:
        instruction = strategies.next_instruction(state, block)
        if instruction["kind"] == "recommendation":
            return state, block, instruction["recommendation"]
        request = instruction["request"]
        score = (
            float(score_for_offset(request["offset"]))
            if callable(score_for_offset)
            else 1.0
        )
        strategies.add_observation(
            block,
            {
                "request_id": request["request_id"],
                "requested_offset": request["offset"],
                "actual_offset": request["offset"],
                "score": score,
                "mad": 0.0,
                "standard_error": 0.0,
            },
        )


def validate_sampling_and_strategy_contract() -> None:
    assert strategies.IMPLEMENTATION_VERSION == 6
    assert strategies.FRAMES_PER_SAMPLE == 2
    assert optical.FRAMES_PER_SAMPLE == 2
    assert optical.FINAL_ENDPOINT_FRAME_COUNT == 2
    assert strategies.ALGORITHM_ORDER == (
        "adaptive_paired_compass",
        "balanced_two_radius_compass",
        "wide_multiscale_compass",
        "individual_ball_compass",
    )
    assert [
        value["id"] for value in strategies.algorithm_specs() if value["recommended"]
    ] == ["adaptive_paired_compass"]

    expected_maximums = {
        "adaptive_paired_compass": 18,
        "balanced_two_radius_compass": 22,
        "wide_multiscale_compass": 38,
        "individual_ball_compass": 22,
    }
    for algorithm_id, expected in expected_maximums.items():
        state = strategies.new_strategy_state(algorithm_id, "hotfix-block-budget")
        assert strategies.max_block_samples(state) == expected
    refined_wide_state = strategies.new_strategy_state(
        "wide_multiscale_compass", "hotfix-refined-wide-budget"
    )
    refined_wide_state["step_index"] = 1
    assert strategies.max_block_samples(refined_wide_state) == 22

    _, wide_block, wide_recommendation = collect_flat_strategy_block(
        "wide_multiscale_compass"
    )
    wide_probes = [
        value
        for value in wide_block["observations"]
        if value["role"] in {"radius1_probe", "radius2_probe"}
    ]
    expected_modes = {name for name, _vector in strategies.COMPASS_MODE_BASIS}
    assert len(wide_block["observations"]) == 38
    assert {
        (value["mode_id"], int(value["radius"]), int(value["sign"]))
        for value in wide_probes
    } == {
        (mode_id, radius, sign)
        for mode_id in expected_modes
        for radius in (1, 2, 3, 4)
        for sign in (-1, 1)
    }
    assert wide_recommendation["action"] == "refine"

    bracketed_state, bracketed_block, bracketed_recommendation = (
        collect_flat_strategy_block(
            "wide_multiscale_compass",
            score_for_offset=lambda offset: 1.0
            + 100.0
            * np.exp(
                -2.0
                * (
                    (float(offset[0]) - 3.0) ** 2
                    + (float(offset[2]) - 3.0) ** 2
                )
            ),
        )
    )
    assert len(bracketed_block["observations"]) == 38
    assert bracketed_recommendation["action"] == "move"
    assert bracketed_recommendation["candidate_max_source_radius"] == 3
    assert bracketed_recommendation["maximum_probe_radius"] == 4
    assert bracketed_recommendation["next_step_um"] == 1.0
    assert bracketed_recommendation["refine_after_move"] is True
    strategies.commit_recommendation(bracketed_state, bracketed_recommendation)
    assert strategies.current_step_um(bracketed_state) == 1.0

    _, individual_block, individual_recommendation = collect_flat_strategy_block(
        "individual_ball_compass"
    )
    individual_probes = [
        value
        for value in individual_block["observations"]
        if value["role"] in {"radius1_probe", "radius2_probe"}
    ]
    assert len(individual_block["observations"]) == 22
    assert {value["mode_id"] for value in individual_probes} == {
        name for name, _vector in strategies.INDIVIDUAL_BALL_MODE_BASIS
    }
    assert all(value["movement_class"] == "single_axis" for value in individual_probes)
    assert strategies.classify_offset(individual_recommendation["candidate_offset"]) == (
        "single_axis"
    )
    assert individual_recommendation["action"] == "refine"

    contract = json.loads(
        (
            ROOT
            / "reference_data"
            / "cleanroom_optical_optimizer_contract_v12.schema.json"
        ).read_text(encoding="utf-8")
    )
    assert tuple(contract["$defs"]["algorithmId"]["enum"]) == strategies.ALGORITHM_ORDER
    assert contract["$defs"]["strategyState"]["properties"][
        "implementation_version"
    ] == {"const": strategies.IMPLEMENTATION_VERSION}
    assert contract["$defs"]["session"]["properties"]["configuration"][
        "properties"
    ]["frames_per_sample"] == {"const": 2}
    assert contract["$defs"]["finalEndpointScore"]["properties"][
        "frame_count"
    ] == {"const": 2}


def snapshot(*, z1: float = 20.0, y1: float = 10.0, z2: float = 40.0, y2: float = 30.0) -> dict[str, object]:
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


def validate_position_tolerance() -> None:
    assert optical.OPTICAL_POSITION_TOLERANCE_UM == 0.2
    base = snapshot()
    within = snapshot(z1=20.2, y1=9.8, z2=40.2, y2=29.8)
    beyond = snapshot(z1=20.200001)
    assert optical.machine_snapshots_differ(base, within) is False
    assert optical.machine_snapshots_differ(base, beyond) is True
    uncommanded_drift = snapshot()
    uncommanded_drift["tower_1"]["machine_x_um"] += 0.3
    uncommanded_drift["tower_2"]["machine_x_um"] -= 0.3
    assert optical.machine_snapshots_differ(base, uncommanded_drift) is True
    assert optical.optimizer_machine_snapshots_differ(base, uncommanded_drift) is False
    assert optical.optimizer_machine_snapshots_differ(base, beyond) is True

    state = {"last_machine_positions_um": base, "queue": [], "phase": "optimizer"}
    optical.schedule_pose_moves(
        state,
        {"Align_Z1": 20.2, "Align_Y1": 9.8, "Align_Z2": 40.2, "Align_Y2": 29.8},
        purpose="tolerance_regression",
        phase_after="final_pose_readback",
    )
    assert state["queue"] == []
    assert state["phase"] == "final_pose_readback"

    state = {"last_machine_positions_um": base, "queue": []}
    optical.schedule_machine_snapshot_restore(
        state,
        snapshot(z1=20.200001, y1=9.9, z2=40.0, y2=30.0),
        purpose="restore_saved_optimization_start",
    )
    assert [operation["stage"] for operation in state["queue"]] == ["Align_Z1"]


def validate_nonblocking_setting_readbacks() -> None:
    observed = {
        "camera_exposure": 10010.0,
        "camera_exposure_last_change_time": 11.0,
        "illu_coax": 0.0,
        "illu_coax_last_change_time": 12.0,
        "illu_1": 0.0,
        "illu_1_last_change_time": 13.0,
        "illu_2": 0.0,
        "illu_2_last_change_time": 14.0,
    }
    evidence = optical.optimizer_analog_setting_evidence(
        {"samples": []}, {"frames": []}, observed
    )
    assert evidence["blocking_mismatch_fields"] == []
    assert evidence["commanded_value_mismatch_fields"] == ["camera_exposure"]

    state = {
        "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
        "strategy_state": strategies.new_strategy_state(
            strategies.ALGORITHM_ORDER[0], "hotfix-regression"
        ),
        "active_block": {},
        "pending_operation": {
            "kind": "sample",
            "purpose": "optimizer_measurement",
            "meta": {},
            "frame_count": 0,
            "frames": [],
        },
        "samples": [],
        "queue": [],
        "frame_counter": 0,
        "configuration": {"camera_id": optical.CAMERA_ID},
        "rois": {},
        "duration_seconds": None,
    }
    originals = {
        "load_state": optical.load_state,
        "resolved_image_path": optical.resolved_image_path,
        "machine_positions_from_params": optical.machine_positions_from_params,
        "analog_readbacks_from_params": optical.analog_readbacks_from_params,
        "analyze_optical_frame": optical.analyze_optical_frame,
        "read_gray": optical.read_gray,
        "sha256_file": optical.sha256_file,
        "retain_bounded_frame_snapshots": optical.retain_bounded_frame_snapshots,
        "persist_state": optical.persist_state,
    }
    optical.load_state = lambda _params: state
    optical.resolved_image_path = lambda _params: Path("unused.bmp")
    optical.machine_positions_from_params = lambda _params: snapshot()
    optical.analog_readbacks_from_params = lambda _params: observed
    optical.read_gray = lambda _path: object()
    optical.analyze_optical_frame = lambda _gray, _rois, _exposure: {
        "measurement_valid": True,
        "invalid_reasons": [],
        "grating_score": 1.0,
        "score_standard_error": 0.0,
        "low_flux_censored": False,
        "positive_residual_mean_counts": 1.0,
    }
    optical.sha256_file = lambda _path: "0" * 64
    optical.retain_bounded_frame_snapshots = lambda *_args, **_kwargs: None
    optical.persist_state = lambda _state, _params: None
    try:
        result = optical.record_frame({})
    finally:
        for name, value in originals.items():
            setattr(optical, name, value)
    assert result["action"] == "frame_recorded"
    assert state["queue"][0]["frames"][0]["analog_setting_evidence"][
        "blocking_mismatch_fields"
    ] == []


def validate_cancelled_restore_state_machine() -> None:
    """Reproduce the reported cancellation at an in-tolerance final readback."""

    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        run_id = "optical_hotfix_cancel"
        run_root = root / run_id
        state_path = root / "state.json"
        image_path = root / "setup.bmp"
        assert cv2.imwrite(str(image_path), np.zeros((32, 32), dtype=np.uint8))
        initial = snapshot()
        common = {
            "state_path": str(state_path),
            "run_id": run_id,
            "run_evidence_dir": str(run_root),
            "machine_positions_um": initial,
        }
        start_result = optical.start_session(
            {
                **common,
                "command": "start_session",
                "image_path": str(image_path),
                "camera_id": optical.CAMERA_ID,
                "commanded_camera_settings": {
                    "exposure": 10000.0,
                    "Illu_Coax": 0.0,
                    "Illu_1": 0.0,
                    "Illu_2": 0.0,
                },
                "camera_exposure": 10010.0,
                "camera_exposure_last_change_time": 1.0,
                "illu_coax": 0.0,
                "illu_coax_last_change_time": 2.0,
                "illu_1": 0.0,
                "illu_1_last_change_time": 3.0,
                "illu_2": 0.0,
                "illu_2_last_change_time": 4.0,
                "setup_result": {
                    "algorithm_id": strategies.ALGORITHM_ORDER[0],
                    "start_choice": optical.START_CHOICE_CURRENT,
                    "rois": {
                        "grating_spot_roi": {
                            "x1": 4,
                            "y1": 4,
                            "x2": 28,
                            "y2": 28,
                        }
                    },
                },
            }
        )
        assert start_result["action"] == "loop"

        first_operation = optical.next_operation(common)
        assert first_operation["action"] == "capture"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        optical.schedule_controlled_cancellation(
            state,
            reason="hotfix regression",
            source="test",
            record_type="test_controlled_cancellation",
        )
        optical.persist_state(state, common)

        in_tolerance = snapshot(z1=20.199, y1=9.801, z2=40.199, y2=29.801)
        result = optical.next_operation(
            {
                **common,
                "machine_positions_um": in_tolerance,
                "terminal_history_result": {"action": "close"},
            }
        )
        assert result["action"] == "cancelled"
        final_state = json.loads(state_path.read_text(encoding="utf-8"))
        assert final_state["status"] == "cancelled"
        assert final_state["final_pose_verification"]["readback_recorded"] is True


def validate_completed_endpoint_tolerance() -> None:
    scored = snapshot()
    endpoint = {
        "schema_version": optical.SCHEMA_VERSION,
        "record_type": optical.FINAL_ENDPOINT_SCORE_RECORD_TYPE,
        "run_id": "run",
        "source_session_id": "session",
        "recorded_at_utc": "2026-09-07T00:00:00+00:00",
        "frame_count": optical.FINAL_ENDPOINT_FRAME_COUNT,
        "machine_positions_um": scored,
        "optimizer_axis_pose_um": optical.stage_pose(scored),
        "score": 1.0,
        "scaled_mad": 0.0,
        "standard_error": 0.0,
        "final_pose_verification": {"readback_recorded": True},
    }
    state = {
        "status": "complete",
        "phase": "complete",
        "run_id": "run",
        "session_id": "session",
        "completed_at_utc": "2026-09-07T00:00:00+00:00",
        "evidence_dir": "evidence",
        "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
        "last_machine_positions_um": snapshot(
            z1=20.199,
            y1=9.801,
            z2=40.199,
            y2=29.801,
        ),
        "final_endpoint_score": endpoint,
        "comparison_roi": {},
    }
    published = optical.run_best_position_record(state)
    assert published["machine_positions_um"] == scored

    state["last_machine_positions_um"]["tower_1"]["machine_x_um"] += 0.3
    state["last_machine_positions_um"]["tower_2"]["machine_x_um"] -= 0.3
    published = optical.run_best_position_record(state)
    assert published["machine_positions_um"] == scored

    state["last_machine_positions_um"] = snapshot(z1=20.200001)
    try:
        optical.run_best_position_record(state)
    except ValueError as error:
        assert "beyond the 0.2 um" in str(error)
    else:
        raise AssertionError("an out-of-tolerance completed endpoint was accepted")


def validate_terminal_save_and_start_from_best() -> None:
    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        run_id = "optical_hotfix_saved_best"
        run_root = root / run_id
        evidence_dir = run_root / "procedures" / "optical_optimization" / "cancelled_session"
        evidence_dir.mkdir(parents=True)
        rois = optical.validate_rois({
            "grating_spot_roi": {"x1": 4, "y1": 4, "x2": 28, "y2": 28}
        }, (32, 32))
        comparison_roi = {
            "source": optical.ROI_SOURCE_OPERATOR,
            "matches_saved_run_default": False,
            "saved_run_default_available": False,
            "sha256": optical.roi_sha256(rois),
            "rois": rois,
        }
        best_machine = snapshot(z1=21.0, y1=11.0, z2=41.0, y2=31.0)
        sample = {
            "record_type": "optical_sample",
            "recorded_at_utc": "2026-09-10T12:00:00+00:00",
            "frame_count": optical.FRAMES_PER_SAMPLE,
            "low_flux_censored": False,
            "grating_score": 7.5,
            "grating_score_mad": 0.2,
            "score_standard_error": 0.1,
            "machine_positions_um": best_machine,
            "measured_pose": optical.stage_pose(best_machine),
        }
        terminal_state = {
            "status": "cancelled",
            "phase": "cancelled",
            "run_id": run_id,
            "run_evidence_dir": str(run_root),
            "session_id": "cancelled_session",
            "completed_at_utc": "2026-09-10T12:01:00+00:00",
            "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
            "image_width": 32,
            "image_height": 32,
            "evidence_dir": str(evidence_dir),
            "samples": [sample],
            "best_observed_score": 7.5,
            "best_observed_pose": optical.stage_pose(best_machine),
            "comparison_roi": comparison_roi,
            "exposure_control": optical.default_exposure_control(),
            "final_pose_verification": {"readback_recorded": True},
            "review_history": [],
            "terminal_history_ui_status": "pending",
        }
        optical.show_terminal_history_once(
            terminal_state,
            {"terminal_history_result": {"action": "save_best"}},
        )
        assert terminal_state["terminal_history_ui_status"] == "shown", terminal_state[
            "review_history"
        ]
        saved_path = optical.run_best_position_path(run_root)
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        assert saved["selection_source"] == "best_observed_sample"
        assert saved["optimizer_axis_pose_um"] == optical.stage_pose(best_machine)
        assert saved["score"]["value"] == 7.5

        image_path = root / "setup.bmp"
        assert cv2.imwrite(str(image_path), np.zeros((32, 32), dtype=np.uint8))
        current = snapshot()
        current["camera"]["machine_x_um"] = 101.0
        current["tower_1"]["machine_x_um"] = 104.0
        current["tower_2"]["machine_x_um"] = 105.0
        state_path = root / "restart_state.json"
        observed = {
            "camera_exposure": 10000.0,
            "camera_exposure_last_change_time": 1.0,
            "illu_coax": 0.0,
            "illu_coax_last_change_time": 2.0,
            "illu_1": 0.0,
            "illu_1_last_change_time": 3.0,
            "illu_2": 0.0,
            "illu_2_last_change_time": 4.0,
        }
        result = optical.start_session(
            {
                "command": "start_session",
                "state_path": str(state_path),
                "run_id": run_id,
                "run_evidence_dir": str(run_root),
                "machine_positions_um": current,
                "image_path": str(image_path),
                "camera_id": optical.CAMERA_ID,
                "commanded_camera_settings": {
                    "exposure": 10000.0,
                    "Illu_Coax": 0.0,
                    "Illu_1": 0.0,
                    "Illu_2": 0.0,
                },
                **observed,
                "setup_result": {
                    "algorithm_id": strategies.ALGORITHM_ORDER[0],
                    "start_choice": optical.START_CHOICE_BEST,
                    "rois": rois,
                },
            }
        )
        assert result["action"] == "loop"
        restarted = json.loads(state_path.read_text(encoding="utf-8"))
        assert restarted["optimization_start"]["choice"] == optical.START_CHOICE_BEST
        assert [operation["stage"] for operation in restarted["queue"]] == list(
            optical.OPTIMIZER_AXIS_ORDER
        )
        assert {
            operation["purpose"] for operation in restarted["queue"]
        } == {"move_to_saved_best_optimization_start"}
        assert restarted["optimization_start"]["selected_start_machine_positions_um"][
            "camera"
        ] == current["camera"]
        assert restarted["optimization_start"]["selected_start_machine_positions_um"][
            "tower_1"
        ]["machine_x_um"] == 104.0
        assert restarted["optimization_start"]["selected_start_machine_positions_um"][
            "tower_2"
        ]["machine_x_um"] == 105.0
        optical.validate_session_state(restarted)


def validate_exposure_contract() -> None:
    assert workflow.OPTICAL_OPTIMIZATION_SETTINGS["exposure"] == 10000.0
    assert workflow.OPTICAL_POST_SETUP_SETTLE_DELAY_MS == 50
    assert optical.SATURATION_EXPOSURE_SETTLE_MS == 50
    assert optical.SATURATION_EXPOSURE_REDUCTION_FACTOR == 0.5
    assert optical.MIN_OPTIMIZER_EXPOSURE == 50.0
    assert optical.FIXED_OPTIMIZER_COMMANDED_SETTINGS["camera_exposure"] == 10000.0
    assert OfflineVirtualMachine().settings["Exposure"] == 10000.0
    contract = json.loads(
        (ROOT / "reference_data" / "cleanroom_optical_optimizer_contract_v12.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert contract["$defs"]["commandedSettings"]["properties"]["camera_exposure"] == {
        "const": 10000.0
    }
    assert "set_exposure" in contract["$defs"]["response"]["properties"]["action"][
        "enum"
    ]
    exposure_contract = contract["$defs"]["exposureControl"]["properties"]
    assert exposure_contract["reduction_factor"] == {"const": 0.5}
    assert exposure_contract["minimum_exposure"] == {"const": 50.0}
    assert exposure_contract["current_commanded_exposure"] == {
        "type": "number",
        "minimum": 50.0,
    }
    assert exposure_contract["maximum_reductions"] == {"const": 16}
    assert contract["$defs"]["response"]["properties"]["target_exposure"] == {
        "type": "number",
        "minimum": 50.0,
    }
    program_text = (ROOT / "programs" / "optical_alignment.json").read_text(
        encoding="utf-8"
    )
    assert '\\"exposure\\":10000.0' in program_text
    assert '\\"exposure\\":1000.0' not in program_text
    program = json.loads(program_text)
    assert program["statement_count"] == len(program["statements"])
    assert program["labels"] == {
        statement["label"]: statement["index"]
        for statement in program["statements"]
        if statement["label"]
    }
    assert all(
        statement["index"] == index
        for index, statement in enumerate(program["statements"])
    )
    manifest = json.loads((ROOT / "programs" / "manifest.json").read_text(encoding="utf-8"))
    manifest_entry = next(
        value for value in manifest["entries"] if value["entry_id"] == "optical_alignment"
    )
    assert manifest_entry["program_sha256"] == hashlib.sha256(
        program_text.encode("utf-8")
    ).hexdigest()
    assert manifest_entry["statement_count"] == program["statement_count"]
    assert manifest_entry["experimental_overrides"] == program["experimental_overrides"]
    assert "startup_restore_align_x_only_v1" in program["experimental_overrides"]
    exposure_writes = []
    zoom_velocity_defaults = []
    for statement in program["statements"]:
        parameters = {value["Name"]: value for value in statement["parameters"]}
        if (
            statement["name"] == "SetAnalogOut"
            and parameters["Analog Line"].get("StringValue") == "cam_12_ExpTime"
        ):
            exposure_writes.append(parameters["Value"])
        if parameters.get("Number out", {}).get("VariableName") == "d_Vel_Zoom":
            zoom_velocity_defaults.append(float(parameters["Value"]["NumericValue"]))
    assert len(exposure_writes) == 2
    assert float(exposure_writes[0]["NumericValue"]) == 10000.0
    assert exposure_writes[1]["VariableName"] == "d_OpticalExposureTarget"
    assert zoom_velocity_defaults == [1000.0]

    adapter_state = xseq_adapter.initial_state("optical_alignment")
    adapter_state["pc"] = program["labels"]["L_Optical_SetExposure"]
    adapter_state["variables"]["s_PythonResultJson"] = json.dumps(
        {"target_exposure": 5000.0}
    )
    adapter_result = xseq_adapter.advance(
        "optical_alignment", adapter_state, {}, None
    )
    assert adapter_result["status"] == "command"
    assert adapter_result["command"]["kind"] == "set_optics"
    payload = adapter_result["command"]["payload"]
    assert payload["set_exposure"] is True
    assert payload["exposure"] == 5000.0
    assert payload["settle_ms"] == 50
    assert payload["set_illu_coax"] is False
    assert payload["set_illu_1"] is False
    assert payload["set_illu_2"] is False

    for stage in ("Align_X1", "Align_X2"):
        restore_state = xseq_adapter.initial_state("optical_alignment")
        restore_state["pc"] = program["labels"]["L_Optical_Move"]
        restore_state["variables"]["d_Vel_Align_Medium"] = 1000.0
        restore_state["variables"]["s_PythonResultJson"] = json.dumps(
            {
                "stage1": stage,
                "target1_um": 1234.5,
                "purpose": "restore_saved_optimization_start",
            }
        )
        restore_result = xseq_adapter.advance(
            "optical_alignment", restore_state, {}, None
        )
        assert restore_result["status"] == "command"
        assert restore_result["command"]["kind"] == "move_stage"
        assert restore_result["command"]["payload"]["stage"] == stage
        assert restore_result["command"]["payload"]["target_um"] == 1234.5

        probe_state = xseq_adapter.initial_state("optical_alignment")
        probe_state["pc"] = program["labels"]["L_Optical_Move"]
        probe_state["variables"]["s_PythonResultJson"] = json.dumps(
            {
                "stage1": stage,
                "target1_um": 1234.5,
                "purpose": "optimizer_measurement",
            }
        )
        probe_result = xseq_adapter.advance(
            "optical_alignment", probe_state, {}, None
        )
        assert probe_result["status"] == "error"
        assert probe_result["summary"]["ErrorType"] == 71.0


def validate_exposure_floor_stops_every_compass_variant() -> None:
    original_append_event = optical.append_event
    try:
        for algorithm_id in strategies.ALGORITHM_ORDER:
            events: list[dict[str, object]] = []
            optical.append_event = lambda _state, event: events.append(event)
            pre_pose = optical.stage_pose(snapshot())
            best_pose = dict(pre_pose)
            best_pose["Align_Y1"] += 1.0
            pending = {
                "kind": "sample",
                "purpose": "optimizer_measurement",
                "meta": {},
                "frame_count": 1,
                "frames": [{"measurement_valid": True}],
            }
            exposure_control = optical.default_exposure_control()
            exposure_control["current_commanded_exposure"] = 75.0
            state = {
                "pre_position_committed": True,
                "pre_position": {"optimizer_axis_pose_um": pre_pose},
                "accepted_center_pose": pre_pose,
                "accepted_center_score": 1.0,
                "best_confirmed_pose": pre_pose,
                "best_confirmed_score": 1.0,
                "best_observed_pose": best_pose,
                "best_observed_score": 2.0,
                "active_block": {"algorithm_id": algorithm_id},
                "pending_recommendation": None,
                "review": None,
                "pending_operation": pending,
                "queue": [],
                "exposure_control": exposure_control,
                "finalist_tournament": None,
            }
            target = optical.schedule_saturation_exposure_retry(
                state,
                pending,
                observed_exposure=75.0,
                rejected_frame_index=1,
                saturated_pixel_count=1,
            )
            assert target == 50.0
            assert optical.stop_optimizer_search_at_exposure_floor(
                state,
                pending,
                target_exposure=target,
                trigger="reduction_reached_floor",
                rejected_frame_index=1,
            ) is True
            assert state["phase"] == "finalist_tournament"
            assert state["pending_operation"] is None
            assert state["active_block"] is None
            assert state["queue"] == []
            assert state["exposure_control"]["floor_stop_triggered"] is True
            assert [event["record_type"] for event in events] == [
                "optical_exposure_reduction_requested",
                "optical_exposure_floor_stop_requested",
                "finalist_tournament_started",
            ]
            candidates = state["finalist_tournament"]["candidates"]
            assert any(value["candidate_id"] == "best_observed" for value in candidates)
    finally:
        optical.append_event = original_append_event


def validate_saturation_recovery_and_normalization() -> None:
    full = np.full((16, 16), 10, dtype=np.uint8)
    full[2:14, 2:14] = 110
    half = np.full((16, 16), 10, dtype=np.uint8)
    half[2:14, 2:14] = 60
    rois = {"grating_spot_roi": {"x1": 0, "y1": 0, "x2": 16, "y2": 16}}
    full_analysis = optical.analyze_optical_frame(full, rois, 10000.0)
    half_analysis = optical.analyze_optical_frame(half, rois, 5000.0)
    assert full_analysis["measurement_valid"] is True
    assert half_analysis["measurement_valid"] is True
    assert abs(full_analysis["grating_score"] - half_analysis["grating_score"]) < 1e-12
    assert full_analysis["exposure_normalization_factor"] == 1.0
    assert half_analysis["exposure_normalization_factor"] == 2.0
    assert (
        full_analysis["initial_exposure_equivalent_integrated_signal_counts"]
        == half_analysis["initial_exposure_equivalent_integrated_signal_counts"]
    )

    observed = {
        "camera_exposure": 10010.0,
        "camera_exposure_last_change_time": 11.0,
        "illu_coax": 0.0,
        "illu_coax_last_change_time": 12.0,
        "illu_1": 0.0,
        "illu_1_last_change_time": 13.0,
        "illu_2": 0.0,
        "illu_2_last_change_time": 14.0,
    }
    preserved_frame = {"analog_readbacks": dict(observed)}
    pending = {
        "kind": "sample",
        "purpose": "optimizer_measurement",
        "meta": {},
        "frame_count": 1,
        "frames": [preserved_frame],
    }
    state = {
        "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
        "strategy_state": strategies.new_strategy_state(
            strategies.ALGORITHM_ORDER[0], "saturation-regression"
        ),
        "active_block": {},
        "pending_operation": pending,
        "samples": [],
        "queue": [],
        "frame_counter": 0,
        "configuration": {"camera_id": optical.CAMERA_ID},
        "exposure_control": optical.default_exposure_control(),
        "rois": {},
        "duration_seconds": None,
    }
    captured_events: list[dict[str, object]] = []
    originals = {
        "load_state": optical.load_state,
        "resolved_image_path": optical.resolved_image_path,
        "machine_positions_from_params": optical.machine_positions_from_params,
        "analog_readbacks_from_params": optical.analog_readbacks_from_params,
        "analyze_optical_frame": optical.analyze_optical_frame,
        "read_gray": optical.read_gray,
        "sha256_file": optical.sha256_file,
        "retain_bounded_frame_snapshots": optical.retain_bounded_frame_snapshots,
        "append_event": optical.append_event,
        "persist_state": optical.persist_state,
    }
    optical.load_state = lambda _params: state
    optical.resolved_image_path = lambda _params: Path("unused.bmp")
    optical.machine_positions_from_params = lambda _params: snapshot()
    optical.analog_readbacks_from_params = lambda _params: observed
    optical.read_gray = lambda _path: object()
    optical.analyze_optical_frame = lambda _gray, _rois, _exposure: {
        "measurement_valid": False,
        "invalid_reasons": ["saturated_roi_pixels"],
        "saturated_pixel_count": 8,
    }
    optical.sha256_file = lambda _path: "0" * 64
    optical.retain_bounded_frame_snapshots = lambda *_args, **_kwargs: None
    optical.append_event = lambda _state, event: captured_events.append(event)
    optical.persist_state = lambda _state, _params: None
    try:
        result = optical.record_frame({})
    finally:
        for name, value in originals.items():
            setattr(optical, name, value)

    assert result["action"] == "set_exposure"
    assert result["target_exposure"] == 5000.0
    assert result["exposure_normalization_factor"] == 2.0
    assert state["pending_operation"] is None
    assert state["queue"][0] is pending
    assert state["queue"][0]["frames"] == [preserved_frame]
    assert state["queue"][0]["frame_count"] == 1
    assert state["exposure_control"]["reduction_count"] == 1
    assert state["exposure_control"]["current_commanded_exposure"] == 5000.0
    assert [event["record_type"] for event in captured_events] == [
        "rejected_optical_frame",
        "optical_exposure_reduction_requested",
    ]

    full_frame = {
        "analysis": full_analysis,
        "analog_readbacks": {**observed, "camera_exposure": 10000.0},
        "machine_positions_um": snapshot(),
    }
    half_frame = {
        "analysis": half_analysis,
        "analog_readbacks": {**observed, "camera_exposure": 5000.0},
        "machine_positions_um": snapshot(),
    }
    summary = optical.summarize_sample(
        {
            "purpose": "optimizer_measurement",
            "meta": {
                "measurement_request": {
                    "offset": [0.0, 0.0, 0.0, 0.0],
                    "role": "center_before",
                },
                "step_um": 1.0,
                "block_serial": 1,
                "block_kind": "regression",
                "requested_target_pose": optical.stage_pose(snapshot()),
                "block_center_pose": optical.stage_pose(snapshot()),
            },
            "frames": [full_frame, half_frame],
        }
    )
    assert abs(summary["grating_score"] - full_analysis["grating_score"]) < 1e-12
    assert summary["camera_exposure_min"] == 5000.0
    assert summary["camera_exposure_max"] == 10000.0
    assert summary["exposure_normalization_factor_min"] == 1.0
    assert summary["exposure_normalization_factor_max"] == 2.0
    visual = optical.visualization_data(
        {
            "optimizer_origin_pose": optical.stage_pose(snapshot()),
            "samples": [summary],
            "active_block": {"serial": 1},
            "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
            "strategy_state": strategies.new_strategy_state(
                strategies.ALGORITHM_ORDER[0], "visualization-regression"
            ),
            "pending_recommendation": {},
            "exposure_control": state["exposure_control"],
        }
    )
    assert visual["score_normalization"]["primary_score_id"] == optical.PRIMARY_SCORE_ID
    assert visual["visits"][0]["camera_exposure_min"] == 5000.0
    assert "raw-signal normalization x1..x2" in optical.visualization_visit_detail(
        visual["visits"][0]
    )

    finalist_summary = json.loads(json.dumps(summary))
    finalist_summary["purpose"] = "finalist_measurement"
    finalist_summary["meta"] = {"candidate_id": "pre"}
    terminal_state = {
        "optimizer_origin_pose": optical.stage_pose(snapshot()),
        "samples": [summary, finalist_summary],
        "active_block": {"serial": 1},
        "selection": {"algorithm_id": strategies.ALGORITHM_ORDER[0]},
        "strategy_state": strategies.new_strategy_state(
            strategies.ALGORITHM_ORDER[0], "terminal-visualization-regression"
        ),
        "configuration": {"step_schedule_um": list(strategies.STEP_SCHEDULE_UM)},
        "pending_recommendation": {},
        "exposure_control": state["exposure_control"],
    }
    terminal_visual = optical.visualization_data(terminal_state)
    assert len(terminal_visual["visits"]) == 2
    assert terminal_visual["visits"][-1]["role"] == "finalist_measurement"
    assert terminal_visual["visits"][-1]["movement_class"] == "center"

    historical_terminal_state = json.loads(json.dumps(terminal_state))
    historical_terminal_state["strategy_state"]["implementation_version"] = 5
    historical_visual = optical.visualization_data(historical_terminal_state)
    assert historical_visual["current_step_um"] == strategies.STEP_SCHEDULE_UM[0]

    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        run_id = "optical_hotfix_saturation"
        run_root = root / run_id
        state_path = root / "state.json"
        image_path = root / "capture.bmp"
        setup_image = np.zeros((32, 32), dtype=np.uint8)
        assert cv2.imwrite(str(image_path), setup_image)
        machine = snapshot()
        common = {
            "state_path": str(state_path),
            "run_id": run_id,
            "run_evidence_dir": str(run_root),
            "machine_positions_um": machine,
        }
        start = optical.start_session(
            {
                **common,
                "command": "start_session",
                "image_path": str(image_path),
                "camera_id": optical.CAMERA_ID,
                "commanded_camera_settings": {
                    "exposure": 10000.0,
                    "Illu_Coax": 0.0,
                    "Illu_1": 0.0,
                    "Illu_2": 0.0,
                },
                **observed,
                "setup_result": {
                    "algorithm_id": strategies.ALGORITHM_ORDER[0],
                    "start_choice": optical.START_CHOICE_CURRENT,
                    "rois": {
                        "grating_spot_roi": {
                            "x1": 4,
                            "y1": 4,
                            "x2": 28,
                            "y2": 28,
                        }
                    },
                },
            }
        )
        assert start["action"] == "loop"
        assert optical.next_operation(common)["action"] == "capture"
        assert cv2.imwrite(str(image_path), np.full((32, 32), 255, dtype=np.uint8))
        saturation_result = optical.record_frame(
            {
                **common,
                "command": "record_frame",
                "image_path": str(image_path),
                **observed,
            }
        )
        assert saturation_result["action"] == "set_exposure"
        assert saturation_result["target_exposure"] == 5000.0
        persisted = json.loads(state_path.read_text(encoding="utf-8"))
        optical.validate_session_state(persisted)
        assert persisted["status"] == "running"
        assert persisted["exposure_control"]["reduction_count"] == 1
        reduction_table = json.loads(
            (
                Path(persisted["evidence_dir"])
                / "tables"
                / "exposure_reductions.json"
            ).read_text(encoding="utf-8")
        )
        assert len(reduction_table) == 1
        assert reduction_table[0]["target_exposure"] == 5000.0
        assert optical.next_operation(common)["action"] == "capture"

        recovered_image = np.full((32, 32), 10, dtype=np.uint8)
        recovered_image[8:24, 8:24] = 60
        assert cv2.imwrite(str(image_path), recovered_image)
        recovered_result = optical.record_frame(
            {
                **common,
                "command": "record_frame",
                "image_path": str(image_path),
                **{**observed, "camera_exposure": 5000.0},
            }
        )
        assert recovered_result["action"] == "frame_recorded"
        persisted = json.loads(state_path.read_text(encoding="utf-8"))
        optical.validate_session_state(persisted)
        assert persisted["queue"][0]["frame_count"] == 1
        assert len(persisted["queue"][0]["frames"]) == 1
        recovered_frame = persisted["queue"][0]["frames"][0]
        recovered_setting_evidence = recovered_frame["analog_setting_evidence"]
        assert recovered_setting_evidence["commanded_values"]["camera_exposure"] == 5000.0
        assert "camera_exposure" not in recovered_setting_evidence[
            "commanded_value_mismatch_fields"
        ]

    exhausted = optical.default_exposure_control()
    exhausted["reduction_count"] = optical.MAX_SATURATION_EXPOSURE_REDUCTIONS
    exhausted["history"] = [{}] * optical.MAX_SATURATION_EXPOSURE_REDUCTIONS
    blocked_state = {"exposure_control": exhausted, "pending_operation": pending, "queue": []}
    assert optical.schedule_saturation_exposure_retry(
        blocked_state,
        pending,
        observed_exposure=10000.0,
        rejected_frame_index=2,
        saturated_pixel_count=1,
    ) is None


def main() -> int:
    validate_sampling_and_strategy_contract()
    validate_position_tolerance()
    validate_nonblocking_setting_readbacks()
    validate_cancelled_restore_state_machine()
    validate_completed_endpoint_tolerance()
    validate_terminal_save_and_start_from_best()
    validate_exposure_contract()
    validate_exposure_floor_stops_every_compass_variant()
    validate_saturation_recovery_and_normalization()
    print("Optical alignment hotfix validation passed (repository only; no hardware motion).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
