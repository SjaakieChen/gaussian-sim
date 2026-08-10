"""Step-size-halving hill-climb controller for manual-confirm autofocus.

Pure logic, no UI/camera/image dependency, so it's cheap to test exhaustively.

Algorithm (operator confirms every move -- this never moves the machine on
its own beyond the single step just requested):

1. Record a baseline focus score at the starting position (no move yet).
2. Each ``step()`` moves by ``direction * step_um`` (starting at
   ``initial_step_um``, default 100 um), rescoring the new position.
3. If the new score is better than the previous one, keep going the same
   direction at the same step size next time.
4. If the new score is NOT better (equal or worse), the peak was just
   crossed: reverse direction and halve the step size for the next call.

This is a classic bracketing hill-climb -- reversing-and-halving on every
overshoot walks the step size down geometrically and converges on the
sharpest position without ever needing to know the "true" focus in advance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class FocusStep:
    """One recorded reading: either the baseline (index 0) or a move+score."""

    index: int
    direction: int
    step_size_um: float
    delta_um: float
    z_um: float
    score: float
    improved: bool | None  # None only for the baseline reading
    reversed_after: bool


Mover = Callable[[float], tuple[float, float]]
"""``mover(delta_um) -> (new_z_um, new_score)`` -- actually perform the move,
retake the image, and score it. Injected so ``HillClimbController`` never
touches hardware or images directly."""


class HillClimbController:
    def __init__(self, *, initial_step_um: float = 100.0, initial_direction: int = 1) -> None:
        if initial_direction not in (1, -1):
            raise ValueError("initial_direction must be 1 or -1")
        if initial_step_um <= 0:
            raise ValueError("initial_step_um must be positive")
        self.step_um = float(initial_step_um)
        self.direction = initial_direction
        self.history: list[FocusStep] = []
        self._last_score: float | None = None

    @property
    def started(self) -> bool:
        return self._last_score is not None

    @property
    def best_step(self) -> FocusStep | None:
        if not self.history:
            return None
        return max(self.history, key=lambda s: s.score)

    def next_delta_um(self) -> float:
        """The delta the *next* ``step()`` call will move by, for UI preview."""
        return self.direction * self.step_um

    def record_baseline(self, score: float, *, z_um: float = 0.0) -> FocusStep:
        """Record the focus score at the starting position, before any move."""
        if self.history:
            raise RuntimeError("record_baseline() can only be called once, before any step()")
        step = FocusStep(
            index=0,
            direction=self.direction,
            step_size_um=0.0,
            delta_um=0.0,
            z_um=z_um,
            score=score,
            improved=None,
            reversed_after=False,
        )
        self.history.append(step)
        self._last_score = score
        return step

    def step(self, mover: Mover) -> FocusStep:
        """Move by ``next_delta_um()``, score the result, and update state.

        ``mover`` is called with the signed delta in um and must return
        ``(new_z_um, new_score)`` -- new_z_um can be an absolute or
        relative-to-start position, whichever the caller finds convenient;
        it is only carried through to the returned/recorded ``FocusStep``.
        """
        if self._last_score is None:
            raise RuntimeError("call record_baseline() before the first step()")

        used_direction = self.direction
        used_step_um = self.step_um
        delta_um = used_direction * used_step_um

        new_z_um, score = mover(delta_um)

        improved = score > self._last_score
        reversed_after = not improved
        if reversed_after:
            self.direction = -used_direction
            self.step_um = used_step_um / 2.0

        step = FocusStep(
            index=len(self.history),
            direction=used_direction,
            step_size_um=used_step_um,
            delta_um=delta_um,
            z_um=new_z_um,
            score=score,
            improved=improved,
            reversed_after=reversed_after,
        )
        self.history.append(step)
        self._last_score = score
        return step
