"""Optional manual feature review using the established native subprocess boundary.

Geometry stays in original image pixels. This dialog returns intent only; its
caller must read the live machine again before interpreting that intent.
"""
from __future__ import annotations

from cleanroom.services.paths import python_root

from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image
from cleanroom.services.ui.image_review import write_json


def validate_geometry(value, image_size, kind):
    if kind not in {"rectangle", "line", "point"}:
        raise ValueError("Geometry must be rectangle, line or point")
    if not isinstance(value, dict) or value.get("kind") != kind:
        raise ValueError(f"Draw a {kind} before accepting")
    points = value.get("points")
    if not isinstance(points, list) or len(points) != (1 if kind == "point" else 2):
        raise ValueError("Geometry needs one point or two endpoints in original image pixels")
    clean = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Each image point needs x and y")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in point):
            raise ValueError("Image coordinates must be finite numbers")
        x, y = map(float, point)
        if not 0 <= x <= image_size[0] - 1 or not 0 <= y <= image_size[1] - 1:
            raise ValueError("Draw inside the image")
        clean.append([x, y])
    if kind == "rectangle":
        clean = [[min(p[0] for p in clean), min(p[1] for p in clean)],
                 [max(p[0] for p in clean), max(p[1] for p in clean)]]
        if min(clean[1][i] - clean[0][i] for i in (0, 1)) < 1:
            raise ValueError("Rectangle needs positive width and height")
    elif kind == "line" and math.dist(*clean) < 1:
        raise ValueError("Line endpoints must be distinct")
    return {"kind": kind, "points": clean, "units": "image_pixels"}


def validate_answer(value, image_size, kind, *, allow_autofocus=False):
    if not isinstance(value, dict) or value.get("action") not in {"accept", "retake", "autofocus", "cancel"}:
        raise ValueError("Review returned an invalid action")
    if value["action"] == "autofocus" and not allow_autofocus:
        raise ValueError("This review has no configured autofocus operation")
    if value.get("source") not in {"manual", "detected"}:
        raise ValueError("Review returned an invalid geometry source")
    return {"action": value["action"], "source": value["source"],
            "geometry": validate_geometry(value.get("geometry"), image_size, kind)
                        if value["action"] == "accept" else None}


def review_geometry(image_path, proposal=None, *, work_dir, geometry="rectangle",
                    title="Draw a feature", request_id="review", allow_autofocus=False,
                    notice=""):
    """One cached native review of one image; an optional detector is only a proposal."""
    if geometry not in {"rectangle", "line", "point"}:
        raise ValueError("Geometry must be rectangle, line or point")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        raise ValueError("Review ID must be short and filename-safe")
    path = Path(image_path).resolve(strict=True)
    with Image.open(path) as image:
        image.load()
        size = list(image.size)
    proposed = None
    if proposal:
        proposed = validate_geometry(proposal.get("geometry", proposal), size, geometry)
    payload = {"image_path": str(path), "image_size": size,
               "image_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
               "geometry": geometry, "proposal": proposed, "title": str(title),
               "allow_autofocus": bool(allow_autofocus), "request_id": request_id,
               "notice": str(notice)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    payload["request_sha256"] = digest
    folder = Path(work_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    request, response = folder / f"{request_id}_request.json", folder / f"{request_id}_result.json"
    if request.exists():
        if json.loads(request.read_text(encoding="utf-8")) != payload:
            raise ValueError("Review ID already belongs to a different image or proposal")
    else:
        write_json(request, payload)
    if not response.is_file():
        runner = python_root() / "_geometry_review_subprocess_runner.py"
        process = subprocess.run([sys.executable, str(runner), str(request), str(response)],
            cwd=str(python_root()), capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if not response.is_file():
            raise RuntimeError(f"Geometry review returned no result (exit {process.returncode}): {process.stderr[-1000:]}")
        if process.returncode:
            raise RuntimeError(f"Geometry review failed: {json.loads(response.read_text(encoding='utf-8')).get('error')}")
    result = json.loads(response.read_text(encoding="utf-8"))
    if result.get("request_sha256") != digest or not result.get("ok"):
        raise ValueError("Geometry review result does not match its successful request")
    return validate_answer(result.get("result"), size, geometry, allow_autofocus=allow_autofocus)


def run_geometry_review_ui(payload):
    """Native main-thread Tk only; all buttons close and return intent."""
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageTk

    path = Path(payload["image_path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != payload["image_sha256"]:
        raise ValueError("Review image changed")
    with Image.open(path) as source:
        original = source.convert("RGB")
    if list(original.size) != payload["image_size"]:
        raise ValueError("Review image dimensions changed")
    root = tk.Tk()
    root.title(payload["title"])
    root.geometry("1060x800")
    root.minsize(640, 480)
    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text=payload["title"], font=("Segoe UI", 13, "bold")).pack(anchor="w")
    instruction = ("Click a point on the image, then Accept." if payload["geometry"] == "point" else
                   f"Drag a {payload['geometry']} on the image, then Accept.")
    ttk.Label(frame, text=" ".join(filter(None, (payload.get("notice"), instruction))),
              wraplength=980).pack(anchor="w", pady=(6, 4))
    status = tk.StringVar(value="Accept the displayed proposal or draw your own." if payload.get("proposal") else "Waiting for your mark.")
    ttk.Label(frame, textvariable=status, wraplength=980).pack(anchor="w", pady=(0, 10))
    canvas = tk.Canvas(frame, background="#19252e", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(10, 0))
    model = {"geometry": deepcopy(payload.get("proposal")), "source": "detected" if payload.get("proposal") else "manual",
             "start": None, "photo": None, "size": None, "scale": 1., "offset": (0., 0.)}
    answer = {"action": "cancel", "geometry": None, "source": "manual"}

    def redraw(event=None):
        width, height = max(canvas.winfo_width(), 1), max(canvas.winfo_height(), 1)
        scale = min(width / original.width, height / original.height)
        size = (max(1, round(original.width * scale)), max(1, round(original.height * scale)))
        if model["size"] != size:
            model["photo"] = ImageTk.PhotoImage(original.resize(size, Image.Resampling.LANCZOS))
            model["size"] = size
        model["scale"], model["offset"] = scale, ((width-size[0])/2, (height-size[1])/2)
        canvas.delete("all")
        ox, oy = model["offset"]
        canvas.create_image(ox, oy, image=model["photo"], anchor="nw")
        if model["geometry"]:
            points = model["geometry"]["points"]
            coords = [c for x, y in points for c in (ox+x*scale, oy+y*scale)]
            if payload["geometry"] == "rectangle":
                canvas.create_rectangle(*coords, outline="#36dfcd", width=3)
            elif payload["geometry"] == "line":
                canvas.create_line(*coords, fill="#36dfcd", width=3, arrow="last")
            for index, (x, y) in enumerate(points):
                px, py = ox+x*scale, oy+y*scale
                canvas.create_oval(px-4, py-4, px+4, py+4, fill="#36dfcd", outline="")
                if payload["geometry"] == "line":
                    canvas.create_text(px+10, py-12, text=str(index+1), fill="#36dfcd", font=("Segoe UI", 12, "bold"))
                elif payload["geometry"] == "point":
                    canvas.create_line(px-10, py, px+10, py, fill="#36dfcd", width=2)
                    canvas.create_line(px, py-10, px, py+10, fill="#36dfcd", width=2)

    def point(event, clamp=False):
        ox, oy = model["offset"]
        x, y = (event.x-ox)/model["scale"], (event.y-oy)/model["scale"]
        if clamp:
            return [min(original.width-1, max(0, x)), min(original.height-1, max(0, y))]
        return [x, y] if 0 <= x < original.width and 0 <= y < original.height else None

    def pressed(event):
        model["start"] = point(event)
        if model["start"] is not None:
            model["source"] = "manual"
            model["geometry"] = {"kind": payload["geometry"], "points": [model["start"]] if payload["geometry"] == "point" else [model["start"], model["start"]]}
            redraw()

    def dragged(event):
        if model["start"] is not None:
            model["geometry"] = {"kind": payload["geometry"], "points": [point(event, True)] if payload["geometry"] == "point" else [model["start"], point(event, True)]}
            redraw()

    def released(event):
        if model["start"] is None:
            return
        dragged(event)
        model["start"] = None
        try:
            model["geometry"] = validate_geometry(model["geometry"], original.size, payload["geometry"])
            status.set("Ready. Accept, or drag again to replace the shape.")
        except ValueError as exc:
            model["geometry"] = None
            status.set(str(exc))
        redraw()

    def complete(action):
        try:
            value = validate_answer({"action": action, "geometry": model["geometry"], "source": model["source"]},
                                    original.size, payload["geometry"], allow_autofocus=payload["allow_autofocus"])
            answer.update(value)
            root.destroy()
        except ValueError as exc:
            status.set(str(exc))

    def clear():
        model.update(geometry=None, start=None, source="manual")
        status.set(instruction)
        redraw()

    ttk.Button(buttons, text="Clear", command=clear).pack(side="left")
    ttk.Button(buttons, text="Cancel", command=lambda: complete("cancel")).pack(side="right", padx=4)
    ttk.Button(buttons, text="Accept", command=lambda: complete("accept")).pack(side="right", padx=4)
    if payload["allow_autofocus"]:
        ttk.Button(buttons, text="Retake with autofocus", command=lambda: complete("autofocus")).pack(side="right", padx=4)
    ttk.Button(buttons, text="Retake", command=lambda: complete("retake")).pack(side="right", padx=4)
    root.protocol("WM_DELETE_WINDOW", lambda: complete("cancel"))
    canvas.bind("<Configure>", redraw)
    canvas.bind("<ButtonPress-1>", pressed)
    canvas.bind("<B1-Motion>", dragged)
    canvas.bind("<ButtonRelease-1>", released)
    root.mainloop()
    return answer
