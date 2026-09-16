"""Typed authoring helpers for the shared YASE kernel's axis operations.

Positions/speeds are native TestMaster values. Linear axes use um and um/s;
rotary/cursor scale is intentionally not converted to degrees or radians.
"""
from __future__ import annotations

from standard_cleanroom_kernel_config import KERNEL_NUMERIC_VALUES
from standard_cleanroom_protocol import ProtocolError, SemanticCommand, normalize_command


def move_axis(stage: str, target: float, *, mode: str = 'absolute',
              start: float | None = None, velocity: float | None = None,
              velocity_preset: str | None = None, wait_timeout_ms: int = 0) -> SemanticCommand:
    """Build a validated move; require one explicit speed or named kernel preset.

For a relative move, target is the delta and start must be a fresh absolute
readback. The host persists the endpoint for recovery without repeating a delta.
"""
    if (velocity is None) == (velocity_preset is None):
        raise ProtocolError('choose exactly one velocity or velocity_preset')
    if velocity_preset is not None:
        if velocity_preset not in KERNEL_NUMERIC_VALUES:
            raise ProtocolError(f'unknown kernel velocity preset {velocity_preset!r}')
        velocity = KERNEL_NUMERIC_VALUES[velocity_preset]
    payload = {'stage': stage, 'target_um': target, 'mode': mode,
               'velocity_um_s': velocity, 'wait_timeout_ms': wait_timeout_ms}
    if start is not None:
        payload['start_position_um'] = start
    return normalize_command({'kind': 'move_stage', 'payload': payload})


def query_axis(stage: str, *, mode: str = 'absolute') -> SemanticCommand:
    """Read the absolute position or the separate native user-offset value."""
    profiles = {'absolute': 'single_stage', 'user_offset': 'single_stage_offset'}
    if mode not in profiles:
        raise ProtocolError('query mode must be absolute or user_offset')
    return normalize_command({'kind': 'snapshot_pose', 'payload': {'profile': profiles[mode], 'stage': stage}})


def check_axis_fiducialed(stage: str) -> SemanticCommand:
    """Read one axis's fiducial flag; this never initiates homing."""
    return normalize_command({'kind': 'snapshot_pose', 'payload': {'profile': 'axis_fiducial_status', 'stage': stage}})
