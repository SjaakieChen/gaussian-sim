"""5-step batch-scan peak-bracketing controller for manual-review autofocus.

Pure logic, no UI/camera/image dependency, so it's cheap to test exhaustively.

Supersedes the earlier single-step ``hill_climb.HillClimbController`` (still
present in this folder, now unused by ``cleanroom_autofocus.py``) with a
batch-scan design: instead of reversing/halving after every single move and
asking the operator to confirm each one, this controller moves
``BATCH_SIZE`` (5) steps in a row automatically, then looks at the resulting
five (position, score) points as a group before ever asking the operator
anything.

Algorithm, per batch ("go"):

1. A batch is 5 consecutive moves of ``direction * step_um`` each, starting
   from the batch's ``origin`` (a position *and* its already-known focus
   score -- the origin is always either the very first baseline reading or
   the last point measured before the current batch, so its score is free
   information, not an extra move).
2. After the batch, the 6-point series [origin, point0, ..., point4] is
   inspected via its 5 score-to-score differences ("gradients"):
   - If they rise then fall around exactly one interior point (an
     unambiguous single interior maximum -- "all the gradients agree that
     one point is the max"), the peak is bracketed: halve ``step_um`` and
     start the next batch from the point *before* the bracketed peak
     (which may be the origin itself, if the very first move already
     passed the peak), continuing in the same direction -- a finer rescan
     through the peak.
   - If they are still rising all the way to the last point, the true peak
     is further out in the current direction: start the next batch from
     the last point, same direction, same step size.
   - If they are already falling from the origin itself (i.e. every one of
     the 5 new points scored worse than the origin, and each other), the
     peak is behind the batch's starting position: reverse direction, same
     step size, restart from the origin.
   - Anything else (a noisy/ambiguous pattern with no single clean
     rise-then-fall switch) is treated as "not found" and falls back to
     continuing toward whichever point in the 6-point series scored
     highest.
3. Direction reversals never change ``step_um`` on their own -- only a
   confirmed interior peak halves the step, per the operator's explicit
   instruction. There is no travel or step-count cap; the operator ends
   the session from the review UI whenever they are satisfied (it shows
   after every batch, not every single move).

Why the origin's score matters: without it, a batch whose very first move
already overshoots the peak (guaranteed whenever ``step_um`` is larger than
the distance from the current position to the true peak -- the normal case
at the start of a session) looks identical to "the peak is somewhere behind
where we started, off past the origin" -- both show up as five
monotonically-decreasing scores. Treating them the same causes the scan to
reverse direction and rescan from the exact same origin with the exact same
step size forever, oscillating without ever narrowing in. Folding the
origin's already-known score into the 6-point analysis distinguishes "we
passed the peak already, on step one" (bracketed between origin and point
0 -- halve and refine) from "we were already past the peak before we even
started this batch" (true reversal).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

BATCH_SIZE = 5


@dataclass(frozen=True)
class BatchPoint:
    """One (position, score) reading -- a batch step, or the batch's origin."""

    z_um: float
    score: float


@dataclass(frozen=True)
class BatchAnalysis:
    """Result of inspecting one completed batch's ``BATCH_SIZE`` points."""

    peak_found: bool
    peak_index: int | None  # index (0..BATCH_SIZE-1) into the batch, only if peak_found
    peak_z_um: float | None
    peak_score: float | None
    direction_hint: int  # which way we now scan / believe the true peak lies
    next_origin: BatchPoint
    next_step_um: float
    next_direction: int


def analyze_batch(
    points: list[BatchPoint], *, direction: int, step_um: float, origin: BatchPoint
) -> BatchAnalysis:
    """Inspect one completed batch's points (plus the known origin) and decide
    the next batch's parameters."""

    if len(points) != BATCH_SIZE:
        raise ValueError(f"expected exactly {BATCH_SIZE} points, got {len(points)}")

    series = [origin, *points]  # 6 points: origin, then the 5 batch points
    scores = [point.score for point in series]
    diffs = [scores[i + 1] - scores[i] for i in range(len(scores) - 1)]  # 5 diffs

    # Look for exactly one rise-then-fall switch at an interior point of the
    # 6-point series (index 1..4): every gradient before it positive, every
    # gradient from it onward negative. series[k] for k>=1 is points[k-1].
    for k in range(1, len(series) - 1):
        rising = all(d > 0 for d in diffs[:k])
        falling = all(d < 0 for d in diffs[k:])
        if rising and falling:
            peak = series[k]
            before_peak = series[k - 1]
            return BatchAnalysis(
                peak_found=True,
                peak_index=k - 1,
                peak_z_um=peak.z_um,
                peak_score=peak.score,
                direction_hint=direction,
                next_origin=before_peak,
                next_step_um=step_um / 2.0,
                next_direction=direction,
            )

    if all(d > 0 for d in diffs):
        # Still climbing through the last point -- the peak is further out.
        return BatchAnalysis(
            peak_found=False,
            peak_index=None,
            peak_z_um=None,
            peak_score=None,
            direction_hint=direction,
            next_origin=points[-1],
            next_step_um=step_um,
            next_direction=direction,
        )

    if all(d < 0 for d in diffs):
        # Already falling from the origin itself -- the peak is behind the
        # batch's starting position; reverse and rescan from there.
        return BatchAnalysis(
            peak_found=False,
            peak_index=None,
            peak_z_um=None,
            peak_score=None,
            direction_hint=-direction,
            next_origin=origin,
            next_step_um=step_um,
            next_direction=-direction,
        )

    # Ambiguous/noisy pattern (no single clean rise-then-fall switch): fall
    # back to whichever point in the 6-point series scored highest.
    best_index = max(range(len(series)), key=lambda i: scores[i])
    if best_index == 0:
        # The origin is still the best point seen -- reverse and rescan from it.
        return BatchAnalysis(
            peak_found=False, peak_index=None, peak_z_um=None, peak_score=None,
            direction_hint=-direction, next_origin=origin,
            next_step_um=step_um, next_direction=-direction,
        )
    if best_index == len(series) - 1:
        # The last point is still the best -- keep scanning that way.
        return BatchAnalysis(
            peak_found=False, peak_index=None, peak_z_um=None, peak_score=None,
            direction_hint=direction, next_origin=points[-1],
            next_step_um=step_um, next_direction=direction,
        )
    # Some interior point scored best without a clean bracket either side --
    # rescan (at the same step size, since this is not a confirmed bracket)
    # starting just before it, continuing the same direction.
    before_best = series[best_index - 1]
    return BatchAnalysis(
        peak_found=False, peak_index=None, peak_z_um=None, peak_score=None,
        direction_hint=direction, next_origin=before_best,
        next_step_um=step_um, next_direction=direction,
    )


Mover = Callable[[float], tuple[float, float]]
"""``mover(delta_um) -> (new_z_um, new_score)`` -- actually perform one move,
retake the image, and score it. Not used by this module directly (the
guarded xseq performs the move itself, see ``cleanroom_autofocus.py``); kept
as a documented type for callers that want to drive the controller
in-process (e.g. tests)."""


class PeakScanController:
    """Runs ``BATCH_SIZE``-move batches, bracketing the focus peak across batches."""

    def __init__(self, *, initial_step_um: float = 500.0, initial_direction: int = 1) -> None:
        if initial_direction not in (1, -1):
            raise ValueError("initial_direction must be 1 or -1")
        if initial_step_um <= 0:
            raise ValueError("initial_step_um must be positive")
        self.step_um = float(initial_step_um)
        self.direction = initial_direction
        self.origin: BatchPoint | None = None
        self.batch: list[BatchPoint] = []
        self.history: list[BatchPoint] = []
        self.last_analysis: BatchAnalysis | None = None

    @property
    def started(self) -> bool:
        return self.origin is not None

    @property
    def batch_index(self) -> int:
        """How many points have been recorded in the current, in-progress batch."""
        return len(self.batch)

    @property
    def best_point(self) -> BatchPoint | None:
        candidates = self.history + ([self.origin] if self.origin is not None else [])
        if not candidates:
            return None
        return max(candidates, key=lambda point: point.score)

    def start(self, *, z_um: float, score: float) -> None:
        if self.started:
            raise RuntimeError("start() can only be called once")
        self.origin = BatchPoint(z_um=z_um, score=score)

    def next_target_um(self) -> float:
        """The absolute target the *next* recorded step will move to."""
        if not self.started:
            raise RuntimeError("call start() before next_target_um()")
        current = self.batch[-1].z_um if self.batch else self.origin.z_um
        return current + self.direction * self.step_um

    def record_step(self, *, z_um: float, score: float) -> bool:
        """Record one measured point. Returns True once the batch has BATCH_SIZE points."""
        if not self.started:
            raise RuntimeError("call start() before record_step()")
        if len(self.batch) >= BATCH_SIZE:
            raise RuntimeError("batch is already full; call finish_batch() first")
        point = BatchPoint(z_um=z_um, score=score)
        self.batch.append(point)
        self.history.append(point)
        return len(self.batch) >= BATCH_SIZE

    def finish_batch(self) -> BatchAnalysis:
        """Analyze the completed batch and roll state forward for the next one."""
        if len(self.batch) != BATCH_SIZE:
            raise RuntimeError(f"batch is not complete ({len(self.batch)}/{BATCH_SIZE} points)")
        analysis = analyze_batch(
            self.batch, direction=self.direction, step_um=self.step_um, origin=self.origin
        )
        self.last_analysis = analysis
        self.direction = analysis.next_direction
        self.step_um = analysis.next_step_um
        self.origin = analysis.next_origin
        self.batch = []
        return analysis
