"""Minimal generic review window for the universal YASE backend."""

from __future__ import annotations

import json
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import cv2


def review(request: dict[str, object]) -> dict[str, object]:
    root = tk.Tk()
    root.title(str(request.get("title") or "Universal YASE review"))
    root.geometry("1200x850")
    result: dict[str, object] = {"accepted": False, "error": "operator cancelled review"}

    title = ttk.Label(root, text=str(request.get("title") or "Review"), font=("Segoe UI", 16, "bold"))
    title.pack(pady=(12, 4))
    detail = ttk.Label(
        root,
        text=(
            f"Capture {request.get('capture_id')} | {request.get('target_kind')} | {request.get('phase')}\n"
            "Cyan is independent segmentation; yellow is the fitted target."
        ),
        justify="center",
    )
    detail.pack(pady=(0, 8))
    image_path = Path(str(request.get("image_path") or ""))
    photo: tk.PhotoImage | None = None
    temporary_path: Path | None = None
    if image_path.is_file():
        display_path = image_path
        if image_path.suffix.lower() == ".bmp":
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
                temporary_path = Path(handle.name)
            frame = cv2.imread(str(image_path))
            if frame is not None:
                cv2.imwrite(str(temporary_path), frame)
                display_path = temporary_path
        photo = tk.PhotoImage(file=str(display_path))
        while photo.width() > 1050 or photo.height() > 650:
            photo = photo.subsample(2, 2)
        label = ttk.Label(root, image=photo)
        label.image = photo
        label.pack(expand=True)
    else:
        ttk.Label(root, text=f"Image not found: {image_path}").pack(expand=True)

    buttons = ttk.Frame(root)
    buttons.pack(pady=12)

    def accept() -> None:
        result.clear()
        result.update(
            {
                "accepted": True,
                "capture_id": request.get("capture_id"),
                "phase": request.get("phase"),
                "target_kind": request.get("target_kind"),
                "operator": "interactive_operator",
            }
        )
        root.destroy()

    ttk.Button(buttons, text="Accept", command=accept).pack(side="left", padx=8)
    ttk.Button(buttons, text="Cancel", command=root.destroy).pack(side="left", padx=8)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    if temporary_path is not None:
        temporary_path.unlink(missing_ok=True)
    return result


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: review_ui.py REQUEST.json RESULT.json")
    request_path, result_path = map(Path, argv)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result_path.write_text(json.dumps(review(request), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
