"""Camera evidence, measured image geometry and plate fits without devices."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

from camera_operations import advance_capture, camera_pose, center_correction, fit_plate, image_jacobian
from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS


def pose_receipt(**changes):
    values = {"Camera_X": -12100.125, "Camera_Y": -44500.5,
              "Camera_Z": 70500.75, "Zoom": 1000.0, **changes}
    return {STAGE_RESULT_FIELDS[axis]: value for axis, value in values.items()}


def save_image(tmp_path):
    path = tmp_path / "actual frame.png"
    Image.new("L", (96, 64), 128).save(path)
    return path


def resumed(state):
    """The caller persists ordinary JSON between separate command receipts."""
    return json.loads(json.dumps(state))


def test_capture_brackets_image_and_preserves_actual_readbacks_across_resume(tmp_path):
    state = {}
    action = advance_capture(state, {}, label="corner_2")["command"]
    assert action["kind"] == "snapshot_pose"
    state = resumed(state)
    before = pose_receipt()
    action = advance_capture(state, before, label="corner_2")["command"]
    assert action["kind"] == "capture_frame"
    assert action["payload"]["capture_id"] == "corner_2"
    path = save_image(tmp_path)
    state = resumed(state)
    action = advance_capture(state, {"image_path": str(path)})["command"]
    assert action["kind"] == "snapshot_pose"
    state = resumed(state)
    after = pose_receipt(Camera_X=-12099.5, Camera_Y=-44500.0)
    completed = advance_capture(state, after)
    assert "command" not in completed
    frame = completed["result"]
    assert frame["image_path"] == str(path)
    assert frame["image_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert frame["before"] == camera_pose(before)
    assert frame["pose"] == camera_pose(after)
    assert frame["pose"]["Camera_X"] == -12099.5
    assert advance_capture(resumed(state), {"unrelated": "duplicate call"}) == completed


@pytest.mark.parametrize("axis", ["Camera_X", "Camera_Y", "Camera_Z", "Zoom"])
def test_capture_rejects_changed_camera_geometry(tmp_path, axis):
    state = {}
    before = pose_receipt()
    advance_capture(state, {})
    advance_capture(state, before)
    advance_capture(state, {"image_path": str(save_image(tmp_path))})
    changed = dict(before)
    changed[STAGE_RESULT_FIELDS[axis]] += 2.01
    with pytest.raises(ValueError, match="moved during capture"):
        advance_capture(resumed(state), changed)


def test_capture_rejects_missing_image_and_nonfinite_pose(tmp_path):
    state = {}
    advance_capture(state, {})
    with pytest.raises(ValueError, match="nonfinite"):
        advance_capture(state, pose_receipt(Camera_Z=float("nan")))
    advance_capture(state, pose_receipt())
    with pytest.raises(OSError):
        advance_capture(state, {"image_path": str(tmp_path / "missing.png")})


def test_capture_rejects_image_replacement_before_final_pose_readback(tmp_path):
    state = {}
    advance_capture(state, {})
    advance_capture(state, pose_receipt())
    path = save_image(tmp_path)
    advance_capture(state, {"image_path": str(path)})
    Image.new("L", (96, 64), 129).save(path)
    with pytest.raises(ValueError, match="image changed"):
        advance_capture(resumed(state), pose_receipt())


def test_archived_capture_survives_shared_camera_filename_reuse(tmp_path):
    archive = tmp_path / "frames"
    scratch = save_image(tmp_path)
    original_bytes = scratch.read_bytes()
    state = {}
    advance_capture(state, {}, archive_directory=archive)
    advance_capture(state, pose_receipt())
    advance_capture(state, {"image_path": str(scratch)})
    # A later use of the machine's fixed transfer filename cannot overwrite the
    # image already associated with this capture's axis-query bracket.
    Image.new("L", (96, 64), 222).save(scratch)
    saved = advance_capture(resumed(state), pose_receipt())["result"]
    retained = Path(saved["image_path"])
    assert retained.parent == archive
    assert len(retained.name) <= 22
    assert retained.read_bytes() == original_bytes
    assert saved["image_sha256"] == hashlib.sha256(original_bytes).hexdigest()
    second = {}
    advance_capture(second, {}, archive_directory=archive)
    advance_capture(second, pose_receipt())
    advance_capture(second, {"image_path": str(scratch)})
    next_frame = advance_capture(second, pose_receipt())["result"]
    assert next_frame["image_path"] != saved["image_path"]
    assert Path(next_frame["image_path"]).read_bytes() == scratch.read_bytes()
    assert retained.read_bytes() == original_bytes


def test_archived_capture_rejects_mismatched_receipt_hash(tmp_path):
    state = {}
    advance_capture(state, {}, archive_directory=tmp_path / "frames")
    advance_capture(state, pose_receipt())
    with pytest.raises(ValueError, match="changed before"):
        advance_capture(state, {"image_path": str(save_image(tmp_path)), "sha256": "0" * 64})


def test_archived_capture_checks_retained_bytes_at_final_readback(tmp_path):
    state = {}
    advance_capture(state, {}, archive_directory=tmp_path / "frames")
    advance_capture(state, pose_receipt())
    advance_capture(state, {"image_path": str(save_image(tmp_path))})
    Image.new("L", (96, 64), 222).save(state["image_path"])
    with pytest.raises(ValueError, match="image changed"):
        advance_capture(state, pose_receipt())


def test_actual_dither_distances_calibrate_coupled_image_axes_and_inverse_centering():
    # Unequal signed readback distances and cross-axis image effects prevent a
    # fixed sign or requested-distance shortcut from satisfying this example.
    expected = np.array([[-0.24, 0.035], [0.02, 0.19]])
    origin = np.array([503.5, 380.25])
    actual_dx, actual_dz = 475.0, -420.0
    x_image = origin + expected @ [actual_dx, 0]
    z_image = origin + expected @ [0, actual_dz]
    measured = image_jacobian(origin.tolist(), x_image.tolist(), z_image.tolist(), actual_dx, actual_dz)
    assert np.allclose(measured, expected, atol=1e-12)
    image_center = np.array([319.5, 239.5])
    corner = image_center + expected @ [320, -140]
    correction = center_correction(corner, [640, 480], measured)
    assert correction["delta_x_um"] == pytest.approx(-320)
    assert correction["delta_z_um"] == pytest.approx(140)
    assert correction["error_px"] == pytest.approx(np.linalg.norm(corner - image_center))
    moved_corner = corner + expected @ [correction["delta_x_um"], correction["delta_z_um"]]
    assert np.allclose(moved_corner, image_center, atol=1e-10)


@pytest.mark.parametrize("distance", [0, float("nan"), float("inf")])
def test_image_response_requires_finite_nonzero_measured_travel(distance):
    with pytest.raises(ValueError, match="actual travel"):
        image_jacobian([100, 100], [110, 100], [100, 110], distance, 100)
    with pytest.raises(ValueError, match="actual travel"):
        image_jacobian([100, 100], [110, 100], [100, 110], 100, distance)


@pytest.mark.parametrize("matrix", [[[1, 2], [2, 4]], [[1, 0], [0, 1e-7]]])
def test_singular_or_illconditioned_image_response_cannot_issue_centering(matrix):
    with pytest.raises(ValueError):
        image_jacobian([10, 20], [10 + matrix[0][0], 20 + matrix[1][0]],
                       [10 + matrix[0][1], 20 + matrix[1][1]], 1, 1)
    with pytest.raises(ValueError):
        center_correction([200, 100], [640, 480], matrix)


def test_centering_enforces_local_distance_budget_and_handles_already_centered():
    jacobian = [[0.2, 0], [0, -0.2]]
    result = center_correction([319.5, 239.5], [640, 480], jacobian)
    assert result == {"delta_x_um": 0, "delta_z_um": 0, "error_px": 0}
    with pytest.raises(ValueError, match="local search region"):
        center_correction([319.5 + 0.2 * 3001, 239.5], [640, 480], jacobian)


PLATE_POINTS = [(-50000, -50000), (50000, -50000), (50000, 50000), (-50000, 50000)]


def measured_corners(xz_matrix, center=(-39000, -97700), focus=(0.012, -0.006, -45500)):
    corners = []
    for point in PLATE_POINTS:
        xz = np.asarray(xz_matrix) @ point + center
        y = np.dot(focus[:2], point) + focus[2]
        corners.append({"plate_point_um": list(point),
                        "pose": {"Camera_X": float(xz[0]), "Camera_Z": float(xz[1]), "Camera_Y": float(y)},
                        "image_sha256": f"corner-{len(corners)}"})
    return corners


def test_four_confirmed_corners_recover_rotated_plate_center_and_tilted_focus_plane():
    angle = np.deg2rad(12)
    rotation = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    corners = measured_corners(rotation)
    calibration = fit_plate(corners)
    assert calibration["plate_size_um"] == [100000, 100000]
    assert calibration["center_pose"] == pytest.approx({"Camera_X": -39000, "Camera_Z": -97700, "Camera_Y": -45500})
    assert np.allclose(calibration["plate_to_camera_xz"], np.column_stack((rotation, [-39000, -97700])), atol=1e-10)
    assert calibration["focus_camera_y_plane"] == pytest.approx([0.012, -0.006, -45500])
    assert calibration["maximum_fit_residual_um"] < 1e-7
    assert calibration["corners"] == corners
    assert calibration["physical_camera_standoff_mm"] is None


@pytest.mark.parametrize("xz_matrix", [[[0, 0], [0, 0]], [[1, 1], [2, 2]], [[1, 0], [0, 1e-7]]])
def test_small_fit_residual_does_not_make_degenerate_measured_plate_valid(xz_matrix):
    # Every case is an exact affine fit, but its measured X/Z transform is
    # unusable. This specifically guards against checking residuals alone.
    with pytest.raises(ValueError):
        fit_plate(measured_corners(xz_matrix))


def test_plate_fit_rejects_outlier_missing_corner_and_nonfinite_measurement():
    corners = measured_corners([[1, 0], [0, 1]])
    corners[2]["pose"]["Camera_Y"] += 200
    with pytest.raises(ValueError, match="disagree"):
        fit_plate(corners)
    with pytest.raises(ValueError, match="four"):
        fit_plate(corners[:3])
    corners = measured_corners([[1, 0], [0, 1]])
    corners[1]["pose"]["Camera_X"] = float("inf")
    with pytest.raises(ValueError):
        fit_plate(corners)
    corners = measured_corners([[1, 0], [0, 1]])
    corners[1]["plate_point_um"][0] = float("nan")
    with pytest.raises(ValueError):
        fit_plate(corners)
