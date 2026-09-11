"""Reusable camera measurements and geometry; no workflow, UI or emulator imports."""
from __future__ import annotations

import hashlib
from pathlib import Path
import uuid
import numpy as np

from program_api import command
from standard_cleanroom_kernel_config import STAGE_RESULT_FIELDS

CAMERA_AXES = ("Camera_X", "Camera_Y", "Camera_Z", "Zoom")


def camera_pose(receipt):
    pose = {axis: float(receipt[STAGE_RESULT_FIELDS[axis]]) for axis in CAMERA_AXES}
    if not all(np.isfinite(value) for value in pose.values()):
        raise ValueError("Camera readback contains a nonfinite value")
    return pose


def snapshot_camera():
    return command("snapshot_pose", profile="stage_list", stages="all_10")


def archive_camera_image(image_path, archive_directory, *, expected_sha256=None):
    """Retain the real camera transfer file before its next use overwrites it.

    Short unique names belong to the caller's run directory. Both the copied
    bytes and the transfer file are checked before the archive is returned.
    Later camera captures may safely reuse the original transfer filename.
    """
    source = Path(image_path)
    contents = source.read_bytes()
    digest = hashlib.sha256(contents).hexdigest()
    if expected_sha256 and digest != expected_sha256:
        raise ValueError("Capture image changed before it could be retained")
    directory = Path(archive_directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    suffix = source.suffix.lower()
    if suffix not in {".bmp", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}:
        suffix = ".image"
    destination = directory / ("f" + uuid.uuid4().hex[:16] + suffix)
    created = False
    try:
        with destination.open("xb") as stream:
            created = True
            stream.write(contents)
        if (hashlib.sha256(destination.read_bytes()).hexdigest() != digest or
                hashlib.sha256(source.read_bytes()).hexdigest() != digest):
            raise ValueError("Capture image changed while it was being retained")
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    return {"image_path": str(destination), "image_sha256": digest}


def advance_capture(state, result, *, label="review", tolerance_um=2.0, archive_directory=None):
    """Bracket one actual frame with readbacks, persisting each intermediate result."""
    phase = state.get("phase", "start")
    if archive_directory is not None:
        archive = str(Path(archive_directory).resolve())
        if state.get("archive_directory", archive) != archive:
            raise ValueError("Capture archive directory changed during the operation")
        state["archive_directory"] = archive
    if phase == "start":
        state["phase"] = "before"
        return {"command": snapshot_camera()}
    if phase == "before":
        state["before"] = camera_pose(result)
        state["phase"] = "image"
        return {"command": command("capture_frame", capture_id=label)}
    if phase == "image":
        path = Path(result["image_path"])
        if state.get("archive_directory"):
            state.update(archive_camera_image(path, state["archive_directory"],
                         expected_sha256=result.get("sha256") or result.get("image_sha256")))
        else:
            state["image_path"] = str(path)
            state["image_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        state["phase"] = "after"
        return {"command": snapshot_camera()}
    if phase == "after":
        state["after"] = camera_pose(result)
        if hashlib.sha256(Path(state["image_path"]).read_bytes()).hexdigest() != state["image_sha256"]:
            raise ValueError("Captured image changed before its pose was verified")
        if any(abs(state["before"][axis] - state["after"][axis]) > tolerance_um for axis in CAMERA_AXES):
            raise ValueError("Camera moved during capture; take a new frame before using it")
        state["phase"] = "done"
    if state["phase"] == "done":
        return {"result": {"image_path":state["image_path"], "image_sha256":state["image_sha256"],
                           "pose":state["after"], "before":state["before"]}}
    raise ValueError("Unknown capture state")


def _clip_image_outline(outline, width, height):
    """Translate the selected shape faithfully, clipping only at frame edges."""
    points = [list(map(float, point)) for point in outline]
    for axis, boundary, sign in ((0, 0., 1), (0, width - 1., -1),
                                  (1, 0., 1), (1, height - 1., -1)):
        clipped = []
        for previous, point in zip(points[-1:] + points[:-1], points):
            previous_inside = sign * (previous[axis] - boundary) >= 0
            inside = sign * (point[axis] - boundary) >= 0
            if previous_inside != inside:
                fraction = (boundary - previous[axis]) / (point[axis] - previous[axis])
                intersection = [previous[a] + fraction * (point[a] - previous[a]) for a in (0, 1)]
                # The clipped coordinate is exactly the boundary. Floating
                # interpolation can otherwise leave it just outside the image.
                intersection[axis] = boundary
                clipped.append(intersection)
            if inside:
                clipped.append(point)
        points = []
        for point in clipped:
            if not points or np.linalg.norm(np.asarray(point) - points[-1]) > 1e-6:
                points.append(point)
        if len(points) > 1 and np.linalg.norm(np.asarray(points[0]) - points[-1]) <= 1e-6:
            points.pop()
    return points


def track_reviewed_corner(reference_frame, reference_review, current_frame, *, allow_focus_change=False):
    """Follow one accepted physical corner using image pixels only.

    Translation matching normally requires unchanged focus and zoom. A caller
    that verified a new focus may opt in to pixel-only identity tracking across
    Camera_Y changes; it must then remeasure its image-to-motion response. Zoom
    must always match. A bounded
    search, two-direction image structure, correlation and separated-peak checks
    reject flat areas, single edges and competing matches. Failure returns an
    empty ambiguous proposal for operator review, never a guessed point.
    Thresholds are conservative image-analysis settings, not machine limits or
    calibrated probabilities. The original manual/detected source is preserved.
    """
    import cv2
    from plate_vision import image_pixels, validate_outline

    evidence = {"method": "local_corner_translation", "confidence": None,
                "minimum_correlation": .88, "minimum_peak_margin": .035}
    proposal = {"schema_version": 1, "status": "ambiguous", "corner": None,
                "outline": [], "image_size": list(reference_review.get("image_size", [])),
                "expected_corner": reference_review.get("expected_corner", "top_left"),
                "source": reference_review.get("source", "detected"),
                "tracking": evidence, "reason": "Corner correspondence needs review"}
    try:
        reference_path, current_path = Path(reference_frame["image_path"]), Path(current_frame["image_path"])
        for frame, path in ((reference_frame, reference_path), (current_frame, current_path)):
            if frame.get("image_sha256") and hashlib.sha256(path.read_bytes()).hexdigest() != frame["image_sha256"]:
                raise ValueError("A tracking frame no longer matches its retained image")
        reference = cv2.cvtColor(image_pixels(reference_path), cv2.COLOR_RGB2GRAY)
        current = cv2.cvtColor(image_pixels(current_path), cv2.COLOR_RGB2GRAY)
        height, width = current.shape
        proposal["image_size"] = [width, height]
        if reference.shape != current.shape:
            raise ValueError("Image dimensions changed; select the corner again")
        for axis in ("Camera_Y", "Zoom"):
            before, after = reference_frame.get("pose", {}).get(axis), current_frame.get("pose", {}).get(axis)
            if before is None or after is None or not np.isfinite([before, after]).all():
                raise ValueError("Focus or zoom changed; corner translation must be re-established")
            changed = abs(after - before) > 2
            if changed and not (axis == "Camera_Y" and allow_focus_change is True):
                raise ValueError("Focus or zoom changed; corner translation must be re-established")
            if axis == "Camera_Y":
                evidence["focus_changed"] = bool(changed)
        outline = validate_outline(reference_review["outline"], [width, height])
        corner = np.asarray(reference_review["corner"], dtype=float)
        if corner.shape != (2,) or not np.isfinite(corner).all() or not any(np.linalg.norm(corner - p) < 1e-6 for p in outline):
            raise ValueError("The reference corner must be an accepted outline vertex")
        cx, cy = map(lambda value: int(round(value)), corner)
        radius = min(72, max(12, round(min(width, height) * .035)), cx, cy, width - 1 - cx, height - 1 - cy)
        if radius < 10:
            raise ValueError("Too little image surrounds the reviewed corner")
        template = reference[cy-radius:cy+radius+1, cx-radius:cx+radius+1]
        if float(np.std(template)) < 4:
            raise ValueError("The reviewed corner has too little image contrast to track")
        gx = cv2.Sobel(template, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(template, cv2.CV_32F, 0, 1, ksize=3)
        eigenvalues = np.linalg.eigvalsh([[float(np.mean(gx*gx)), float(np.mean(gx*gy))],
                                         [float(np.mean(gx*gy)), float(np.mean(gy*gy))]])
        evidence["structure_ratio"] = float(eigenvalues[0] / max(eigenvalues[1], 1e-12))
        if eigenvalues[0] < 1 or evidence["structure_ratio"] < .025:
            raise ValueError("A single straight edge does not establish a trackable corner")
        search_radius = min(512, max(32, round(min(width, height) * .35)))
        left, right = max(radius, cx-search_radius), min(width-1-radius, cx+search_radius)
        top, bottom = max(radius, cy-search_radius), min(height-1-radius, cy+search_radius)
        search = current[top-radius:bottom+radius+1, left-radius:right+radius+1]
        matches = cv2.matchTemplate(search, template, cv2.TM_CCOEFF_NORMED)
        if not np.isfinite(matches).all():
            raise ValueError("Image matching did not produce finite evidence")
        _, score, _, location = cv2.minMaxLoc(matches)
        px, py = location
        separated = matches.copy()
        separation = max(4, radius // 4)
        separated[max(0,py-separation):py+separation+1, max(0,px-separation):px+separation+1] = -1
        runner_up = float(np.max(separated))
        evidence.update(confidence=float(score), runner_up_correlation=runner_up,
                        peak_margin=float(score-runner_up), search_radius_px=search_radius,
                        template_radius_px=radius)
        if score < evidence["minimum_correlation"] or score-runner_up < evidence["minimum_peak_margin"]:
            raise ValueError("The image does not contain one distinct matching corner")
        translation = np.asarray([left+px-cx, top+py-cy], dtype=float)
        if np.max(np.abs(translation)) >= search_radius:
            raise ValueError("The matching corner reaches the bounded search edge")
        tracked = corner + translation
        if not (3 <= tracked[0] <= width-4 and 3 <= tracked[1] <= height-4):
            raise ValueError("The tracked corner is clipped by the image boundary")
        translated_outline = _clip_image_outline(np.asarray(outline) + translation, width, height)
        translated_outline = validate_outline(translated_outline, [width, height])
        if not any(np.linalg.norm(tracked-point) < 1e-6 for point in translated_outline):
            raise ValueError("The selected outline corner was lost during image clipping")
        evidence["translation_px"] = translation.tolist()
        proposal.update(status="detected", corner=tracked.tolist(), outline=translated_outline,
                        reason="Tracking the previously reviewed corner")
    except (OSError, ValueError, TypeError, KeyError, cv2.error) as exc:
        proposal["reason"] = str(exc)
    return proposal


def image_jacobian(origin_px, x_px, z_px, x_step_um, z_step_um):
    if not all(np.isfinite(v) and v != 0 for v in (x_step_um, z_step_um)):
        raise ValueError("Image-response measurement needs nonzero finite actual travel")
    matrix = np.column_stack(((np.asarray(x_px)-origin_px)/x_step_um,
                              (np.asarray(z_px)-origin_px)/z_step_um))
    if not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 30:
        raise ValueError("Image movement did not establish independent camera X and Z directions")
    return matrix.tolist()


def center_correction(corner_px, image_size, jacobian, *, max_distance_um=3000):
    # Measured image response fixes the sign; no mirrored-axis convention here.
    offset = np.asarray(corner_px, dtype=float) - (np.asarray(image_size, dtype=float)-1)/2
    matrix = np.asarray(jacobian, dtype=float)
    if not np.isfinite(matrix).all() or np.linalg.cond(matrix) > 30:
        raise ValueError("Camera image response is singular")
    delta = np.linalg.solve(matrix, -offset)
    if not np.isfinite(delta).all() or np.linalg.norm(delta) > max_distance_um:
        raise ValueError("Corner correction exceeds the reviewed local search region")
    return {"delta_x_um":float(delta[0]), "delta_z_um":float(delta[1]),
            "error_px":float(np.linalg.norm(offset))}


def fit_plate(corners, *, max_residual_um=40):
    if len(corners) != 4:
        raise ValueError("Plate calibration needs four separately confirmed corners")
    design = np.asarray([[*point["plate_point_um"],1] for point in corners], dtype=float)
    measured = np.asarray([[point["pose"][axis] for axis in ("Camera_X","Camera_Z","Camera_Y")]
                           for point in corners], dtype=float)
    if not np.isfinite(design).all() or np.linalg.matrix_rank(design) != 3 or not np.isfinite(measured).all():
        raise ValueError("Plate corner coordinates do not define a plane")
    coefficients = np.linalg.lstsq(design, measured, rcond=None)[0]
    linear = coefficients[:2, :2]
    if np.linalg.svd(linear, compute_uv=False)[-1] < 1e-6 or np.linalg.cond(linear) > 30:
        raise ValueError("Measured corners do not establish independent camera X and Z directions")
    residuals = measured - design @ coefficients
    if float(np.max(np.abs(residuals))) > max_residual_um:
        raise ValueError("Four corner measurements disagree; inspect the outlying corner before saving")
    center = coefficients[2]
    return {"schema_version":1, "surface":"base_plate", "plate_size_um":[100000,100000],
            "plate_to_camera_xz":coefficients[:, :2].T.tolist(),
            "focus_camera_y_plane":coefficients[:,2].tolist(),
            "center_pose":dict(zip(("Camera_X","Camera_Z","Camera_Y"), map(float,center))),
            "maximum_fit_residual_um":float(np.max(np.abs(residuals))),
            "residuals_um":residuals.tolist(), "corners":corners,
            "height_reference":"Camera_Y controller coordinate at best focus on the base plate",
            "physical_camera_standoff_mm":None}
