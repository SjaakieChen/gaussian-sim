# Alignment Lab optimization: when to halve the step and when to stop

Generated 2026-08-30 from the repository's default two-ball-lens Alignment Lab model. This is an offline simulation report, not cleanroom commissioning evidence.

## Decision in one picture

![Efficiency versus robustness](07_efficiency_vs_robustness.png)

The simulated power hill is dominated by two steep **common-motion** modes and two much flatter **differential-motion** modes. A single global step size therefore answers two very different questions: the steep modes need early refinement, while the flat modes often produce changes below the measurement uncertainty even when the balls remain geometrically displaced.

Under the strongest hypothetical stress condition in this report, the best robustness-first result was **Quadratic trust region** with a 100% success rate and 392 median camera frames. The complete grid used 826 median frames. The eager pattern policy used 244 frames and succeeded in 72% of runs; confidence guarding used 272 frames with 80% success; the directly benchmarked pattern-to-quadratic hybrid used 354 frames with 98% success.

## What the Alignment Lab hill actually looks like

The model maximum is **77.4854 mW**. The report uses the machine coordinate roles throughout: Alignment Lab internal `z` is **Machine X**, the optical/propagation axis; internal `x` is **Machine Z**, the horizontal transverse axis; and internal `y` is **Machine Y**, the vertical transverse axis. The four optimized coordinates are therefore `(Z1, Y1, Z2, Y2)` offsets from the model's nominal ball poses. No absolute stage origin or extra sign inversion is introduced.

![Native central slices](01_native_zy_slices.png)

These familiar central slices are individually narrow, but they hide the strong correlation between the balls.

![Principal-mode slices](02_principal_mode_slices.png)

![Principal-mode profiles](03_eigenmode_profiles.png)

| Mode | log-power curvature (1/um^2) | half-power half-width (um) | Direction |
| --- | --- | --- | --- |
| Z common | -2.589 | 0.73 | Z1 -0.710, Y1 +0.000, Z2 -0.704, Y2 +0.000 |
| Y common | -0.47762 | 1.70 | Z1 +0.000, Y1 +0.715, Z2 -0.000, Y2 +0.700 |
| Y differential | -0.0088224 | 12.54 | Z1 -0.000, Y1 -0.700, Z2 +0.000, Y2 +0.715 |
| Z differential | -0.0016186 | 29.27 | Z1 +0.704, Y1 -0.000, Z2 -0.710, Y2 +0.000 |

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

Success means the final **true Alignment Lab power** is at least 99% of the model maximum. "Frames after target" measures how much work the algorithm spends proving it is done after its accepted state first reaches that level.

| Condition | Algorithm | Success | Median final power | Median frames | Median frames after target |
| --- | --- | --- | --- | --- | --- |
| Ideal | Complete 81-cell grid | 98% | 99.653% | 1488 | 658 |
| Ideal | Pattern: eager halve/stop | 98% | 99.614% | 408 | 146 |
| Ideal | Pattern: confidence guarded | 98% | 99.614% | 412 | 150 |
| Ideal | Hybrid pattern then quadratic | 100% | 99.996% | 576 | 516 |
| Ideal | SPSA paired gradient | 12% | 96.577% | 120 | 40 |
| Ideal | Quadratic trust region | 100% | 99.997% | 616 | 532 |
| Ideal | Bayesian trust region | 92% | 99.879% | 456 | 304 |
| 0.1% peak-power noise | Complete 81-cell grid | 95% | 99.589% | 1156 | 330 |
| 0.1% peak-power noise | Pattern: eager halve/stop | 92% | 99.595% | 285 | 82 |
| 0.1% peak-power noise | Pattern: confidence guarded | 95% | 99.542% | 302 | 94 |
| 0.1% peak-power noise | Hybrid pattern then quadratic | 100% | 99.972% | 384 | 324 |
| 0.1% peak-power noise | SPSA paired gradient | 12% | 97.312% | 140 | 40 |
| 0.1% peak-power noise | Quadratic trust region | 100% | 99.955% | 392 | 336 |
| 0.1% peak-power noise | Bayesian trust region | 85% | 99.828% | 304 | 228 |
| 0.5% noise + 0.5%/100-frame drift | Complete 81-cell grid | 72% | 99.264% | 826 | 330 |
| 0.5% noise + 0.5%/100-frame drift | Pattern: eager halve/stop | 72% | 99.325% | 244 | 84 |
| 0.5% noise + 0.5%/100-frame drift | Pattern: confidence guarded | 80% | 99.325% | 272 | 90 |
| 0.5% noise + 0.5%/100-frame drift | Hybrid pattern then quadratic | 98% | 99.852% | 354 | 260 |
| 0.5% noise + 0.5%/100-frame drift | SPSA paired gradient | 18% | 97.843% | 120 | 40 |
| 0.5% noise + 0.5%/100-frame drift | Quadratic trust region | 100% | 99.868% | 392 | 280 |
| 0.5% noise + 0.5%/100-frame drift | Bayesian trust region | 78% | 99.608% | 285 | 152 |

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
- Each optimization sample contains 2 simulated camera frames.
- Per-run diagnostic ceiling: 1600 samples; reaching it is reported as budget exhaustion, not convergence.
- Monte Carlo repetitions: 8 per starting-situation and measurement-condition pair.
- Raw results: [benchmark_runs.csv](benchmark_runs.csv)
- Aggregate results: [benchmark_summary.csv](benchmark_summary.csv)
- Hill matrix and representative histories: [analysis_details.json](analysis_details.json)
- Reproduction script: [benchmark_power_hill.py](../benchmark_power_hill.py)

The report evaluates optimization logic against the repository model only. It does not establish real camera noise, physical drift, stage backlash, machine limits, or safe motion parameters.
