"""Data model, synthetic data, and health diagnostics for the 5-axis power scan.

This backs the "power scan history" visualiser for the YASE ``HillClimb``
optimisation process. That process maximises the ``TIA2`` optical power by
coordinate-ascent line scans over five stage axes
(``Align_X1``, ``Align_Y1``, ``Align_Y2``, ``Align_Pitch2``, ``Align_Yaw2``),
shrinking the scan step from coarse to fine across several passes.

The real run data comes from the machine (TestMaster/YASE) and is not stored in
this repository. This module therefore also provides a physically-plausible
simulator so the UI can be developed, demonstrated, and reviewed off-machine.
Everything here is pure logic (no UI / matplotlib), so it is cheap to test.

Units: linear axes are micrometres (um); angular axes are millidegrees (mdeg).
Power is the ``TIA2`` reading in milliwatts (mW).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import Enum


# --- Axis configuration ------------------------------------------------------


@dataclass(frozen=True)
class AxisSpec:
    """One optimisation axis and how it is scanned."""

    name: str
    unit: str
    sigma: float               # 1/e half-width of the power lobe in axis units
    step_schedule: tuple[float, ...]  # coarse -> fine scan step per pass


# The five axes optimised by the HillClimb process, in scan order. Angular
# axes carry their own (smaller-numbered) step schedule expressed in mdeg.
DEFAULT_AXES: tuple[AxisSpec, ...] = (
    AxisSpec("Align_X1", "um", sigma=140.0, step_schedule=(100.0, 50.0, 25.0, 10.0)),
    AxisSpec("Align_Y1", "um", sigma=120.0, step_schedule=(100.0, 50.0, 25.0, 10.0)),
    AxisSpec("Align_Y2", "um", sigma=95.0, step_schedule=(100.0, 50.0, 25.0, 10.0)),
    AxisSpec("Align_Pitch2", "mdeg", sigma=55.0, step_schedule=(40.0, 20.0, 10.0, 4.0)),
    AxisSpec("Align_Yaw2", "mdeg", sigma=60.0, step_schedule=(40.0, 20.0, 10.0, 4.0)),
)

SAMPLES_PER_SIDE = 3  # 7-point line scan (center +/- 3 steps), matching 100/600
DARK_POWER_MW = 0.02  # residual TIA dark reading with no coupling


class SweepHealth(str, Enum):
    """Per-sweep verdict used to colour the dashboard and flag failures."""

    OK = "ok"
    EDGE = "edge"          # peak sat at the scan edge -> range too small
    FLAT = "flat"          # no meaningful power change this pass
    NOISY = "noisy"        # no single defensible peak (ties / non-concave)
    REGRESSION = "regression"  # the pass ended below where it started

    @property
    def label(self) -> str:
        return {
            SweepHealth.OK: "Clean peak",
            SweepHealth.EDGE: "Edge peak",
            SweepHealth.FLAT: "No change",
            SweepHealth.NOISY: "Noisy",
            SweepHealth.REGRESSION: "Regressed",
        }[self]

    @property
    def color(self) -> str:
        return {
            SweepHealth.OK: "#2e9e5b",
            SweepHealth.EDGE: "#e8a12b",
            SweepHealth.FLAT: "#9aa3ad",
            SweepHealth.NOISY: "#8e5bd0",
            SweepHealth.REGRESSION: "#d64545",
        }[self]

    @property
    def is_problem(self) -> bool:
        return self in (SweepHealth.EDGE, SweepHealth.NOISY, SweepHealth.REGRESSION)


# --- Records -----------------------------------------------------------------


@dataclass(frozen=True)
class ScanSample:
    """One commanded axis position and its measured TIA2 power."""

    position: float
    power: float


@dataclass(frozen=True)
class AxisSweep:
    """One axis line scan at one step size (a single cell in the matrix)."""

    order: int          # global sweep index (0-based)
    pass_index: int     # coarse->fine pass (matrix row)
    axis_index: int     # which axis (matrix column)
    axis_name: str
    unit: str
    step: float
    start_position: float
    start_power: float
    samples: tuple[ScanSample, ...]
    best_position: float
    best_power: float
    fit_position: float | None
    fit_power: float | None
    health: SweepHealth

    @property
    def positions(self) -> tuple[float, ...]:
        return tuple(sample.position for sample in self.samples)

    @property
    def powers(self) -> tuple[float, ...]:
        return tuple(sample.power for sample in self.samples)

    @property
    def peak_index(self) -> int:
        powers = self.powers
        return max(range(len(powers)), key=powers.__getitem__)

    @property
    def gain(self) -> float:
        """Change in power over the pass (measured best minus starting)."""
        return self.best_power - self.start_power


@dataclass(frozen=True)
class ScanRun:
    """A full optimisation run: many axis sweeps over several passes."""

    name: str
    axes: tuple[AxisSpec, ...]
    sweeps: tuple[AxisSweep, ...]
    target_power: float
    scenario: str = "custom"
    notes: str = ""
    step_levels: tuple[float, ...] = field(default_factory=tuple)

    @property
    def n_passes(self) -> int:
        return len(self.step_levels)

    @property
    def final_power(self) -> float:
        return self.sweeps[-1].best_power if self.sweeps else 0.0

    @property
    def best_power(self) -> float:
        return max((sweep.best_power for sweep in self.sweeps), default=0.0)

    def best_so_far(self) -> list[float]:
        """Running maximum of measured power across the whole history."""
        running: list[float] = []
        current = -math.inf
        for sweep in self.sweeps:
            current = max(current, sweep.best_power)
            running.append(current)
        return running

    def sweep_at(self, pass_index: int, axis_index: int) -> AxisSweep | None:
        for sweep in self.sweeps:
            if sweep.pass_index == pass_index and sweep.axis_index == axis_index:
                return sweep
        return None

    def problems(self) -> list[AxisSweep]:
        return [sweep for sweep in self.sweeps if sweep.health.is_problem]


# --- Peak maths --------------------------------------------------------------


def parabolic_vertex(
    positions: tuple[float, ...],
    powers: tuple[float, ...],
) -> tuple[float, float] | None:
    """Return the (position, power) vertex of a concave parabola fit.

    Returns ``None`` when the samples do not describe a single downward-opening
    parabola (so the caller can treat the scan as unbracketed / noisy).
    """

    if len(positions) < 3:
        return None
    matrix = [[pos * pos, pos, 1.0] for pos in positions]
    coeffs = _least_squares_quadratic(matrix, list(powers))
    if coeffs is None:
        return None
    a, b, _c = coeffs
    if a >= -1e-12:  # not concave -> no interior maximum
        return None
    vertex_x = -b / (2.0 * a)
    lo, hi = min(positions), max(positions)
    if not lo <= vertex_x <= hi:
        return None
    vertex_y = a * vertex_x * vertex_x + b * vertex_x + _c
    return vertex_x, vertex_y


def _least_squares_quadratic(
    matrix: list[list[float]],
    rhs: list[float],
) -> tuple[float, float, float] | None:
    """Solve the 3x3 normal equations for a quadratic least-squares fit."""

    ata = [[0.0] * 3 for _ in range(3)]
    atb = [0.0] * 3
    for row, target in zip(matrix, rhs):
        for i in range(3):
            atb[i] += row[i] * target
            for j in range(3):
                ata[i][j] += row[i] * row[j]
    return _solve_3x3(ata, atb)


def _solve_3x3(
    matrix: list[list[float]],
    rhs: list[float],
) -> tuple[float, float, float] | None:
    augmented = [row[:] + [rhs[i]] for i, row in enumerate(matrix)]
    for col in range(3):
        pivot_row = max(range(col, 3), key=lambda r: abs(augmented[r][col]))
        if abs(augmented[pivot_row][col]) < 1e-15:
            return None
        augmented[col], augmented[pivot_row] = augmented[pivot_row], augmented[col]
        pivot = augmented[col][col]
        augmented[col] = [value / pivot for value in augmented[col]]
        for other in range(3):
            if other == col:
                continue
            factor = augmented[other][col]
            augmented[other] = [
                cell - factor * augmented[col][idx]
                for idx, cell in enumerate(augmented[other])
            ]
    return augmented[0][3], augmented[1][3], augmented[2][3]


def classify_sweep(
    samples: tuple[ScanSample, ...],
    start_power: float,
    best_power: float,
    fit: tuple[float, float] | None,
    *,
    flat_fraction: float = 0.05,
) -> SweepHealth:
    """Assign a health verdict to one completed line scan."""

    powers = [sample.power for sample in samples]
    span = max(powers) - min(powers)
    reference = max(abs(best_power), abs(start_power), DARK_POWER_MW)

    # Net power loss over the pass is always a failure, regardless of shape.
    if best_power < start_power - flat_fraction * reference:
        return SweepHealth.REGRESSION

    # A nearly flat pass (already converged on this axis) is benign, and must
    # be recognised before the noise/peak shape checks so that tiny wiggles on
    # a converged lobe are not mislabelled as noise.
    if span < flat_fraction * reference:
        return SweepHealth.FLAT

    peak_index = max(range(len(powers)), key=powers.__getitem__)
    if peak_index in (0, len(powers) - 1):
        return SweepHealth.EDGE

    interior_maxima = [
        i
        for i in range(1, len(powers) - 1)
        if powers[i] > powers[i - 1] and powers[i] > powers[i + 1]
    ]
    if fit is None or len(interior_maxima) > 1:
        # No single downward parabola -> the peak is not defensible.
        return SweepHealth.NOISY

    return SweepHealth.OK


# --- Simulation --------------------------------------------------------------


SCENARIOS: tuple[str, ...] = ("healthy", "edge_peak", "regression", "noisy")

SCENARIO_LABELS: dict[str, str] = {
    "healthy": "Healthy convergence",
    "edge_peak": "Edge peak (range too small)",
    "regression": "Regression / lost signal",
    "noisy": "Noisy / low SNR",
}


@dataclass
class _AxisState:
    spec: AxisSpec
    optimum: float
    position: float


def _objective(states: list[_AxisState], peak_power: float) -> float:
    """Noiseless 5-D Gaussian coupling model in absolute power (mW)."""

    exponent = 0.0
    for state in states:
        delta = (state.position - state.optimum) / state.spec.sigma
        exponent += delta * delta
    return DARK_POWER_MW + peak_power * math.exp(-0.5 * exponent)


def simulate_run(
    scenario: str = "healthy",
    *,
    seed: int = 7,
    axes: tuple[AxisSpec, ...] = DEFAULT_AXES,
    peak_power: float = 1.85,
) -> ScanRun:
    """Generate a plausible five-axis coordinate-ascent optimisation run.

    ``scenario`` selects a healthy run or one of three characteristic failure
    modes so the visualiser can be shown distinguishing good scans from bad.
    """

    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; choose from {SCENARIOS}")

    rng = random.Random(seed)
    noise_fraction = {"healthy": 0.0035, "edge_peak": 0.006, "regression": 0.012, "noisy": 0.08}[
        scenario
    ]

    # Starting misalignment per axis (fraction of sigma). edge_peak starts one
    # axis so far out that the coarse range cannot bracket its optimum.
    states: list[_AxisState] = []
    for index, spec in enumerate(axes):
        optimum = rng.uniform(-0.2, 0.2) * spec.sigma
        offset_scale = 1.05 if scenario == "healthy" else rng.uniform(1.1, 1.8)
        offset = offset_scale * spec.sigma
        offset *= 1.0 if rng.random() < 0.5 else -1.0
        if scenario == "edge_peak" and index == 2:
            offset = 4.9 * spec.sigma  # optimum beyond the coarse + medium windows
        states.append(_AxisState(spec=spec, optimum=optimum, position=optimum + offset))

    # A regression fault: partway through the run the coupled signal collapses
    # (e.g. a lens slips in its tweezer), so every later pass reads far lower
    # power and can never recover to the best value already seen.
    collapse_order = 8 if scenario == "regression" else None

    n_passes = len(axes[0].step_schedule)
    sweeps: list[AxisSweep] = []
    order = 0
    prev_peak = peak_power
    for pass_index in range(n_passes):
        for axis_index, state in enumerate(states):
            step = state.spec.step_schedule[pass_index]
            collapsed = collapse_order is not None and order >= collapse_order
            effective_peak = peak_power * (0.5 if collapsed else 1.0)
            sweep = _simulate_sweep(
                states=states,
                axis_index=axis_index,
                pass_index=pass_index,
                order=order,
                step=step,
                effective_peak=effective_peak,
                start_peak=prev_peak,
                noise_fraction=noise_fraction,
                rng=rng,
            )
            sweeps.append(sweep)
            state.position = sweep.fit_position if sweep.fit_position is not None else sweep.best_position
            prev_peak = effective_peak
            order += 1

    step_levels = tuple(axes[0].step_schedule)
    notes = _run_notes(scenario, sweeps)
    return ScanRun(
        name=SCENARIO_LABELS.get(scenario, scenario),
        axes=axes,
        sweeps=tuple(sweeps),
        target_power=peak_power + DARK_POWER_MW,
        scenario=scenario,
        notes=notes,
        step_levels=step_levels,
    )


def _simulate_sweep(
    *,
    states: list[_AxisState],
    axis_index: int,
    pass_index: int,
    order: int,
    step: float,
    effective_peak: float,
    start_peak: float,
    noise_fraction: float,
    rng: random.Random,
) -> AxisSweep:
    state = states[axis_index]
    center = state.position
    # The pass "starts" from the last power the optimiser believed it had, so a
    # mid-run signal collapse shows up as a within-pass loss (a regression).
    start_power = _objective(states, start_peak)

    positions = tuple(
        center + offset * step
        for offset in range(-SAMPLES_PER_SIDE, SAMPLES_PER_SIDE + 1)
    )
    samples: list[ScanSample] = []
    saved = state.position
    for position in positions:
        state.position = position
        clean = _objective(states, effective_peak)
        noise = rng.gauss(0.0, noise_fraction * effective_peak)
        samples.append(ScanSample(position=position, power=max(DARK_POWER_MW * 0.5, clean + noise)))
    state.position = saved

    sample_tuple = tuple(samples)
    peak_index = max(range(len(samples)), key=lambda i: samples[i].power)
    best_position = samples[peak_index].position
    best_power = samples[peak_index].power

    fit = parabolic_vertex(
        tuple(sample.position for sample in sample_tuple),
        tuple(sample.power for sample in sample_tuple),
    )
    fit_position = fit[0] if fit is not None else None
    fit_power = fit[1] if fit is not None else None

    health = classify_sweep(sample_tuple, start_power, best_power, fit)
    return AxisSweep(
        order=order,
        pass_index=pass_index,
        axis_index=axis_index,
        axis_name=state.spec.name,
        unit=state.spec.unit,
        step=step,
        start_position=center,
        start_power=start_power,
        samples=sample_tuple,
        best_position=best_position,
        best_power=best_power,
        fit_position=fit_position,
        fit_power=fit_power,
        health=health,
    )


def _run_notes(scenario: str, sweeps: list[AxisSweep]) -> str:
    problems = [sweep for sweep in sweeps if sweep.health.is_problem]
    if not problems:
        return "Every pass improved cleanly and bracketed an interior peak."
    parts = []
    for sweep in problems:
        parts.append(f"{sweep.axis_name} @ {sweep.step:g}{sweep.unit}: {sweep.health.label}")
    return "; ".join(parts)


def diagnose(run: ScanRun) -> str:
    """Return a one-line plain-language verdict for the whole run."""

    problems = run.problems()
    reached = run.final_power / run.target_power if run.target_power else 0.0
    headline = f"Final TIA2 {run.final_power:.3f} mW ({reached * 100:.0f}% of target)."
    if not problems:
        return f"OK - {headline} No failed passes."
    kinds = sorted({sweep.health.label for sweep in problems})
    return f"CHECK - {headline} {len(problems)} flagged pass(es): {', '.join(kinds)}."
