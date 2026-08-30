"""Benchmark step-halving and stopping policies on the Alignment Lab power hill.

This is an offline analysis tool.  It evaluates the repository's default
two-ball-lens model through ``simulate_source_to_taper`` and never talks to
YASE, TMPython, or cleanroom hardware.

Run from the repository root with::

    .venv\Scripts\python.exe "alignment lab\optimization_analysis\benchmark_power_hill.py"

The generated report, figures, CSV, and JSON are written beside this file in a
dated output directory.
"""

from __future__ import annotations

import copy
import csv
import html
import itertools
import json
import math
import random
import statistics
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


HERE = Path(__file__).resolve().parent
ALIGNMENT_LAB_ROOT = HERE.parent
REPOSITORY_ROOT = ALIGNMENT_LAB_ROOT.parent
CLEANROOM_PYTHON_ENV = REPOSITORY_ROOT / "cleanroom code" / "python_env"
if str(ALIGNMENT_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(ALIGNMENT_LAB_ROOT))
if str(CLEANROOM_PYTHON_ENV) not in sys.path:
    sys.path.insert(0, str(CLEANROOM_PYTHON_ENV))

import cleanroom_optical_strategies as shared_strategies  # noqa: E402
from interactive_setup import simulate_source_to_taper  # noqa: E402
from machine_coordinates import INTERNAL_TO_MACHINE_AXIS  # noqa: E402
from setup_demo import BALL_LENSES, SOURCE, TAPER_DETECTOR  # noqa: E402


REPORT_DATE = "2026-08-30"
OUTPUT_DIR = HERE / f"report_{REPORT_DATE}"
FRAMES_PER_SAMPLE = shared_strategies.FRAMES_PER_SAMPLE
INITIAL_STEP_UM = shared_strategies.STEP_SCHEDULE_UM[0]
MINIMUM_STEP_UM = shared_strategies.STEP_SCHEDULE_UM[-1]
TARGET_POWER_FRACTION = 0.99
MAX_SAMPLES = shared_strategies.MAX_SAMPLES
MONTE_CARLO_TRIALS = 8

AXIS_LABELS = ("Z1", "Y1", "Z2", "Y2")
SCENARIO_LABELS = {
    "near_peak": "Near peak",
    "steep_shoulder": "Steep shoulder",
    "low_signal": "Low-signal shoulder",
    "flat_ridge": "Far along flat ridge",
    "one_ball_error": "One-ball error",
}
CONDITIONS = {
    "ideal": {"noise_fraction": 0.0, "drift_per_100_frames": 0.0},
    "noise_0p1": {"noise_fraction": 0.001, "drift_per_100_frames": 0.0},
    "noise_0p5_drift": {
        "noise_fraction": 0.005,
        "drift_per_100_frames": 0.005,
    },
}
CONDITION_LABELS = {
    "ideal": "Ideal",
    "noise_0p1": "0.1% peak-power noise",
    "noise_0p5_drift": "0.5% noise + 0.5%/100-frame drift",
}
ALGORITHM_LABELS = {
    "full_grid_81": "Complete 81-cell grid",
    "pattern_eager": "Pattern: eager halve/stop",
    "pattern_confidence": "Pattern: confidence guarded",
    "hybrid_pattern_quadratic": "Hybrid pattern then quadratic",
    "spsa": "SPSA paired gradient",
    "quadratic_trust": "Quadratic trust region",
    "bayesian_trust": "Bayesian trust region",
}
ALGORITHM_ORDER = shared_strategies.ALGORITHM_ORDER
if tuple(ALGORITHM_LABELS) != ALGORITHM_ORDER:
    raise RuntimeError("benchmark labels drifted from the shared Cleanroom strategy registry")
ALGORITHM_COLORS = {
    "full_grid_81": "#4C78A8",
    "pattern_eager": "#F58518",
    "pattern_confidence": "#54A24B",
    "hybrid_pattern_quadratic": "#FF9DA6",
    "spsa": "#E45756",
    "quadratic_trust": "#72B7B2",
    "bayesian_trust": "#B279A2",
}


def _json_default(value: object) -> object:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.floating):
        return float(value)
    if isinstance(value, np.integer):
        return int(value)
    raise TypeError(f"cannot serialize {type(value)!r}")


class AlignmentLabPowerHill:
    """Fast exact evaluator for the default Alignment Lab taper objective."""

    def __init__(self) -> None:
        self.source = copy.deepcopy(SOURCE)
        self.balls = copy.deepcopy(BALL_LENSES)
        self.taper = copy.deepcopy(TAPER_DETECTOR)
        self.nominal_offsets = tuple(
            (float(ball.x_offset), float(ball.y_offset)) for ball in self.balls
        )
        self._power_cache: dict[tuple[float, ...], float] = {}
        self.peak_power_w = self._power_w(np.zeros(4, dtype=float))

    def _power_w(self, offset_um: np.ndarray) -> float:
        key = tuple(round(float(value), 9) for value in offset_um)
        if key in self._power_cache:
            return self._power_cache[key]
        for index, ball in enumerate(self.balls):
            nominal_x, nominal_y = self.nominal_offsets[index]
            ball.x_offset = nominal_x + float(offset_um[2 * index]) * 1e-6
            ball.y_offset = nominal_y + float(offset_um[2 * index + 1]) * 1e-6
        result = simulate_source_to_taper(self.source, self.balls, self.taper)
        power = float(result.received_power)
        self._power_cache[key] = power
        return power

    def fraction(self, offset_um: Sequence[float]) -> float:
        value = self._power_w(np.asarray(offset_um, dtype=float)) / self.peak_power_w
        return max(0.0, float(value))

    @property
    def peak_power_mw(self) -> float:
        return self.peak_power_w * 1e3


@dataclass
class Observation:
    x_um: np.ndarray
    true_fraction: float
    observed_fraction: float
    sample_mad: float
    sample_number: int
    frame_number: int
    step_um: float
    label: str


@dataclass
class StatePoint:
    frame_number: int
    true_fraction: float
    observed_fraction: float
    step_um: float
    x_um: np.ndarray
    event: str


@dataclass
class OptimizationResult:
    algorithm: str
    scenario: str
    condition: str
    trial: int
    start_um: np.ndarray
    final_um: np.ndarray
    initial_true_fraction: float
    final_true_fraction: float
    samples: int
    frames: int
    accepted_moves: int
    halvings: int
    stop_reason: str
    first_target_frame: int | None
    state_history: list[StatePoint] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.final_true_fraction >= TARGET_POWER_FRACTION

    @property
    def wasted_frames_after_target(self) -> int | None:
        if self.first_target_frame is None:
            return None
        return max(0, self.frames - self.first_target_frame)

    def record(self) -> dict[str, object]:
        return {
            "algorithm": self.algorithm,
            "algorithm_label": ALGORITHM_LABELS[self.algorithm],
            "scenario": self.scenario,
            "scenario_label": SCENARIO_LABELS[self.scenario],
            "condition": self.condition,
            "condition_label": CONDITION_LABELS[self.condition],
            "trial": self.trial,
            "start_um": self.start_um.tolist(),
            "final_um": self.final_um.tolist(),
            "initial_true_fraction": self.initial_true_fraction,
            "final_true_fraction": self.final_true_fraction,
            "success": self.success,
            "samples": self.samples,
            "frames": self.frames,
            "accepted_moves": self.accepted_moves,
            "halvings": self.halvings,
            "stop_reason": self.stop_reason,
            "first_target_frame": self.first_target_frame,
            "wasted_frames_after_target": self.wasted_frames_after_target,
        }


class NoisyOracle:
    """Alignment Lab objective with explicitly simulated camera noise and drift."""

    def __init__(
        self,
        hill: AlignmentLabPowerHill,
        *,
        seed: int,
        noise_fraction: float,
        drift_per_100_frames: float,
    ) -> None:
        self.hill = hill
        self.rng = random.Random(seed)
        self.noise_fraction = float(noise_fraction)
        self.drift_per_100_frames = float(drift_per_100_frames)
        self.samples = 0
        self.frames = 0
        self.observations: list[Observation] = []

    def sample(self, x_um: np.ndarray, *, step_um: float, label: str) -> Observation:
        true_fraction = self.hill.fraction(x_um)
        values: list[float] = []
        for _frame in range(FRAMES_PER_SAMPLE):
            self.frames += 1
            drift_gain = 1.0 + self.drift_per_100_frames * self.frames / 100.0
            noise = self.rng.uniform(-self.noise_fraction, self.noise_fraction)
            values.append(max(0.0, true_fraction * drift_gain + noise))
        self.samples += 1
        observed = float(np.median(values))
        mad = float(np.median(np.abs(np.asarray(values) - observed)))
        result = Observation(
            x_um=np.asarray(x_um, dtype=float).copy(),
            true_fraction=true_fraction,
            observed_fraction=observed,
            sample_mad=mad,
            sample_number=self.samples,
            frame_number=self.frames,
            step_um=float(step_um),
            label=label,
        )
        self.observations.append(result)
        return result


def next_step(step_um: float) -> float:
    if step_um <= MINIMUM_STEP_UM + 1e-12:
        return MINIMUM_STEP_UM
    return max(MINIMUM_STEP_UM, step_um / 2.0)


def estimated_threshold(
    observations: Sequence[Observation],
    center_before: Observation,
    center_after: Observation,
) -> float:
    mads = [item.sample_mad for item in observations if item.sample_mad > 0.0]
    sample_noise = 3.0 * float(np.median(mads)) if mads else 0.0
    center_drift = abs(center_after.observed_fraction - center_before.observed_fraction)
    return max(1e-6, sample_noise, center_drift)


def _state_point(
    oracle: NoisyOracle,
    x_um: np.ndarray,
    observed: float,
    step_um: float,
    event: str,
) -> StatePoint:
    return StatePoint(
        frame_number=oracle.frames,
        true_fraction=oracle.hill.fraction(x_um),
        observed_fraction=float(observed),
        step_um=float(step_um),
        x_um=x_um.copy(),
        event=event,
    )


def _finalize_result(
    *,
    algorithm: str,
    scenario: str,
    condition: str,
    trial: int,
    start_um: np.ndarray,
    x_um: np.ndarray,
    oracle: NoisyOracle,
    accepted_moves: int,
    halvings: int,
    stop_reason: str,
    state_history: list[StatePoint],
) -> OptimizationResult:
    final_true = oracle.hill.fraction(x_um)
    first_target = next(
        (
            point.frame_number
            for point in state_history
            if point.true_fraction >= TARGET_POWER_FRACTION
        ),
        None,
    )
    return OptimizationResult(
        algorithm=algorithm,
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um.copy(),
        final_um=x_um.copy(),
        initial_true_fraction=oracle.hill.fraction(start_um),
        final_true_fraction=final_true,
        samples=oracle.samples,
        frames=oracle.frames,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        first_target_frame=first_target,
        state_history=state_history,
    )


def _confirm_candidate(
    oracle: NoisyOracle,
    candidate: Observation,
    *,
    center_before: Observation,
    center_after: Observation,
    neighborhood: Sequence[Observation],
    step_um: float,
) -> tuple[bool, Observation, float, float]:
    confirmation = oracle.sample(candidate.x_um, step_um=step_um, label="candidate confirmation")
    baseline = 0.5 * (
        center_before.observed_fraction + center_after.observed_fraction
    )
    candidate_score = 0.5 * (
        candidate.observed_fraction + confirmation.observed_fraction
    )
    threshold = estimated_threshold(
        [*neighborhood, confirmation], center_before, center_after
    )
    return candidate_score > baseline + threshold, confirmation, candidate_score, threshold


def optimize_full_grid(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(
            frame_number=0,
            true_fraction=hill.fraction(x_um),
            observed_fraction=hill.fraction(x_um),
            step_um=step_um,
            x_um=x_um.copy(),
            event="start",
        )
    ]
    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="center before grid")
        probes: list[Observation] = []
        for signs in itertools.product((-1.0, 0.0, 1.0), repeat=4):
            if not any(signs):
                continue
            candidate_x = x_um + step_um * np.asarray(signs, dtype=float)
            probes.append(
                oracle.sample(candidate_x, step_um=step_um, label="81-cell grid probe")
            )
        after = oracle.sample(x_um, step_um=step_um, label="center after grid")
        baseline = 0.5 * (before.observed_fraction + after.observed_fraction)
        best = max(probes, key=lambda item: item.observed_fraction)
        threshold = estimated_threshold([before, *probes, after], before, after)
        accepted = False
        observed_state = baseline
        if best.observed_fraction > baseline + threshold:
            accepted, confirmation, candidate_score, _threshold = _confirm_candidate(
                oracle,
                best,
                center_before=before,
                center_after=after,
                neighborhood=[before, *probes, after],
                step_um=step_um,
            )
            observed_state = candidate_score
            if accepted:
                x_um = best.x_um.copy()
                accepted_moves += 1
                state_history.append(
                    _state_point(oracle, x_um, observed_state, step_um, "accepted grid winner")
                )
        if accepted:
            continue
        if step_um <= MINIMUM_STEP_UM + 1e-12:
            stop_reason = "no confirmed gain at minimum step"
            state_history.append(
                _state_point(oracle, x_um, observed_state, step_um, "stop")
            )
            break
        step_um = next_step(step_um)
        halvings += 1
        state_history.append(
            _state_point(oracle, x_um, observed_state, step_um, "halve")
        )
    return _finalize_result(
        algorithm="full_grid_81",
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


HADAMARD_DIRECTIONS = np.asarray(
    [
        [1.0, 1.0, 1.0, 1.0],
        [1.0, -1.0, 1.0, -1.0],
        [1.0, 1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0, 1.0],
    ]
)


def optimize_pattern(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    algorithm: str,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    if algorithm not in {"pattern_eager", "pattern_confidence"}:
        raise ValueError(algorithm)
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(0, hill.fraction(x_um), hill.fraction(x_um), step_um, x_um.copy(), "start")
    ]
    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="center before pattern")
        axes: dict[tuple[int, int], Observation] = {}
        probes: list[Observation] = []
        for axis_index in range(4):
            for sign in (-1, 1):
                delta = np.zeros(4, dtype=float)
                delta[axis_index] = sign * step_um
                obs = oracle.sample(x_um + delta, step_um=step_um, label="axial probe")
                axes[(axis_index, sign)] = obs
                probes.append(obs)

        gradient = np.asarray(
            [
                (
                    axes[(axis_index, 1)].observed_fraction
                    - axes[(axis_index, -1)].observed_fraction
                )
                / (2.0 * step_um)
                for axis_index in range(4)
            ]
        )
        if np.max(np.abs(gradient)) > 1e-15:
            proposed_delta = step_um * gradient / np.max(np.abs(gradient))
            probes.append(
                oracle.sample(
                    x_um + proposed_delta,
                    step_um=step_um,
                    label="combined gradient candidate",
                )
            )

        provisional_after = oracle.sample(
            x_um, step_um=step_um, label="center after axial block"
        )
        provisional_baseline = 0.5 * (
            before.observed_fraction + provisional_after.observed_fraction
        )
        provisional_threshold = estimated_threshold(
            [before, *probes, provisional_after], before, provisional_after
        )
        best = max(probes, key=lambda item: item.observed_fraction)

        if best.observed_fraction <= provisional_baseline + provisional_threshold:
            for direction in HADAMARD_DIRECTIONS:
                for sign in (-1.0, 1.0):
                    probes.append(
                        oracle.sample(
                            x_um + sign * step_um * direction,
                            step_um=step_um,
                            label="balanced diagonal fallback",
                        )
                    )
            best = max(probes, key=lambda item: item.observed_fraction)

        after = oracle.sample(x_um, step_um=step_um, label="center after pattern")
        baseline = 0.5 * (before.observed_fraction + after.observed_fraction)
        threshold = estimated_threshold([before, *probes, after], before, after)
        accepted = False
        observed_state = baseline
        if best.observed_fraction > baseline:
            accepted, _confirmation, candidate_score, threshold = _confirm_candidate(
                oracle,
                best,
                center_before=before,
                center_after=after,
                neighborhood=[before, *probes, after],
                step_um=step_um,
            )
            observed_state = candidate_score

            if (
                not accepted
                and algorithm == "pattern_confidence"
                and best.observed_fraction > baseline - threshold
            ):
                repeat_center = oracle.sample(
                    x_um, step_um=step_um, label="borderline center repeat"
                )
                repeat_candidate = oracle.sample(
                    best.x_um, step_um=step_um, label="borderline candidate repeat"
                )
                refined_baseline = statistics.mean(
                    [
                        before.observed_fraction,
                        after.observed_fraction,
                        repeat_center.observed_fraction,
                    ]
                )
                refined_candidate = statistics.mean(
                    [
                        best.observed_fraction,
                        repeat_candidate.observed_fraction,
                    ]
                )
                refined_threshold = estimated_threshold(
                    [before, *probes, after, repeat_center, repeat_candidate],
                    before,
                    repeat_center,
                )
                accepted = refined_candidate > refined_baseline + refined_threshold
                observed_state = refined_candidate

        if accepted:
            x_um = best.x_um.copy()
            accepted_moves += 1
            state_history.append(
                _state_point(oracle, x_um, observed_state, step_um, "accepted pattern move")
            )
            continue

        if step_um <= MINIMUM_STEP_UM + 1e-12:
            if algorithm == "pattern_confidence":
                guard_center = oracle.sample(
                    x_um,
                    step_um=step_um,
                    label="minimum-step guard center",
                )
                guard_candidate = oracle.sample(
                    best.x_um,
                    step_um=step_um,
                    label="minimum-step guard candidate",
                )
                guard_threshold = estimated_threshold(
                    [after, best, guard_center, guard_candidate],
                    after,
                    guard_center,
                )
                guard_baseline = 0.5 * (
                    after.observed_fraction + guard_center.observed_fraction
                )
                guard_score = 0.5 * (
                    best.observed_fraction + guard_candidate.observed_fraction
                )
                if guard_score > guard_baseline + guard_threshold:
                    x_um = best.x_um.copy()
                    accepted_moves += 1
                    state_history.append(
                        _state_point(
                            oracle,
                            x_um,
                            guard_score,
                            step_um,
                            "accepted minimum-step guard move",
                        )
                    )
                    continue
                observed_state = guard_baseline
                stop_reason = "failed full pass plus candidate/center guard at minimum step"
            else:
                stop_reason = "one failed minimum-step pass"
            state_history.append(_state_point(oracle, x_um, observed_state, step_um, "stop"))
            break
        step_um = next_step(step_um)
        halvings += 1
        state_history.append(_state_point(oracle, x_um, observed_state, step_um, "halve"))

    return _finalize_result(
        algorithm=algorithm,
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def optimize_spsa(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    rng = np.random.default_rng(seed + 1771)
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    minimum_failures = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(0, hill.fraction(x_um), hill.fraction(x_um), step_um, x_um.copy(), "start")
    ]
    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="center before SPSA")
        probes: list[Observation] = []
        gradient = np.zeros(4, dtype=float)
        for _pair in range(3):
            direction = rng.choice((-1.0, 1.0), size=4)
            plus = oracle.sample(
                x_um + step_um * direction, step_um=step_um, label="SPSA plus"
            )
            minus = oracle.sample(
                x_um - step_um * direction, step_um=step_um, label="SPSA minus"
            )
            probes.extend((plus, minus))
            gradient += (
                (plus.observed_fraction - minus.observed_fraction)
                / (2.0 * step_um)
            ) * direction
        gradient /= 3.0
        if np.max(np.abs(gradient)) > 1e-15:
            delta = step_um * gradient / np.max(np.abs(gradient))
        else:
            delta = np.zeros(4, dtype=float)
        candidate = oracle.sample(
            x_um + delta, step_um=step_um, label="SPSA gradient candidate"
        )
        probes.append(candidate)
        after = oracle.sample(x_um, step_um=step_um, label="center after SPSA")
        accepted, _confirmation, candidate_score, _threshold = _confirm_candidate(
            oracle,
            candidate,
            center_before=before,
            center_after=after,
            neighborhood=[before, *probes, after],
            step_um=step_um,
        )
        baseline = 0.5 * (before.observed_fraction + after.observed_fraction)
        if accepted:
            x_um = candidate.x_um.copy()
            accepted_moves += 1
            minimum_failures = 0
            state_history.append(
                _state_point(oracle, x_um, candidate_score, step_um, "accepted SPSA move")
            )
            continue
        if step_um <= MINIMUM_STEP_UM + 1e-12:
            minimum_failures += 1
            if minimum_failures >= 2:
                stop_reason = "two failed SPSA updates at minimum step"
                state_history.append(
                    _state_point(oracle, x_um, baseline, step_um, "stop")
                )
                break
            state_history.append(
                _state_point(oracle, x_um, baseline, step_um, "repeat minimum step")
            )
            continue
        step_um = next_step(step_um)
        halvings += 1
        state_history.append(_state_point(oracle, x_um, baseline, step_um, "halve"))

    return _finalize_result(
        algorithm="spsa",
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def quadratic_features(points: np.ndarray) -> np.ndarray:
    rows: list[list[float]] = []
    for point in np.atleast_2d(points):
        row = [1.0]
        row.extend(float(value) for value in point)
        row.extend(float(value * value) for value in point)
        row.extend(
            float(point[first] * point[second])
            for first in range(4)
            for second in range(first + 1, 4)
        )
        rows.append(row)
    return np.asarray(rows, dtype=float)


def quadratic_proposal(
    normalized_offsets: Sequence[np.ndarray],
    observations: Sequence[Observation],
    rng: np.random.Generator,
) -> np.ndarray:
    fit_offsets = np.asarray(normalized_offsets, dtype=float)
    fit_values = np.asarray(
        [item.observed_fraction for item in observations], dtype=float
    )
    log_values = np.log(np.clip(fit_values, 1e-8, None))
    features = quadratic_features(fit_offsets)
    ridge = 1e-7 * np.eye(features.shape[1])
    coefficients = np.linalg.solve(
        features.T @ features + ridge, features.T @ log_values
    )
    candidate_pool = np.vstack(
        [
            np.zeros((1, 4)),
            fit_offsets,
            rng.uniform(-1.0, 1.0, size=(2500, 4)),
        ]
    )
    prediction = quadratic_features(candidate_pool) @ coefficients
    return candidate_pool[int(np.argmax(prediction))]


def optimize_hybrid_pattern_quadratic(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    """Use cheap axial evidence first and buy a quadratic design only on doubt."""

    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    rng = np.random.default_rng(seed + 2399)
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(0, hill.fraction(x_um), hill.fraction(x_um), step_um, x_um.copy(), "start")
    ]

    axial_design: list[np.ndarray] = []
    for axis_index in range(4):
        for sign in (-1.0, 1.0):
            point = np.zeros(4, dtype=float)
            point[axis_index] = sign
            axial_design.append(point)
    corner_design = [
        np.asarray(signs, dtype=float)
        for signs in itertools.product((-1.0, 1.0), repeat=4)
    ]

    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="hybrid center before")
        axial_observations = [
            oracle.sample(
                x_um + step_um * offset,
                step_um=step_um,
                label="hybrid axial probe",
            )
            for offset in axial_design
        ]
        gradient = np.asarray(
            [
                (
                    axial_observations[2 * axis_index + 1].observed_fraction
                    - axial_observations[2 * axis_index].observed_fraction
                )
                / (2.0 * step_um)
                for axis_index in range(4)
            ]
        )
        gradient_offset: np.ndarray | None = None
        gradient_observation: Observation | None = None
        if np.max(np.abs(gradient)) > 1e-15:
            gradient_offset = gradient / np.max(np.abs(gradient))
            gradient_observation = oracle.sample(
                x_um + step_um * gradient_offset,
                step_um=step_um,
                label="hybrid combined gradient candidate",
            )
        after_axial = oracle.sample(
            x_um, step_um=step_um, label="hybrid center after axial"
        )
        cheap_candidates = list(axial_observations)
        if gradient_observation is not None:
            cheap_candidates.append(gradient_observation)
        cheap_best = max(cheap_candidates, key=lambda item: item.observed_fraction)
        cheap_accepted, _confirmation, cheap_score, _threshold = _confirm_candidate(
            oracle,
            cheap_best,
            center_before=before,
            center_after=after_axial,
            neighborhood=[before, *cheap_candidates, after_axial],
            step_um=step_um,
        )
        if cheap_accepted:
            x_um = cheap_best.x_um.copy()
            accepted_moves += 1
            state_history.append(
                _state_point(
                    oracle,
                    x_um,
                    cheap_score,
                    step_um,
                    "accepted cheap hybrid move",
                )
            )
            continue

        corner_observations = [
            oracle.sample(
                x_um + step_um * offset,
                step_um=step_um,
                label="hybrid quadratic corner",
            )
            for offset in corner_design
        ]
        after_model = oracle.sample(
            x_um, step_um=step_um, label="hybrid center after quadratic"
        )
        normalized_offsets = [
            np.zeros(4),
            *axial_design,
            *corner_design,
            np.zeros(4),
        ]
        model_observations = [
            before,
            *axial_observations,
            *corner_observations,
            after_model,
        ]
        if gradient_offset is not None and gradient_observation is not None:
            normalized_offsets.append(gradient_offset)
            model_observations.append(gradient_observation)
        proposed_offset = quadratic_proposal(
            normalized_offsets, model_observations, rng
        )
        predicted = oracle.sample(
            x_um + step_um * proposed_offset,
            step_um=step_um,
            label="hybrid quadratic candidate",
        )
        expensive_candidates = [
            *axial_observations,
            *corner_observations,
            predicted,
        ]
        best = max(expensive_candidates, key=lambda item: item.observed_fraction)
        accepted, _confirmation, candidate_score, _threshold = _confirm_candidate(
            oracle,
            best,
            center_before=before,
            center_after=after_model,
            neighborhood=[before, *model_observations, predicted, after_model],
            step_um=step_um,
        )
        baseline = 0.5 * (
            before.observed_fraction + after_model.observed_fraction
        )
        if accepted:
            x_um = best.x_um.copy()
            accepted_moves += 1
            state_history.append(
                _state_point(
                    oracle,
                    x_um,
                    candidate_score,
                    step_um,
                    "accepted quadratic escalation",
                )
            )
            continue

        if step_um <= MINIMUM_STEP_UM + 1e-12:
            guard_center = oracle.sample(
                x_um, step_um=step_um, label="hybrid minimum guard center"
            )
            guard_candidate = oracle.sample(
                best.x_um, step_um=step_um, label="hybrid minimum guard candidate"
            )
            guard_threshold = estimated_threshold(
                [after_model, best, guard_center, guard_candidate],
                after_model,
                guard_center,
            )
            guard_baseline = 0.5 * (
                after_model.observed_fraction + guard_center.observed_fraction
            )
            guard_score = 0.5 * (
                best.observed_fraction + guard_candidate.observed_fraction
            )
            if guard_score > guard_baseline + guard_threshold:
                x_um = best.x_um.copy()
                accepted_moves += 1
                state_history.append(
                    _state_point(
                        oracle,
                        x_um,
                        guard_score,
                        step_um,
                        "accepted hybrid minimum guard",
                    )
                )
                continue
            stop_reason = "hybrid quadratic block plus minimum-step guard found no gain"
            state_history.append(
                _state_point(oracle, x_um, guard_baseline, step_um, "stop")
            )
            break

        step_um = next_step(step_um)
        halvings += 1
        state_history.append(_state_point(oracle, x_um, baseline, step_um, "halve"))

    return _finalize_result(
        algorithm="hybrid_pattern_quadratic",
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def optimize_quadratic(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    rng = np.random.default_rng(seed + 2843)
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    minimum_failures = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(0, hill.fraction(x_um), hill.fraction(x_um), step_um, x_um.copy(), "start")
    ]
    normalized_design = []
    for axis_index in range(4):
        for sign in (-1.0, 1.0):
            point = np.zeros(4, dtype=float)
            point[axis_index] = sign
            normalized_design.append(point)
    normalized_design.extend(
        np.asarray(signs, dtype=float)
        for signs in itertools.product((-1.0, 1.0), repeat=4)
    )

    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="center before quadratic")
        probes = [
            oracle.sample(
                x_um + step_um * offset,
                step_um=step_um,
                label="quadratic design probe",
            )
            for offset in normalized_design
        ]
        after = oracle.sample(x_um, step_um=step_um, label="center after quadratic")
        fit_offsets = np.vstack(
            [np.zeros(4), *normalized_design, np.zeros(4)]
        )
        fit_values = np.asarray(
            [before.observed_fraction, *[item.observed_fraction for item in probes], after.observed_fraction],
            dtype=float,
        )
        log_values = np.log(np.clip(fit_values, 1e-8, None))
        features = quadratic_features(fit_offsets)
        ridge = 1e-7 * np.eye(features.shape[1])
        coefficients = np.linalg.solve(
            features.T @ features + ridge, features.T @ log_values
        )
        candidate_pool = np.vstack(
            [
                np.zeros((1, 4)),
                np.asarray(normalized_design),
                rng.uniform(-1.0, 1.0, size=(2500, 4)),
            ]
        )
        prediction = quadratic_features(candidate_pool) @ coefficients
        predicted_offset = candidate_pool[int(np.argmax(prediction))]
        predicted = oracle.sample(
            x_um + step_um * predicted_offset,
            step_um=step_um,
            label="quadratic predicted candidate",
        )
        candidates = [*probes, predicted]
        best = max(candidates, key=lambda item: item.observed_fraction)
        accepted, _confirmation, candidate_score, _threshold = _confirm_candidate(
            oracle,
            best,
            center_before=before,
            center_after=after,
            neighborhood=[before, *candidates, after],
            step_um=step_um,
        )
        baseline = 0.5 * (before.observed_fraction + after.observed_fraction)
        if accepted:
            x_um = best.x_um.copy()
            accepted_moves += 1
            minimum_failures = 0
            state_history.append(
                _state_point(oracle, x_um, candidate_score, step_um, "accepted quadratic move")
            )
            continue
        if step_um <= MINIMUM_STEP_UM + 1e-12:
            minimum_failures += 1
            if minimum_failures >= 2:
                stop_reason = "two failed quadratic proposals at minimum step"
                state_history.append(
                    _state_point(oracle, x_um, baseline, step_um, "stop")
                )
                break
            state_history.append(
                _state_point(oracle, x_um, baseline, step_um, "repeat minimum step")
            )
            continue
        step_um = next_step(step_um)
        halvings += 1
        state_history.append(_state_point(oracle, x_um, baseline, step_um, "halve"))

    return _finalize_result(
        algorithm="quadratic_trust",
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def _gp_ucb(
    train_x: np.ndarray,
    train_y: np.ndarray,
    candidates: np.ndarray,
    *,
    noise_variance: float,
) -> np.ndarray:
    length_scale = 0.85

    def kernel(first: np.ndarray, second: np.ndarray) -> np.ndarray:
        squared = np.sum(
            (first[:, None, :] - second[None, :, :]) ** 2, axis=2
        )
        return np.exp(-0.5 * squared / (length_scale**2))

    center = float(np.mean(train_y))
    scale = max(float(np.std(train_y)), 1e-4)
    normalized_y = (train_y - center) / scale
    covariance = kernel(train_x, train_x)
    covariance += max(noise_variance / (scale**2), 1e-6) * np.eye(len(train_x))
    try:
        solved = np.linalg.solve(covariance, normalized_y)
        projection = np.linalg.solve(covariance, kernel(train_x, candidates))
    except np.linalg.LinAlgError:
        covariance += 1e-5 * np.eye(len(train_x))
        solved = np.linalg.solve(covariance, normalized_y)
        projection = np.linalg.solve(covariance, kernel(train_x, candidates))
    cross = kernel(candidates, train_x)
    mean = center + scale * (cross @ solved)
    variance = np.maximum(
        1e-9,
        1.0 - np.sum(kernel(candidates, train_x) * projection.T, axis=1),
    )
    return mean + 1.6 * scale * np.sqrt(variance)


def optimize_bayesian(
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    rng = np.random.default_rng(seed + 3907)
    x_um = start_um.copy()
    step_um = INITIAL_STEP_UM
    accepted_moves = 0
    halvings = 0
    minimum_failures = 0
    stop_reason = "sample budget"
    state_history = [
        StatePoint(0, hill.fraction(x_um), hill.fraction(x_um), step_um, x_um.copy(), "start")
    ]

    while oracle.samples < MAX_SAMPLES:
        before = oracle.sample(x_um, step_um=step_um, label="center before Bayesian")
        normalized_points = [np.zeros(4, dtype=float)]
        observations = [before]
        for axis_index in range(4):
            for sign in (-1.0, 1.0):
                offset = np.zeros(4, dtype=float)
                offset[axis_index] = sign
                normalized_points.append(offset)
                observations.append(
                    oracle.sample(
                        x_um + step_um * offset,
                        step_um=step_um,
                        label="Bayesian axial seed",
                    )
                )

        for _acquisition in range(8):
            candidate_pool = np.vstack(
                [
                    rng.uniform(-1.0, 1.0, size=(900, 4)),
                    np.asarray(
                        list(itertools.product((-1.0, 1.0), repeat=4)),
                        dtype=float,
                    ),
                ]
            )
            train_x = np.asarray(normalized_points, dtype=float)
            train_y = np.asarray(
                [item.observed_fraction for item in observations], dtype=float
            )
            noise_estimate = 3.0 * float(
                np.median([item.sample_mad for item in observations])
            )
            acquisition = _gp_ucb(
                train_x,
                train_y,
                candidate_pool,
                noise_variance=max(noise_estimate**2, 1e-10),
            )
            order = np.argsort(acquisition)[::-1]
            selected = None
            for index in order:
                proposed = candidate_pool[int(index)]
                if all(np.linalg.norm(proposed - used) > 0.05 for used in normalized_points):
                    selected = proposed
                    break
            if selected is None:
                break
            normalized_points.append(selected)
            observations.append(
                oracle.sample(
                    x_um + step_um * selected,
                    step_um=step_um,
                    label="Bayesian acquisition",
                )
            )

        after = oracle.sample(x_um, step_um=step_um, label="center after Bayesian")
        candidate_observations = observations[1:]
        best = max(candidate_observations, key=lambda item: item.observed_fraction)
        accepted, _confirmation, candidate_score, _threshold = _confirm_candidate(
            oracle,
            best,
            center_before=before,
            center_after=after,
            neighborhood=[*observations, after],
            step_um=step_um,
        )
        baseline = 0.5 * (before.observed_fraction + after.observed_fraction)
        if accepted:
            x_um = best.x_um.copy()
            accepted_moves += 1
            minimum_failures = 0
            state_history.append(
                _state_point(oracle, x_um, candidate_score, step_um, "accepted Bayesian move")
            )
            continue
        if step_um <= MINIMUM_STEP_UM + 1e-12:
            minimum_failures += 1
            if minimum_failures >= 2:
                stop_reason = "two failed Bayesian proposals at minimum step"
                state_history.append(
                    _state_point(oracle, x_um, baseline, step_um, "stop")
                )
                break
            state_history.append(
                _state_point(oracle, x_um, baseline, step_um, "repeat minimum step")
            )
            continue
        step_um = next_step(step_um)
        halvings += 1
        state_history.append(_state_point(oracle, x_um, baseline, step_um, "halve"))

    return _finalize_result(
        algorithm="bayesian_trust",
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=start_um,
        x_um=x_um,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def local_log_hessian(
    hill: AlignmentLabPowerHill, step_um: float = 0.05
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    center = np.zeros(4, dtype=float)
    center_log = math.log(max(hill.fraction(center), 1e-300))
    hessian = np.zeros((4, 4), dtype=float)
    for first in range(4):
        e_first = np.zeros(4, dtype=float)
        e_first[first] = step_um
        hessian[first, first] = (
            math.log(max(hill.fraction(e_first), 1e-300))
            - 2.0 * center_log
            + math.log(max(hill.fraction(-e_first), 1e-300))
        ) / (step_um**2)
        for second in range(first):
            e_second = np.zeros(4, dtype=float)
            e_second[second] = step_um
            mixed = (
                math.log(max(hill.fraction(e_first + e_second), 1e-300))
                - math.log(max(hill.fraction(e_first - e_second), 1e-300))
                - math.log(max(hill.fraction(-e_first + e_second), 1e-300))
                + math.log(max(hill.fraction(-e_first - e_second), 1e-300))
            ) / (4.0 * step_um**2)
            hessian[first, second] = mixed
            hessian[second, first] = mixed
    eigenvalues, eigenvectors = np.linalg.eigh(hessian)
    order = np.argsort(np.abs(eigenvalues))[::-1]
    return hessian, eigenvalues[order], eigenvectors[:, order]


def mode_label(vector: np.ndarray) -> str:
    z_energy = float(vector[0] ** 2 + vector[2] ** 2)
    if z_energy >= 0.5:
        common = vector[0] * vector[2] >= 0.0
        return "Z common" if common else "Z differential"
    common = vector[1] * vector[3] >= 0.0
    return "Y common" if common else "Y differential"


def scenario_start(
    scenario: str,
    trial: int,
    eigenvectors: np.ndarray,
) -> np.ndarray:
    vectors = {mode_label(eigenvectors[:, index]): eigenvectors[:, index] for index in range(4)}
    rng = np.random.default_rng(8219 + 101 * trial + sum(ord(char) for char in scenario))

    if scenario == "one_ball_error":
        start = np.asarray([1.0, -0.8, 0.0, 0.0], dtype=float)
        signs = rng.choice((-1.0, 1.0), size=2)
        start[0] *= signs[0]
        start[1] *= signs[1]
        return start * rng.uniform(0.9, 1.1, size=4)

    coefficients = {
        "near_peak": {
            "Z common": 0.30,
            "Y common": 0.25,
            "Z differential": 1.0,
            "Y differential": 1.0,
        },
        "steep_shoulder": {
            "Z common": 0.80,
            "Y common": 0.70,
            "Z differential": 1.5,
            "Y differential": 1.5,
        },
        "low_signal": {
            "Z common": 1.55,
            "Y common": 1.30,
            "Z differential": 2.0,
            "Y differential": 2.0,
        },
        "flat_ridge": {
            "Z common": 0.10,
            "Y common": 0.10,
            "Z differential": 8.0,
            "Y differential": 5.0,
        },
    }[scenario]
    start = np.zeros(4, dtype=float)
    for label, magnitude in coefficients.items():
        signed = magnitude * rng.choice((-1.0, 1.0)) * rng.uniform(0.9, 1.1)
        start += signed * vectors[label]
    return start


Optimizer = Callable[..., OptimizationResult]


def optimize_shared_strategy(
    algorithm: str,
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    *,
    scenario: str,
    condition: str,
    trial: int,
    seed: int,
    noise_fraction: float,
    drift_per_100_frames: float,
) -> OptimizationResult:
    """Auto-approve the exact serialized strategy used by the Cleanroom UI."""

    algorithm = shared_strategies.require_algorithm_id(algorithm)
    oracle = NoisyOracle(
        hill,
        seed=seed,
        noise_fraction=noise_fraction,
        drift_per_100_frames=drift_per_100_frames,
    )
    strategy_state = shared_strategies.new_strategy_state(algorithm, str(seed))
    accepted = np.asarray(start_um, dtype=float).copy()
    accepted_moves = 0
    halvings = 0
    state_history = [
        StatePoint(
            frame_number=0,
            true_fraction=hill.fraction(accepted),
            observed_fraction=hill.fraction(accepted),
            step_um=shared_strategies.current_step_um(strategy_state),
            x_um=accepted.copy(),
            event="start",
        )
    ]
    stop_reason = "strategy decision limit reached"

    for _decision in range(1000):
        remaining = MAX_SAMPLES - oracle.samples
        if remaining < shared_strategies.max_block_samples(strategy_state):
            recommendation = shared_strategies.budget_stop_recommendation(
                strategy_state, remaining
            )
        else:
            block = shared_strategies.new_block(strategy_state)
            block_center = accepted.copy()
            while True:
                instruction = shared_strategies.next_instruction(
                    strategy_state, block
                )
                if instruction["kind"] == "recommendation":
                    recommendation = dict(instruction["recommendation"])
                    break
                request = dict(instruction["request"])
                offset = np.asarray(request["offset"], dtype=float)
                target = block_center + float(block["step_um"]) * offset
                observation = oracle.sample(
                    target,
                    step_um=float(block["step_um"]),
                    label=f"{algorithm}:{request['role']}",
                )
                shared_strategies.add_observation(
                    block,
                    {
                        "request_id": request["request_id"],
                        "requested_offset": offset.tolist(),
                        # Offline benchmark motion is exact by construction;
                        # the machine runner derives this field from readbacks.
                        "actual_offset": offset.tolist(),
                        "score": observation.observed_fraction,
                        "mad": observation.sample_mad,
                    },
                )

        action = str(recommendation["action"])
        step_before = shared_strategies.current_step_um(strategy_state)
        if action == "move":
            accepted = accepted + float(recommendation["step_um"]) * np.asarray(
                recommendation["candidate_offset"], dtype=float
            )
            accepted_moves += 1
        shared_strategies.commit_recommendation(strategy_state, recommendation)
        if (
            shared_strategies.current_step_um(strategy_state)
            < step_before - 1e-12
        ):
            halvings += 1
        observed = float(
            recommendation.get("candidate_score")
            if action == "move"
            and recommendation.get("candidate_score") is not None
            else recommendation.get("baseline_score")
            or hill.fraction(accepted)
        )
        state_history.append(
            _state_point(
                oracle,
                accepted,
                observed,
                shared_strategies.current_step_um(strategy_state),
                f"approved {action}: {recommendation.get('reason') or ''}",
            )
        )
        if action == "stop":
            stop_reason = str(recommendation.get("reason") or "strategy stopped")
            break
    else:
        raise RuntimeError(f"shared strategy {algorithm!r} did not stop")

    return _finalize_result(
        algorithm=algorithm,
        scenario=scenario,
        condition=condition,
        trial=trial,
        start_um=np.asarray(start_um, dtype=float),
        x_um=accepted,
        oracle=oracle,
        accepted_moves=accepted_moves,
        halvings=halvings,
        stop_reason=stop_reason,
        state_history=state_history,
    )


def run_optimizer(
    algorithm: str,
    hill: AlignmentLabPowerHill,
    start_um: np.ndarray,
    **kwargs: object,
) -> OptimizationResult:
    return optimize_shared_strategy(algorithm, hill, start_um, **kwargs)


def run_benchmark(
    hill: AlignmentLabPowerHill,
    eigenvectors: np.ndarray,
) -> list[OptimizationResult]:
    results: list[OptimizationResult] = []
    total = len(SCENARIO_LABELS) * len(CONDITIONS) * MONTE_CARLO_TRIALS * len(ALGORITHM_ORDER)
    completed = 0
    for scenario in SCENARIO_LABELS:
        for condition, condition_values in CONDITIONS.items():
            for trial in range(MONTE_CARLO_TRIALS):
                start = scenario_start(scenario, trial, eigenvectors)
                for algorithm in ALGORITHM_ORDER:
                    seed = (
                        100_003 * trial
                        + 1009 * list(SCENARIO_LABELS).index(scenario)
                        + 53 * list(CONDITIONS).index(condition)
                        + 7 * list(ALGORITHM_ORDER).index(algorithm)
                    )
                    result = run_optimizer(
                        algorithm,
                        hill,
                        start,
                        scenario=scenario,
                        condition=condition,
                        trial=trial,
                        seed=seed,
                        **condition_values,
                    )
                    results.append(result)
                    completed += 1
                    if completed % 40 == 0 or completed == total:
                        print(f"benchmark {completed}/{total}", flush=True)
    return results


def grouped_results(
    results: Sequence[OptimizationResult],
    *,
    algorithm: str | None = None,
    scenario: str | None = None,
    condition: str | None = None,
) -> list[OptimizationResult]:
    return [
        result
        for result in results
        if (algorithm is None or result.algorithm == algorithm)
        and (scenario is None or result.scenario == scenario)
        and (condition is None or result.condition == condition)
    ]


def median(values: Iterable[float]) -> float:
    data = list(values)
    return float(np.median(data)) if data else math.nan


def summary_rows(results: Sequence[OptimizationResult]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for condition in CONDITIONS:
        for algorithm in ALGORITHM_ORDER:
            group = grouped_results(results, algorithm=algorithm, condition=condition)
            successes = [result for result in group if result.success]
            wasted = [
                result.wasted_frames_after_target
                for result in group
                if result.wasted_frames_after_target is not None
            ]
            rows.append(
                {
                    "condition": condition,
                    "algorithm": algorithm,
                    "runs": len(group),
                    "success_rate": sum(result.success for result in group) / len(group),
                    "median_final_power_fraction": median(
                        result.final_true_fraction for result in group
                    ),
                    "median_frames": median(result.frames for result in group),
                    "median_frames_successful": median(result.frames for result in successes),
                    "p90_frames": float(np.percentile([result.frames for result in group], 90)),
                    "median_wasted_frames_after_target": median(wasted),
                }
            )
    return rows


def save_data(
    results: Sequence[OptimizationResult],
    summary: Sequence[dict[str, object]],
    hessian: np.ndarray,
    eigenvalues: np.ndarray,
    eigenvectors: np.ndarray,
    hill: AlignmentLabPowerHill,
) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    records = [result.record() for result in results]
    with (OUTPUT_DIR / "benchmark_runs.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0]))
        writer.writeheader()
        for record in records:
            row = dict(record)
            row["start_um"] = json.dumps(row["start_um"])
            row["final_um"] = json.dumps(row["final_um"])
            writer.writerow(row)
    with (OUTPUT_DIR / "benchmark_summary.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    representative = [
        result
        for result in results
        if result.condition == "noise_0p5_drift" and result.trial == 0
    ]
    payload = {
        "model": {
            "peak_power_mw": hill.peak_power_mw,
            "axes": AXIS_LABELS,
            "alignment_lab_internal_to_machine_axes": INTERNAL_TO_MACHINE_AXIS,
            "log_power_hessian_per_um2": hessian,
            "eigenvalues_per_um2": eigenvalues,
            "eigenvectors": eigenvectors,
            "mode_labels": [mode_label(eigenvectors[:, index]) for index in range(4)],
        },
        "assumptions": {
            "frames_per_sample": FRAMES_PER_SAMPLE,
            "initial_step_um": INITIAL_STEP_UM,
            "minimum_step_um": MINIMUM_STEP_UM,
            "target_power_fraction": TARGET_POWER_FRACTION,
            "conditions": CONDITIONS,
            "monte_carlo_trials_per_scenario_condition": MONTE_CARLO_TRIALS,
        },
        "representative_histories": [
            {
                **result.record(),
                "state_history": [
                    {
                        **asdict(point),
                        "x_um": point.x_um.tolist(),
                    }
                    for point in result.state_history
                ],
            }
            for result in representative
        ],
    }
    (OUTPUT_DIR / "analysis_details.json").write_text(
        json.dumps(payload, indent=2, default=_json_default), encoding="utf-8"
    )


def _save_figure(fig: plt.Figure, name: str) -> None:
    fig.savefig(OUTPUT_DIR / name, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def plot_native_slices(hill: AlignmentLabPowerHill) -> None:
    values = np.linspace(-2.0, 2.0, 81)
    fig, axes = plt.subplots(1, 2, figsize=(11.2, 4.7), constrained_layout=True)
    for ball_index, axis in enumerate(axes):
        field = np.zeros((len(values), len(values)), dtype=float)
        for row, y_value in enumerate(values):
            for column, z_value in enumerate(values):
                point = np.zeros(4, dtype=float)
                point[2 * ball_index] = z_value
                point[2 * ball_index + 1] = y_value
                field[row, column] = hill.fraction(point)
        image = axis.imshow(
            field,
            origin="lower",
            extent=(values[0], values[-1], values[0], values[-1]),
            cmap="magma",
            vmin=0.0,
            vmax=1.0,
            aspect="equal",
        )
        contours = axis.contour(values, values, field, levels=(0.5, 0.9, 0.99), colors="white", linewidths=0.8)
        axis.clabel(contours, fmt=lambda level: f"{level * 100:.0f}%", fontsize=8)
        axis.set_title(f"Ball {ball_index + 1}: other ball fixed at centre")
        axis.set_xlabel(f"Z{ball_index + 1} offset (um)")
        axis.set_ylabel(f"Y{ball_index + 1} offset (um)")
    colorbar = fig.colorbar(image, ax=axes, shrink=0.88)
    colorbar.set_label("Power / model maximum")
    fig.suptitle("Alignment Lab central Z/Y slices")
    _save_figure(fig, "01_native_zy_slices.png")


def plot_mode_slices(
    hill: AlignmentLabPowerHill,
    eigenvectors: np.ndarray,
) -> None:
    modes = {mode_label(eigenvectors[:, index]): eigenvectors[:, index] for index in range(4)}
    panels = (
        ("Z common", "Z differential", (-1.8, 1.8), (-12.0, 12.0)),
        ("Y common", "Y differential", (-3.0, 3.0), (-12.0, 12.0)),
    )
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 4.8), constrained_layout=True)
    for axis, (steep_label, flat_label, steep_range, flat_range) in zip(axes, panels):
        steep_values = np.linspace(*steep_range, 71)
        flat_values = np.linspace(*flat_range, 81)
        field = np.zeros((len(flat_values), len(steep_values)), dtype=float)
        for row, flat_value in enumerate(flat_values):
            for column, steep_value in enumerate(steep_values):
                point = steep_value * modes[steep_label] + flat_value * modes[flat_label]
                field[row, column] = hill.fraction(point)
        image = axis.imshow(
            field,
            origin="lower",
            extent=(*steep_range, *flat_range),
            cmap="viridis",
            vmin=0.0,
            vmax=1.0,
            aspect="auto",
        )
        contours = axis.contour(
            steep_values,
            flat_values,
            field,
            levels=(0.5, 0.9, 0.99),
            colors="white",
            linewidths=0.8,
        )
        axis.clabel(contours, fmt=lambda level: f"{level * 100:.0f}%", fontsize=8)
        axis.set_xlabel(f"{steep_label} displacement (um)")
        axis.set_ylabel(f"{flat_label} displacement (um)")
        axis.set_title(f"{steep_label.split()[0]} coupled modes")
    colorbar = fig.colorbar(image, ax=axes, shrink=0.88)
    colorbar.set_label("Power / model maximum")
    fig.suptitle("The four-dimensional hill is a long ridge, not a round peak")
    _save_figure(fig, "02_principal_mode_slices.png")


def plot_mode_profiles(
    hill: AlignmentLabPowerHill,
    eigenvalues: np.ndarray,
    eigenvectors: np.ndarray,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.5), constrained_layout=True)
    for index in range(4):
        label = mode_label(eigenvectors[:, index])
        half_width = math.sqrt(2.0 * math.log(2.0) / abs(float(eigenvalues[index])))
        is_flat = "differential" in label
        limit = 35.0 if is_flat else 4.0
        values = np.linspace(-limit, limit, 241)
        powers = [hill.fraction(value * eigenvectors[:, index]) for value in values]
        axis = axes[1 if is_flat else 0]
        axis.plot(values, powers, label=f"{label}; half-width {half_width:.2f} um")
        axis.axvline(-half_width, color="0.75", linewidth=0.7)
        axis.axvline(half_width, color="0.75", linewidth=0.7)
    for axis, title in zip(axes, ("Common-motion modes", "Differential-motion modes")):
        axis.axhline(0.5, color="0.35", linestyle="--", linewidth=0.8)
        axis.axhline(0.99, color="0.65", linestyle=":", linewidth=0.8)
        axis.set_ylim(-0.02, 1.03)
        axis.set_xlabel("Displacement along principal mode (um)")
        axis.set_ylabel("Power / model maximum")
        axis.set_title(title)
        axis.grid(alpha=0.2)
        axis.legend(fontsize=8)
    fig.suptitle("Local power-hill widths differ by about forty times")
    _save_figure(fig, "03_eigenmode_profiles.png")


def plot_starting_scenarios(
    results: Sequence[OptimizationResult],
    eigenvectors: np.ndarray,
) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8), constrained_layout=True)
    scenarios = list(SCENARIO_LABELS)
    initial_groups = []
    for scenario in scenarios:
        starts = [
            result
            for result in results
            if result.scenario == scenario
            and result.condition == "ideal"
            and result.algorithm == "full_grid_81"
        ]
        initial_groups.append([result.initial_true_fraction for result in starts])
    axes[0].boxplot(initial_groups, tick_labels=[SCENARIO_LABELS[value] for value in scenarios], showfliers=False)
    axes[0].set_ylabel("Initial power / model maximum")
    axes[0].set_ylim(0.0, 1.03)
    axes[0].tick_params(axis="x", rotation=25)
    axes[0].set_title("Power at the chosen starting situations")
    axes[0].grid(axis="y", alpha=0.2)

    modes = {mode_label(eigenvectors[:, index]): eigenvectors[:, index] for index in range(4)}
    for scenario in scenarios:
        starts = [
            result.start_um
            for result in results
            if result.scenario == scenario
            and result.condition == "ideal"
            and result.algorithm == "full_grid_81"
        ]
        steep = [float(np.dot(point, modes["Z common"])) for point in starts]
        flat = [float(np.dot(point, modes["Z differential"])) for point in starts]
        axes[1].scatter(steep, flat, label=SCENARIO_LABELS[scenario], s=26, alpha=0.8)
    axes[1].axvline(0.0, color="0.7", linewidth=0.8)
    axes[1].axhline(0.0, color="0.7", linewidth=0.8)
    axes[1].set_xlabel("Z common-mode error (um)")
    axes[1].set_ylabel("Z differential-mode error (um)")
    axes[1].set_title("Same power can hide very different geometric errors")
    axes[1].legend(fontsize=7, loc="best")
    axes[1].grid(alpha=0.2)
    fig.suptitle("Benchmark starts are structured hill situations, not arbitrary points")
    _save_figure(fig, "04_starting_situations.png")


def representative_results(
    results: Sequence[OptimizationResult], scenario: str
) -> list[OptimizationResult]:
    return [
        result
        for result in results
        if result.scenario == scenario
        and result.condition == "noise_0p5_drift"
        and result.trial == 0
    ]


def plot_representative_histories(results: Sequence[OptimizationResult]) -> None:
    scenarios = list(SCENARIO_LABELS)
    fig, axes = plt.subplots(3, 2, figsize=(12.5, 11.0), constrained_layout=True)
    flat_axes = list(axes.flat)
    for panel, scenario in enumerate(scenarios):
        axis = flat_axes[panel]
        for result in representative_results(results, scenario):
            frames = [point.frame_number for point in result.state_history]
            powers = [point.true_fraction for point in result.state_history]
            axis.step(
                frames,
                powers,
                where="post",
                label=ALGORITHM_LABELS[result.algorithm],
                color=ALGORITHM_COLORS[result.algorithm],
                linewidth=1.4,
            )
        axis.axhline(TARGET_POWER_FRACTION, color="0.25", linestyle="--", linewidth=0.8)
        axis.set_ylim(0.0, 1.02)
        axis.set_xlabel("Camera frames consumed")
        axis.set_ylabel("True power / maximum")
        axis.set_title(SCENARIO_LABELS[scenario])
        axis.grid(alpha=0.18)
    legend_axis = flat_axes[-1]
    legend_axis.axis("off")
    handles = [
        plt.Line2D([0], [0], color=ALGORITHM_COLORS[key], linewidth=2.0)
        for key in ALGORITHM_ORDER
    ]
    legend_axis.legend(
        handles,
        [ALGORITHM_LABELS[key] for key in ALGORITHM_ORDER],
        loc="center",
        frameon=False,
    )
    fig.suptitle("Representative histories under 0.5% noise and slow drift")
    _save_figure(fig, "05_representative_power_histories.png")


def plot_representative_steps(results: Sequence[OptimizationResult]) -> None:
    scenarios = list(SCENARIO_LABELS)
    fig, axes = plt.subplots(3, 2, figsize=(12.5, 10.5), constrained_layout=True)
    flat_axes = list(axes.flat)
    for panel, scenario in enumerate(scenarios):
        axis = flat_axes[panel]
        for result in representative_results(results, scenario):
            frames = [point.frame_number for point in result.state_history]
            steps = [point.step_um for point in result.state_history]
            axis.step(
                frames,
                steps,
                where="post",
                label=ALGORITHM_LABELS[result.algorithm],
                color=ALGORITHM_COLORS[result.algorithm],
                linewidth=1.3,
            )
        axis.set_yscale("log", base=2)
        axis.set_yticks((0.25, 0.5, 1.0), labels=("0.25", "0.5", "1"))
        axis.set_xlabel("Camera frames consumed")
        axis.set_ylabel("Step size (um)")
        axis.set_title(SCENARIO_LABELS[scenario])
        axis.grid(alpha=0.18)
    legend_axis = flat_axes[-1]
    legend_axis.axis("off")
    handles = [
        plt.Line2D([0], [0], color=ALGORITHM_COLORS[key], linewidth=2.0)
        for key in ALGORITHM_ORDER
    ]
    legend_axis.legend(
        handles,
        [ALGORITHM_LABELS[key] for key in ALGORITHM_ORDER],
        loc="center",
        frameon=False,
    )
    fig.suptitle("When each method halves the step or stops")
    _save_figure(fig, "06_representative_step_histories.png")


def plot_efficiency_robustness(
    results: Sequence[OptimizationResult],
) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14.0, 4.6), constrained_layout=True)
    for axis, condition in zip(axes, CONDITIONS):
        for algorithm in ALGORITHM_ORDER:
            group = grouped_results(results, algorithm=algorithm, condition=condition)
            success_rate = sum(result.success for result in group) / len(group)
            frame_median = median(result.frames for result in group)
            axis.scatter(
                frame_median,
                success_rate,
                s=75,
                color=ALGORITHM_COLORS[algorithm],
                marker=(
                    "s"
                    if "pattern" in algorithm
                    else "D"
                    if algorithm == "quadratic_trust"
                    else "o"
                ),
                label=ALGORITHM_LABELS[algorithm],
            )
        axis.set_ylim(-0.03, 1.05)
        axis.set_xlabel("Median camera frames")
        axis.set_ylabel("Runs ending at >=99% power")
        axis.set_title(CONDITION_LABELS[condition])
        axis.grid(alpha=0.2)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        bbox_to_anchor=(0.5, -0.08),
        ncol=4,
        frameon=False,
        fontsize=8,
    )
    fig.suptitle("Efficiency versus robustness across all starting situations")
    _save_figure(fig, "07_efficiency_vs_robustness.png")


def plot_final_power_distributions(results: Sequence[OptimizationResult]) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14.0, 4.8), constrained_layout=True)
    for axis, condition in zip(axes, CONDITIONS):
        groups = [
            [
                result.final_true_fraction
                for result in grouped_results(results, algorithm=algorithm, condition=condition)
            ]
            for algorithm in ALGORITHM_ORDER
        ]
        boxes = axis.boxplot(groups, patch_artist=True, showfliers=False)
        for patch, algorithm in zip(boxes["boxes"], ALGORITHM_ORDER):
            patch.set_facecolor(ALGORITHM_COLORS[algorithm])
            patch.set_alpha(0.55)
        axis.axhline(TARGET_POWER_FRACTION, color="0.25", linestyle="--", linewidth=0.8)
        axis.set_xticks(
            range(1, len(ALGORITHM_ORDER) + 1),
            [
                "Grid",
                "Pattern\neager",
                "Pattern\nguarded",
                "Hybrid",
                "SPSA",
                "Quadratic",
                "Bayesian",
            ],
        )
        axis.set_ylim(0.0, 1.02)
        axis.set_ylabel("Final true power / maximum")
        axis.set_title(CONDITION_LABELS[condition])
        axis.grid(axis="y", alpha=0.2)
    fig.suptitle("Final-power distributions across all starts")
    _save_figure(fig, "08_final_power_distributions.png")


def plot_failure_heatmaps(results: Sequence[OptimizationResult]) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(14.2, 5.0), constrained_layout=True)
    for axis, condition in zip(axes, CONDITIONS):
        matrix = np.zeros((len(ALGORITHM_ORDER), len(SCENARIO_LABELS)), dtype=float)
        for row, algorithm in enumerate(ALGORITHM_ORDER):
            for column, scenario in enumerate(SCENARIO_LABELS):
                group = grouped_results(
                    results,
                    algorithm=algorithm,
                    scenario=scenario,
                    condition=condition,
                )
                matrix[row, column] = 100.0 * (
                    1.0 - sum(result.success for result in group) / len(group)
                )
        image = axis.imshow(matrix, cmap="Reds", vmin=0.0, vmax=100.0, aspect="auto")
        for row in range(matrix.shape[0]):
            for column in range(matrix.shape[1]):
                axis.text(column, row, f"{matrix[row, column]:.0f}%", ha="center", va="center", fontsize=7)
        axis.set_xticks(range(len(SCENARIO_LABELS)), [SCENARIO_LABELS[key] for key in SCENARIO_LABELS], rotation=32, ha="right")
        axis.set_yticks(range(len(ALGORITHM_ORDER)), [ALGORITHM_LABELS[key] for key in ALGORITHM_ORDER], fontsize=7)
        axis.set_title(CONDITION_LABELS[condition])
    colorbar = fig.colorbar(image, ax=axes, shrink=0.86)
    colorbar.set_label("Runs stopping below 99% power")
    fig.suptitle("Where halving and stopping miss recoverable power")
    _save_figure(fig, "09_premature_stop_heatmaps.png")


def plot_halving_cost(results: Sequence[OptimizationResult]) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.7), constrained_layout=True)
    condition = "noise_0p5_drift"
    algorithms = ("pattern_eager", "pattern_confidence", "full_grid_81")
    positions = range(1, len(algorithms) + 1)
    for position, algorithm in zip(positions, algorithms):
        group = grouped_results(results, algorithm=algorithm, condition=condition)
        first_target = [
            result.first_target_frame
            for result in group
            if result.first_target_frame is not None
        ]
        wasted = [
            result.wasted_frames_after_target
            for result in group
            if result.wasted_frames_after_target is not None
        ]
        axes[0].boxplot(
            [first_target],
            positions=[position],
            widths=0.55,
            patch_artist=True,
            boxprops={"facecolor": ALGORITHM_COLORS[algorithm], "alpha": 0.55},
            showfliers=False,
        )
        axes[1].boxplot(
            [wasted],
            positions=[position],
            widths=0.55,
            patch_artist=True,
            boxprops={"facecolor": ALGORITHM_COLORS[algorithm], "alpha": 0.55},
            showfliers=False,
        )
    tick_labels = ["Pattern\neager", "Pattern\nguarded", "Full grid"]
    axes[0].set_xticks(list(positions), tick_labels)
    axes[0].set_ylabel("Frames to first accepted state at 99% power")
    axes[0].set_title("Cost of reaching the target")
    axes[0].grid(axis="y", alpha=0.2)
    axes[1].set_xticks(list(positions), tick_labels)
    axes[1].set_ylabel("Frames after first reaching 99% power")
    axes[1].set_title("Cost of proving that the run is done")
    axes[1].grid(axis="y", alpha=0.2)
    fig.suptitle("The stop decision trades missed gain against verification cost")
    _save_figure(fig, "10_halving_and_stop_cost.png")


def plot_modal_paths(
    results: Sequence[OptimizationResult], eigenvectors: np.ndarray
) -> None:
    modes = {mode_label(eigenvectors[:, index]): eigenvectors[:, index] for index in range(4)}
    selected = representative_results(results, "steep_shoulder")
    fig, axes = plt.subplots(1, 2, figsize=(12.0, 4.8), constrained_layout=True)
    for result in selected:
        points = [point.x_um for point in result.state_history]
        common = [float(np.dot(point, modes["Z common"])) for point in points]
        differential = [float(np.dot(point, modes["Z differential"])) for point in points]
        frames = [point.frame_number for point in result.state_history]
        axes[0].plot(
            common,
            differential,
            marker="o",
            markersize=2.8,
            linewidth=1.1,
            color=ALGORITHM_COLORS[result.algorithm],
            label=ALGORITHM_LABELS[result.algorithm],
        )
        axes[1].plot(
            frames,
            [abs(value) for value in common],
            linewidth=1.2,
            color=ALGORITHM_COLORS[result.algorithm],
            label=ALGORITHM_LABELS[result.algorithm],
        )
    axes[0].axvline(0.0, color="0.7", linewidth=0.8)
    axes[0].axhline(0.0, color="0.7", linewidth=0.8)
    axes[0].set_xlabel("Z common-mode error (um)")
    axes[0].set_ylabel("Z differential-mode error (um)")
    axes[0].set_title("Accepted-state path across the ridge")
    axes[0].grid(alpha=0.2)
    axes[1].set_yscale("log")
    axes[1].set_xlabel("Camera frames consumed")
    axes[1].set_ylabel("Absolute steep-mode error (um)")
    axes[1].set_title("Removal of the power-sensitive error")
    axes[1].grid(alpha=0.2)
    axes[1].legend(fontsize=7)
    fig.suptitle("Optimizers should remove common-mode error before chasing the flat ridge")
    _save_figure(fig, "11_modal_optimization_paths.png")


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    return "\n".join(
        [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _header in headers) + " |",
            *["| " + " | ".join(row) + " |" for row in rows],
        ]
    )


def build_report(
    results: Sequence[OptimizationResult],
    summary: Sequence[dict[str, object]],
    hill: AlignmentLabPowerHill,
    eigenvalues: np.ndarray,
    eigenvectors: np.ndarray,
) -> None:
    mode_rows = []
    for index in range(4):
        half_width = math.sqrt(2.0 * math.log(2.0) / abs(float(eigenvalues[index])))
        vector = eigenvectors[:, index]
        vector_text = ", ".join(
            f"{axis} {coefficient:+.3f}" for axis, coefficient in zip(AXIS_LABELS, vector)
        )
        mode_rows.append(
            [
                mode_label(vector),
                f"{float(eigenvalues[index]):.5g}",
                f"{half_width:.2f}",
                vector_text,
            ]
        )

    result_rows = []
    for condition in CONDITIONS:
        for algorithm in ALGORITHM_ORDER:
            row = next(
                item
                for item in summary
                if item["condition"] == condition and item["algorithm"] == algorithm
            )
            result_rows.append(
                [
                    CONDITION_LABELS[condition],
                    ALGORITHM_LABELS[algorithm],
                    f"{100.0 * float(row['success_rate']):.0f}%",
                    f"{float(row['median_final_power_fraction']) * 100.0:.3f}%",
                    f"{float(row['median_frames']):.0f}",
                    (
                        "n/a"
                        if math.isnan(float(row["median_wasted_frames_after_target"]))
                        else f"{float(row['median_wasted_frames_after_target']):.0f}"
                    ),
                ]
            )

    noisy_rows = [
        item for item in summary if item["condition"] == "noise_0p5_drift"
    ]
    robust_candidates = [item for item in noisy_rows if float(item["success_rate"]) >= 0.90]
    recommended = min(
        robust_candidates or noisy_rows,
        key=lambda item: (
            -float(item["success_rate"]),
            float(item["median_frames"]),
        ),
    )
    eager = next(item for item in noisy_rows if item["algorithm"] == "pattern_eager")
    guarded = next(item for item in noisy_rows if item["algorithm"] == "pattern_confidence")
    hybrid = next(
        item
        for item in noisy_rows
        if item["algorithm"] == "hybrid_pattern_quadratic"
    )
    grid = next(item for item in noisy_rows if item["algorithm"] == "full_grid_81")

    report = f"""# Alignment Lab optimization: when to halve the step and when to stop

Generated {REPORT_DATE} from the repository's default two-ball-lens Alignment Lab model. This is an offline simulation report, not cleanroom commissioning evidence.

## Decision in one picture

![Efficiency versus robustness](07_efficiency_vs_robustness.png)

The simulated power hill is dominated by two steep **common-motion** modes and two much flatter **differential-motion** modes. A single global step size therefore answers two very different questions: the steep modes need early refinement, while the flat modes often produce changes below the measurement uncertainty even when the balls remain geometrically displaced.

Under the strongest hypothetical stress condition in this report, the best robustness-first result was **{ALGORITHM_LABELS[str(recommended['algorithm'])]}** with a {100.0 * float(recommended['success_rate']):.0f}% success rate and {float(recommended['median_frames']):.0f} median camera frames. The complete grid used {float(grid['median_frames']):.0f} median frames. The eager pattern policy used {float(eager['median_frames']):.0f} frames and succeeded in {100.0 * float(eager['success_rate']):.0f}% of runs; confidence guarding used {float(guarded['median_frames']):.0f} frames with {100.0 * float(guarded['success_rate']):.0f}% success; the directly benchmarked pattern-to-quadratic hybrid used {float(hybrid['median_frames']):.0f} frames with {100.0 * float(hybrid['success_rate']):.0f}% success.

## What the Alignment Lab hill actually looks like

The model maximum is **{hill.peak_power_mw:.6g} mW**. The report uses the machine coordinate roles throughout: Alignment Lab internal `z` is **Machine X**, the optical/propagation axis; internal `x` is **Machine Z**, the horizontal transverse axis; and internal `y` is **Machine Y**, the vertical transverse axis. The four optimized coordinates are therefore `(Z1, Y1, Z2, Y2)` offsets from the model's nominal ball poses. No absolute stage origin or extra sign inversion is introduced.

![Native central slices](01_native_zy_slices.png)

These familiar central slices are individually narrow, but they hide the strong correlation between the balls.

![Principal-mode slices](02_principal_mode_slices.png)

![Principal-mode profiles](03_eigenmode_profiles.png)

{markdown_table(('Mode', 'log-power curvature (1/um^2)', 'half-power half-width (um)', 'Direction'), mode_rows)}

The half-power widths span a very large range. Moving both balls together changes the beam strongly; moving them oppositely can preserve nearly the same output mode over many micrometres. This makes "the optimum" a long, gently curved ridge rather than a single round summit.

## Starting situations tested

![Starting situations](04_starting_situations.png)

Each scenario has eight deterministic jittered starts. The benchmark repeats every start under ideal measurements, 0.1% absolute peak-power noise, and a stress case with 0.5% noise plus a linear 0.5%-per-100-frame gain drift. Those noise and drift levels are deliberately hypothetical stress tests; they are not asserted cleanroom measurements.

## Potential optimization histories

![Power histories](05_representative_power_histories.png)

![Step histories](06_representative_step_histories.png)

The step histories show the central speed issue directly. A complete grid spends most of its time proving that no better cell exists. Eager halving is cheaper but can treat an unlucky noisy neighbourhood as evidence of convergence. Repeating every failed neighbourhood is robust but wastes measurements when all observed gains are far below uncertainty.

## Robustness and failure modes

![Final power distributions](08_final_power_distributions.png)

![Premature stopping](09_premature_stop_heatmaps.png)

![Halving and stopping cost](10_halving_and_stop_cost.png)

![Modal paths](11_modal_optimization_paths.png)

The low-signal shoulder is the hardest situation because additive measurement noise can dominate the true power differences. The flat ridge is different: the power may already be high while geometric error remains large, and a power-only optimizer cannot justify spending many samples to resolve motion that produces less gain than the noise floor.

## Aggregate results

Success means the final **true Alignment Lab power** is at least {TARGET_POWER_FRACTION * 100:.0f}% of the model maximum. "Frames after target" measures how much work the algorithm spends proving it is done after its accepted state first reaches that level.

{markdown_table(('Condition', 'Algorithm', 'Success', 'Median final power', 'Median frames', 'Median frames after target'), result_rows)}

## Recommended halve/stop rule

Use a confidence-gated trust-region rule rather than "always halve after one miss" or "always repeat the whole neighbourhood":

1. Bracket every probe block with a fresh centre measurement.
2. Estimate the decision threshold as the maximum of within-sample noise, centre drift, and a small numerical floor.
3. Keep the current step after a confirmed improvement.
4. If the best candidate is clearly below `centre + threshold`, halve immediately; another full neighbourhood is not informative.
5. If the best candidate lies within approximately one threshold of the centre, repeat only that candidate and the centre. Do not repeat all probes.
6. At the minimum step, apply the strategy-specific guard: targeted candidate/centre repeats for confidence and hybrid blocks, and a second failed block for SPSA, quadratic trust, and Bayesian trust.
7. Stop on power when the upper confidence bound on any measured/predicted gain is below threshold. Report unresolved differential-mode position separately; power data alone cannot prove that the geometric centre of a flat ridge has been found.
8. Retain the complete 81-cell scan as an operator-selected diagnostic and model-validation mode, not the default optimization loop.

The UI marks the directly benchmarked **hybrid pattern-then-quadratic method** as the speed/robustness recommendation: use the eight axial probes and a combined gradient candidate first, then collect the corner points and fit a quadratic only when the cheap block cannot justify a move. With the 0.25 um floor, the full quadratic-trust strategy achieved the highest robustness in the strongest simulated stress condition, at a modest additional median-frame cost. The complete grid remains a separately selected diagnostic, not a silent fallback.

## Reproducibility and boundaries

- Objective: exact `simulate_source_to_taper` evaluation from the default Alignment Lab setup.
- Coordinate crosswalk: lab `z -> Machine X` (optical axis), lab `x -> Machine Z`, lab `y -> Machine Y`.
- Optimized coordinates: four transverse ball offsets `(Z1, Y1, Z2, Y2)` in micrometres; Machine X remains fixed during this power-only study.
- Step schedule: `1, 0.5, 0.25 um`.
- Each optimization sample contains {FRAMES_PER_SAMPLE} simulated camera frames.
- Per-run diagnostic ceiling: {MAX_SAMPLES} samples; reaching it is reported as budget exhaustion, not convergence.
- Monte Carlo repetitions: {MONTE_CARLO_TRIALS} per starting-situation and measurement-condition pair.
- Raw results: [benchmark_runs.csv](benchmark_runs.csv)
- Aggregate results: [benchmark_summary.csv](benchmark_summary.csv)
- Hill matrix and representative histories: [analysis_details.json](analysis_details.json)
- Reproduction script: [benchmark_power_hill.py](../benchmark_power_hill.py)

The report evaluates optimization logic against the repository model only. It does not establish real camera noise, physical drift, stage backlash, machine limits, or safe motion parameters.
"""
    (OUTPUT_DIR / "REPORT.md").write_text(report, encoding="utf-8")

    image_names = [
        "07_efficiency_vs_robustness.png",
        "01_native_zy_slices.png",
        "02_principal_mode_slices.png",
        "03_eigenmode_profiles.png",
        "04_starting_situations.png",
        "05_representative_power_histories.png",
        "06_representative_step_histories.png",
        "08_final_power_distributions.png",
        "09_premature_stop_heatmaps.png",
        "10_halving_and_stop_cost.png",
        "11_modal_optimization_paths.png",
    ]
    sections = "\n".join(
        f'<figure><img src="{name}" alt="{html.escape(name)}"><figcaption>{html.escape(name.replace("_", " ").replace(".png", ""))}</figcaption></figure>'
        for name in image_names
    )
    html_report = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Alignment Lab optimization report</title>
<style>
body{{font-family:Segoe UI,Arial,sans-serif;margin:0;background:#f4f6f8;color:#18212b}}main{{max-width:1200px;margin:auto;padding:28px}}
h1{{margin-bottom:6px}}p{{max-width:900px;line-height:1.55}}.lead{{font-size:1.08rem}}figure{{margin:28px 0;background:white;padding:14px;box-shadow:0 1px 5px #0002}}
img{{display:block;width:100%;height:auto}}figcaption{{margin-top:8px;color:#53606d;font-size:.9rem}}a{{color:#005ea8}}
.decision{{background:#eaf4ff;border-left:5px solid #2676b8;padding:14px 18px;margin:20px 0;max-width:900px}}code{{background:#e8edf2;padding:1px 4px}}
</style></head><body><main><h1>Alignment Lab optimization: step-halving and stopping</h1>
<p class="lead">Graph-first offline comparison of seven optimization policies on the repository's default two-ball-lens power hill.</p>
<div class="decision"><strong>Speed/robustness choice:</strong> the hybrid buys quadratic corners only after its cheap pattern block is inconclusive. In the strongest simulated stress condition, full quadratic trust was most robust.</div>
{sections}
<p>Full numerical interpretation, assumptions, result tables, and links to raw data are in <a href="REPORT.md">REPORT.md</a>.</p>
</main></body></html>"""
    (OUTPUT_DIR / "REPORT.html").write_text(html_report, encoding="utf-8")


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    hill = AlignmentLabPowerHill()
    hessian, eigenvalues, eigenvectors = local_log_hessian(hill)
    print(f"Alignment Lab model peak: {hill.peak_power_mw:.9g} mW")
    for index in range(4):
        width = math.sqrt(2.0 * math.log(2.0) / abs(float(eigenvalues[index])))
        print(
            f"  {mode_label(eigenvectors[:, index]):15s} "
            f"curvature={eigenvalues[index]:.8g}/um^2 half-width={width:.5g} um"
        )

    results = run_benchmark(hill, eigenvectors)
    summary = summary_rows(results)
    save_data(results, summary, hessian, eigenvalues, eigenvectors, hill)
    plot_native_slices(hill)
    plot_mode_slices(hill, eigenvectors)
    plot_mode_profiles(hill, eigenvalues, eigenvectors)
    plot_starting_scenarios(results, eigenvectors)
    plot_representative_histories(results)
    plot_representative_steps(results)
    plot_efficiency_robustness(results)
    plot_final_power_distributions(results)
    plot_failure_heatmaps(results)
    plot_halving_cost(results)
    plot_modal_paths(results, eigenvectors)
    build_report(results, summary, hill, eigenvalues, eigenvectors)
    print(f"Report written to {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
