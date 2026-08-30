"""Interactive UI for stepping, running, and inspecting a universal VM job."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from tkinter import ttk

import cv2

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from run_simulation import prepare_job
from universal_yase.virtual_machine import VirtualMachine


class VMWindow:
    def __init__(self, root: tk.Tk, vm: VirtualMachine):
        self.root = root
        self.vm = vm
        self.pending_completion: dict[str, object] | None = vm.recover_completion()
        self.running = False
        self.frame_paths: list[Path] = []
        self.frame_index = -1
        self.photo: tk.PhotoImage | None = None

        root.title(f"Universal YASE Virtual Machine - {vm.host.session_id}")
        root.geometry("1600x960")
        toolbar = ttk.Frame(root)
        toolbar.pack(fill="x", padx=8, pady=8)
        ttk.Button(toolbar, text="Step one primitive", command=self.step).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Run / resume", command=self.run_resume).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Pause", command=self.pause).pack(side="left", padx=4)
        ttk.Button(toolbar, text="Previous image", command=lambda: self.browse(-1)).pack(side="left", padx=18)
        ttk.Button(toolbar, text="Next image", command=lambda: self.browse(1)).pack(side="left", padx=4)
        self.status = ttk.Label(toolbar, text="ready", font=("Segoe UI", 11, "bold"))
        self.status.pack(side="right", padx=12)

        body = ttk.Panedwindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        left = ttk.Frame(body)
        right = ttk.Notebook(body)
        body.add(left, weight=3)
        body.add(right, weight=2)
        self.image_label = ttk.Label(left, anchor="center")
        self.image_label.pack(fill="both", expand=True)
        self.image_caption = ttk.Label(left, text="", anchor="center")
        self.image_caption.pack(fill="x", pady=6)

        self.machine_text = tk.Text(right, wrap="none", font=("Consolas", 10))
        self.memory_text = tk.Text(right, wrap="none", font=("Consolas", 9))
        self.events_text = tk.Text(right, wrap="none", font=("Consolas", 9))
        right.add(self.machine_text, text="Machine")
        right.add(self.memory_text, text="Workflow memory")
        right.add(self.events_text, text="Journal / actions")
        self.refresh()

    def refresh(self) -> None:
        try:
            state = self.vm.host.load_state()
        except (OSError, json.JSONDecodeError, RuntimeError):
            state = {"status": "not started", "memory": {}, "journal": [], "ui": {}}
        machine = self.vm.machine_state
        self.status.configure(
            text=f"{state.get('status')} | actions {len(self.vm.events)} | virtual {machine.get('simulated_time_ms', 0)} ms"
        )
        self._replace(self.machine_text, json.dumps({
            "ui": state.get("ui", {}),
            "stages": machine.get("stages", {}),
            "analog": machine.get("analog", {}),
            "sampled_daily_offsets_um": machine.get("sampled_daily_offsets_um", {}),
            "evidence_profile_runs": machine.get("profile_runs", []),
        }, indent=2, sort_keys=True))
        self._replace(self.memory_text, json.dumps(state.get("memory", {}), indent=2, sort_keys=True))
        self._replace(self.events_text, json.dumps(self.vm.events[-30:], indent=2, sort_keys=True))
        old_current = self.frame_paths[self.frame_index] if self.frame_paths and self.frame_index >= 0 else None
        self.frame_paths = sorted([*self.vm.frames_dir.glob("*.bmp"), *self.vm.frames_dir.glob("*.png")])
        if self.frame_paths:
            if old_current in self.frame_paths:
                self.frame_index = self.frame_paths.index(old_current)
            else:
                self.frame_index = len(self.frame_paths) - 1
            self.show_frame()

    @staticmethod
    def _replace(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def show_frame(self) -> None:
        if not self.frame_paths:
            return
        path = self.frame_paths[self.frame_index]
        display_path = path
        temporary_path: Path | None = None
        if path.suffix.lower() == ".bmp":
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as handle:
                temporary_path = Path(handle.name)
            frame = cv2.imread(str(path))
            if frame is not None:
                cv2.imwrite(str(temporary_path), frame)
                display_path = temporary_path
        photo = tk.PhotoImage(file=str(display_path))
        while photo.width() > 920 or photo.height() > 760:
            photo = photo.subsample(2, 2)
        self.photo = photo
        self.image_label.configure(image=photo)
        self.image_caption.configure(text=f"{self.frame_index + 1}/{len(self.frame_paths)}  {path.name}")
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)

    def browse(self, delta: int) -> None:
        if not self.frame_paths:
            return
        self.frame_index = (self.frame_index + delta) % len(self.frame_paths)
        self.show_frame()

    def step(self) -> None:
        envelope, self.pending_completion = self.vm.step(self.pending_completion, render=True)
        self.refresh()
        if envelope.get("status") != "command":
            self.running = False

    def run_resume(self) -> None:
        self.running = True
        self._run_chunk()

    def _run_chunk(self) -> None:
        if not self.running:
            return
        for _ in range(8):
            envelope, self.pending_completion = self.vm.step(self.pending_completion, render=False)
            if envelope.get("status") != "command":
                self.running = False
                self.vm.render_outputs(envelope)
                break
        self.refresh()
        if self.running:
            self.root.after(20, self._run_chunk)

    def pause(self) -> None:
        self.running = False
        self.refresh()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--session-id")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--profile", type=Path, default=ROOT / "profiles" / "current_cleanroom_evidence_profile.json")
    parser.add_argument("--seed", type=int, default=20260826)
    args = parser.parse_args()
    if args.template is not None:
        template = args.template.resolve()
        session_id = args.session_id or f"{template.stem}_demo"
        job_path = prepare_job(template, session_id=session_id, reset=args.reset)
    else:
        if args.reset:
            parser.error("--reset requires --template")
        job_path = (args.job or ROOT / "output" / "jobs" / "combined_cleanroom_demo.json").resolve()
    vm = VirtualMachine(job_path=job_path, profile_path=args.profile.resolve(), seed=args.seed)
    root = tk.Tk()
    VMWindow(root, vm)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
