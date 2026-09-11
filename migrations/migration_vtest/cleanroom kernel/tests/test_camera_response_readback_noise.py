import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python_env"))
import program_blocks
from camera_operations import _clip_image_outline
from plate_vision import validate_outline


@pytest.mark.parametrize("zoom_delta,reuse", [(0.4, True), (-0.4, True), (2.01, False)])
def test_image_response_cache_uses_existing_zoom_tolerance(monkeypatch, zoom_delta, reuse):
    memory = {"jacobian": [[1, 0], [0, 1]], "jacobian_pose": {"Zoom": 0, "Camera_Y": 0},
              "frame": {"pose": {"Zoom": zoom_delta, "Camera_Y": 0.2, "Camera_X": 0, "Camera_Z": 0}},
              "reviewed": {"corner": [100, 100]}, "config": {"dither_um": 500}}
    p = SimpleNamespace(phase="start", memory=memory, done=lambda: "reused",
                        sequence=lambda *args: "remeasure")
    monkeypatch.setattr(program_blocks, "_program", lambda context: (p, None))
    assert program_blocks.measure_response(None, {}) == ("reused" if reuse else "remeasure")


@pytest.mark.parametrize("zoom", [0, 6000])
def test_restoring_pose_does_not_command_encoder_jitter_at_zoom_boundary(monkeypatch, zoom):
    pose = {"Camera_X": 10, "Camera_Y": 20, "Camera_Z": 30, "Zoom": zoom - .2}
    current = {**pose, "Camera_X": 0, "Zoom": zoom + .2}
    memory = {"calibration": {"center_pose": pose}, "config": {"motion_speed_um_s": 1000}}
    p = SimpleNamespace(phase="current_pose", memory=memory, result=current, done=lambda: [],
                        sequence=lambda actions, *args: actions)
    monkeypatch.setattr(program_blocks, "_program", lambda context: (p, None))
    monkeypatch.setattr(program_blocks, "camera_pose", lambda result: result)
    parameters = {"record": "calibration", "field": "center_pose", "axes": list(pose)}
    actions = program_blocks.move_pose(None, parameters)
    assert [action["payload"]["stage"] for action in actions] == ["Camera_X"]
    current["Camera_X"] = 10.2
    assert program_blocks.move_pose(None, parameters) == []


def test_corner_approach_retains_zoom_already_within_tolerance(monkeypatch):
    memory = {"config": program_blocks.DEFAULTS, "corner_index": 1, "calibration_zoom": -.2}
    p = SimpleNamespace(phase="approach_pose", memory=memory, result={"Zoom": .2},
                        sequence=lambda actions, *args: actions)
    monkeypatch.setattr(program_blocks, "_program", lambda context: (p, None))
    monkeypatch.setattr(program_blocks, "camera_pose", lambda result: result)
    actions = program_blocks.approach(None, {})
    assert [action["payload"]["stage"] for action in actions] == ["Camera_Y", "Camera_X", "Camera_Z"]
    p.result["Zoom"] = 10
    assert program_blocks.approach(None, {})[-1]["payload"]["stage"] == "Zoom"


def test_subpixel_outline_clipping_lands_exactly_on_image_boundary():
    # Retained noisy plate-run regression: interpolation previously gave y=-1e-16.
    points = [[1298.999978712554, -1], [1299.000021068889, 968],
              [2591., 968], [2590.9999788218324, -1]]
    clipped = _clip_image_outline(points, 2592, 1944)
    assert clipped[0][1] == 0
    validate_outline(clipped, [2592, 1944])
