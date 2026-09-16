"""Reusable native image/outline review, isolated in a Tk main-thread process.

The caller owns captures, autofocus, motion and run-local working directories.
Review buttons return intent only. Completed responses are cached against the
exact request and image bytes so retrying one review does not answer it twice.
"""
from __future__ import annotations

from cleanroom.services.paths import python_root

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from PIL import Image

from cleanroom.domain.plate_vision import CORNERS, select_outline_corner, validate_outline


ACTIONS = {"accept", "retake", "autofocus", "cancel"}


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, allow_nan=False)


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(_json(value), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def validate_review_result(result, *, image_size, expected_corner):
    if not isinstance(result, dict) or result.get("action") not in ACTIONS:
        raise ValueError("Image review returned an invalid action")
    if result.get("expected_corner") != expected_corner:
        raise ValueError("Image review returned a different corner request")
    if result.get("source") not in {"detected", "manual"}:
        raise ValueError("Image review returned an invalid outline source")
    clean = {"action": result["action"], "outline": [], "corner": None,
             "expected_corner": expected_corner, "source": result["source"]}
    if result["action"] != "accept":
        return clean
    points = validate_outline(result.get("outline"), image_size)
    corner = result.get("corner")
    if not isinstance(corner, (list, tuple)) or len(corner) != 2 or any(isinstance(v, bool) for v in corner):
        raise ValueError("Select a corner before accepting")
    corner = list(map(float, corner))
    if not all(math.isfinite(value) for value in corner) or not any(
        math.dist(corner, point) < 1e-6 for point in points
    ):
        raise ValueError("The selected corner must be an outline vertex")
    width, height = image_size
    if not (3 <= corner[0] <= width - 4 and 3 <= corner[1] <= height - 4):
        raise ValueError("A corner on the image boundary is clipping, not a visible physical corner")
    clean.update(outline=points, corner=corner)
    return clean


def review_image(image_path, proposal, *, work_dir, title="Review image", request_id="review"):
    """Review once per stable request ID in a caller-owned review directory."""
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        raise ValueError("Review request_id must be a short filename-safe token")
    image_path = Path(image_path).resolve(strict=True)
    with Image.open(image_path) as image:
        image.load()
        image_size = list(image.size)
    expected = proposal.get("expected_corner", "top_left")
    if expected not in CORNERS:
        raise ValueError("Unsupported expected corner")
    payload = {"schema_version": 1, "image_path": str(image_path),
               "image_sha256": hashlib.sha256(image_path.read_bytes()).hexdigest(),
               "image_size": image_size, "proposal": proposal, "title": str(title),
               "expected_corner": expected, "request_id": request_id}
    request_hash = hashlib.sha256(_json(payload).encode("utf-8")).hexdigest()
    payload["request_sha256"] = request_hash
    folder = Path(work_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    request_path, result_path = folder / f"{request_id}_request.json", folder / f"{request_id}_result.json"
    if request_path.exists():
        if json.loads(request_path.read_text(encoding="utf-8")) != payload:
            raise ValueError("Review directory/request_id was already used for different image or proposal")
    else:
        write_json(request_path, payload)
    if not result_path.exists():
        runner = python_root() / "_image_review_subprocess_runner.py"
        process = subprocess.run(
            [sys.executable, str(runner), str(request_path), str(result_path)],
            cwd=str(python_root()), capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if not result_path.is_file():
            raise RuntimeError(f"Image review produced no result (exit {process.returncode}): {process.stderr[-1500:]}")
        if process.returncode:
            response = json.loads(result_path.read_text(encoding="utf-8"))
            raise RuntimeError(f"Image review failed: {response.get('error', process.stderr[-1500:])}")
    response = json.loads(result_path.read_text(encoding="utf-8"))
    if response.get("request_sha256") != request_hash:
        raise ValueError("Image review result does not match this request")
    if not response.get("ok"):
        raise RuntimeError(f"Image review failed: {response.get('error', 'Unknown failure')}")
    return validate_review_result(response.get("result"), image_size=image_size, expected_corner=expected)


class ReviewSelection:
    """Original-pixel editing state, independent of Tk and display resizing."""
    def __init__(self, image_size, proposal):
        self.image_size = list(image_size)
        self.expected_corner = proposal.get("expected_corner", "top_left")
        self.outline = []
        self.corner = None
        self.source = "detected"
        if proposal.get("status") in {"detected", "manual"}:
            self.set_outline(proposal.get("outline", []), source="manual" if proposal["status"] == "manual" else "detected")
            supplied = proposal.get("corner")
            if supplied is not None:
                result = validate_review_result({**self.result("accept"), "corner": supplied},
                                               image_size=self.image_size, expected_corner=self.expected_corner)
                self.corner = result["corner"]

    def set_outline(self, points, *, source="manual"):
        points = validate_outline(points, self.image_size)
        corner = select_outline_corner(points, self.image_size, self.expected_corner)
        self.outline, self.corner, self.source = points, corner, source

    def set_corner(self, point):
        if not self.outline:
            raise ValueError("Draw an outline first")
        nearest = min(range(len(self.outline)), key=lambda i: math.dist(self.outline[i], point))
        points = [list(value) for value in self.outline]
        points[nearest] = list(point)
        checked = validate_review_result({"action": "accept", "outline": points, "corner": point,
                                         "expected_corner": self.expected_corner, "source": "manual"},
                                        image_size=self.image_size, expected_corner=self.expected_corner)
        self.outline, self.corner, self.source = checked["outline"], checked["corner"], "manual"

    def result(self, action):
        return {"action": action, "outline": self.outline, "corner": self.corner,
                "expected_corner": self.expected_corner, "source": self.source}


def run_image_review_ui(payload):
    """Run only in the runner's main thread; never execute a machine action."""
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageTk

    image_path = Path(payload["image_path"])
    if hashlib.sha256(image_path.read_bytes()).hexdigest() != payload["image_sha256"]:
        raise ValueError("Image changed before review opened")
    with Image.open(image_path) as source:
        original = source.convert("RGB")
    if list(original.size) != payload["image_size"]:
        raise ValueError("Image dimensions changed")
    selection = ReviewSelection(original.size, payload["proposal"])
    root = tk.Tk()
    root.title(payload["title"])
    root.geometry("1080x820")
    root.minsize(620, 500)
    result = {"value": selection.result("cancel")}
    status = tk.StringVar(value=payload["proposal"].get("reason", "Review the outlined surface and highlighted corner."))
    mode = {"value": "view", "points": [], "scale": 1., "offset": (0., 0.), "photo": None,
            "start": None, "rectangle": None, "display_size": None}
    outer = ttk.Frame(root, padding=12)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text=payload["title"], font=("Segoe UI", 13, "bold")).pack(anchor="w")
    ttk.Label(outer, text="Confirm the intended outline. The orange point is the selected corner.").pack(anchor="w", pady=(5, 8))
    canvas = tk.Canvas(outer, background="#20272c", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    tools = ttk.Frame(outer)
    tools.pack(fill="x", pady=8)
    ttk.Label(outer, textvariable=status, wraplength=1000).pack(anchor="w", pady=(0, 10))
    actions = ttk.Frame(outer)
    actions.pack(fill="x")

    def redraw(event=None):
        width, height = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        scale = min(width / original.width, height / original.height)
        size = (max(1, round(original.width * scale)), max(1, round(original.height * scale)))
        if mode["display_size"] != size:
            shown = original.resize(size, Image.Resampling.LANCZOS)
            mode["photo"] = ImageTk.PhotoImage(shown)
            mode["display_size"] = size
        mode["scale"], mode["offset"] = scale, ((width - size[0]) / 2, (height - size[1]) / 2)
        canvas.delete("all")
        ox, oy = mode["offset"]
        canvas.create_image(ox, oy, image=mode["photo"], anchor="nw")
        points = (mode["rectangle"] or []) if mode["value"] == "rectangle" else mode["points"] if mode["value"] == "draw" else selection.outline
        if len(points) >= 2:
            xy = [coordinate for x, y in points for coordinate in (ox + x * scale, oy + y * scale)]
            if mode["value"] != "draw":
                xy.extend(xy[:2])
            canvas.create_line(*xy, fill="#42e0dc", width=2)
        for x, y in points:
            x, y = ox + x * scale, oy + y * scale
            canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#42e0dc", outline="")
        if selection.corner and mode["value"] != "draw":
            x, y = selection.corner
            x, y = ox + x * scale, oy + y * scale
            canvas.create_oval(x - 7, y - 7, x + 7, y + 7, outline="#ffb44e", width=3)
            canvas.create_text(x + 12, y - 12, text="Corner", fill="#ffca7a", anchor="w")

    def set_mode(value):
        mode["value"] = value
        mode["start"], mode["rectangle"] = None, None
        if value == "draw":
            mode["points"] = []
            status.set("Click boundary vertices in order, then Finish outline (at least 3 points). Include the visible physical corner.")
        elif value == "rectangle":
            status.set("Drag between opposite corners of the visible plate area. Release to finish, then Accept.")
        else:
            status.set("Click the corner to select it, or click its corrected position to adjust the nearest outline vertex.")
        redraw()

    def clicked(event):
        ox, oy = mode["offset"]
        point = [(event.x - ox) / mode["scale"], (event.y - oy) / mode["scale"]]
        if not (0 <= point[0] < original.width and 0 <= point[1] < original.height):
            return
        try:
            if mode["value"] == "rectangle":
                mode["start"] = point
            elif mode["value"] == "draw":
                mode["points"].append(point)
            elif mode["value"] == "corner":
                selection.set_corner(point)
                status.set("Corner adjusted. Check the outline, then Accept.")
            redraw()
        except ValueError as exc:
            status.set(str(exc))

    def dragged(event):
        if mode["value"] != "rectangle" or mode["start"] is None:
            return
        ox, oy = mode["offset"]
        x = min(original.width - 1, max(0, (event.x - ox) / mode["scale"]))
        y = min(original.height - 1, max(0, (event.y - oy) / mode["scale"]))
        sx, sy = mode["start"]
        left, right = sorted((sx, x))
        top, bottom = sorted((sy, y))
        mode["rectangle"] = [[left, top], [right, top], [right, bottom], [left, bottom]]
        redraw()

    def released(event):
        if mode["value"] != "rectangle" or mode["start"] is None:
            return
        dragged(event)
        try:
            selection.set_outline(mode["rectangle"])
            mode["value"] = "view"
            status.set("Rectangle ready. Check the orange corner, then Accept.")
        except ValueError as exc:
            status.set(str(exc))
        mode["start"] = None
        redraw()

    def finish_outline():
        try:
            selection.set_outline(mode["points"])
            mode["value"] = "view"
            status.set("Outline drawn. Check the orange corner; use Adjust corner if needed.")
            redraw()
        except ValueError as exc:
            status.set(str(exc))

    def clear():
        selection.outline, selection.corner = [], None
        selection.source = "manual"
        set_mode("draw")

    def undo():
        if mode["value"] == "draw" and mode["points"]:
            mode["points"].pop()
            redraw()

    def complete(action):
        try:
            if action == "accept" and mode["value"] == "draw":
                selection.set_outline(mode["points"])
            if action == "accept" and mode["value"] == "rectangle":
                raise ValueError("Drag a rectangle on the image first")
            if action == "accept" and payload["proposal"].get("accept_disabled_reason"):
                raise ValueError(payload["proposal"]["accept_disabled_reason"])
            result["value"] = validate_review_result(selection.result(action), image_size=original.size,
                                                       expected_corner=selection.expected_corner)
            root.destroy()
        except ValueError as exc:
            status.set(str(exc))

    for label, callback in (("Draw rectangle", lambda: set_mode("rectangle")),
                            ("Draw polygon", lambda: set_mode("draw")), ("Finish outline", finish_outline),
                            ("Adjust corner", lambda: set_mode("corner")), ("Undo point", undo), ("Clear", clear)):
        ttk.Button(tools, text=label, command=callback).pack(side="left", padx=(0, 6))
    for label, action in (("Accept", "accept"), ("Retake", "retake"),
                          ("Retake with autofocus", "autofocus"), ("Cancel", "cancel")):
        ttk.Button(actions, text=label, command=lambda value=action: complete(value)).pack(side="left", padx=(0, 8))
    root.protocol("WM_DELETE_WINDOW", lambda: complete("cancel"))
    root.bind("<Escape>", lambda event: complete("cancel"))
    canvas.bind("<Button-1>", clicked)
    canvas.bind("<B1-Motion>", dragged)
    canvas.bind("<ButtonRelease-1>", released)
    canvas.bind("<Configure>", redraw)
    root.mainloop()
    return result["value"]
