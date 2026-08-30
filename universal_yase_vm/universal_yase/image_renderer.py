"""Synthetic cleanroom camera and cyan/yellow overlay renderer."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import cv2
import numpy as np

CYAN = (255, 220, 0)  # BGR
YELLOW = (0, 230, 255)
GREEN = (90, 230, 90)
WHITE = (245, 245, 245)
PANEL = (20, 24, 29)


def _put(image: np.ndarray, text: str, xy: tuple[int, int], *, color: tuple[int, int, int] = WHITE, scale: float = 0.55, thickness: int = 1) -> None:
    cv2.putText(image, text, xy, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)


def _noise(shape: tuple[int, ...], rng: np.random.Generator, sigma: float) -> np.ndarray:
    return rng.normal(0.0, sigma, shape).astype(np.float32)


def render_camera_frame(
    path: Path,
    *,
    scene: dict[str, Any],
    stages: dict[str, float],
    analog: dict[str, float],
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Render one deterministic 960x720 camera frame and recognition overlay."""

    width, height = 960, 720
    capture_id = str(scene.get("capture_id") or "camera")
    view = str(scene.get("view") or "top")
    target_kind = str(scene.get("target_kind") or "visual")
    phase = str(scene.get("phase") or "focused")
    focus_offset = float(scene.get("focus_offset_um") or 0.0)
    focused = phase in {"focused", "post_focus", "final"} or abs(focus_offset) <= 4.0

    yy, xx = np.mgrid[0:height, 0:width]
    background = 178 + 15 * np.sin(xx / 37.0) + 8 * np.cos(yy / 29.0)
    gray = np.clip(background + _noise((height, width), rng, 5.0), 0, 255).astype(np.uint8)

    top_view = "top" in view or "final" in view
    if top_view:
        cv2.rectangle(gray, (0, 270), (665, 440), 35, -1)
        cv2.rectangle(gray, (665, 0), (959, 719), 55, -1)
        for x in range(690, 950, 18):
            cv2.line(gray, (x, 0), (x, 719), 88 + (x % 40), 3)
        cv2.rectangle(gray, (0, 445), (400, 719), 225, -1)
        ball_center = (545 if capture_id.startswith(("2", "3", "4")) else 470, 205)
    else:
        gray[:] = np.clip(48 + _noise((height, width), rng, 7.0), 0, 255)
        cv2.rectangle(gray, (0, 285), (610, 445), 215, -1)
        cv2.line(gray, (0, 365), (610, 365), 45, 6)
        cv2.rectangle(gray, (610, 0), (959, 719), 75, -1)
        ball_center = (530 if capture_id.startswith(("2", "3", "4")) else 450, 170)

    radius = 82 if "coarse" in view else (118 if "fine" in view or "refine" in view else 98)
    if target_kind == "ball" or target_kind == "visual" or scene.get("show_ball", True):
        cv2.circle(gray, ball_center, radius, 25 if top_view else 92, -1, cv2.LINE_AA)
        cv2.circle(gray, (ball_center[0] - radius // 3, ball_center[1] - radius // 3), max(8, radius // 7), 190, -1, cv2.LINE_AA)

    if not focused:
        sigma = min(15.0, 3.0 + abs(focus_offset) / 8.0)
        gray = cv2.GaussianBlur(gray, (0, 0), sigma)

    image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    confidence = 0.96 if focused else max(0.35, 0.72 - abs(focus_offset) / 180.0)
    geometry: dict[str, Any] = {}

    if target_kind == "rectangle":
        if top_view:
            contour = np.array([[0, 270], [665, 270], [665, 440], [0, 440]], np.int32)
            yellow = (0, 270, 665, 440)
            geometry = {
                "kind": "rectangle",
                "bounds_px": [0, 270, 665, 440],
                "laser_top_z_um": 250.0,
                "laser_bottom_z_um": -250.0,
                "wall_left_x_um": -620.0,
                "wall_right_x_um": 1320.0,
            }
        else:
            contour = np.array([[0, 285], [610, 285], [610, 445], [0, 445]], np.int32)
            yellow = (0, 285, 610, 445)
            geometry = {
                "kind": "rectangle",
                "bounds_px": [0, 285, 610, 445],
                "lasing_edge_y_down_um": 0.0,
                "air_edge_y_down_um": -150.0,
            }
        # Keep cyan visibly independent even when the fitted yellow rectangle
        # shares the same ideal bounds in the synthetic scene.
        cv2.polylines(image, [contour], True, CYAN, 6, cv2.LINE_AA)
        x1, y1, x2, y2 = yellow
        cv2.rectangle(image, (x1, y1), (x2, y2), YELLOW, 2, cv2.LINE_AA)
    elif target_kind == "ball":
        cv2.circle(image, ball_center, radius, CYAN, 3, cv2.LINE_AA)
        cv2.circle(image, ball_center, radius, YELLOW, 2, cv2.LINE_AA)
        target_number = 1 if capture_id.startswith(("2", "3", "4")) else 2
        if top_view:
            relative_x = 120.0 if target_number == 1 else 840.0
            relative_z = 180.0 if target_number == 1 else -180.0
            geometry = {
                "kind": "circle",
                "center_px": list(ball_center),
                "radius_px": radius,
                "machine_x_relative_to_laser_um": relative_x,
                "machine_z_relative_to_laser_um": relative_z,
            }
        else:
            geometry = {
                "kind": "circle",
                "center_px": list(ball_center),
                "radius_px": radius,
                "side_y_down_um": -40.0,
            }

    if phase == "final":
        cv2.rectangle(image, (95, 335), (350, 470), (60, 60, 60), 2)
        cv2.line(image, (100, 397), (345, 397), (80, 80, 80), 3)
        cv2.circle(image, (215, 397), 13, (80, 210, 255), -1, cv2.LINE_AA)
        cv2.rectangle(image, (710, 250), (875, 410), (100, 100, 100), 2)
        cv2.circle(image, (790, 330), 19, (245, 245, 255), -1, cv2.LINE_AA)
        _put(image, "trench edge / waveguide", (100, 325), color=CYAN)
        _put(image, "grating light", (712, 240), color=YELLOW)

    cv2.rectangle(image, (0, 0), (959, 70), PANEL, -1)
    _put(image, f"{capture_id}  {view}  {phase}", (18, 28), color=GREEN, scale=0.68, thickness=2)
    _put(image, f"cyan=segmentation  yellow={target_kind}  confidence={confidence:.2f}", (18, 57), color=WHITE)
    _put(image, f"Camera Y {stages.get('Camera_Y', 0.0):.2f} um   Zoom {stages.get('Zoom', 0.0):.0f}", (570, 28), color=WHITE)
    _put(image, f"Exposure {analog.get('cam_12_ExpTime', 0.0):.0f}", (680, 57), color=WHITE)

    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), image):
        raise OSError(f"could not write synthetic frame {path}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    laplacian = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    # Keep scoring smooth and deterministic even when synthetic texture varies.
    focus_score = max(0.0, 1.0 - (focus_offset / 48.0) ** 2) * 1000.0 + min(200.0, laplacian / 20.0)
    return {
        "image_path": str(path.resolve()),
        "image_sha256": digest,
        "width_px": width,
        "height_px": height,
        "focus_score": focus_score,
        "confidence": confidence,
        "geometry": geometry,
        "cyan_present": target_kind in {"rectangle", "ball"},
        "yellow_present": target_kind in {"rectangle", "ball"},
    }


def render_dashboard(
    path: Path,
    *,
    latest_frame: Path | None,
    state: dict[str, Any],
    machine_state: dict[str, Any],
    events: list[dict[str, Any]],
) -> None:
    """Render a headless representation of the actual VM UI for inspection."""

    canvas = np.full((980, 1600, 3), PANEL, dtype=np.uint8)
    cv2.rectangle(canvas, (0, 0), (1599, 74), (11, 14, 18), -1)
    _put(canvas, "UNIVERSAL YASE VIRTUAL MACHINE", (24, 34), color=CYAN, scale=0.9, thickness=2)
    _put(canvas, f"session {state.get('session_id', '')}   status {state.get('status', '')}", (24, 64), color=GREEN, scale=0.55)
    if latest_frame and latest_frame.is_file():
        frame = cv2.imread(str(latest_frame))
        if frame is not None:
            frame = cv2.resize(frame, (960, 720), interpolation=cv2.INTER_AREA)
            canvas[90:810, 20:980] = frame
    cv2.rectangle(canvas, (1000, 90), (1580, 430), (29, 34, 40), -1)
    _put(canvas, "MACHINE STATE", (1020, 122), color=YELLOW, scale=0.65, thickness=2)
    y = 155
    for stage, value in sorted(machine_state.get("stages", {}).items()):
        _put(canvas, f"{stage:<10} {float(value):>12.3f} um", (1020, y), scale=0.5)
        y += 24
    y += 8
    for line, value in sorted(machine_state.get("analog", {}).items()):
        _put(canvas, f"{line:<16} {float(value):>10.3f}", (1020, y), color=(205, 210, 220), scale=0.45)
        y += 22

    cv2.rectangle(canvas, (1000, 450), (1580, 810), (29, 34, 40), -1)
    _put(canvas, "WORKFLOW MEMORY", (1020, 482), color=YELLOW, scale=0.65, thickness=2)
    memory = state.get("memory", {})
    lines = []
    for key, value in sorted(memory.items()):
        text = f"{key}: {value}"
        lines.extend(text[index:index + 67] for index in range(0, len(text), 67))
    y = 514
    for line in lines[:13]:
        _put(canvas, line, (1020, y), scale=0.43)
        y += 22

    cv2.rectangle(canvas, (20, 830), (1580, 960), (29, 34, 40), -1)
    _put(canvas, "RECENT UNIVERSAL ACTIONS", (38, 860), color=YELLOW, scale=0.6, thickness=2)
    y = 888
    for event in events[-3:]:
        text = f"#{event.get('sequence', '?')} {event.get('kind', '')}: {event.get('summary', '')}"
        _put(canvas, text[:150], (38, y), scale=0.46)
        y += 26
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), canvas):
        raise OSError(f"could not write dashboard {path}")


def render_contact_sheet(path: Path, frames: list[Path], *, labels: list[str] | None = None) -> None:
    labels = labels or [item.stem for item in frames]
    thumb_w, thumb_h = 384, 288
    columns = 4
    rows = max(1, (len(frames) + columns - 1) // columns)
    sheet = np.full((rows * (thumb_h + 38), columns * thumb_w, 3), PANEL, dtype=np.uint8)
    for index, frame_path in enumerate(frames):
        frame = cv2.imread(str(frame_path))
        if frame is None:
            continue
        frame = cv2.resize(frame, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
        row, column = divmod(index, columns)
        x, y = column * thumb_w, row * (thumb_h + 38)
        sheet[y:y + thumb_h, x:x + thumb_w] = frame
        _put(sheet, labels[index][:48], (x + 8, y + thumb_h + 25), color=WHITE, scale=0.45)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), sheet):
        raise OSError(f"could not write contact sheet {path}")
