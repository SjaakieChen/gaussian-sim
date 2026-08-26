"""Main-thread Tk subprocess used by Start Run to collect an operator name."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any


JsonDict = dict[str, Any]


def write_json_atomic(path: Path, payload: JsonDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent), text=True
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    except Exception:
        try:
            os.unlink(temporary_name)
        except OSError:
            pass
        raise


def run_dialog(request: JsonDict) -> JsonDict:
    root = tk.Tk()
    root.title(str(request.get("title") or "Start cleanroom run"))
    root.resizable(False, False)
    result: JsonDict = {"action": "cancelled", "cancelled": True}
    name_var = tk.StringVar()

    frame = ttk.Frame(root, padding=14)
    frame.grid(row=0, column=0, sticky="nsew")
    ttk.Label(
        frame,
        text=str(request.get("prompt") or "Enter a name for this run."),
        wraplength=360,
        justify="left",
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
    entry = ttk.Entry(frame, textvariable=name_var, width=42)
    entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 12))

    def submit(_event: tk.Event[Any] | None = None) -> None:
        nonlocal result
        result = {"action": "submitted", "cancelled": False, "run_name": name_var.get()}
        root.destroy()

    def cancel() -> None:
        root.destroy()

    ttk.Button(frame, text="Start Run", command=submit).grid(row=2, column=0, sticky="e", padx=(0, 6))
    ttk.Button(frame, text="Cancel", command=cancel).grid(row=2, column=1, sticky="w")
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Return>", submit)
    root.bind("<Escape>", lambda _event: cancel())
    entry.focus_set()
    root.update_idletasks()
    root.eval("tk::PlaceWindow . center")
    root.mainloop()
    return result


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: _cleanroom_run_name_subprocess_runner.py REQUEST_JSON RESULT_JSON")
    request_path = Path(argv[0])
    result_path = Path(argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    if not isinstance(request, dict):
        raise ValueError("request JSON root must be an object")
    write_json_atomic(result_path, run_dialog(request))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
