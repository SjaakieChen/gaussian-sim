"""Pure five-position autofocus scan-window logic.

Every decision is made from one complete five-sample window.  The module has
no camera, UI, YASE, or file dependency, which keeps the motion policy cheap to
test independently from the machine bridge.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


WINDOW_SIZE = 5
BATCH_SIZE = WINDOW_SIZE  # compatibility name used by the YASE/Python bridge
MAX_STEP_UM = 500.0
MIN_REFINEMENT_STEP_UM = 25.0


@dataclass(frozen=True)
class BatchPoint:
    """One commanded Camera_Y position and its measured focus score."""

    z_um: float
    score: float

    @property
    def camera_y_um(self) -> float:
        return self.z_um


@dataclass(frozen=True)
class BatchAnalysis:
    """Decision made after exactly five valid move/captures."""

    peak_state: str
    peak_found: bool
    peak_index: int | None
    peak_z_um: float | None
    peak_score: float | None
    direction_hint: int
    next_center_um: float
    next_step_um: float
    next_mode: str
    next_direction: int
    next_anchor_um: float
    last_peak_um: float | None
    uncertain_reason: str | None = None
    diagnostic: str | None = None


def centered_targets(center_um: float, step_um: float) -> tuple[float, ...]:
    center = _finite(center_um, "center_um")
    step = _positive_step(step_um)
    half_window = WINDOW_SIZE // 2
    return tuple(center + offset * step for offset in range(-half_window, half_window + 1))


def directional_targets(anchor_um: float, step_um: float, direction: int) -> tuple[float, ...]:
    anchor = _finite(anchor_um, "anchor_um")
    step = _positive_step(step_um)
    sign = _direction(direction)
    return tuple(anchor + sign * index * step for index in range(WINDOW_SIZE))


def analyze_batch(
    points: list[BatchPoint],
    *,
    direction: int = 1,
    step_um: float,
    origin: BatchPoint | None = None,
    center_um: float | None = None,
    mode: str = "centered",
    last_peak_um: float | None = None,
) -> BatchAnalysis:
    """Analyze one complete centered or directional five-point window.

    ``origin`` remains accepted for older callers, but it is used only as the
    centered-window anchor.  Its score is never included in the decision.
    """

    if len(points) != WINDOW_SIZE:
        raise ValueError(f"expected exactly {WINDOW_SIZE} points, got {len(points)}")
    step = _positive_step(step_um)
    sign = _direction(direction)
    if mode not in {"centered", "directional"}:
        raise ValueError("mode must be centered or directional")
    if center_um is None:
        if origin is not None:
            center_um = origin.z_um
        elif mode == "centered":
            center_um = points[WINDOW_SIZE // 2].z_um
        else:
            center_um = points[0].z_um
    center = _finite(center_um, "center_um")

    positions = [_finite(point.z_um, f"points[{index}].z_um") for index, point in enumerate(points)]
    scores = [_finite(point.score, f"points[{index}].score") for index, point in enumerate(points)]
    if len({round(value, 9) for value in positions}) != WINDOW_SIZE:
        return _uncertain(
            center=center,
            step=step,
            direction=sign,
            mode=mode,
            last_peak_um=last_peak_um,
            reason="window contains duplicate Camera_Y positions",
        )

    maximum = max(scores)
    best_indices = [index for index, score in enumerate(scores) if score == maximum]
    if len(best_indices) != 1:
        return _uncertain(
            center=center,
            step=step,
            direction=sign,
            mode=mode,
            last_peak_um=last_peak_um,
            reason="focus scores have a tie or multiple maxima",
        )
    best_index = best_indices[0]
    best = points[best_index]

    interior_local_maxima = [
        index
        for index in range(1, WINDOW_SIZE - 1)
        if points[index].score > points[index - 1].score
        and points[index].score > points[index + 1].score
    ]
    if len(interior_local_maxima) > 1 or (
        best_index in {0, WINDOW_SIZE - 1} and interior_local_maxima
    ):
        # Keep the unique tallest measured peak as the next center. The caller
        # pauses here for the operator; Continue uses this already-halved next
        # window, while Stop leaves focus at the tallest measured sample.
        return _multiple_peaks(
            step=step,
            direction=sign,
            best_index=best_index,
            best=best,
        )

    if 0 < best_index < WINDOW_SIZE - 1:
        if not (best.score > points[best_index - 1].score and best.score > points[best_index + 1].score):
            return _uncertain(
                center=center,
                step=step,
                direction=sign,
                mode=mode,
                last_peak_um=last_peak_um,
                best_index=best_index,
                best=best,
                reason="unique best point is not a defensible local peak",
            )
        next_step = max(step / 2.0, MIN_REFINEMENT_STEP_UM)
        return BatchAnalysis(
            peak_state="interior",
            peak_found=True,
            peak_index=best_index,
            peak_z_um=best.z_um,
            peak_score=best.score,
            direction_hint=sign,
            next_center_um=best.z_um,
            next_step_um=next_step,
            next_mode="centered",
            next_direction=sign,
            next_anchor_um=best.z_um,
            last_peak_um=best.z_um,
        )

    if mode == "centered":
        outside_direction = -1 if best_index == 0 else 1
        next_step = min(step * 2.0, MAX_STEP_UM)
        # Continue from the measured outer edge. Starting again from the old
        # center needlessly re-scans the interior and makes a later reversal
        # ambiguous.
        anchor = best.z_um
        state = "negative outside" if outside_direction < 0 else "positive outside"
        return BatchAnalysis(
            peak_state=state,
            peak_found=False,
            peak_index=best_index,
            peak_z_um=best.z_um,
            peak_score=best.score,
            direction_hint=outside_direction,
            next_center_um=anchor,
            next_step_um=next_step,
            next_mode="directional",
            next_direction=outside_direction,
            next_anchor_um=anchor,
            last_peak_um=last_peak_um,
        )

    # Directional recovery: a far-edge maximum continues from that measured
    # endpoint at the current (already expanded and capped) spacing.  A best at
    # the starting edge is an immediate direction reversal. The outward scan
    # and preceding window share that measured point, so refine around it with
    # half spacing instead of expanding back across the previous window.
    if best_index == WINDOW_SIZE - 1:
        state = "positive outside" if sign > 0 else "negative outside"
        return BatchAnalysis(
            peak_state=state,
            peak_found=False,
            peak_index=best_index,
            peak_z_um=best.z_um,
            peak_score=best.score,
            direction_hint=sign,
            next_center_um=best.z_um,
            next_step_um=step,
            next_mode="directional",
            next_direction=sign,
            next_anchor_um=best.z_um,
            last_peak_um=last_peak_um,
        )

    reverse = -sign
    next_step = max(step / 2.0, MIN_REFINEMENT_STEP_UM)
    anchor = best.z_um
    return BatchAnalysis(
        peak_state="edge bracketed",
        peak_found=True,
        peak_index=best_index,
        peak_z_um=best.z_um,
        peak_score=best.score,
        direction_hint=reverse,
        next_center_um=anchor,
        next_step_um=next_step,
        next_mode="centered",
        next_direction=reverse,
        next_anchor_um=anchor,
        last_peak_um=best.z_um,
    )


class PeakScanController:
    """State machine for complete five-position focus windows."""

    def __init__(self, *, initial_step_um: float = 400.0, initial_direction: int = 1) -> None:
        self.step_um = _positive_step(initial_step_um)
        self.direction = _direction(initial_direction)
        self.center_um: float | None = None
        self.anchor_um: float | None = None
        self.mode = "centered"
        self.last_peak_um: float | None = None
        self.batch: list[BatchPoint] = []
        self.history: list[BatchPoint] = []
        self.completed_windows: list[dict[str, object]] = []
        self.last_analysis: BatchAnalysis | None = None

    @property
    def started(self) -> bool:
        return self.center_um is not None

    @property
    def batch_index(self) -> int:
        return len(self.batch)

    @property
    def window_index(self) -> int:
        return len(self.completed_windows)

    @property
    def best_point(self) -> BatchPoint | None:
        if self.last_analysis is not None and self.last_analysis.peak_z_um is not None:
            return BatchPoint(self.last_analysis.peak_z_um, float(self.last_analysis.peak_score))
        if not self.history:
            return None
        best_score = max(point.score for point in self.history)
        winners = [point for point in self.history if point.score == best_score]
        return winners[0] if len(winners) == 1 else None

    def start(self, *, z_um: float, score: float | None = None) -> None:
        if self.started:
            raise RuntimeError("start() can only be called once")
        self.center_um = _finite(z_um, "z_um")
        self.anchor_um = self.center_um
        if score is not None:
            _finite(score, "score")  # accepted for API compatibility, never sampled

    def targets_um(self) -> tuple[float, ...]:
        if not self.started or self.center_um is None or self.anchor_um is None:
            raise RuntimeError("call start() before targets_um()")
        if self.mode == "centered":
            return centered_targets(self.center_um, self.step_um)
        return directional_targets(self.anchor_um, self.step_um, self.direction)

    def next_target_um(self) -> float:
        if len(self.batch) >= WINDOW_SIZE:
            raise RuntimeError("window is already full; call finish_batch() first")
        return self.targets_um()[len(self.batch)]

    def record_step(self, *, z_um: float, score: float, position_tolerance_um: float = 1.0) -> bool:
        if not self.started:
            raise RuntimeError("call start() before record_step()")
        if len(self.batch) >= WINDOW_SIZE:
            raise RuntimeError("window is already full; call finish_batch() first")
        expected = self.next_target_um()
        observed = _finite(z_um, "z_um")
        tolerance = _finite(position_tolerance_um, "position_tolerance_um")
        if tolerance < 0.0:
            raise ValueError("position_tolerance_um must be non-negative")
        if abs(observed - expected) > tolerance:
            raise ValueError(f"sample position {observed:.6f} does not match expected target {expected:.6f}")
        point = BatchPoint(z_um=observed, score=_finite(score, "score"))
        self.batch.append(point)
        self.history.append(point)
        return len(self.batch) == WINDOW_SIZE

    def finish_batch(self) -> BatchAnalysis:
        if len(self.batch) != WINDOW_SIZE:
            raise RuntimeError(f"window is not complete ({len(self.batch)}/{WINDOW_SIZE} points)")
        assert self.center_um is not None
        analysis = analyze_batch(
            self.batch,
            direction=self.direction,
            step_um=self.step_um,
            center_um=self.center_um if self.mode == "centered" else self.anchor_um,
            mode=self.mode,
            last_peak_um=self.last_peak_um,
        )
        completed = {
            "window_index": self.window_index,
            "mode": self.mode,
            "center_um": self.center_um,
            "anchor_um": self.anchor_um,
            "step_um": self.step_um,
            "direction": self.direction,
            "targets_um": list(self.targets_um()),
            "points": [{"z_um": point.z_um, "score": point.score} for point in self.batch],
            "analysis": analysis,
        }
        self.completed_windows.append(completed)
        self.last_analysis = analysis
        self.center_um = analysis.next_center_um
        self.anchor_um = analysis.next_anchor_um
        self.step_um = analysis.next_step_um
        self.mode = analysis.next_mode
        self.direction = analysis.next_direction
        self.last_peak_um = analysis.last_peak_um
        self.batch = []
        return analysis


def _uncertain(
    *,
    center: float,
    step: float,
    direction: int,
    mode: str,
    last_peak_um: float | None,
    reason: str,
    best_index: int | None = None,
    best: BatchPoint | None = None,
) -> BatchAnalysis:
    # A unique highest valid measurement remains the safest place to leave the
    # focus axis even when its surrounding pattern is too noisy to authorize a
    # next scan. Ties/duplicate positions deliberately provide no automatic
    # choice, so those callers leave ``best`` unset and the camera is not moved.
    return BatchAnalysis(
        peak_state="uncertain",
        peak_found=False,
        peak_index=best_index,
        peak_z_um=best.z_um if best is not None else None,
        peak_score=best.score if best is not None else None,
        direction_hint=direction,
        next_center_um=center,
        next_step_um=step,
        next_mode=mode,
        next_direction=direction,
        next_anchor_um=center,
        last_peak_um=last_peak_um,
        uncertain_reason=reason,
        diagnostic=reason,
    )


def _multiple_peaks(
    *,
    step: float,
    direction: int,
    best_index: int,
    best: BatchPoint,
) -> BatchAnalysis:
    return BatchAnalysis(
        peak_state="multiple peaks",
        peak_found=True,
        peak_index=best_index,
        peak_z_um=best.z_um,
        peak_score=best.score,
        direction_hint=direction,
        next_center_um=best.z_um,
        next_step_um=max(step / 2.0, MIN_REFINEMENT_STEP_UM),
        next_mode="centered",
        next_direction=direction,
        next_anchor_um=best.z_um,
        last_peak_um=best.z_um,
        diagnostic="multiple_local_peaks",
    )


def _finite(value: float, name: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _positive_step(value: float) -> float:
    result = _finite(value, "step_um")
    if result <= 0.0:
        raise ValueError("step_um must be positive")
    if result > MAX_STEP_UM:
        raise ValueError(f"step_um must not exceed {MAX_STEP_UM:g} um")
    return result


def _direction(value: int) -> int:
    result = int(value)
    if result not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    return result
