"""Track accepted pixel geometry without controller coordinates or fixtures."""
from pathlib import Path
import hashlib
import sys

import cv2
import numpy as np
from PIL import Image
import pytest

PYTHON_ENV = Path(__file__).resolve().parents[1] / "python_env"
if str(PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(PYTHON_ENV))

from camera_operations import track_reviewed_corner
from image_review import validate_review_result


def frame(tmp_path, name, pixels, **pose):
    path = tmp_path / name
    Image.fromarray(pixels).save(path)
    return {"image_path": str(path), "image_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "pose": {"Camera_Y": -44000., "Zoom": 0., **pose}}


def plate_image(size=(480, 640), corner=(290, 220)):
    image = np.full(size, 25, dtype=np.uint8)
    x, y = corner
    image[y:, x:] = 170
    # A largely flat surface still has a distinctive intersection of two edges.
    return image


def reviewed(corner=(290, 220), source="manual", outline=None):
    x, y = corner
    return {"image_size": [640, 480], "corner": list(corner), "source": source,
            "expected_corner": "top_left",
            "outline": outline or [[x, y], [620, y], [620, 460], [x, 460]]}


@pytest.mark.parametrize("translation", [(31, -22), (-37, 18), (0, 0), (130, 0)])
@pytest.mark.parametrize("source", ["manual", "detected"])
def test_flat_plate_corner_follows_pixels_and_preserves_accepted_outline(tmp_path, translation, source):
    reference_pixels = plate_image()
    dx, dy = translation
    current_pixels = cv2.warpAffine(reference_pixels, np.float32([[1, 0, dx], [0, 1, dy]]),
                                   (640, 480), borderValue=25)
    accepted = reviewed(source=source)
    # Arbitrarily changing controller X/Z cannot tell this tracker the answer.
    reference = frame(tmp_path, "reference.png", reference_pixels, Camera_X=99999, Camera_Z=-33333)
    current = frame(tmp_path, "current.png", current_pixels, Camera_X=-88888, Camera_Z=77777)
    proposal = track_reviewed_corner(reference, accepted, current)
    assert proposal["status"] == "detected", proposal
    assert proposal["source"] == source
    assert proposal["corner"] == pytest.approx([290 + dx, 220 + dy], abs=.01)
    assert proposal["tracking"]["translation_px"] == pytest.approx(translation, abs=.01)
    assert proposal["tracking"]["confidence"] > .99
    validate_review_result({**proposal, "action": "accept"}, image_size=[640, 480], expected_corner="top_left")
    if dx <= 0 and dy <= 0:
        assert np.allclose(proposal["outline"], np.asarray(accepted["outline"]) + translation)


def test_manual_corner_offset_is_preserved_instead_of_redetected(tmp_path):
    reference = frame(tmp_path, "reference.png", plate_image())
    current = frame(tmp_path, "current.png", plate_image(corner=(305, 210)))
    # Deliberately operator-selected fractional vertex; tracker must transport
    # that selection rather than silently replacing it with a detector result.
    accepted = reviewed(corner=(288.25, 221.5))
    proposal = track_reviewed_corner(reference, accepted, current)
    assert proposal["status"] == "detected", proposal
    assert proposal["corner"] == pytest.approx([303.25, 211.5], abs=.01)
    assert proposal["source"] == "manual"


@pytest.mark.parametrize("kind", ["flat", "edge", "lost", "repeated", "outside_search"])
def test_ambiguous_or_lost_correspondence_never_supplies_motion_geometry(tmp_path, kind):
    reference_pixels = plate_image()
    current_pixels = plate_image()
    if kind == "flat":
        reference_pixels[:] = 100
        current_pixels[:] = 100
    elif kind == "edge":
        reference_pixels[:, 290:] = 170
        current_pixels[:, 290:] = 170
    elif kind == "lost":
        current_pixels[:] = 25
    elif kind == "outside_search":
        current_pixels = plate_image(corner=(510, 220))
    elif kind == "repeated":
        # Two identical L intersections lie inside the bounded search.
        current_pixels[:] = 25
        current_pixels[180:250, 200:270] = 170
        current_pixels[280:350, 350:420] = 170
    proposal = track_reviewed_corner(frame(tmp_path, "ref.png", reference_pixels), reviewed(),
                                      frame(tmp_path, "cur.png", current_pixels))
    assert proposal["status"] == "ambiguous", proposal
    assert proposal["corner"] is None and proposal["outline"] == []
    assert proposal["reason"]


@pytest.mark.parametrize("axis", ["Camera_Y", "Zoom"])
def test_changed_focus_or_scale_requires_new_correspondence(tmp_path, axis):
    reference = frame(tmp_path, "ref.png", plate_image())
    changed = {axis: reference["pose"][axis] + 10}
    current = frame(tmp_path, "cur.png", plate_image(), **changed)
    proposal = track_reviewed_corner(reference, reviewed(), current)
    assert proposal["status"] == "ambiguous"
    assert "Focus or zoom changed" in proposal["reason"]


def test_reused_scratch_file_cannot_masquerade_as_retained_reference(tmp_path):
    reference = frame(tmp_path, "shared.png", plate_image())
    current = frame(tmp_path, "shared.png", plate_image(corner=(310, 220)))
    proposal = track_reviewed_corner(reference, reviewed(), current)
    assert proposal["status"] == "ambiguous"
    assert "retained image" in proposal["reason"]


@pytest.mark.parametrize("matching", [True, False])
def test_explicit_focus_change_opt_in_still_requires_matching_real_pixels(tmp_path, matching):
    reference = frame(tmp_path, "ref.png", plate_image())
    pixels = plate_image(corner=(300, 235)) if matching else np.full((480, 640), 55, dtype=np.uint8)
    current = frame(tmp_path, "cur.png", pixels, Camera_Y=-43600.)
    proposal = track_reviewed_corner(reference, reviewed(), current, allow_focus_change=True)
    assert proposal["tracking"]["focus_changed"] is True
    if matching:
        assert proposal["status"] == "detected", proposal
        assert proposal["corner"] == pytest.approx([300, 235])
    else:
        assert proposal["status"] == "ambiguous", proposal
        assert proposal["corner"] is None


def test_focus_change_opt_in_never_allows_changed_zoom(tmp_path):
    reference = frame(tmp_path, "ref.png", plate_image())
    current = frame(tmp_path, "cur.png", plate_image(), Camera_Y=-43600., Zoom=1000.)
    proposal = track_reviewed_corner(reference, reviewed(), current, allow_focus_change=True)
    assert proposal["status"] == "ambiguous"
    assert "Focus or zoom changed" in proposal["reason"]
