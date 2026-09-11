from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

STANDARD_ROOT = Path(__file__).resolve().parents[1]
PYTHON_ROOT = STANDARD_ROOT / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

import cleanroom_autofocus as autofocus
import cleanroom_manual_save as manual_save
import cleanroom_workflow as workflow
import standard_cleanroom_entries as entries
import standard_cleanroom_xseq_adapter as adapter
from standard_cleanroom_host import EntryDecision, EntryRegistry, StandardCleanroomHost
from standard_cleanroom_virtual_machine import OfflineVirtualMachine, run_to_terminal


def _isolated_python_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "python_env"
    (root / "log").mkdir(parents=True)
    shutil.copy2(PYTHON_ROOT / "cleanroom_data.json", root / "cleanroom_data.json")
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    monkeypatch.setattr(
        adapter, "LOCAL_IMAGE_PATH", root / "log" / "python_vision_input.bmp"
    )
    return root


def _capture_test_image(_count: int, _payload: dict[str, Any]) -> None:
    """Write one valid, unsaturated scratch frame for offline entry tests."""

    image = np.full((64, 64), 20, dtype=np.uint8)
    image[28:36, 28:36] = 180
    adapter.LOCAL_IMAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(adapter.LOCAL_IMAGE_PATH), image)


def _current_run_memory(run_id: str) -> dict[str, Any]:
    return {
        "schema_version": workflow.SCHEMA_VERSION,
        "created_at_utc": "2026-09-04T12:00:00Z",
        "calibrations": {},
        "active_run": {
            "run_id": run_id,
            "status": "completed",
            "started_at_utc": "2026-09-04T12:00:00Z",
            "completed_at_utc": "2026-09-04T12:10:00Z",
            "active_run_contract_version": workflow.ACTIVE_RUN_CONTRACT_VERSION,
            "capture_contract_version": workflow.CAPTURE_CONTRACT_VERSION,
            "side_y_convention": workflow.SIDE_Y_CONVENTION,
            "fine_xz_anchor_convention": workflow.FINE_XZ_ANCHOR_CONVENTION,
            "final_x_target_convention": workflow.FINAL_X_TARGET_CONVENTION,
            "top_x_coordinate_convention": workflow.TOP_X_COORDINATE_CONVENTION,
        },
    }


def _host_with_projection(
    database: Path, entry_id: str, projection: dict[str, Any]
) -> StandardCleanroomHost:
    registry = EntryRegistry()
    registry.register(
        "seed_shared_state",
        lambda _context: EntryDecision.done(
            {"message": "seeded"},
            domain_state={
                "compatibility_json_projections": {
                    "log/cleanroom_vision_memory.json": projection
                }
            },
        ),
    )
    registry.register(entry_id, entries.ENTRY_HANDLERS[entry_id])
    host = StandardCleanroomHost(database, registry)
    seeded = host.run(
        {
            "schema_version": 1,
            "entry_id": "seed_shared_state",
            "entry_input": {},
            "observation": None,
        }
    )
    assert seeded["status"] == "done"
    return host


def _session_state(database: Path, session_id: str) -> dict[str, Any]:
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT domain_state_json FROM sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    assert row is not None
    return json.loads(row[0])


def _projection_with_action(
    state: dict[str, Any], expected_action: str
) -> dict[str, Any]:
    projections = state.get("compatibility_json_projections") or {}
    matches = [
        value
        for value in projections.values()
        if isinstance(value, dict) and value.get("action") == expected_action
    ]
    assert len(matches) == 1, projections
    return matches[0]


def _establish_calibrations(
    host: StandardCleanroomHost,
    machine: OfflineVirtualMachine,
    isolated_root: Path,
) -> None:
    data = json.loads((isolated_root / "cleanroom_data.json").read_text())
    for entry_id, position_id in (
        ("SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly", "1.1"),
        ("SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly", "5.1"),
    ):
        _set_machine_from_saved_position(machine, data["stored_positions"][position_id])
        calibrated = run_to_terminal(
            host,
            entry_id,
            machine,
            entry_input={"path_mode": "local_experimental"},
        )
        assert calibrated["status"] == "done", calibrated


def test_combined_start_run_cancellation_has_no_motion_or_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolated_root = _isolated_python_root(tmp_path, monkeypatch)
    monkeypatch.setattr(
        workflow,
        "open_run_name_dialog",
        lambda _params: {"action": "cancelled", "cancelled": True},
    )
    entry_id = "SUB_CleanroomCombinedWorkflow_Guarded"
    host = StandardCleanroomHost(tmp_path / "combined-cancel.sqlite3")
    machine = OfflineVirtualMachine(capture_hook=_capture_test_image)
    _establish_calibrations(host, machine, isolated_root)
    machine.trace.clear()
    machine.capture_count = 0

    result = run_to_terminal(
        host,
        entry_id,
        machine,
        entry_input={"path_mode": "local_experimental"},
    )

    assert result["status"] == "done"
    assert result["summary"]["ErrorType"] == 0.0
    assert "cancelled" in result["summary"]["ErrorMessage"].lower()
    assert [item["kind"] for item in machine.trace] == ["snapshot_pose"]
    assert machine.capture_count == 0
    assert machine.effect_count_by_action == {}


def _set_machine_from_saved_position(
    machine: OfflineVirtualMachine, saved: dict[str, Any]
) -> None:
    pose = saved["machine_positions_um"]
    stage_map = {
        "Camera_X": ("camera", "machine_x_um"),
        "Camera_Y": ("camera", "machine_y_um"),
        "Camera_Z": ("camera", "machine_z_um"),
        "Align_X1": ("tower_1", "machine_x_um"),
        "Align_Y1": ("tower_1", "machine_y_um"),
        "Align_Z1": ("tower_1", "machine_z_um"),
        "Align_X2": ("tower_2", "machine_x_um"),
        "Align_Y2": ("tower_2", "machine_y_um"),
        "Align_Z2": ("tower_2", "machine_z_um"),
        "Zoom": ("zoom", "zoom_um"),
    }
    for stage, (owner, coordinate) in stage_map.items():
        if owner in pose and coordinate in pose[owner]:
            machine.positions_um[stage] = float(pose[owner][coordinate])


def test_combined_first_review_cancel_preserves_uncommitted_capture_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reach a real review using only the copied, operator-trusted positions."""

    isolated_root = _isolated_python_root(tmp_path, monkeypatch)
    machine = OfflineVirtualMachine(capture_hook=_capture_test_image)
    host = StandardCleanroomHost(tmp_path / "combined-review.sqlite3")

    # Establish both calibrations through their real experimental entries.  No
    # test-only coordinate is synthesized: the VM receives the exact stored
    # pickup poses from the copied current cleanroom data.
    _establish_calibrations(host, machine, isolated_root)

    monkeypatch.setattr(
        workflow,
        "open_run_name_dialog",
        lambda _params: {
            "action": "submitted",
            "run_name": "offline_review",
            workflow.TOP_VIEW_SCALE_REFERENCE_KEY: 520.0,
            workflow.SIDE_VIEW_SCALE_REFERENCE_KEY: 140.0,
            "measurement_scale_source": "test_start_run_dialog",
        },
    )
    review_calls: list[str] = []
    review_scales: list[dict[str, Any]] = []

    def cancel_review(params: dict[str, Any]) -> dict[str, Any]:
        review_calls.append(str(params.get("capture_id") or ""))
        review_scales.append(dict(params.get("measurement_scale") or {}))
        return {
            "action": "cancelled",
            "cancelled": True,
            "capture_id": params.get("capture_id"),
        }

    monkeypatch.setattr(workflow, "open_review_ui", cancel_review)
    machine.trace.clear()
    machine.capture_count = 0
    combined = run_to_terminal(
        host,
        "SUB_CleanroomCombinedWorkflow_Guarded",
        machine,
        entry_input={"path_mode": "local_experimental"},
        maximum_commands=500,
    )

    assert combined["status"] == "cancelled", combined
    assert review_calls == ["2.1.1R"]
    expected_scale = workflow.measurement_scale_snapshot(520.0, 140.0)
    assert review_scales == [expected_scale]
    assert machine.capture_count == 1
    assert any(item["kind"] == "move_stage" for item in machine.trace)
    state = _session_state(tmp_path / "combined-review.sqlite3", combined["session_id"])
    memory = state["compatibility_json_projections"]["log/cleanroom_vision_memory.json"]
    assert memory["active_run"]["status"] == "active"
    assert memory["active_run"]["measurement_scale"] == expected_scale
    assert memory["active_run"]["measurement_scale_source"] == "test_start_run_dialog"
    assert "2.1.1R" not in memory.get("capture_records", {})
    runtime = isolated_root / "log" / "cleanroom_run_evidence" / memory["active_run"]["run_id"] / "runtime" / combined["session_id"]
    assert (runtime / "cleanroom_vision_memory.json").is_file()
    assert (runtime / "kernel_status.json").is_file()
    assert (runtime / "scratch" / "python_vision_input.bmp").is_file()
    assert not list((isolated_root / "log").glob("*.json"))


def test_autofocus_setup_cancel_uses_one_frame_and_no_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolated_python_root(tmp_path, monkeypatch)
    monkeypatch.setattr(
        autofocus,
        "open_autofocus_dialog",
        lambda *_args, **_kwargs: {"cancelled": True},
    )
    entry_id = "SUB_CleanroomAutofocus_Guarded"
    database = tmp_path / "autofocus-cancel.sqlite3"
    host = _host_with_projection(
        database, entry_id, _current_run_memory("offline-autofocus")
    )
    machine = OfflineVirtualMachine(capture_hook=_capture_test_image)

    result = run_to_terminal(
        host,
        entry_id,
        machine,
        entry_input={"path_mode": "local_experimental"},
    )

    assert result["status"] == "done", result
    assert machine.capture_count == 1
    assert not any(item["kind"] == "move_stage" for item in machine.trace)
    state = _session_state(database, result["session_id"])
    projection = _projection_with_action(state, "cancelled")
    assert projection["camera_y_moved"] is False
    assert projection["move_count"] == 0


def test_manual_save_cancel_brackets_capture_without_archive_or_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolated_root = _isolated_python_root(tmp_path, monkeypatch)
    monkeypatch.setattr(
        manual_save,
        "open_manual_save_ui",
        lambda *_args, **_kwargs: {"cancelled": True},
    )
    entry_id = "SUB_CleanroomManualSavePosition_ReadOnly"
    database = tmp_path / "manual-save-cancel.sqlite3"
    host = StandardCleanroomHost(database)
    machine = OfflineVirtualMachine(capture_hook=_capture_test_image)

    result = run_to_terminal(
        host,
        entry_id,
        machine,
        entry_input={"path_mode": "local_experimental"},
    )

    assert result["status"] == "done", result
    assert machine.capture_count == 1
    assert not any(item["kind"] == "move_stage" for item in machine.trace)
    state = _session_state(database, result["session_id"])
    projection = _projection_with_action(state, "manual_save_position_cancelled")
    assert projection["archive_saved"] is False
    assert projection["operational_memory_updated"] is False
    assert not (isolated_root / "log" / "manual_saved_position_images").exists()


def test_manual_save_simulator_calibration_archives_intent_without_motion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    isolated_root = _isolated_python_root(tmp_path, monkeypatch)
    selected_label = (
        "simcal_tower1_bare_tool_head_plate_image_left_edge_midpoint"
    )
    monkeypatch.setattr(
        manual_save,
        "open_manual_save_ui",
        lambda *_args, **_kwargs: {
            "cancelled": False,
            "selected_save_label": selected_label,
            "custom_save_name": "",
        },
    )
    entry_id = "SUB_CleanroomManualSavePosition_ReadOnly"
    database = tmp_path / "manual-save-simcal.sqlite3"
    host = StandardCleanroomHost(database)
    machine = OfflineVirtualMachine(capture_hook=_capture_test_image)

    result = run_to_terminal(
        host,
        entry_id,
        machine,
        entry_input={"path_mode": "local_experimental"},
    )

    assert result["status"] == "done", result
    assert machine.capture_count == 1
    assert not any(item["kind"] == "move_stage" for item in machine.trace)
    state = _session_state(database, result["session_id"])
    projection = _projection_with_action(state, "manual_save_position_archived")
    assert projection["move_count"] == 0
    assert projection["ok"] is True
    saved_metadata = Path(projection["saved_metadata_path"])
    assert saved_metadata.is_relative_to(isolated_root)
    metadata = json.loads(saved_metadata.read_text(encoding="utf-8"))
    assert metadata["save_label"] == selected_label
    assert metadata["move_count"] == 0
    assert metadata["calibration_intent"]["calibration_subject"] == "tower_1"
    assert (
        metadata["calibration_intent"]["tool_reference_point"]
        == "center_of_bare_tool_head"
    )






def _historical_replay_source() -> Path:
    source = (
        STANDARD_ROOT
        / "reference_data"
        / "historical_replay_runs"
        / "20260827T140900_laser_working"
    )
    assert source.is_dir(), (
        "the self-contained historical replay fixture is unavailable"
    )
    return source


def test_historical_replay_fixture_is_exact() -> None:
    source = _historical_replay_source()
    tree_hash = hashlib.sha256()
    files = sorted(path for path in source.rglob("*") if path.is_file())
    for path in files:
        relative = path.relative_to(source).as_posix()
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        tree_hash.update(f"{relative}\t{file_hash}\n".encode())
    assert len(files) == 28
    assert (
        tree_hash.hexdigest()
        == "76368d86f499b91cd1f67ba06d14cde713d306245d94bbf0d9aff141c87f45b2"
    )




