"""Reusable autofocus uses measured pixels and survives JSON-only continuation."""
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np
from PIL import Image
import pytest


KERNEL = Path(__file__).parents[1]
SIMULATOR = KERNEL.parent / "yase developer simulator"


@pytest.fixture
def operation(monkeypatch):
    monkeypatch.syspath_prepend(str(KERNEL / "python_env"))
    spec = importlib.util.spec_from_file_location("autofocus_operation_tested", KERNEL / "python_env/autofocus_operation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def drive(operation, state, image_for_y, tmp_path, *, verification_offset=0, readback_offset=0):
    result = None
    commands = []
    y = None
    for _ in range(150):
        reply = operation.advance_autofocus(state, result)
        # Every boundary is a serialization/restart point. There are no live
        # closures, image objects or Python stacks in persisted operation state.
        state = json.loads(json.dumps(state))
        if reply["command"] is None:
            for _ in range(3):
                assert operation.advance_autofocus(state, {}) == reply
            return reply["result"], commands, state
        command = reply["command"]
        commands.append(command)
        if command["kind"] == "move_stage":
            assert command["payload"]["stage"] == "Camera_Y"
            y = command["payload"]["target_position_um"]
            result = {"position_um": y + readback_offset}
        elif command["kind"] == "capture_frame":
            image = image_for_y(y)
            path = tmp_path / "camera.png"
            Image.fromarray(image).save(path)
            result = {"image_path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        elif command["kind"] == "snapshot_pose":
            assert command["payload"]["profile"] == "single_stage"
            assert command["payload"]["stage"] == "Camera_Y"
            result = {"position_um": y + verification_offset}
        else:
            pytest.fail(f"Unexpected autofocus command: {command}")
    pytest.fail("Autofocus exceeded bounded test command budget")


def test_focus_fixture_peak_is_measured_and_freshly_verified(operation, monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SIMULATOR))
    from camera_calibration import read_camera_scene
    from simulator_core import PlateCalibration, DEFAULT_CALIBRATION_PATH, _make_synthetic_pixels
    profile = read_camera_scene()
    fragment = json.loads((SIMULATOR / "scenes/plate_calibration.json").read_text())
    for name, fields in fragment["geometry"].items():
        profile["geometry"][name].update(fields)
    positions = dict(profile["reference_stages_um"]["safe"])
    positions.update(Camera_X=-88997, Camera_Z=-47694.25, Zoom=0)
    calibration = PlateCalibration.from_cleanroom_data(DEFAULT_CALIBRATION_PATH)

    def camera(y):
        width, height, rgb = _make_synthetic_pixels(calibration, {**positions, "Camera_Y": y}, size=2592,
            scene_profile=profile, settings={"cam_12_ExpTime": 1000, "Illu_Coax": .7, "Illu_1": 0, "Illu_2": 0})
        return np.frombuffer(rgb, np.uint8).reshape(height, width, 3)

    result, commands, state = drive(operation, operation.start_autofocus(-45495.75), camera, tmp_path)
    assert result["status"] == "focused", result
    assert abs(result["best_y_um"] - (-45195.75)) <= 50
    assert result["verified_y_um"] == result["best_y_um"]
    assert result["final_image"]["observed_y_um"] == result["best_y_um"]
    assert result["final_image"]["image_sha256"]
    assert result["metric"] == "tenengrad"
    assert len(result["samples"]) == 13
    assert [command["kind"] for command in commands[-3:]] == ["move_stage", "capture_frame", "snapshot_pose"]
    assert all(-46295.75 <= sample["observed_y_um"] <= -44695.75 for sample in result["samples"])
    assert all(command["payload"]["velocity_um_s"] == 500 for command in commands if command["kind"] == "move_stage")
    assert state["phase"] == "done"


@pytest.mark.parametrize("shape,reason", [
    ("flat", "flat"), ("endpoint", "endpoint"), ("multiple", "Multiple"), ("tied", "share the best"),
])
def test_unbracketed_or_ambiguous_scores_stop_without_guessing(operation, tmp_path, shape, reason):
    checker = np.indices((80, 100)).sum(axis=0) // 4 % 2
    def camera(y):
        if shape == "flat":
            amplitude = 0
        elif shape == "endpoint":
            amplitude = 20 + (y + 800) / 10
        else:
            amplitude = {-800: 20, -400: 180, 0: 20, 400: 180 if shape == "tied" else 160, 800: 20}[y]
        gray = (checker * amplitude).astype(np.uint8)
        return np.repeat(gray[:, :, None], 3, axis=2)
    result, commands, state = drive(operation, operation.start_autofocus(0), camera, tmp_path)
    assert result["status"] == "uncertain"
    assert reason in result["reason"]
    assert len(result["samples"]) == 5
    assert len(commands) == 10
    assert result["best_y_um"] in [-800, -400, 0, 400, 800]
    assert result["final_image"] is None
    assert commands[-1]["kind"] == "capture_frame"
    assert state["phase"] == "done"


@pytest.mark.parametrize("offset", [-0.2, 0.2])
def test_encoder_shake_does_not_reject_scan_endpoints_or_duplicate_peak(operation, tmp_path, offset):
    checker = np.indices((80, 100)).sum(axis=0) // 4 % 2
    def camera(y):
        amplitude = 240 * np.exp(-(y / 180) ** 2)
        return (checker * amplitude).astype(np.uint8)
    result, commands, _ = drive(operation, operation.start_autofocus(0), camera, tmp_path,
                                readback_offset=offset, verification_offset=-offset)
    assert result["status"] == "focused", result["reason"]
    targets = [sample["target_y_um"] for sample in result["samples"]]
    assert len(targets) == len(set(targets))
    assert all(-800 <= c["payload"]["target_position_um"] <= 800
               for c in commands if c["kind"] == "move_stage")


@pytest.mark.parametrize("outside", [-800.401, 800.401])
def test_readback_beyond_shake_allowance_still_stops(operation, outside):
    state = operation.start_autofocus(0)
    operation.advance_autofocus(state)
    reply = operation.advance_autofocus(state, {"position_um": outside})
    assert reply["result"]["status"] == "uncertain"
    assert "outside" in reply["result"]["reason"]


@pytest.mark.parametrize("case", ["missing", "changed"])
def test_missing_or_changed_capture_stops_before_another_move(operation, tmp_path, case):
    state = operation.start_autofocus(0)
    operation.advance_autofocus(state)
    operation.advance_autofocus(state, {"position_um": -800})
    path = tmp_path / "image.bmp"
    receipt = {"image_path": str(path)}
    if case == "changed":
        Image.new("RGB", (100, 80), (50, 50, 50)).save(path)
        receipt["sha256"] = "0" * 64
    result = operation.advance_autofocus(state, receipt)
    assert result["command"] is None and result["result"]["status"] == "uncertain"
    assert result["result"]["samples"] == []
    assert operation.advance_autofocus(state) == result


def test_final_camera_readback_must_still_support_selected_focus_sample(operation, tmp_path):
    checker = np.indices((80, 100)).sum(axis=0) // 4 % 2
    def camera(y):
        amplitude = max(1, 200 - (y / 80) ** 2)
        gray = (checker * amplitude).astype(np.uint8)
        return np.repeat(gray[:, :, None], 3, axis=2)
    result, commands, _ = drive(operation, operation.start_autofocus(0), camera, tmp_path, verification_offset=100)
    assert result["status"] == "uncertain"
    assert "half a fine step" in result["reason"]
    assert result["best_y_um"] == 0 and result["verified_y_um"] == 100
    assert commands[-1]["kind"] == "snapshot_pose"


@pytest.mark.parametrize("kwargs", [{"half_range_um": 0}, {"fine_step_um": .01}, {"speed_um_s": 0}, {"roi": [20, 20, 10, 10]}])
def test_bad_recipe_values_fail_before_any_command(operation, kwargs):
    with pytest.raises(ValueError):
        operation.start_autofocus(0, **kwargs)


def test_focus_retains_each_real_sample_and_final_image_from_reused_transfer_file(operation, tmp_path):
    checker = np.indices((80, 100)).sum(axis=0) // 4 % 2

    def camera(y):
        return (checker * max(1, 200 - (y / 80) ** 2)).astype(np.uint8)

    archive = tmp_path / "focus" / "f001"
    result, _, state = drive(operation, operation.start_autofocus(0, archive_directory=archive), camera, tmp_path)
    assert result["status"] == "focused", result
    assert state["archive_directory"] == str(archive)
    samples = [*result["samples"], result["final_image"]]
    paths = [Path(sample["image_path"]) for sample in samples]
    assert len(set(paths)) == len(paths)
    assert all(path.parent == archive for path in paths)
    Image.new("L", (100, 80), 99).save(tmp_path / "camera.png")
    for sample, path in zip(samples, paths):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == sample["image_sha256"]
        with Image.open(path) as saved:
            assert np.array_equal(np.asarray(saved), camera(sample["observed_y_um"]))
