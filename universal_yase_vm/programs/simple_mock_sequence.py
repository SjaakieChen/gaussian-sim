"""A small end-to-end universal-machine program.

The program contains no virtual-machine imports.  It therefore exercises the
same author-facing API that the fixed YASE kernel serves on the real backend.
All mock distances and settings come from the selected job JSON.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from universal_yase.protocol import Machine


def _required_number(program_input: dict[str, Any], name: str) -> float:
    if name not in program_input:
        raise ValueError(f"program_input.{name} is required")
    return float(program_input[name])


def run(machine: Machine, program_input: dict[str, Any]) -> None:
    """Move, acquire, focus, review, restore, and finish."""

    machine.require_capabilities(
        "read_stage",
        "move_stage",
        "read_analog",
        "write_analog",
        "wait",
        "grab",
        "review",
        "display",
        "done",
    )

    scan_stage = str(program_input["scan_stage"])
    focus_stage = str(program_input["focus_stage"])
    exposure_line = str(program_input["exposure_line"])
    camera = str(program_input["camera"])
    scan_delta_um = _required_number(program_input, "scan_delta_um")
    focus_delta_um = _required_number(program_input, "focus_delta_um")
    velocity_um_s = _required_number(program_input, "velocity_um_s")
    mock_exposure = _required_number(program_input, "mock_exposure")
    settle_ms = int(program_input["settle_ms"])
    output_dir = Path(str(program_input["image_output_dir"]))

    machine.publish(
        phase="setup",
        title="Simple mock sequence",
        detail="Read and remember the initial virtual-machine state",
    )
    initial_scan_um = machine.read_stage(scan_stage, key="initial-scan-position")
    initial_focus_um = machine.read_stage(focus_stage, key="initial-focus-position")
    initial_exposure = machine.read_analog(exposure_line, key="initial-exposure")
    machine.remember(
        "initial_state",
        {
            scan_stage: initial_scan_um,
            focus_stage: initial_focus_um,
            exposure_line: initial_exposure,
        },
    )

    machine.publish(
        phase="unfocused acquisition",
        title="Move to the mock inspection position",
        detail="The first image is deliberately offset from the focus plane",
    )
    machine.write_analog(exposure_line, mock_exposure, key="set-mock-exposure")
    moved_scan_um = machine.move_stage(
        scan_stage,
        scan_delta_um,
        velocity_um_s=velocity_um_s,
        mode="relative",
        key="move-to-inspection-position",
        intent="simple mock camera translation",
    )
    machine.wait(settle_ms, key="settle-before-unfocused-grab")

    focus_target_um = initial_focus_um + focus_delta_um
    unfocused_path = output_dir / "mock_rectangle_unfocused.bmp"
    unfocused = machine.grab(
        camera=camera,
        filename=str(unfocused_path),
        scene={
            "capture_id": "MOCK.1R",
            "view": "top coarse",
            "target_kind": "rectangle",
            "phase": "unfocused",
            "focus_target_y_um": focus_target_um,
        },
        key="grab-unfocused",
    )
    machine.review(
        image_path=str(unfocused["image_path"]),
        title="Mock rectangle before focus",
        target_kind="rectangle",
        capture_id="MOCK.1R",
        phase="prefocus",
        key="review-unfocused",
    )

    machine.publish(
        phase="focus",
        title="Move Camera Y to the mock focus point",
        detail="Acquire and review a fresh image after the focus move",
    )
    focused_y_um = machine.move_stage(
        focus_stage,
        focus_target_um,
        velocity_um_s=velocity_um_s,
        mode="absolute",
        key="focus-camera-y",
        intent="simple mock autofocus result",
    )
    machine.wait(settle_ms, key="settle-before-focused-grab")
    focused_path = output_dir / "mock_rectangle_focused.bmp"
    focused = machine.grab(
        camera=camera,
        filename=str(focused_path),
        scene={
            "capture_id": "MOCK.1R",
            "view": "top coarse",
            "target_kind": "rectangle",
            "phase": "post_focus",
            "focus_target_y_um": focus_target_um,
        },
        key="grab-focused",
    )
    accepted = machine.review(
        image_path=str(focused["image_path"]),
        title="Mock rectangle after focus",
        target_kind="rectangle",
        capture_id="MOCK.1R",
        phase="accepted",
        key="review-focused",
    )

    machine.remember(
        "mock_result",
        {
            "scan_position_um": moved_scan_um,
            "focused_camera_y_um": focused_y_um,
            "focus_score": focused["focus_score"],
            "accepted": accepted["accepted"],
            "geometry": accepted["geometry"],
        },
    )

    machine.publish(
        phase="restore",
        title="Restore the initial mock state",
        detail="Return both camera axes and exposure to their recorded values",
    )
    machine.move_stage(
        scan_stage,
        initial_scan_um,
        velocity_um_s=velocity_um_s,
        mode="absolute",
        key="restore-scan-position",
        intent="restore state after simple mock",
    )
    machine.move_stage(
        focus_stage,
        initial_focus_um,
        velocity_um_s=velocity_um_s,
        mode="absolute",
        key="restore-focus-position",
        intent="restore state after simple mock",
    )
    machine.write_analog(exposure_line, initial_exposure, key="restore-exposure")
    machine.display("Simple mock sequence completed", key="show-completion")
    machine.done(
        {
            "accepted": bool(accepted["accepted"]),
            "capture_id": "MOCK.1R",
            "focused_image": focused["image_path"],
            "restored_initial_state": True,
        }
    )
