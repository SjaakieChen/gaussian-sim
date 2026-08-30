"""Pure-Python executor for the same primitives exposed by the fixed XSEQ."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

import numpy as np

from .host import UniversalHost, atomic_write_json, make_completion, utc_now
from .image_renderer import render_camera_frame, render_contact_sheet, render_dashboard
from .protocol import PROTOCOL_VERSION, ProtocolError

DEFAULT_STAGES = {
    "Camera_X": -74996.25,
    "Camera_Y": -44001.0,
    "Camera_Z": -60395.25,
    "Zoom": 0.0,
    "Align_X1": -26622.991842,
    "Align_Y1": 11199.999301,
    "Align_Z1": 50397.838237,
    "Align_X2": 35300.00183,
    "Align_Y2": 11599.981292,
    "Align_Z2": -34100.009371,
}

DEFAULT_ANALOG = {
    "cam_12_ExpTime": 10990.0,
    "Illu_Coax": 0.9,
    "Illu_1": 0.9,
    "Illu_2": 0.9,
}


class VirtualMachine:
    """Executes universal commands, records state, and renders synthetic images."""

    def __init__(self, *, job_path: Path, profile_path: Path, seed: int = 20260826):
        self.job_path = job_path.resolve()
        self.host = UniversalHost(self.job_path)
        self.session_dir = self.host.session_dir
        self.profile = json.loads(profile_path.read_text(encoding="utf-8"))
        self.seed = int(seed)
        self.random = random.Random(self.seed)
        self.numpy_rng = np.random.default_rng(self.seed)
        self.machine_path = self.session_dir / "machine_state.json"
        self.events_path = self.session_dir / "events.json"
        self.frames_dir = self.session_dir / "frames"
        self.dashboard_path = self.session_dir / "vm_dashboard.png"
        program_input = self.host.job.get("program_input") or {}
        artifact_prefix = str(program_input.get("artifact_prefix") or "combined_workflow")
        if re.fullmatch(r"[A-Za-z0-9_-]+", artifact_prefix) is None:
            raise ValueError("program_input.artifact_prefix must contain only letters, numbers, '_' or '-'")
        self.contact_sheet_path = self.session_dir / f"{artifact_prefix}_contact_sheet.png"
        self._machine = self._load_or_create_machine()
        self._events = self._load_events()
        self._frame_metadata: dict[str, dict[str, Any]] = self._machine.setdefault("frame_metadata", {})

    def _load_or_create_machine(self) -> dict[str, Any]:
        if self.machine_path.is_file():
            return json.loads(self.machine_path.read_text(encoding="utf-8"))
        machine = {
            "protocol_version": PROTOCOL_VERSION,
            "seed": self.seed,
            "sequence": 0,
            "simulated_time_ms": 0,
            "stages": dict(DEFAULT_STAGES),
            "analog": dict(DEFAULT_ANALOG),
            "latest_frame": "",
            "frame_metadata": {},
            "profile_kind": self.profile.get("profile_kind"),
            "profile_runs": [run.get("run_id") for run in self.profile.get("runs", [])],
        }
        offsets = self.profile.get("observed_daily_offsets_um", {})
        sampled: dict[str, Any] = {}
        for target, mapping in (("ball_1", ("Align_X1", "Align_Y1", "Align_Z1")), ("ball_2", ("Align_X2", "Align_Y2", "Align_Z2"))):
            vectors = list(offsets.get(target, []))
            if not vectors:
                continue
            chosen = vectors[self.random.randrange(len(vectors))]
            sampled[target] = chosen
            for stage, axis in zip(mapping, ("machine_x_um", "machine_y_um", "machine_z_um")):
                machine["stages"][stage] += float(chosen[axis])
        machine["sampled_daily_offsets_um"] = sampled
        self._save_machine(machine)
        return machine

    def _load_events(self) -> list[dict[str, Any]]:
        if self.events_path.is_file():
            value = json.loads(self.events_path.read_text(encoding="utf-8"))
            return value if isinstance(value, list) else []
        return []

    def _save_machine(self, machine: dict[str, Any] | None = None) -> None:
        atomic_write_json(self.machine_path, machine or self._machine)

    def _save_events(self) -> None:
        atomic_write_json(self.events_path, self._events)

    def _sample(self, section: str, key: str) -> float:
        record = self.profile.get(section, {}).get(key, {})
        mean = float(record.get("mean", 0.0))
        sigma = float(record.get("population_sigma", 0.0))
        maximum = float(record.get("max_abs", 0.0))
        value = self.random.gauss(mean, sigma) if sigma else mean
        if maximum > 0:
            value = max(-maximum, min(maximum, value))
        return value

    def _event(self, *, kind: str, command_id: str, args: dict[str, Any], result: dict[str, Any], summary: str) -> None:
        self._machine["sequence"] = int(self._machine.get("sequence", 0)) + 1
        event = {
            "sequence": self._machine["sequence"],
            "recorded_at_utc": utc_now(),
            "simulated_time_ms": self._machine["simulated_time_ms"],
            "command_id": command_id,
            "kind": kind,
            "args": args,
            "result": result,
            "summary": summary,
        }
        self._events.append(event)
        self._save_machine()
        self._save_events()

    def execute(self, envelope: dict[str, Any]) -> dict[str, Any]:
        command = envelope.get("command")
        if not isinstance(command, dict):
            raise ProtocolError("command envelope has no command object")
        command_id = str(command.get("command_id") or "")
        kind = str(command.get("kind") or "")
        args = command.get("args", {})
        if not isinstance(args, dict):
            raise ProtocolError("command.args must be an object")
        try:
            result, summary = self._execute_kind(kind, args)
        except Exception as exc:  # noqa: BLE001 - backend failures are protocol results.
            self._event(kind=kind, command_id=command_id, args=args, result={}, summary=f"FAILED {exc}")
            return make_completion(command_id, ok=False, error=f"{type(exc).__name__}: {exc}")
        self._event(kind=kind, command_id=command_id, args=args, result=result, summary=summary)
        return make_completion(command_id, ok=True, result=result)

    def _execute_kind(self, kind: str, args: dict[str, Any]) -> tuple[dict[str, Any], str]:
        stages: dict[str, float] = self._machine["stages"]
        analog: dict[str, float] = self._machine["analog"]
        if kind == "read_stage":
            stage = str(args["stage"])
            if stage not in stages:
                raise ValueError(f"unknown simulated stage {stage}")
            value = float(stages[stage])
            return {"position_um": value}, f"read {stage} = {value:.3f} um"
        if kind == "move_stage":
            stage = str(args["stage"])
            if stage not in stages:
                raise ValueError(f"unknown simulated stage {stage}")
            distance = float(args["distance_um"])
            mode = str(args.get("mode") or "Absolute").lower()
            requested = distance if mode == "absolute" else float(stages[stage]) + distance
            error = self._sample("observed_move_target_error_um_by_stage", stage)
            observed = requested + error
            travelled = abs(observed - float(stages[stage]))
            velocity = float(args["velocity_um_s"])
            self._machine["simulated_time_ms"] += int(1000.0 * travelled / max(velocity, 1e-9))
            stages[stage] = observed
            return {
                "position_um": observed,
                "requested_target_um": requested,
                "target_error_um": error,
                "mode": mode,
            }, f"move {stage} {mode} -> {observed:.3f} um (error {error:+.3f})"
        if kind == "read_analog":
            line = str(args["line"])
            if line not in analog:
                raise ValueError(f"unknown simulated analog line {line}")
            return {"value": float(analog[line])}, f"read {line} = {analog[line]:.3f}"
        if kind == "write_analog":
            line, value = str(args["line"]), float(args["value"])
            if line not in analog:
                raise ValueError(f"unknown simulated analog line {line}")
            # Evidence mixes controller readback with operator-retained settings,
            # so it is diagnostic only and is not misused as hardware noise.
            analog[line] = value
            return {"value": value}, f"write {line} = {value:.3f}"
        if kind == "wait":
            value = int(args["milliseconds"])
            self._machine["simulated_time_ms"] += value
            return {"milliseconds": value}, f"wait {value} ms (virtual clock)"
        if kind == "display":
            text = str(args["text"])
            return {"displayed": True}, text
        if kind == "grab":
            filename = Path(str(args["filename"]))
            if not filename.is_absolute():
                filename = self.frames_dir / filename.name
            scene = dict(args.get("scene") or {})
            focus_target = float(scene.get("focus_target_y_um", stages.get("Camera_Y", 0.0)))
            scene["focus_offset_um"] = float(stages.get("Camera_Y", 0.0)) - focus_target
            metadata = render_camera_frame(
                filename,
                scene=scene,
                stages=stages,
                analog=analog,
                rng=self.numpy_rng,
            )
            self._machine["latest_frame"] = metadata["image_path"]
            metadata["frame_sequence"] = int(self._machine.get("sequence", 0)) + 1
            self._frame_metadata[metadata["image_path"]] = {"scene": scene, **metadata}
            # Model observed stationary tower readback deltas at image time.
            axis_map = {
                "Align_X1": "tower_1.machine_x_um", "Align_Y1": "tower_1.machine_y_um", "Align_Z1": "tower_1.machine_z_um",
                "Align_X2": "tower_2.machine_x_um", "Align_Y2": "tower_2.machine_y_um", "Align_Z2": "tower_2.machine_z_um",
            }
            for stage, key in axis_map.items():
                stages[stage] += self._sample("observed_stationary_grab_delta_um_by_axis", key)
            return metadata, f"grab {filename.name} focus={metadata['focus_score']:.1f}"
        if kind == "review":
            image_path = str(Path(str(args["image_path"])).resolve())
            metadata = self._frame_metadata.get(image_path, {})
            if not metadata:
                raise ValueError(f"review image was not generated by this VM: {image_path}")
            result = {
                "accepted": True,
                "operator": "virtual_operator",
                "capture_id": args.get("capture_id"),
                "phase": args.get("phase"),
                "target_kind": args.get("target_kind"),
                "geometry": metadata.get("geometry", {}),
                "cyan_present": metadata.get("cyan_present", False),
                "yellow_present": metadata.get("yellow_present", False),
                "confidence": metadata.get("confidence", 0.0),
            }
            return result, f"review accepted {args.get('capture_id')} {args.get('phase')}"
        if kind == "done":
            return {"summary": dict(args.get("summary") or {})}, "workflow done"
        if kind == "abort":
            return {"reason": str(args.get("reason") or "aborted")}, f"workflow abort: {args.get('reason')}"
        raise ValueError(f"unsupported VM action {kind}")

    def step(self, completion: dict[str, Any] | None = None, *, render: bool = True) -> tuple[dict[str, Any], dict[str, Any] | None]:
        envelope = self.host.turn(completion)
        if envelope.get("status") != "command":
            if render:
                self.render_outputs(envelope)
            return envelope, None
        next_completion = self.execute(envelope)
        if render:
            self.render_outputs(envelope)
        return envelope, next_completion

    def run(self, *, max_actions: int = 10000) -> dict[str, Any]:
        completion = self.recover_completion()
        for _ in range(max_actions):
            envelope, completion = self.step(completion, render=False)
            if envelope.get("status") != "command":
                self.render_outputs(envelope)
                return envelope
        raise RuntimeError(f"universal workflow exceeded {max_actions} actions")

    def recover_completion(self) -> dict[str, Any] | None:
        """Recover a VM-only completion from its durable event log.

        A real machine restart deliberately requires operator reconciliation;
        the VM can prove what it executed because its executor and event append
        are in one local process.
        """

        try:
            state = self.host.load_state()
        except (OSError, json.JSONDecodeError, ProtocolError):
            return None
        pending = [entry for entry in state.get("journal", []) if entry.get("status") == "pending"]
        if len(pending) != 1:
            return None
        command_id = str(pending[0].get("operation_id") or "")
        matches = [event for event in self._events if event.get("command_id") == command_id]
        if not matches:
            return None
        event = matches[-1]
        if str(event.get("summary", "")).startswith("FAILED"):
            return make_completion(command_id, ok=False, error=str(event.get("summary")))
        return make_completion(command_id, ok=True, result=dict(event.get("result") or {}))

    def render_outputs(self, envelope: dict[str, Any]) -> None:
        state = self.host.load_state()
        latest_text = str(self._machine.get("latest_frame") or "")
        latest = Path(latest_text) if latest_text else None
        render_dashboard(
            self.dashboard_path,
            latest_frame=latest,
            state=state,
            machine_state=self._machine,
            events=self._events,
        )
        # One pre-focus and one accepted frame for every R/B capture, plus the
        # visual-only and final frames.  Focus-scan internals stay browsable in
        # frames/ but do not swamp the inspection sheet.
        selected: list[tuple[str, Path]] = []
        for path_text, metadata in self._frame_metadata.items():
            scene = metadata.get("scene", {})
            phase = str(scene.get("phase") or "")
            if phase in {"unfocused", "post_focus", "visual", "final"}:
                selected.append((f"{scene.get('capture_id')} {phase}", Path(path_text)))
        selected.sort(key=lambda item: int(self._frame_metadata[str(item[1])].get("frame_sequence", 0)))
        if selected:
            render_contact_sheet(
                self.contact_sheet_path,
                [item[1] for item in selected],
                labels=[item[0] for item in selected],
            )

    @property
    def events(self) -> list[dict[str, Any]]:
        return list(self._events)

    @property
    def machine_state(self) -> dict[str, Any]:
        return json.loads(json.dumps(self._machine))
