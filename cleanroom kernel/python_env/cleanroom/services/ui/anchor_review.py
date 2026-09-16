"""Named top-view shapes and anchors, reviewed in a native Tk subprocess.

This module returns operator intent and pixel measurements. It never commands
the camera, stages, autofocus or other machine operations.
"""
from __future__ import annotations

from cleanroom.services.paths import python_root

from cleanroom.domain.anchor_geometry import (
    ACTIONS,
    FOCUS_FIELDS,
    IDENTIFIER,
    default_definition,
    _text,
    _number,
    _id,
    _image_size,
    validate_definition,
    resolve_point,
    measure_definition,
)

from copy import deepcopy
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


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def prepare_request(image_path, definition=None, *, title="Anchor review", configure=True, request_id="review", notice=""):
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        raise ValueError("Review ID must be short and filename safe")
    path = Path(image_path).resolve(strict=True)
    data = path.read_bytes()
    with Image.open(path) as image:
        image.load()
        size = list(image.size)
    original_definition = validate_definition(definition, require_complete=False, allow_draft=True)
    proposed = deepcopy(original_definition)
    previous_size = proposed["image_size"]
    has_marks = any(shape["points"] for shape in proposed["shapes"])
    annotation_notice = ""
    if has_marks and previous_size != size:
        if previous_size is None or previous_size[0]*size[1] != previous_size[1]*size[0]:
            for shape in proposed["shapes"]:
                shape["points"] = []
            annotation_notice = ("Saved marks have no image size. Draw the named marks on this image." if previous_size is None else
                                 "The image aspect ratio changed. Draw the named marks on this image.")
        else:
            # These are only editable annotation proposals. Scale and anchor
            # measurements are calculated after acceptance of the current image.
            factors = [size[i]/previous_size[i] for i in (0, 1)]
            for shape in proposed["shapes"]:
                points = [[min(size[i]-1, max(0, point[i]*factors[i])) for i in (0, 1)] for point in shape["points"]]
                if points and ((shape["kind"] == "line" and math.dist(*points) < 1) or
                        (shape["kind"] == "rectangle" and min(abs(points[1][i]-points[0][i]) for i in (0, 1)) < 1)):
                    points = []
                shape["points"] = points
            annotation_notice = "Image resolution changed. Proposed marks were resized; check them before accepting. Redraw any missing marks."
    proposed["image_size"] = size
    payload = {"image_path": str(path), "image_size": size, "image_sha256": hashlib.sha256(data).hexdigest(),
        "definition": proposed, "original_definition": original_definition, "title": str(title),
        "configure": bool(configure), "request_id": request_id,
        "notice": " ".join(text for text in (str(notice).strip(), annotation_notice) if text)}
    payload["request_sha256"] = hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return payload


def validate_result(result, payload):
    if not isinstance(result, dict) or result.get("action") not in ACTIONS:
        raise ValueError("Anchor review returned an invalid action")
    action = result["action"]
    returned_definition = (payload.get("original_definition", payload["definition"]) if action == "cancel" else
                           result.get("definition", payload["definition"]))
    definition = validate_definition(returned_definition,
        payload["image_size"] if action == "accept" else None,
        require_complete=action == "accept" and not payload["configure"],
        allow_draft=payload["configure"] or action in {"cancel", "retake"})
    answer = {"action": action, "definition": definition, "image_sha256": payload["image_sha256"], "image_size": payload["image_size"]}
    if action == "accept" and not payload["configure"]:
        answer["measurement"] = measure_definition(definition, payload["image_size"])
    if action == "retake_autofocus":
        if definition["autofocus"] is None or any(definition["autofocus"].get(key) is None for key in FOCUS_FIELDS):
            raise ValueError("Enter all autofocus settings before using this action")
    return answer


def review_anchor(image_path, definition=None, *, work_dir, request_id="review", title="Anchor review", configure=False, notice=""):
    payload = prepare_request(image_path, definition, title=title, configure=configure, request_id=request_id, notice=notice)
    folder = Path(work_dir).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    request, response = folder / f"{request_id}_request.json", folder / f"{request_id}_result.json"
    if request.exists() and json.loads(request.read_text(encoding="utf-8")) != payload:
        raise ValueError("Review ID already belongs to a different request")
    if not request.exists():
        write_json(request, payload)
    if not response.exists():
        runner = python_root() / "_anchor_review_subprocess_runner.py"
        completed = subprocess.run([sys.executable, str(runner), str(request), str(response)],
            cwd=str(runner.parent), capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if not response.exists():
            raise RuntimeError(f"Anchor review returned no result: {completed.stderr[-1000:]}")
    envelope = json.loads(response.read_text(encoding="utf-8"))
    if envelope.get("request_sha256") != payload["request_sha256"] or not envelope.get("ok"):
        raise ValueError("Anchor review failed or returned a different request: " + str(envelope.get("error", "")))
    if hashlib.sha256(Path(payload["image_path"]).read_bytes()).hexdigest() != payload["image_sha256"]:
        raise ValueError("Anchor image changed while reviewing")
    return validate_result(envelope.get("result"), payload)


def run_anchor_review_ui(payload):
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageTk

    path = Path(payload["image_path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != payload["image_sha256"]:
        raise ValueError("Anchor review image changed")
    original = Image.open(path).convert("RGB")
    if list(original.size) != payload["image_size"]:
        raise ValueError("Anchor review image dimensions changed")
    model = {"definition": deepcopy(payload["definition"]), "selected": None, "start": None,
             "photo": None, "scale": 1., "offset": (0., 0.)}
    answer = {"action": "cancel", "definition": deepcopy(payload.get("original_definition", payload["definition"]))}
    root = tk.Tk()
    root.title(payload["title"])
    # Tk dimensions are logical pixels on Windows. Leave space for the taskbar,
    # window frame and display scaling, and keep the actions outside scrolling.
    screen_width, screen_height = root.winfo_screenwidth(), root.winfo_screenheight()
    width, height = min(1220, screen_width - 100), min(880, screen_height - 150)
    root.geometry(f"{max(640, width)}x{max(460, height)}+35+35")
    root.minsize(min(880, max(640, width)), min(580, max(460, height)))
    base = ttk.Frame(root, padding=10)
    base.pack(fill="both", expand=True)
    ttk.Label(base, text=payload["title"], font=("Segoe UI", 14, "bold")).pack(anchor="w")
    status = tk.StringVar(value=payload.get("notice") or "Select a named shape, then draw it on the image.")
    ttk.Label(base, textvariable=status, wraplength=1150).pack(anchor="w", pady=(5, 8))
    body = ttk.Frame(base)
    body.pack(fill="both", expand=True)
    left = ttk.Frame(body)
    left.pack(side="left", fill="both", expand=True)
    canvas = tk.Canvas(left, background="#1b2732", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    controls = ttk.Notebook(body, width=340)
    controls.pack(side="right", fill="y", padx=(10, 0))
    tab_scrollers = {}
    def scrollable_tab(title):
        outer = ttk.Frame(controls)
        controls.add(outer, text=title)
        viewport = tk.Canvas(outer, highlightthickness=0, width=330)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=viewport.yview)
        scrollbar.pack(side="right", fill="y")
        viewport.pack(side="left", fill="both", expand=True)
        viewport.configure(yscrollcommand=scrollbar.set)
        content = ttk.Frame(viewport, padding=10)
        window = viewport.create_window(0, 0, window=content, anchor="nw")
        content.bind("<Configure>", lambda _event: viewport.configure(scrollregion=viewport.bbox("all")))
        viewport.bind("<Configure>", lambda event: viewport.itemconfigure(window, width=event.width))
        tab_scrollers[outer] = viewport
        return content
    shapes_tab, roles_tab, buttons_tab = [scrollable_tab(title) for title in ("Shapes", "Scale & anchors", "Buttons")]
    def scroll_tab(event):
        widget = event.widget
        if isinstance(widget, (tk.Listbox, ttk.Combobox)):
            return
        while widget is not None:
            if widget in tab_scrollers:
                tab_scrollers[widget].yview_scroll(-1 if event.delta > 0 else 1, "units")
                return "break"
            widget = getattr(widget, "master", None)
    root.bind("<MouseWheel>", scroll_tab)
    shape_list = tk.Listbox(shapes_tab, height=12, exportselection=False)
    shape_list.pack(fill="x")
    shape_name = tk.StringVar()
    ttk.Label(shapes_tab, text="Name").pack(anchor="w", pady=(10, 2))
    ttk.Entry(shapes_tab, textvariable=shape_name).pack(fill="x")
    selectors = []

    def shape_options(kind=None):
        return [item["name"] for item in model["definition"]["shapes"] if kind is None or item["kind"] == kind]

    def shape_id(name):
        return next((item["id"] for item in model["definition"]["shapes"] if item["name"] == name), "")

    def shape_label(key):
        return next((item["name"] for item in model["definition"]["shapes"] if item["id"] == key), "")

    def field(tab, label, value="", options=None, kind=None):
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text=label).pack(anchor="w", pady=(6, 1))
        variable = tk.StringVar(value=str(value) if value is not None else "")
        if options is not None:
            widget = ttk.Combobox(row, textvariable=variable, values=options, state="readonly")
            if kind is not None:
                selectors.append((widget, kind))
        else:
            widget = ttk.Entry(row, textvariable=variable)
        widget.pack(fill="x")
        variable.row, variable.widget = row, widget
        return variable

    d = model["definition"]
    scale_shape = field(roles_tab, "Scale line", shape_label(d["scale"]["shape"]), shape_options("line"), "line")
    known_length = field(roles_tab, "Known length (µm)", d["scale"]["known_length_um"])
    positive = field(roles_tab, "Draw endpoint 1 → 2 toward", "+"+d["scale"]["positive_axis"], ["+X", "+Z"])
    perpendicular = field(roles_tab, "Other positive axis", "Clockwise" if d["scale"]["perpendicular_sign"] == 1 else "Counterclockwise", ["Clockwise", "Counterclockwise"])
    ttk.Separator(roles_tab).pack(fill="x", pady=9)
    tower_id = field(roles_tab, "Moving tower", "Tower 1" if d["tower"]["tower"] == "tower1" else "Tower 2", ["Tower 1", "Tower 2"])
    point_labels = {"center": "Center / midpoint", "start": "Endpoint 1", "end": "Endpoint 2", "intersection": "Intersection"}
    point_keys = {label: key for key, label in point_labels.items()}
    point_modes = list(point_labels.values())
    tower_shape = field(roles_tab, "Tower shape", shape_label(d["tower"]["shape"]), shape_options(), "all")
    tower_point = field(roles_tab, "Tower point", point_labels[d["tower"]["point"]], point_modes)
    tower_other = field(roles_tab, "Second line for intersection", shape_label(d["tower"].get("other_shape")), shape_options("line"), "line")
    tower_separator = ttk.Separator(roles_tab)
    tower_separator.pack(fill="x", pady=9)
    anchor_name = field(roles_tab, "Background anchor name", d["anchor"]["name"])
    anchor_shape = field(roles_tab, "Background shape", shape_label(d["anchor"]["shape"]), shape_options(), "all")
    anchor_point = field(roles_tab, "Background point", point_labels[d["anchor"]["point"]], point_modes)
    anchor_other = field(roles_tab, "Second line for intersection", shape_label(d["anchor"].get("other_shape")), shape_options("line"), "line")
    button_list = tk.Listbox(buttons_tab, height=7, exportselection=False)
    button_list.pack(fill="x")
    button_label = field(buttons_tab, "Button label")
    action_labels = {"accept": "Accept", "retake": "Retake", "retake_autofocus": "Retake + autofocus", "cancel": "Cancel"}
    action_keys = {label: key for key, label in action_labels.items()}
    button_action = field(buttons_tab, "Button action", action_labels["retake"], list(action_labels.values()))
    focus_enabled = tk.BooleanVar(value=d["autofocus"] is not None)
    ttk.Separator(buttons_tab).pack(fill="x", pady=10)
    ttk.Checkbutton(buttons_tab, text="Configure autofocus", variable=focus_enabled).pack(anchor="w")
    focus_fields = ttk.Frame(buttons_tab)
    focus_fields.pack(fill="x")
    focus_vars = {}
    labels = {"half_range_um": "Half range (µm)", "coarse_step_um": "Coarse step (µm)", "fine_step_um": "Fine step (µm)", "speed_um_s": "Speed (µm/s)"}
    for key in FOCUS_FIELDS:
        focus_vars[key] = field(focus_fields, labels[key], (d["autofocus"] or {}).get(key))
    focus_notice = ttk.Label(buttons_tab, text="Retake captures a fresh image. Add autofocus only when its range, steps and speed are configured.", wraplength=290)
    focus_notice.pack(anchor="w", pady=10)
    def show_focus_fields(*_):
        if focus_enabled.get():
            focus_fields.pack(fill="x", before=focus_notice)
        else:
            focus_fields.pack_forget()
    focus_enabled.trace_add("write", show_focus_fields)
    show_focus_fields()
    def show_role_fields(*_):
        for shape_var, point_var, other_var, before in ((tower_shape, tower_point, tower_other, tower_separator),
                                                       (anchor_shape, anchor_point, anchor_other, None)):
            item = next((item for item in model["definition"]["shapes"] if item["name"] == shape_var.get()), None)
            modes = point_modes if item and item["kind"] == "line" else [point_labels["center"]]
            point_var.widget.configure(values=modes)
            if point_var.get() not in modes:
                point_var.set(point_labels["center"])
            other_var.widget.configure(values=[name for name in shape_options("line") if name != shape_var.get()])
            if point_var.get() == point_labels["intersection"]:
                other_var.row.pack(fill="x", **({"before": before} if before is not None else {}))
            else:
                other_var.row.pack_forget()
    for variable in (tower_shape, tower_point, anchor_shape, anchor_point):
        variable.trace_add("write", show_role_fields)
    show_role_fields()
    bottom = ttk.Frame(base)
    bottom.pack(fill="x", pady=(10, 0))

    def selected_shape():
        return next((item for item in model["definition"]["shapes"] if item["id"] == model["selected"]), None)

    def draw(_event=None):
        width, height = max(canvas.winfo_width(), 1), max(canvas.winfo_height(), 1)
        scale = min(width/original.width, height/original.height)
        size = (max(1, round(original.width*scale)), max(1, round(original.height*scale)))
        model["photo"] = ImageTk.PhotoImage(original.resize(size, Image.Resampling.LANCZOS))
        ox, oy = (width-size[0])/2, (height-size[1])/2
        model.update(scale=scale, offset=(ox, oy))
        canvas.delete("all")
        canvas.create_image(ox, oy, image=model["photo"], anchor="nw")
        for item in model["definition"]["shapes"]:
            points = item["points"]
            if not points:
                continue
            color = "#ffe477" if item["id"] == model["selected"] else "#43dec9"
            coords = [v for x, y in points for v in (ox+x*scale, oy+y*scale)]
            if item["kind"] == "point":
                x, y = coords
                canvas.create_oval(x-5, y-5, x+5, y+5, outline=color, width=2)
                canvas.create_line(x-9, y, x+9, y, fill=color)
                canvas.create_line(x, y-9, x, y+9, fill=color)
            elif item["kind"] == "line":
                canvas.create_line(*coords, fill=color, width=2, arrow="last")
                for n in (0, 1):
                    canvas.create_text(coords[2*n]+7, coords[2*n+1]+10, text=str(n+1), fill=color, anchor="w")
            else:
                canvas.create_rectangle(*coords, outline=color, width=2)
            canvas.create_text(coords[0]+7, coords[1]-10, text=item["name"], fill=color, anchor="w")

    def refresh_shapes():
        shape_list.delete(0, "end")
        for index, item in enumerate(model["definition"]["shapes"]):
            shape_list.insert("end", f"{'✓' if item['points'] else '○'} {item['name']} · {item['kind']}")
            if item["id"] == model["selected"]:
                shape_list.selection_set(index)
        for widget, kind in selectors:
            widget.configure(values=shape_options(None if kind == "all" else kind))
        show_role_fields()
        draw()

    def choose_shape(_event=None):
        selection = shape_list.curselection()
        if selection:
            item = model["definition"]["shapes"][selection[0]]
            model["selected"] = item["id"]
            shape_name.set(item["name"])
            status.set(f"{item['name']}: {'click a point' if item['kind'] == 'point' else 'drag two endpoints'}. Existing marks can be redrawn.")
            draw()

    def unique_id(prefix, rows):
        used = {item["id"] for item in rows}
        n = 1
        while f"{prefix}_{n}" in used:
            n += 1
        return f"{prefix}_{n}"

    def add_shape(kind):
        key = unique_id(kind, model["definition"]["shapes"])
        item = {"id": key, "name": key.replace("_", " ").title(), "kind": kind, "points": []}
        model["definition"]["shapes"].append(item)
        model["selected"] = key
        shape_name.set(item["name"])
        refresh_shapes()
        status.set(f"Draw {item['name']} on the image.")

    def rename_shape():
        item = selected_shape()
        if item is None:
            return True
        try:
            name = _text(shape_name.get(), "Shape name", 60)
            if any(peer["id"] != item["id"] and peer["name"].casefold() == name.casefold() for peer in model["definition"]["shapes"]):
                raise ValueError("Choose a unique shape name")
            old = item["name"]
            item["name"] = name
            for variable in (scale_shape, tower_shape, tower_other, anchor_shape, anchor_other):
                if variable.get() == old:
                    variable.set(name)
            refresh_shapes()
            return True
        except ValueError as error:
            status.set(str(error))
            return False

    def remove_shape():
        item = selected_shape()
        if item is None:
            return
        if len(model["definition"]["shapes"]) == 1:
            status.set("Keep at least one shape.")
            return
        for variable in (scale_shape, tower_shape, tower_other, anchor_shape, anchor_other):
            if variable.get() == item["name"]:
                variable.set("")
        model["definition"]["shapes"].remove(item)
        model["selected"] = None
        shape_name.set("")
        refresh_shapes()

    edit_row = ttk.Frame(shapes_tab)
    edit_row.pack(fill="x", pady=7)
    ttk.Button(edit_row, text="Rename", command=rename_shape).pack(side="left")
    ttk.Button(edit_row, text="Remove", command=remove_shape).pack(side="left", padx=5)
    ttk.Label(shapes_tab, text="Add shape").pack(anchor="w", pady=(8, 3))
    add_row = ttk.Frame(shapes_tab)
    add_row.pack(fill="x")
    for kind in ("point", "line", "rectangle"):
        ttk.Button(add_row, text=kind.title(), command=lambda kind=kind: add_shape(kind)).pack(side="left", padx=(0, 4))
    ttk.Label(shapes_tab, text="Lines retain endpoint order. A rectangle uses its center. Intersections use two extended lines.", wraplength=290).pack(anchor="w", pady=12)

    def image_point(event, clamp=False):
        ox, oy = model["offset"]
        x, y = (event.x-ox)/model["scale"], (event.y-oy)/model["scale"]
        if clamp:
            return [min(original.width-1, max(0, x)), min(original.height-1, max(0, y))]
        return [x, y] if 0 <= x <= original.width-1 and 0 <= y <= original.height-1 else None

    def press(event):
        item, point = selected_shape(), image_point(event)
        if item is None or point is None:
            return
        model["start"] = point
        item["points"] = [point] if item["kind"] == "point" else [point, point]
        draw()

    def drag(event):
        item = selected_shape()
        if item is not None and model["start"] is not None:
            point = image_point(event, True)
            item["points"] = [point] if item["kind"] == "point" else [model["start"], point]
            draw()

    def release(event):
        drag(event)
        model["start"] = None
        refresh_shapes()

    def collect():
        value = deepcopy(model["definition"])
        def numeric(variable):
            text = variable.get().strip()
            if not text:
                return None
            try:
                return float(text)
            except ValueError as error:
                raise ValueError("Use numbers for lengths, steps and speeds") from error
        value["scale"] = {"shape": shape_id(scale_shape.get()), "known_length_um": numeric(known_length),
            "positive_axis": positive.get().lstrip("+"), "perpendicular_sign": 1 if perpendicular.get() == "Clockwise" else -1}
        value["tower"] = {"tower": "tower1" if tower_id.get() == "Tower 1" else "tower2", "shape": shape_id(tower_shape.get()), "point": point_keys[tower_point.get()]}
        value["anchor"] = {"name": anchor_name.get(), "shape": shape_id(anchor_shape.get()), "point": point_keys[anchor_point.get()]}
        for target, variable in (("tower", tower_other), ("anchor", anchor_other)):
            if value[target]["point"] == "intersection":
                value[target]["other_shape"] = shape_id(variable.get())
        value["autofocus"] = {key: numeric(variable) for key, variable in focus_vars.items()} if focus_enabled.get() else None
        return value

    def finish(action):
        if action == "cancel":
            root.destroy()
            return
        try:
            if action == "accept" and not rename_shape():
                return
            result = validate_result({"action": action, "definition": collect()}, payload)
            answer.clear()
            answer.update(result)
            root.destroy()
        except (ValueError, KeyError, TypeError) as error:
            status.set(str(error))

    def refresh_buttons():
        button_list.delete(0, "end")
        for item in model["definition"]["buttons"]:
            button_list.insert("end", f"{item['label']} · {action_labels[item['action']]}")
        for widget in bottom.winfo_children():
            widget.destroy()
        if payload["configure"]:
            values = [{"label": "Save configuration", "action": "accept"}, {"label": "Cancel", "action": "cancel"}]
        else:
            values = model["definition"]["buttons"]
        for item in values:
            ttk.Button(bottom, text=item["label"], command=lambda action=item["action"]: finish(action)).pack(side="left", padx=(0, 8))

    def choose_button(_event=None):
        selected = button_list.curselection()
        if selected:
            item = model["definition"]["buttons"][selected[0]]
            button_label.set(item["label"])
            button_action.set(action_labels[item["action"]])

    def edit_button(mode):
        try:
            values = deepcopy(model["definition"]["buttons"])
            selected = button_list.curselection()
            if mode == "remove":
                if not selected:
                    return
                values.pop(selected[0])
            else:
                item = {"id": values[selected[0]]["id"] if mode == "apply" and selected else unique_id("button", values),
                        "label": _text(button_label.get(), "Button label", 40), "action": action_keys[button_action.get()]}
                if mode == "apply" and selected:
                    values[selected[0]] = item
                else:
                    values.append(item)
            if not {"accept", "cancel"}.issubset({item["action"] for item in values}):
                raise ValueError("Keep an Accept action and a Cancel action")
            if not 2 <= len(values) <= 8:
                raise ValueError("Use 2 to 8 buttons")
            model["definition"]["buttons"] = values
            refresh_buttons()
        except ValueError as error:
            status.set(str(error))

    buttons_row = ttk.Frame(buttons_tab)
    buttons_row.pack(fill="x", before=next(widget for widget in buttons_tab.winfo_children() if isinstance(widget, ttk.Separator)), pady=7)
    for mode, label in (("add", "Add"), ("apply", "Apply edit"), ("remove", "Remove")):
        ttk.Button(buttons_row, text=label, command=lambda mode=mode: edit_button(mode)).pack(side="left", padx=(0, 4))
    canvas.bind("<Configure>", draw)
    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    shape_list.bind("<<ListboxSelect>>", choose_shape)
    button_list.bind("<<ListboxSelect>>", choose_button)
    root.protocol("WM_DELETE_WINDOW", lambda: finish("cancel"))
    refresh_shapes()
    refresh_buttons()
    if model["definition"]["shapes"]:
        shape_list.selection_set(0)
        choose_shape()
    root.mainloop()
    original.close()
    return answer
