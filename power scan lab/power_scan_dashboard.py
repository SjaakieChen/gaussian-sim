"""Matplotlib dashboard for the 5-axis TIA2 power-scan history.

The dashboard answers one question at a glance: *did this optimisation run go
well, and if not, which pass and axis went wrong?* It has two coordinated
regions:

* a full-width **convergence** trace across the whole run, with the coarse to
  fine passes shaded as bands so the multiple step sizes are obvious; and
* a tidy **axis x step-size matrix** of the individual line scans, one cell per
  (pass, axis), each outlined in its health colour so a bad scan jumps out.

Rendering is backend-agnostic (works headless with Agg, or embedded in Tk).
"""

from __future__ import annotations

from collections.abc import Sequence

from matplotlib.figure import Figure
from matplotlib.gridspec import GridSpecFromSubplotSpec
from matplotlib.lines import Line2D
from matplotlib.patches import FancyBboxPatch

from power_scan_history import ScanRun, SweepHealth, diagnose

# A calm, modern palette. One stable colour per axis column.
AXIS_COLORS = ("#2f6fb0", "#2f9e7f", "#c98a1b", "#9b5bd0", "#d4607a")
INK = "#1f2933"
MUTED = "#7b8794"
GRID = "#d8dee6"
PANEL_BG = "#ffffff"
FIG_BG = "#f5f7fa"
BEST_LINE = "#12324f"
SWEEP_LINE = "#9fb3c8"
TARGET_LINE = "#94a3b8"


def build_figure(
    run: ScanRun,
    *,
    normalize: bool = False,
    visible_axes: Sequence[int] | None = None,
    visible_passes: Sequence[int] | None = None,
    figure: Figure | None = None,
) -> Figure:
    """Render ``run`` into ``figure`` (created if not supplied) and return it."""

    axis_indices = list(visible_axes) if visible_axes is not None else list(range(len(run.axes)))
    pass_indices = (
        list(visible_passes) if visible_passes is not None else list(range(run.n_passes))
    )
    axis_indices = axis_indices or list(range(len(run.axes)))
    pass_indices = pass_indices or list(range(run.n_passes))

    if figure is None:
        figure = Figure(figsize=(15.0, 9.0), dpi=110)
    figure.clear()
    figure.set_facecolor(FIG_BG)

    n_rows = len(pass_indices)
    n_cols = len(axis_indices)

    outer = figure.add_gridspec(
        nrows=2,
        ncols=1,
        height_ratios=[1.9, max(1.0, 1.15 * n_rows)],
        hspace=0.3,
        left=0.075,
        right=0.985,
        top=0.885,
        bottom=0.085,
    )

    _draw_convergence(figure.add_subplot(outer[0]), run, axis_indices)
    _draw_matrix(figure, outer[1], run, axis_indices, pass_indices, normalize)
    _draw_header(figure, run)
    _draw_health_legend(figure)
    return figure


# --- Header ------------------------------------------------------------------


def _draw_header(figure: Figure, run: ScanRun) -> None:
    verdict = diagnose(run)
    ok = verdict.startswith("OK")
    figure.text(
        0.065,
        0.965,
        "Power Scan History",
        fontsize=19,
        fontweight="bold",
        color=INK,
        ha="left",
        va="center",
    )
    figure.text(
        0.065,
        0.933,
        f"5-axis TIA2 coordinate ascent  \u2014  {run.name}",
        fontsize=11,
        color=MUTED,
        ha="left",
        va="center",
    )
    badge_color = "#2e9e5b" if ok else "#d4763a"
    figure.text(
        0.985,
        0.955,
        verdict,
        fontsize=10.5,
        color="white",
        ha="right",
        va="center",
        bbox={
            "boxstyle": "round,pad=0.5",
            "facecolor": badge_color,
            "edgecolor": "none",
        },
    )


# --- Convergence panel -------------------------------------------------------


def _draw_convergence(ax, run: ScanRun, axis_indices: Sequence[int]) -> None:
    ax.set_facecolor(PANEL_BG)
    sweeps = [s for s in run.sweeps if s.axis_index in set(axis_indices)]
    if not sweeps:
        return
    orders = [s.order + 1 for s in sweeps]
    sweep_power = [s.best_power for s in sweeps]

    # Coarse -> fine pass bands (this is where the "multiple step sizes" read).
    per_pass = len(run.axes)
    for pass_index, step in enumerate(run.step_levels):
        left = pass_index * per_pass + 0.5
        right = left + per_pass
        if pass_index % 2 == 0:
            ax.axvspan(left, right, color="#eef2f7", zorder=0)
        ax.text(
            left + per_pass / 2.0,
            0.965,
            f"Pass {pass_index + 1} \u00b7 {step:g} \u00b5m",
            transform=ax.get_xaxis_transform(),
            ha="center",
            va="top",
            fontsize=8.5,
            color=MUTED,
            zorder=1,
        )

    ax.axhline(run.target_power, color=TARGET_LINE, ls="--", lw=1.2, zorder=2)
    ax.text(
        orders[0],
        run.target_power,
        f"target {run.target_power:.2f} mW",
        color=MUTED,
        fontsize=8.5,
        va="bottom",
        ha="left",
    )

    best_so_far = run.best_so_far()
    best_by_order = {s.order: b for s, b in zip(run.sweeps, best_so_far)}
    ax.plot(
        orders,
        [best_by_order[s.order] for s in sweeps],
        color=BEST_LINE,
        lw=2.6,
        zorder=3,
        label="Best so far",
        solid_capstyle="round",
    )
    ax.plot(
        orders,
        sweep_power,
        color=SWEEP_LINE,
        lw=1.4,
        zorder=3,
        label="Per-pass power",
    )
    for sweep, order, power in zip(sweeps, orders, sweep_power):
        ax.scatter(
            order,
            power,
            s=46,
            color=sweep.health.color,
            edgecolor="white",
            linewidth=0.8,
            zorder=4,
        )

    ax.set_xlim(0.5, len(run.sweeps) + 0.5)
    top = max(run.target_power, max(sweep_power)) * 1.16
    ax.set_ylim(bottom=0.0, top=top)
    ax.set_ylabel("TIA2 power (mW)", fontsize=10, color=INK)
    ax.set_xlabel("Scan number (5 axes per pass, coarse \u2192 fine)", fontsize=10, color=INK)
    ax.grid(True, axis="y", color=GRID, lw=0.7)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=9)
    ax.legend(
        loc="lower right",
        frameon=False,
        fontsize=9,
        ncol=2,
    )


# --- Scan matrix -------------------------------------------------------------


def _draw_matrix(figure, subplot_spec, run, axis_indices, pass_indices, normalize) -> None:
    n_rows = len(pass_indices)
    n_cols = len(axis_indices)
    inner = GridSpecFromSubplotSpec(
        nrows=n_rows,
        ncols=n_cols,
        subplot_spec=subplot_spec,
        hspace=0.62,
        wspace=0.3,
    )

    global_lo, global_hi = _global_power_range(run, axis_indices, pass_indices)

    for row, pass_index in enumerate(pass_indices):
        for col, axis_index in enumerate(axis_indices):
            ax = figure.add_subplot(inner[row, col])
            sweep = run.sweep_at(pass_index, axis_index)
            is_top = row == 0
            is_left = col == 0
            is_bottom = row == n_rows - 1
            _draw_scan_cell(
                ax,
                sweep,
                normalize=normalize,
                power_range=(global_lo, global_hi),
                axis_color=AXIS_COLORS[axis_index % len(AXIS_COLORS)],
                column_title=run.axes[axis_index].name if is_top else None,
                row_title=(
                    f"Pass {pass_index + 1}\n{run.step_levels[pass_index]:g} \u00b5m"
                    if is_left
                    else None
                ),
                show_xlabel=is_bottom,
            )


def _global_power_range(run, axis_indices, pass_indices):
    values = []
    axis_set, pass_set = set(axis_indices), set(pass_indices)
    for sweep in run.sweeps:
        if sweep.axis_index in axis_set and sweep.pass_index in pass_set:
            values.extend(sweep.powers)
    if not values:
        return 0.0, 1.0
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        hi = lo + 1.0
    pad = 0.08 * (hi - lo)
    return lo - pad, hi + pad


def _draw_scan_cell(
    ax,
    sweep,
    *,
    normalize,
    power_range,
    axis_color,
    column_title,
    row_title,
    show_xlabel=True,
) -> None:
    ax.set_facecolor(PANEL_BG)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    for spine in ("left", "bottom"):
        ax.spines[spine].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=7)
    ax.grid(True, color=GRID, lw=0.5)
    ax.set_axisbelow(True)

    if column_title:
        ax.text(
            0.5,
            1.34,
            column_title,
            transform=ax.transAxes,
            ha="center",
            va="bottom",
            fontsize=10.5,
            color=INK,
            fontweight="semibold",
        )
    if row_title:
        ax.text(
            -0.42,
            0.5,
            row_title,
            transform=ax.transAxes,
            ha="right",
            va="center",
            fontsize=9,
            color=INK,
            fontweight="semibold",
        )

    if sweep is None:
        ax.text(0.5, 0.5, "\u2014", transform=ax.transAxes, ha="center", va="center", color=MUTED)
        ax.set_xticks([])
        ax.set_yticks([])
        return

    rel = [p - sweep.start_position for p in sweep.positions]
    powers = list(sweep.powers)

    def scale(value: float) -> float:
        if not normalize:
            return value
        lo, hi = power_range
        return (value - lo) / (hi - lo) if hi > lo else 0.0

    powers_plot = [scale(p) for p in powers]

    # Parabola fit curve (smooth) if this scan bracketed a peak.
    if sweep.fit_position is not None and sweep.fit_power is not None:
        curve = _fit_curve(sweep)
        if curve is not None:
            xs, ys = curve
            ax.plot(xs, [scale(y) for y in ys], color=axis_color, lw=1.4, alpha=0.55, zorder=2)

    ax.plot(rel, powers_plot, color=axis_color, lw=0.9, alpha=0.35, zorder=2)
    ax.scatter(rel, powers_plot, s=20, color=axis_color, edgecolor="white", linewidth=0.6, zorder=3)

    # Chosen peak marker (fit vertex if available, else best sample).
    peak_pos = sweep.fit_position if sweep.fit_position is not None else sweep.best_position
    peak_power = sweep.fit_power if sweep.fit_power is not None else sweep.best_power
    ax.axvline(peak_pos - sweep.start_position, color=sweep.health.color, lw=1.2, ls=":", zorder=2)
    ax.scatter(
        [peak_pos - sweep.start_position],
        [scale(peak_power)],
        marker="*",
        s=130,
        color=sweep.health.color,
        edgecolor="white",
        linewidth=0.7,
        zorder=5,
    )

    if not normalize:
        ax.set_ylim(*power_range)
    else:
        ax.set_ylim(-0.05, 1.08)

    # Health-tinted rounded frame + compact caption.
    _outline_cell(ax, sweep.health.color)
    gain = sweep.gain
    sign = "+" if gain >= 0 else "\u2212"
    ax.text(
        0.5,
        1.04,
        f"{sweep.health.label}   \u0394{sign}{abs(gain):.2f} mW",
        transform=ax.transAxes,
        ha="center",
        va="bottom",
        fontsize=7.8,
        color=sweep.health.color,
        fontweight="semibold",
    )

    if show_xlabel:
        ax.set_xlabel(f"\u0394 position ({sweep.unit})", fontsize=8, color=MUTED, labelpad=2)
    ax.locator_params(axis="x", nbins=4)
    ax.locator_params(axis="y", nbins=4)


def _fit_curve(sweep):
    lo = min(sweep.positions)
    hi = max(sweep.positions)
    # Reconstruct the concave parabola from three well-spaced sample points.
    xs = sweep.positions
    ys = sweep.powers
    from power_scan_history import parabolic_vertex  # local import avoids cycle at top

    vertex = parabolic_vertex(xs, ys)
    if vertex is None:
        return None
    # Fit a,b,c again for drawing the smooth curve.
    n = 40
    a, b, c = _quadratic_coeffs(xs, ys)
    if a is None:
        return None
    curve_x = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    rel_x = [x - sweep.start_position for x in curve_x]
    curve_y = [a * x * x + b * x + c for x in curve_x]
    return rel_x, curve_y


def _quadratic_coeffs(xs, ys):
    from power_scan_history import _least_squares_quadratic  # reuse solver

    matrix = [[x * x, x, 1.0] for x in xs]
    coeffs = _least_squares_quadratic(matrix, list(ys))
    if coeffs is None:
        return None, None, None
    return coeffs


def _outline_cell(ax, color) -> None:
    frame = FancyBboxPatch(
        (0.0, 0.0),
        1.0,
        1.0,
        boxstyle="round,pad=0.012,rounding_size=0.05",
        transform=ax.transAxes,
        facecolor="none",
        edgecolor=color,
        linewidth=1.6,
        clip_on=False,
        zorder=6,
    )
    ax.add_patch(frame)


# --- Legend ------------------------------------------------------------------


def _draw_health_legend(figure) -> None:
    handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="none",
            markersize=9,
            markerfacecolor=health.color,
            markeredgecolor="white",
            label=health.label,
        )
        for health in (
            SweepHealth.OK,
            SweepHealth.FLAT,
            SweepHealth.EDGE,
            SweepHealth.NOISY,
            SweepHealth.REGRESSION,
        )
    ]
    figure.legend(
        handles=handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.005),
        ncol=5,
        frameon=False,
        fontsize=9,
        handletextpad=0.4,
        columnspacing=1.6,
    )


def save_dashboard(run: ScanRun, path: str, **kwargs) -> str:
    """Render ``run`` to an image file and return the path (headless helper)."""

    figure = build_figure(run, **kwargs)
    figure.savefig(path, facecolor=figure.get_facecolor(), bbox_inches="tight")
    return path


if __name__ == "__main__":  # pragma: no cover - manual render helper
    import sys

    from power_scan_history import simulate_run

    scenario = sys.argv[1] if len(sys.argv) > 1 else "healthy"
    out = sys.argv[2] if len(sys.argv) > 2 else f"scan_{scenario}.png"
    save_dashboard(simulate_run(scenario, seed=9), out)
    print(f"wrote {out}")
