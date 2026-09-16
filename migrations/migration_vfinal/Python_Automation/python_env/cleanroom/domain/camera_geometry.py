"""Pixel clipping, measured camera response and plate-fit geometry."""
from __future__ import annotations

import numpy as np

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
