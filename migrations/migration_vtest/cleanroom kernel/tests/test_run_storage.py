from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

PYTHON_ROOT = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ROOT) not in sys.path:
    sys.path.insert(0, str(PYTHON_ROOT))

import cleanroom_workflow as workflow
import standard_cleanroom_logging as bounded_logs
import standard_cleanroom_run_storage as storage_module
import standard_cleanroom_xseq_adapter as adapter


def make_storage(
    root: Path, session: str, *, run: str = "run_a", program: str = "optical_alignment"
):
    state = adapter.initial_state(program, {"path_mode": "local_experimental"})
    state["compatibility_json_projections"] = {
        storage_module.MEMORY_KEY: {
            "schema_version": workflow.SCHEMA_VERSION,
            "calibrations": {},
            "active_run": {"run_id": run, "status": "active"},
        }
    }
    return storage_module.RunStorage(state, root, session)


def test_repeated_invocations_and_other_runs_cannot_overwrite_each_other(
    tmp_path, monkeypatch
):
    root = tmp_path / "python_env"
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    first = make_storage(root, "attempt_1")
    second = make_storage(root, "attempt_2")
    other = make_storage(root, "attempt_3", run="run_b")
    legacy = root / "log" / "result.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text('{"historical":true}')
    targets = []
    for index, storage in enumerate((first, second, other)):
        with storage_module.activate(storage):
            params = adapter._runtime_params(
                json.dumps({"output_path": str(legacy)}), storage.state
            )
            target = Path(params["output_path"])
            adapter._atomic_write(target, json.dumps({"attempt": index}))
            adapter._capture_compatibility_projections(params, storage.state)
            targets.append(target)
            assert storage.state["compatibility_json_projections"][
                "log/result.json"
            ] == {"attempt": index}
    assert len(set(targets)) == 3
    assert [json.loads(p.read_text())["attempt"] for p in targets] == [0, 1, 2]
    assert legacy.read_text() == '{"historical":true}'


@pytest.mark.parametrize("program", ["optical_alignment", "manual_save", "calibrate_ball_1"])
def test_unprepared_invocations_have_distinct_bounded_paths_and_stable_resume(tmp_path, program):
    # Allocate every invocation before any directory is created: the old
    # minute/exists scheme assigned all of these to the same writable path.
    invocations = [make_storage(tmp_path, f"session_{number}", program=program) for number in range(40)]
    assert len({storage.runtime for storage in invocations}) == 40
    assert all(not storage.runtime.exists() for storage in invocations)
    for number, storage in enumerate(invocations):
        assert storage.record["directory_id"].startswith(program + "_")
        assert len(storage.record["directory_id"]) <= 53
        assert make_storage(tmp_path, f"session_{number}", program=program).runtime == storage.runtime
        restored = storage_module.RunStorage(json.loads(json.dumps(storage.state)), tmp_path, f"session_{number}")
        assert restored.runtime == storage.runtime


def test_runtime_marker_rejects_a_directory_owned_by_another_session(tmp_path):
    storage = make_storage(tmp_path, "first")
    storage.prepare()
    conflicting = json.loads(json.dumps(storage.state))
    conflicting["run_storage"]["session_id"] = "second"
    other = storage_module.RunStorage(conflicting, tmp_path, "second")
    with pytest.raises(ValueError, match="another invocation"):
        other.prepare()
    assert json.loads((storage.runtime / "storage.json").read_text())["session_id"] == "first"


def test_recovery_uses_recorded_owner_and_rehydrates_only_its_projection(
    tmp_path, monkeypatch
):
    root = tmp_path / "python_env"
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    first = make_storage(root, "restart_1")
    first.state["compatibility_json_projections"]["log/result.json"] = {"revision": 7}
    # Simulate a serialization boundary and a newer run in the shared memory.
    restored_state = json.loads(json.dumps(first.state))
    restored_state["compatibility_json_projections"][storage_module.MEMORY_KEY][
        "active_run"
    ]["run_id"] = "newer_run"
    restored = storage_module.RunStorage(restored_state, root, "ignored_new_session")
    assert restored.runtime == first.runtime
    with storage_module.activate(restored):
        target = restored.runtime / "result.json"
        adapter._restore_compatibility_projections(
            {"output_path": str(target)}, restored.state
        )
        assert json.loads(target.read_text()) == {"revision": 7}
        archive = root / "log" / "cleanroom_run_evidence" / "historical" / "review.json"
        archive.parent.mkdir(parents=True)
        archive.write_text('{"historical":true}')
        adapter._restore_compatibility_projections(
            {"review_path": str(archive)}, restored.state
        )
        assert archive.read_text() == '{"historical":true}'


def test_start_run_adopts_preflight_and_calibrations_without_flat_outputs(
    tmp_path, monkeypatch
):
    root = tmp_path / "python_env"
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    monkeypatch.setattr(workflow, "new_run_id", lambda _name: "20260908_run_a")
    storage = make_storage(root, "combined_1", program="combined_workflow")
    old_root = storage.owner_root
    variables = storage.state["variables"]
    with storage_module.activate(storage):
        params = adapter._runtime_params(
            json.dumps(
                {
                    "schema_version": workflow.SCHEMA_VERSION,
                    "run_name": "run_a",
                    "memory_path": str(root / "log" / "cleanroom_vision_memory.json"),
                    "output_path": str(root / "log" / "cleanroom_vision_memory.json"),
                }
            ),
            storage.state,
        )
        # Start Run imports a calibration snapshot, then clears previous run memory.
        storage.state["compatibility_json_projections"][storage_module.MEMORY_KEY][
            "calibrations"
        ] = {"ball_1": {"source": "earlier calibration"}}
        adapter._restore_compatibility_projections(params, storage.state)
        (storage.runtime / "preflight.json").write_text('{"checked":true}')
        variables["path"] = str(storage.runtime / "preflight.json")
        result = workflow.begin_run(params)
        adapter._capture_compatibility_projections(params, storage.state)
        assert result["run_id"] == "20260908_run_a"
        assert storage.owner_root.name == result["run_id"]
        assert not old_root.exists()
        assert json.loads((storage.runtime / "preflight.json").read_text()) == {
            "checked": True
        }
        assert Path(variables["path"]) == storage.runtime / "preflight.json"
        memory = json.loads(Path(params["memory_path"]).read_text())
        assert memory["active_run"]["run_id"] == result["run_id"]
        assert memory["calibrations"]["ball_1"]["source"] == "earlier calibration"
    assert not list((root / "log").glob("*.json"))


def test_camera_copy_and_ui_scratch_stay_with_invocation(tmp_path, monkeypatch):
    root = tmp_path / "python_env"
    storage = make_storage(root, "image_test")
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    transfer = root / "log" / "python_vision_input.bmp"
    monkeypatch.setattr(adapter, "LOCAL_IMAGE_PATH", transfer)
    transfer.parent.mkdir(parents=True)
    transfer.write_bytes(b"test frame")
    with storage_module.activate(storage):
        params = adapter._runtime_params(
            json.dumps({"image_path": adapter.MACHINE_IMAGE_PATHS[0]}), storage.state
        )
        image = Path(params["image_path"])
        assert image.is_relative_to(storage.runtime / "scratch")
        transfer.write_bytes(b"next transfer")
        assert image.read_bytes() == b"test frame"
        with storage_module.temporary_directory(prefix="dialog_") as folder:
            temporary = Path(folder)
            assert temporary.is_relative_to(storage.runtime / "scratch")
        assert not temporary.exists()


def test_explicit_evidence_root_keeps_its_existing_meaning(tmp_path, monkeypatch):
    root = tmp_path / "python_env"
    monkeypatch.setattr(adapter, "PYTHON_ROOT", root)
    storage = make_storage(root, "explicit_evidence")
    explicit = tmp_path / "selected_evidence_root"
    with storage_module.activate(storage):
        params = adapter._runtime_params(
            json.dumps({"record_folder_root": str(explicit)}), storage.state
        )
        assert workflow.default_evidence_root(params) == explicit




def test_vendor_log_handler_routes_only_its_sink_and_rotates_with_a_total_bound(
    tmp_path, monkeypatch
):
    root = tmp_path / "python_env"
    log_root = root / "log"
    log_root.mkdir(parents=True)
    logger = logging.getLogger("test.cleanroom.vendor")
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    original = logging.FileHandler(log_root / "tmpython_worker.log")
    unrelated = logging.FileHandler(log_root / "other_application.log")
    logger.addHandler(original)
    logger.addHandler(unrelated)
    monkeypatch.setattr(bounded_logs, "MAX_BYTES", 128 * 1024)
    try:
        assert bounded_logs.install_tmpython_log_bounds(log_root) == 1
        assert bounded_logs.install_tmpython_log_bounds(log_root) == 0
        assert unrelated in logger.handlers
        logger.info("outside kernel invocation")
        storage = make_storage(root, "log_owner")
        with storage_module.activate(storage):
            for _ in range(12):
                logger.debug("x" * 200_000)
        logger.info("after kernel invocation")
        files = list((storage.runtime / "logs").glob("tmpython.log*"))
        assert len(files) <= bounded_logs.BACKUP_COUNT + 1
        assert sum(p.stat().st_size for p in files) <= bounded_logs.MAX_BYTES * (
            bounded_logs.BACKUP_COUNT + 1
        )
        assert all(p.stat().st_size <= bounded_logs.MAX_BYTES for p in files)
        service = (log_root / "_service" / "tmpython.log").read_text()
        assert "outside kernel" in service and "after kernel" in service
        assert "xxxxxxxx" not in service
        assert (log_root / "tmpython_worker.log").stat().st_size == 0
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)
            handler.close()


@pytest.mark.parametrize("name", ["../outside", "x/y", "x\\y", "CON", "run.", "", ".."])
def test_run_owner_cannot_escape_or_use_reserved_windows_names(name):
    with pytest.raises(ValueError):
        storage_module.component(name)


def test_service_rotation_is_serialized_between_worker_processes(tmp_path):
    script = """
import logging, sys
from pathlib import Path
import standard_cleanroom_logging as bounded
bounded.MAX_BYTES = 4096
handler = bounded.BoundedTMPythonHandler(Path(sys.argv[1]))
logger = logging.getLogger('worker')
logger.propagate = False
logger.setLevel(logging.DEBUG)
logger.addHandler(handler)
for number in range(150):
    logger.info('worker_%s:%s:%s', sys.argv[2], number, 'x' * 200)
"""
    environment = {**os.environ, "PYTHONPATH": str(PYTHON_ROOT)}
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(tmp_path), str(index)],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        for index in range(2)
    ]
    for process in processes:
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, (stdout, stderr)
        assert not stderr
    logs = list((tmp_path / "_service").glob("tmpython.log*"))
    assert len(logs) == 4
    assert sum(path.stat().st_size for path in logs) <= 4 * 4096
    for path in logs:
        for line in path.read_text().splitlines():
            worker, number, payload = line.split(":")
            assert worker in {"worker_0", "worker_1"}
            assert number.isdigit()
            assert payload == "x" * 200
