"""Daily pickup calibration arithmetic; programs own reads and publication."""
from __future__ import annotations

from cleanroom.domain.contracts import axis_value

def daily_calibration_offset(stored_positions, live_positions, tower, axes):
    """Measured live minus stored pickup coordinate, for the specified tower."""
    return {axis: axis_value(live_positions, tower, axis) - axis_value(stored_positions, tower, axis)
            for axis in axes}
