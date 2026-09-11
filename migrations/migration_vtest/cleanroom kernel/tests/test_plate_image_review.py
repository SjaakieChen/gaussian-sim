"""Pixel proposals and native-review boundaries, without a camera or motion."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
import cv2
from PIL import Image
import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

import image_review
from image_review import ReviewSelection, review_image, validate_review_result
from plate_vision import detect_plate_corner, select_outline_corner, validate_outline


def save_pixels(tmp_path, pixels, name="capture.png"):
    path = tmp_path / name
    Image.fromarray(np.asarray(pixels, dtype=np.uint8)).save(path)
    return path


@pytest.mark.parametrize("corner", ["top_left", "top_right", "bottom_left", "bottom_right"])
def test_partial_plate_selects_visible_corner_instead_of_frame_edges(tmp_path, corner):
    pixels = np.full((300, 400), 35.0)
    x, y = 183, 141
    rows = slice(y, None) if corner.startswith("top") else slice(None, y + 1)
    columns = slice(x, None) if corner.endswith("left") else slice(None, x + 1)
    pixels[rows, columns] = 150
    pixels += np.random.default_rng(41).normal(0, 2, pixels.shape)
    path = save_pixels(tmp_path, np.clip(pixels, 0, 255))
    proposal = detect_plate_corner(path, expected_corner=corner)
    assert proposal["status"] == "detected", proposal
    assert np.linalg.norm(np.array(proposal["corner"]) - [x, y]) <= 2
    assert any(point[0] in (0, 399) or point[1] in (0, 299) for point in proposal["outline"])
    assert proposal["metrics"]["median_contrast_gray"] > 110
    assert proposal["metrics"]["contrast_to_noise"] > 30


@pytest.mark.parametrize("corner", ["top_left", "top_right", "bottom_left", "bottom_right"])
@pytest.mark.parametrize("marked", [False, True])
def test_long_edges_recover_rotated_partial_corner_with_or_without_thin_mark(tmp_path, corner, marked):
    height, width = 480, 640
    true_corner = np.array([377.7, 291.25] if marked else [261.25, 173.6])
    theta = np.deg2rad(17 if marked else -11)
    y, x = np.mgrid[:height, :width]
    dx, dy = x - true_corner[0], y - true_corner[1]
    u, v = dx * np.cos(theta) + dy * np.sin(theta), -dx * np.sin(theta) + dy * np.cos(theta)
    inside_u = u >= 0 if corner.endswith("left") else u <= 0
    inside_v = v >= 0 if corner.startswith("top") else v <= 0
    pixels = np.where(inside_u & inside_v, 155., 35.)
    pixels += np.random.default_rng(82).normal(0, 2, pixels.shape)
    pixels = np.clip(pixels, 0, 255).astype(np.uint8)
    if marked:
        # A thin arbitrary bright mark may cross the real corner; no detector
        # code sees this generated position or knows that it is a marker.
        cx, cy = np.rint(true_corner).astype(int)
        cv2.line(pixels, (cx - 22, cy), (cx + 22, cy), 210, 2)
        cv2.line(pixels, (cx, cy - 22), (cx, cy + 22), 210, 2)
    proposal = detect_plate_corner(save_pixels(tmp_path, pixels), expected_corner=corner)
    assert proposal["status"] == "detected", proposal
    assert np.linalg.norm(np.array(proposal["corner"]) - true_corner) <= 2, proposal
    assert proposal["metrics"]["edge_fit_residual_px"] < 1


def test_low_contrast_and_two_equal_outlines_require_manual_review(tmp_path):
    blank = save_pixels(tmp_path, np.full((240, 320), 100), "blank.png")
    proposal = detect_plate_corner(blank)
    assert proposal["status"] == "not_found"
    assert proposal["corner"] is None and proposal["outline"] == []
    pixels = np.full((240, 320), 35)
    pixels[40:130, 30:110] = 150
    pixels[90:180, 205:285] = 150
    proposal = detect_plate_corner(save_pixels(tmp_path, pixels))
    assert proposal["status"] == "ambiguous", proposal
    assert len(proposal["candidates"]) == 2
    assert proposal["corner"] is None and proposal["outline"] == []


def test_unstructured_noise_and_smooth_illumination_do_not_propose_plate_corner(tmp_path):
    noise = np.random.default_rng(71).normal(100, 12, (300, 400))
    gradient = np.tile(np.linspace(30, 160, 400), (300, 1))
    for name, pixels in (("noise.png", noise), ("gradient.png", gradient)):
        proposal = detect_plate_corner(save_pixels(tmp_path, np.clip(pixels, 0, 255), name))
        assert proposal["status"] == "not_found", proposal
        assert proposal["corner"] is None


def test_manual_outline_overrides_ambiguity_but_rejects_clipping_and_crossing(tmp_path):
    path = save_pixels(tmp_path, np.full((240, 320), 100))
    points = [[0, 0], [150, 0], [150, 100], [0, 100]]
    proposal = detect_plate_corner(path, expected_corner="bottom_right", outline=points)
    assert proposal["status"] == "manual"
    assert proposal["corner"] == [150, 100]
    with pytest.raises(ValueError, match="boundary"):
        select_outline_corner([[0, 0], [319, 0], [319, 239], [0, 239]], [320, 240], "top_left")
    with pytest.raises(ValueError):
        validate_outline([[20, 20], [180, 180], [20, 180], [180, 20]], [320, 240])
    with pytest.raises(ValueError, match="inside"):
        validate_outline([[20, 20], [400, 30], [50, 50]], [320, 240])


def test_manual_review_selection_keeps_original_pixels_and_requires_valid_corner():
    model = ReviewSelection([320, 240], {"status": "not_found", "expected_corner": "bottom_left"})
    with pytest.raises(ValueError, match="outline"):
        validate_review_result(model.result("accept"), image_size=model.image_size,
                               expected_corner=model.expected_corner)
    model.set_outline([[0, 130], [160, 130], [160, 0], [0, 0]])
    assert model.corner == [160, 130]
    model.set_corner([162.5, 131.25])
    result = validate_review_result(model.result("accept"), image_size=model.image_size,
                                   expected_corner=model.expected_corner)
    assert result["source"] == "manual" and result["corner"] == [162.5, 131.25]
    with pytest.raises(ValueError, match="boundary"):
        model.set_corner([0, 130])


@pytest.mark.parametrize("action", ["retake", "autofocus", "cancel"])
def test_non_accept_actions_need_no_outline_and_return_intent_only(action):
    result = validate_review_result({"action": action, "outline": [], "corner": None,
                                     "expected_corner": "top_left", "source": "manual"},
                                    image_size=[320, 240], expected_corner="top_left")
    assert result["action"] == action
    assert result["outline"] == [] and result["corner"] is None


def test_native_review_request_survives_retry_without_reopening_and_rejects_changed_image(tmp_path, monkeypatch):
    path = save_pixels(tmp_path, np.full((240, 320), 100))
    proposal = detect_plate_corner(path, expected_corner="bottom_right",
                                   outline=[[0, 0], [150, 0], [150, 100], [0, 100]])
    invocations = []

    def run_native(argv, **kwargs):
        invocations.append((argv, kwargs))
        assert Path(argv[1]).name == "_image_review_subprocess_runner.py"
        request = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        assert request["image_size"] == [320, 240]
        assert request["title"] == "Corner 1"
        image_review.write_json(argv[3], {"ok": True, "request_sha256": request["request_sha256"],
                                          "result": ReviewSelection([320, 240], proposal).result("accept")})
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(image_review.subprocess, "run", run_native)
    kwargs = {"work_dir": tmp_path / "review revision 1", "title": "Corner 1", "request_id": "corner_1"}
    accepted = review_image(path, proposal, **kwargs)
    assert accepted["action"] == "accept" and accepted["corner"] == [150, 100]
    assert review_image(path, proposal, **kwargs) == accepted
    assert len(invocations) == 1
    save_pixels(tmp_path, np.full((240, 320), 101))
    with pytest.raises(ValueError, match="different image"):
        review_image(path, proposal, **kwargs)
    assert len(invocations) == 1


def test_native_review_rejects_unmatched_result_and_invalid_acceptance(tmp_path, monkeypatch):
    path = save_pixels(tmp_path, np.full((240, 320), 100))
    proposal = detect_plate_corner(path)

    def run_native(argv, **kwargs):
        image_review.write_json(argv[3], {"ok": True, "request_sha256": "stale request", "result": {}})
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(image_review.subprocess, "run", run_native)
    with pytest.raises(ValueError, match="does not match"):
        review_image(path, proposal, work_dir=tmp_path / "review")
    result = {"action": "accept", "expected_corner": "top_left", "source": "manual",
              "outline": [[0, 0], [150, 0], [150, 100], [0, 100]], "corner": [0, 0]}
    with pytest.raises(ValueError, match="boundary"):
        validate_review_result(result, image_size=[320, 240], expected_corner="top_left")
    result["corner"] = [75, 50]
    with pytest.raises(ValueError, match="vertex"):
        validate_review_result(result, image_size=[320, 240], expected_corner="top_left")


def test_failed_native_review_stays_failed_after_retry_without_implicit_answer(tmp_path, monkeypatch):
    path = save_pixels(tmp_path, np.full((240, 320), 100))
    proposal = detect_plate_corner(path)
    calls = []

    def run_native(argv, **kwargs):
        calls.append(argv)
        request = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
        image_review.write_json(argv[3], {"ok": False, "request_sha256": request["request_sha256"],
                                          "error": "Display unavailable"})
        return SimpleNamespace(returncode=1, stderr="")

    monkeypatch.setattr(image_review.subprocess, "run", run_native)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="Display unavailable"):
            review_image(path, proposal, work_dir=tmp_path / "failed review")
    assert len(calls) == 1


def test_real_tk_autofocus_button_returns_review_intent(tmp_path, monkeypatch):
    """Hidden real Tk smoke check; visible layout is checked in the operator flow."""
    label, action = "Retake with autofocus", "autofocus"
    tkinter = pytest.importorskip("tkinter")
    try:
        window = tkinter.Tk()
    except tkinter.TclError as exc:
        pytest.skip(f"Tk display unavailable: {exc}")
    window.withdraw()
    monkeypatch.setattr(tkinter, "Tk", lambda: window)
    path = save_pixels(tmp_path, np.full((240, 320), 100))
    proposal = detect_plate_corner(path, expected_corner="bottom_right",
                                   outline=[[0, 0], [150, 0], [150, 100], [0, 100]])
    invoked = []

    def invoke_button():
        pending = [window]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if widget.winfo_class() == "TButton" and widget.cget("text") == label:
                invoked.append(label)
                widget.invoke()
                return
        window.destroy()

    # Keep the repository's no-interactive-waits contract: construct real Tk
    # widgets, then invoke the intended button directly instead of mainloop.
    monkeypatch.setattr(window, "mainloop", invoke_button)
    result = image_review.run_image_review_ui({"image_path": str(path), "image_size": [320, 240],
                                               "image_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                               "title": "Test image review", "proposal": proposal})
    assert invoked == [label]
    assert result["action"] == action
    assert result["corner"] == ([150, 100] if action == "accept" else None)
