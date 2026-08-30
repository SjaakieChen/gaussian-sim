"""Coordinate-role checks for the Alignment Lab machine-facing display."""

from __future__ import annotations

from machine_coordinates import (
    INTERNAL_TO_MACHINE_AXIS,
    internal_offsets_to_machine,
    internal_pose_to_machine,
    machine_pose_to_internal,
)


def test_alignment_lab_axis_roles_match_cleanroom_machine_names() -> None:
    assert INTERNAL_TO_MACHINE_AXIS == {"z": "X", "x": "Z", "y": "Y"}


def test_lens_pose_round_trip_uses_machine_xyz_order() -> None:
    internal_pose = (30.0, 20.0, 10.0)
    machine_pose = internal_pose_to_machine(internal_pose)
    assert machine_pose == (10.0, 20.0, 30.0)
    assert machine_pose_to_internal(machine_pose) == internal_pose


def test_named_internal_offsets_expose_machine_axis_roles_without_sign_change() -> None:
    machine = internal_offsets_to_machine(
        propagation_z=10.0,
        transverse_x=30.0,
        transverse_y=20.0,
    )
    assert (machine.x, machine.y, machine.z) == (10.0, 20.0, 30.0)
