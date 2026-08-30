from __future__ import annotations

import copy
import importlib.util
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import cv2
import numpy as np
import pytest


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENV = ROOT / "cleanroom code" / "python_env"
TOOLS = ROOT / "cleanroom code" / "tools"
MANUAL = ROOT / "cleanroom code" / "SUB_cleanroom_manual"
sys.path.insert(0, str(PYTHON_ENV))

import cleanroom_optical_optimization_evaluation as evaluation  # noqa: E402


def machine_positions(**overrides: float) -> dict[str, object]:
    flat = {
        "camera_machine_x_um": 1.0,
        "camera_machine_y_um": 2.0,
        "camera_machine_z_um": 3.0,
        "tower_1_machine_x_um": 100.0,
        "tower_1_machine_y_um": 20.0,
        "tower_1_machine_z_um": 10.0,
        "tower_2_machine_x_um": 200.0,
        "tower_2_machine_y_um": 40.0,
        "tower_2_machine_z_um": 30.0,
        "zoom_um": 50.0,
        **overrides,
    }
    return evaluation.machine_positions_from_params(flat)


def flat_positions(positions: dict[str, object]) -> dict[str, float]:
    return {
        "camera_machine_x_um": float(positions["camera"]["machine_x_um"]),
        "camera_machine_y_um": float(positions["camera"]["machine_y_um"]),
        "camera_machine_z_um": float(positions["camera"]["machine_z_um"]),
        "tower_1_machine_x_um": float(positions["tower_1"]["machine_x_um"]),
        "tower_1_machine_y_um": float(positions["tower_1"]["machine_y_um"]),
        "tower_1_machine_z_um": float(positions["tower_1"]["machine_z_um"]),
        "tower_2_machine_x_um": float(positions["tower_2"]["machine_x_um"]),
        "tower_2_machine_y_um": float(positions["tower_2"]["machine_y_um"]),
        "tower_2_machine_z_um": float(positions["tower_2"]["machine_z_um"]),
        "zoom_um": float(positions["zoom"]["zoom_um"]),
    }


def setup_result() -> dict[str, object]:
    return {
        "cancelled": False,
        "confirmed_good_alignment": True,
        "common_half_range_um": 1.0,
        "common_increment_um": 0.25,
        "differential_half_range_um": 1.0,
        "differential_increment_um": 0.25,
        "rois": {"grating_spot_roi": {"x1": 8, "y1": 8, "x2": 56, "y2": 56}},
    }


def analog_fields() -> dict[str, float]:
    return {
        "camera_exposure": 10000.0,
        "camera_exposure_last_change_time": 1.0,
        "illu_coax": 0.8,
        "illu_coax_last_change_time": 2.0,
        "illu_1": 0.1,
        "illu_1_last_change_time": 3.0,
        "illu_2": 0.2,
        "illu_2_last_change_time": 4.0,
    }


def start_state(tmp_path: Path) -> tuple[dict[str, object], Path, Path, Path]:
    image_path = tmp_path / "frame.bmp"
    image = np.full((64, 64), 20, dtype=np.uint8)
    image[28:34, 28:34] = 240
    assert cv2.imwrite(str(image_path), image)
    state_path = tmp_path / "state.json"
    output_path = tmp_path / "result.json"
    params = {
        "schema_version": evaluation.SCHEMA_VERSION,
        "command": "start_session",
        "state_path": str(state_path),
        "output_path": str(output_path),
        "evidence_root_dir": str(tmp_path / "evidence"),
        "image_path": str(image_path),
        "setup_result": setup_result(),
        **flat_positions(machine_positions()),
    }
    result = evaluation.dispatch(params)
    assert result["action"] == "loop"
    return json.loads(state_path.read_text(encoding="utf-8")), state_path, output_path, image_path


def parameter_value(statement: ET.Element, name: str) -> str:
    parameter = next(value for value in statement.findall("Parameter") if value.attrib.get("Name") == name)
    return parameter.attrib.get("StringValue") or parameter.attrib.get("VariableName") or ""


def test_modal_targets_and_half_sum_half_difference_are_exact() -> None:
    origin = {"Align_Z1": 10.0, "Align_Y1": 20.0, "Align_Z2": 30.0, "Align_Y2": 40.0}
    expected = {
        "z_common": (11.0, 20.0, 31.0, 40.0),
        "z_differential": (11.0, 20.0, 29.0, 40.0),
        "y_common": (10.0, 21.0, 30.0, 41.0),
        "y_differential": (10.0, 21.0, 30.0, 39.0),
    }
    for mode_id, values in expected.items():
        target = evaluation.modal_target_pose(origin, mode_id, 1.0)
        assert tuple(target[stage] for stage in evaluation.AXIS_ORDER) == values
        modal = evaluation.modal_coordinates(origin, target)
        assert modal[evaluation.MODE_BY_ID[mode_id]["coordinate"]] == pytest.approx(1.0)
        assert sum(abs(value) for key, value in modal.items() if key != evaluation.MODE_BY_ID[mode_id]["coordinate"]) == pytest.approx(0.0)


def test_scan_paths_ranges_and_minimum_increment() -> None:
    assert evaluation.initial_scan_displacements(1.0, 0.25) == [
        0.0, 0.25, 0.5, 0.75, 1.0, 0.0, -0.25, -0.5, -0.75, -1.0, 0.0
    ]
    assert evaluation.extension_displacements(1.0, 1.5, 0.25) == [
        1.25, 1.5, 0.0, -1.25, -1.5, 0.0
    ]
    assert evaluation.initial_placement_count(evaluation.validate_setup(setup_result())) == 44
    with pytest.raises(ValueError, match="at least 0.25"):
        evaluation.validate_range(1.0, 0.125, "common")
    with pytest.raises(ValueError, match="exactly divisible"):
        evaluation.validate_range(1.1, 0.25, "common")
    with pytest.raises(ValueError, match="at least 4"):
        evaluation.validate_range(0.75, 0.25, "common")


def test_setup_requires_explicit_good_alignment_confirmation() -> None:
    setup = setup_result()
    setup["confirmed_good_alignment"] = False
    with pytest.raises(ValueError, match="confirm"):
        evaluation.validate_setup(setup)


def test_pair_placement_is_ordered_moves_with_capture_only_after_final() -> None:
    positions = machine_positions()
    state = {
        "last_machine_positions_um": positions,
        "queue": [],
    }
    origin = evaluation.stage_pose(positions)
    target = evaluation.modal_target_pose(origin, "z_common", 1.0)
    evaluation.schedule_pose_moves(
        state,
        target,
        purpose="test_pair",
        sample_after=True,
        sample_meta={"mode_id": "z_common", "requested_modal_um": 1.0},
        phase_after="scan",
    )
    assert [value["stage"] for value in state["queue"]] == ["Align_Z1", "Align_Z2"]
    assert state["queue"][0]["sample_after"] is False
    assert state["queue"][1]["sample_after"] is True


def test_start_resume_and_three_frame_actual_readback_sample(tmp_path: Path) -> None:
    state, state_path, output_path, image_path = start_state(tmp_path)
    evaluation.validate_session_state(state)
    next_result = evaluation.dispatch(
        {
            "schema_version": evaluation.SCHEMA_VERSION,
            "command": "next_operation",
            "state_path": str(state_path),
            "output_path": str(output_path),
            **flat_positions(machine_positions()),
        }
    )
    assert next_result["action"] == "capture"
    for frame_number in range(3):
        if frame_number:
            next_result = evaluation.dispatch(
                {
                    "schema_version": evaluation.SCHEMA_VERSION,
                    "command": "next_operation",
                    "state_path": str(state_path),
                    "output_path": str(output_path),
                    **flat_positions(
                        machine_positions(
                            tower_1_machine_z_um=10.01 + (frame_number - 1) * 0.01
                        )
                    ),
                }
            )
            assert next_result["action"] == "capture"
        result = evaluation.dispatch(
            {
                "schema_version": evaluation.SCHEMA_VERSION,
                "command": "record_frame",
                "state_path": str(state_path),
                "output_path": str(output_path),
                "image_path": str(image_path),
                **flat_positions(machine_positions(tower_1_machine_z_um=10.01 + frame_number * 0.01)),
                **analog_fields(),
            }
        )
    assert result["action"] == "placement_recorded"
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    placement = saved["placements"][0]
    assert placement["frame_count"] == 3
    assert placement["actual_modal_um"] == pytest.approx(0.01)
    assert placement["maximum_absolute_off_mode_um"] == pytest.approx(0.01)
    assert placement["frames"][0]["analog_readbacks"]["camera_exposure"] == 10000.0
    assert placement["physical_separation_sign_commissioned"] is False
    assert placement["brightness_excess_score"] > 0.0
    assert (Path(saved["evidence_dir"]) / "tables" / "frames.csv").is_file()
    assert (Path(saved["evidence_dir"]) / "manifest.json").is_file()


def test_review_accept_extend_cancel_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state, _, _, _ = start_state(tmp_path)
    state["phase"] = "mode_review"
    state["mode_states"][0]["pending_displacements_um"] = []
    monkeypatch.setattr(evaluation, "render_mode_report", lambda *_args: tmp_path / "report.png")
    monkeypatch.setattr(evaluation, "render_combined_report", lambda *_args: None)

    accepted = copy.deepcopy(state)
    evaluation.handle_mode_review(accepted, {"review_result": {"action": "accept"}})
    assert accepted["current_mode_index"] == 1
    assert accepted["mode_states"][0]["reviewed"] is True

    extended = copy.deepcopy(state)
    evaluation.handle_mode_review(
        extended,
        {"review_result": {"action": "extend", "new_half_range_um": 1.5}},
    )
    assert extended["mode_states"][0]["pending_displacements_um"] == [
        1.25, 1.5, 0.0, -1.25, -1.5, 0.0
    ]

    cancelled = copy.deepcopy(state)
    cancelled["last_machine_positions_um"] = machine_positions(tower_1_machine_z_um=11.0, tower_2_machine_z_um=31.0)
    evaluation.handle_mode_review(cancelled, {"review_result": {"action": "cancel"}})
    assert [value["stage"] for value in cancelled["queue"]] == ["Align_Z1", "Align_Z2"]
    assert cancelled["restoration"]["operator_confirmed"] is None
    assert cancelled["restoration"]["verification_policy"] == (
        "fresh_readback_operator_gate_no_invented_numeric_tolerance"
    )


def test_extension_budget_is_checked_before_new_outer_points(tmp_path: Path) -> None:
    state, _, _, _ = start_state(tmp_path)
    state["mode_states"][0]["pending_displacements_um"] = []
    state["placements"] = [{} for _ in range(evaluation.MAX_PLACEMENTS - 1)]
    with pytest.raises(ValueError, match="above the 1600 ceiling"):
        evaluation.validate_extension(state, 1.5)


def test_quadratic_gaussian_and_non_verdict_fit_outputs() -> None:
    x = np.linspace(-2.0, 2.0, 17)
    quadratic_y = 10.0 - 0.7 * x**2 + 0.2 * x
    quadratic = evaluation.fit_profile(x.tolist(), quadratic_y.tolist())
    assert quadratic["quadratic"]["ok"] is True
    assert quadratic["quadratic"]["residual_rms"] < 1e-10
    assert "verdict" not in quadratic

    gaussian_y = evaluation.offset_gaussian(x, 0.2, 3.0, 0.3, 0.7)
    gaussian = evaluation.fit_profile(x.tolist(), gaussian_y.tolist())
    assert gaussian["gaussian"]["ok"] is True
    assert gaussian["gaussian"]["residual_rms"] < 1e-6
    assert gaussian["gaussian"]["parameters"]["mu_um"] == pytest.approx(0.3, abs=1e-4)

    multimodal_y = np.exp(-((x - 0.8) ** 2) / 0.2) + np.exp(-((x + 0.8) ** 2) / 0.2)
    multimodal = evaluation.fit_profile(x.tolist(), multimodal_y.tolist())
    assert "verdict" not in multimodal
    assert multimodal["gaussian"]["maximum_absolute_residual"] > 0.05


def test_report_uses_actual_positions_and_handles_nonpositive_log_values(tmp_path: Path) -> None:
    state, _, _, _ = start_state(tmp_path)
    placements = []
    for sequence, requested in enumerate(
        evaluation.initial_scan_displacements(1.0, 0.25), start=1
    ):
        actual = requested + 0.01 * sequence
        score = -0.01 if sequence == 1 else 1.0 - 0.15 * actual**2
        modal = {
            "z_common_um": actual,
            "z_differential_um": 0.002 * sequence,
            "y_common_um": 0.0,
            "y_differential_um": 0.0,
        }
        frames = [
            {
                "modal_coordinates_um": modal,
                "analysis": {
                    "grating_score": score + offset,
                    "brightness_excess_score": 20.0 + score + offset,
                },
            }
            for offset in (-0.001, 0.0, 0.001)
        ]
        placements.append(
            {
                "sequence": sequence,
                "mode_id": "z_common",
                "requested_modal_um": requested,
                "actual_modal_um": actual,
                "grating_score": score,
                "grating_score_mad": 0.001,
                "brightness_excess_score": 20.0 + score,
                "brightness_excess_score_mad": 0.001,
                "modal_coordinates_um": modal,
                "frames": frames,
            }
        )
    state["placements"] = placements
    report = evaluation.render_mode_report(state, "z_common")
    combined = evaluation.render_combined_report(state)
    assert report.is_file() and report.stat().st_size > 0
    assert combined and combined.is_file() and combined.stat().st_size > 0
    report_data = json.loads(report.with_suffix(".json").read_text(encoding="utf-8"))
    assert [value["actual_modal_um"] for value in report_data["placements"]] == [
        value["actual_modal_um"] for value in placements
    ]
    assert "verdict" not in report_data


def test_normal_completion_schedules_restore_of_original_pose(tmp_path: Path) -> None:
    state, _, _, _ = start_state(tmp_path)
    state["current_mode_index"] = len(evaluation.MODE_SPECS)
    state["last_machine_positions_um"] = machine_positions(
        tower_1_machine_y_um=21.0,
        tower_2_machine_y_um=39.0,
    )
    state["queue"] = []
    evaluation.drive_scan(state)
    assert [value["stage"] for value in state["queue"]] == ["Align_Y1", "Align_Y2"]
    assert state["restoration"]["requested_pose"] == state["origin_pose"]
    assert state["queue"][-1]["phase_after"] == "restoration_review"


@pytest.mark.parametrize(
    ("action", "expected_phase", "expected_status"),
    (("confirm", "complete", "running"), ("reject", "restoration_failed", "error")),
)
def test_restoration_readback_review_blocks_completion_and_never_retries_motion(
    tmp_path: Path, action: str, expected_phase: str, expected_status: str
) -> None:
    state, _, _, _ = start_state(tmp_path)
    state["phase"] = "restoration_review"
    state["restoration"] = {
        "requested_at_utc": "2026-08-30T00:00:00Z",
        "requested_pose": dict(state["origin_pose"]),
        "intended_outcome": "complete",
        "operator_confirmed": None,
        "verification_policy": "fresh_readback_operator_gate_no_invented_numeric_tolerance",
    }
    evaluation.handle_restoration_review(
        state, {"review_result": {"action": action}}
    )
    assert state["phase"] == expected_phase
    assert state["status"] == expected_status
    assert state["queue"] == []
    assert state["restoration"]["operator_confirmed"] is (action == "confirm")


def test_all_four_modes_drive_to_completion_with_auto_accepted_reviews(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state, state_path, output_path, image_path = start_state(tmp_path)
    report_path = Path(state["evidence_dir"]) / "reports" / "test.png"
    monkeypatch.setattr(evaluation, "render_mode_report", lambda *_args: report_path)
    monkeypatch.setattr(evaluation, "render_combined_report", lambda *_args: report_path)
    state_holder = {"state": copy.deepcopy(state)}

    def load_in_memory(_params: dict[str, object]) -> dict[str, object]:
        evaluation.validate_session_state(state_holder["state"])
        return state_holder["state"]

    def persist_in_memory(
        current_state: dict[str, object], _params: dict[str, object]
    ) -> None:
        evaluation.validate_session_state(current_state)
        state_holder["state"] = current_state

    # Disk serialization/resume and CSV/JSON evidence are covered separately.
    # Keeping this exhaustive 132-frame state-machine replay in memory avoids
    # OneDrive latency tripping the repository's 120-second per-test watchdog.
    monkeypatch.setattr(evaluation, "load_state", load_in_memory)
    monkeypatch.setattr(evaluation, "persist_state", persist_in_memory)
    monkeypatch.setattr(evaluation.shutil, "copy2", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(evaluation.optical, "sha256_file", lambda _path: "test-sha256")
    monkeypatch.setattr(
        evaluation,
        "run_ui_subprocess",
        lambda request: {
            "action": "confirm"
            if request.get("mode") == "restoration_verification"
            else "accept"
        },
    )
    current = flat_positions(machine_positions())
    stage_key = {
        "Align_Z1": "tower_1_machine_z_um",
        "Align_Y1": "tower_1_machine_y_um",
        "Align_Z2": "tower_2_machine_z_um",
        "Align_Y2": "tower_2_machine_y_um",
    }
    for _ in range(2000):
        result = evaluation.dispatch(
            {
                "schema_version": evaluation.SCHEMA_VERSION,
                "command": "next_operation",
                "state_path": str(state_path),
                "output_path": str(output_path),
                **current,
            }
        )
        if result["action"] == "move":
            current[stage_key[result["stage1"]]] = float(result["target1_um"])
            recorded = evaluation.dispatch(
                {
                    "schema_version": evaluation.SCHEMA_VERSION,
                    "command": "record_move",
                    "state_path": str(state_path),
                    "output_path": str(output_path),
                    **current,
                }
            )
            assert recorded["action"] == "move_recorded"
        elif result["action"] == "capture":
            recorded = evaluation.dispatch(
                {
                    "schema_version": evaluation.SCHEMA_VERSION,
                    "command": "record_frame",
                    "state_path": str(state_path),
                    "output_path": str(output_path),
                    "image_path": str(image_path),
                    **current,
                    **analog_fields(),
                }
            )
            assert recorded["action"] in {"frame_recorded", "placement_recorded"}
        elif result["action"] == "complete":
            break
        else:
            pytest.fail(f"unexpected evaluation action {result}")
    else:
        pytest.fail("evaluation did not complete")
    final = state_holder["state"]
    assert final["status"] == "complete"
    assert len(final["placements"]) == 44
    assert final["frame_counter"] == 132
    assert final["restoration"]["observed_pose"] == final["origin_pose"]
    assert final["restoration"]["operator_confirmed"] is True
    assert all(value["reviewed"] for value in final["mode_states"])


@pytest.mark.parametrize("old_schema", [1, 6])
def test_nonfinite_targets_and_wrong_schema_fail_closed(
    tmp_path: Path, old_schema: int
) -> None:
    result = evaluation.CleanroomOpticalOptimizationEvaluationStep().run(
        {"schema_version": old_schema, "command": "next_operation"}
    )
    assert result["action"] == "error"
    assert result["move_count"] == 0
    with pytest.raises(ValueError):
        evaluation.move_operation("Align_Z1", math.inf, "bad")
    with pytest.raises(ValueError):
        evaluation.move_operation("Align_X1", 1.0, "bad")


def test_generated_manual_xseq_is_exact_guarded_schema2_artifact() -> None:
    spec = importlib.util.spec_from_file_location("generate_cleanroom_yase_evaluation_test", TOOLS / "generate_cleanroom_yase.py")
    assert spec and spec.loader
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    generated = generator.optical_evaluation_sequence()
    canonical = MANUAL / "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq"
    assert canonical.read_text(encoding="utf-8") == generated
    root = ET.fromstring(generated)
    statements = root.findall("Statement")
    move_indices = [index for index, value in enumerate(statements) if value.attrib.get("Name") == "MoveStage"]
    assert {
        parameter_value(statements[index], "Stage") for index in move_indices
    } == set(evaluation.AXIS_ORDER)
    assert all(statements[index + 1].attrib.get("Name") == "SEQ::SUB_SYS_AxisWaitFinishList" for index in move_indices)
    assert sum(value.attrib.get("Name") == "GetAnalogOut" for value in statements) == 4
    assert "placement_recorded" in generated
    tmpython = [value for value in statements if value.attrib.get("Name") == "TMPython_ExecuteScript"]
    assert tmpython
    assert {parameter_value(value, "Interpreter") for value in tmpython} == {"Python_310_PYTHON_AUTOMATION_INTERPRETER"}
    assert {parameter_value(value, "Module") for value in tmpython} == {"cleanroom_optical_optimization_evaluation"}
    assert {parameter_value(value, "Class") for value in tmpython} == {"CleanroomOpticalOptimizationEvaluationStep"}
    assert {parameter_value(value, "ParamIn") for value in tmpython} == {"s_PythonInputJson"}
    assert {parameter_value(value, "ParamOut") for value in tmpython} == {"s_PythonResultJson"}


def test_evaluation_xseq_passes_active_preflight() -> None:
    spec = importlib.util.spec_from_file_location("cleanroom_preflight_evaluation_test", PYTHON_ENV / "cleanroom_preflight_check.py")
    assert spec and spec.loader
    preflight = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = preflight
    spec.loader.exec_module(preflight)
    results = preflight.check_one_xseq(
        MANUAL / "SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq"
    )
    assert not [value for value in results if value.status == "fail"]


def test_contract_schema_records_fixed_axis_and_sampling_contract() -> None:
    contract = json.loads(
        (
            ROOT
            / "cleanroom code"
            / "reference_data"
            / "cleanroom_optical_optimization_evaluation_contract_v2.schema.json"
        ).read_text(encoding="utf-8")
    )
    configuration = contract["$defs"]["session"]["properties"]["configuration"]["properties"]
    assert configuration["axis_order"]["const"] == list(evaluation.AXIS_ORDER)
    assert configuration["frames_per_placement"] == {"const": 3}
    assert configuration["minimum_increment_um"] == {"const": 0.25}
