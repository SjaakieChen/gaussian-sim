"""Small authoring example: ordinary sequential Python, no state machine."""

from __future__ import annotations

from typing import Any

from universal_yase.protocol import Machine


def run(machine: Machine, program_input: dict[str, Any]) -> None:
    machine.require_capabilities("read_stage", "move_stage", "display", "done")
    stage = str(program_input.get("stage") or "Camera_X")
    delta_um = float(program_input.get("delta_um", 10.0))
    velocity_um_s = float(program_input.get("velocity_um_s", 1000.0))
    machine.publish(phase="example", title="Minimal universal workflow")
    before = machine.read_stage(stage, key="read-before")
    after = machine.move_stage(
        stage,
        delta_um,
        velocity_um_s=velocity_um_s,
        mode="relative",
        key="one-move",
        intent="minimal API example",
    )
    machine.display(f"{stage}: {before:.3f} -> {after:.3f} um", key="show-result")
    machine.done({"stage": stage, "before_um": before, "after_um": after})
