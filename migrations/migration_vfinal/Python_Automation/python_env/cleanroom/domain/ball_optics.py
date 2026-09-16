"""Ball-lens back focal length shared by run setup and geometry, in air."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Any

from cleanroom.configuration import (
    BALL_DIAMETER_KEY,
    BALL_REFRACTIVE_INDEX_KEY,
    DEFAULT_BALL_REFRACTIVE_INDEX,
    FOCAL_LENGTH_BALL_LENS_KEY,
)
from cleanroom.domain.contracts import positive_float


def ball_lens_focal_length_um(
    diameter_um: Any,
    refractive_index: Any = DEFAULT_BALL_REFRACTIVE_INDEX,
) -> int:
    """Return D(2-n)/(4(n-1)), rounded half up to whole micrometres.

    This is the focus distance from the ball surface, not its centre. The
    ball is surrounded by air; the refractive index is supplied for the
    wavelength in use. Decimal arithmetic keeps exact half-micrometre ties
    independent of binary floating-point rounding.
    """

    for value, label in ((diameter_um, BALL_DIAMETER_KEY),
                         (refractive_index, BALL_REFRACTIVE_INDEX_KEY)):
        if isinstance(value, bool):
            raise ValueError(f"{label} must be a positive number, not a boolean")
    diameter = positive_float(diameter_um, BALL_DIAMETER_KEY)
    index = positive_float(refractive_index, BALL_REFRACTIVE_INDEX_KEY)
    if index == 1.0:
        raise ValueError("ball_refractive_index of 1 makes the focal length undefined")
    with localcontext() as context:
        context.prec = 60
        d, n = Decimal(str(diameter)), Decimal(str(index))
        focal = d * (2 - n) / (4 * (n - 1))
        positive_float(focal, FOCAL_LENGTH_BALL_LENS_KEY)
        rounded = int(focal.to_integral_value(rounding=ROUND_HALF_UP))
    positive_float(rounded, FOCAL_LENGTH_BALL_LENS_KEY)
    return rounded
