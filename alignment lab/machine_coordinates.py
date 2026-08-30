"""Machine-facing coordinate names for the Alignment Lab.

The optical calculations retain their conventional notation internally:

* internal ``z`` is propagation distance,
* internal ``x`` is the first transverse plane,
* internal ``y`` is the second transverse plane.

The cleanroom machine presents those same roles as:

* Machine X: optical/propagation axis,
* Machine Z: horizontal transverse axis,
* Machine Y: vertical transverse axis.

This module changes names and tuple ordering only.  It deliberately adds no
absolute stage origin, tower-specific offset, or sign inversion.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypeAlias


InternalLensPose: TypeAlias = tuple[float, float, float]
MachineLensPose: TypeAlias = tuple[float, float, float]

INTERNAL_TO_MACHINE_AXIS = {
    "z": "X",
    "x": "Z",
    "y": "Y",
}
MACHINE_TO_INTERNAL_AXIS = {
    machine_axis: internal_axis
    for internal_axis, machine_axis in INTERNAL_TO_MACHINE_AXIS.items()
}


@dataclass(frozen=True)
class MachineCoordinates:
    """A point in Machine X/Y/Z ordering, in the caller's chosen units."""

    x: float
    y: float
    z: float


def internal_pose_to_machine(pose: InternalLensPose) -> MachineLensPose:
    """Convert internal ``(transverse_x, transverse_y, propagation_z)`` to X/Y/Z."""

    transverse_x, transverse_y, propagation_z = pose
    return (propagation_z, transverse_y, transverse_x)


def machine_pose_to_internal(pose: MachineLensPose) -> InternalLensPose:
    """Convert Machine ``(X, Y, Z)`` to the internal lens-pose tuple."""

    machine_x, machine_y, machine_z = pose
    return (machine_z, machine_y, machine_x)


def internal_offsets_to_machine(
    *,
    propagation_z: float,
    transverse_x: float,
    transverse_y: float,
) -> MachineCoordinates:
    """Return the machine-axis view of explicit internal coordinates."""

    return MachineCoordinates(
        x=propagation_z,
        y=transverse_y,
        z=transverse_x,
    )
