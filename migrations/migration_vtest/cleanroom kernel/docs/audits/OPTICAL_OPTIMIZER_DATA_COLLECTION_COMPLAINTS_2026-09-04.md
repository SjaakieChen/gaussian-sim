# Optical optimizer data-collection complaints and next-trial requirements

Date: 2026-09-04

Historical-status note (2026-09-06): this investigation records the optimizer
revision that preceded schema 12 / strategy implementation 5. Its references
to schema 10, implementation 3, and the seven former algorithms are retained as
diagnostic history; none of those strategy identifiers is callable now.

Status: investigation and implementation specification only. This document does not authorize machine motion, invent a motion tolerance, or claim physical commissioning.

## Purpose

The current retained data cannot separate algorithm quality, ROI choice, camera/laser state, time drift, anchor bias, and the physical coupling surface. The next trial must make those effects identifiable before a more sophisticated optimizer is trusted.

The quantitative evidence is in:

- `alignment lab/optimization_analysis/report_2026-09-04_retained_machine_data/REPORT.md`
- `alignment lab/optimization_analysis/report_2026-09-04_retained_machine_data/analysis_details.json`
- `alignment lab/optimization_analysis/report_2026-09-04_retained_machine_data/input_manifest.csv`

Historical sessions are schema 9 / strategy implementation 2. Active code is schema 10 / implementation 3. Historical results are offline diagnostic evidence, not validation of the live revision.

## Immediate conclusion

Do not compare historical algorithms by their reported absolute scores or final coordinates.

- 1194/1204 primary frames contain saturated ROI pixels.
- Four different ROIs were used in the six September `laser_fix` sessions.
- Re-scoring each of six retained initial images with every ROI gives a median per-image largest/smallest score ratio of 1.67.
- At one unchanged requested origin and one unchanged ROI, score rose 25.5x in 35 seconds immediately after the camera-setting transition.
- One demo sample contains exposure 1015 in one frame and 2030 in the other; the following spatial probe was captured at 6090.
- The accepted complete-session coordinates differ by 1.85-6.54 um, with 91.5% of between-result spread in differential ridge modes.
- Alignment Lab defaults to axial gaps 39/200/39 um; the combined run records 89/150/39 um.
- The September active fine/refined and coarse laser anchor zeros disagree by up to 196.9 um in stored coordinates. That is an anchor-systematic warning, not measured physical ball motion.

## P0 complaints: fix before an algorithm comparison

### OPT-DATA-001 -- Saturated measurements are accepted as optimizer scores

Evidence:

- Hybrid: 410/420 frames contain saturated pixels.
- Every frame in each of the other five primary sessions contains saturated pixels.
- Per-session score-versus-saturated-fraction Spearman correlation is 0.918-0.978.
- Every frame in the historical 1D evaluator reaches pixel value 255.

Why it matters:

Clipping destroys exposure linearity and can create flat tops, edge-dominated responses, and false gradients. A fit to clipped camera texture cannot establish the physical coupling shape.

Required implementation:

- Add a fixed-pose exposure preflight before optimization.
- Record histogram/percentiles and saturated-pixel count for every frame.
- Mark a sample invalid before it reaches an optimizer if the commissioned saturation gate fails.
- Until a hot-pixel policy and threshold are measured, use the conservative data-collection default that any unexplained ROI clipping fails the trial measurement.
- Do not silently reduce exposure during an optimizer trajectory. A changed exposure begins a new condition block.

Acceptance check:

Every score used for a decision is linked to frames that pass the declared saturation/linearity rule, and the rule/value are stored in the session contract.

### OPT-DATA-002 -- The primary score is not flux or coupled optical power

Evidence:

The score is the sum of every positive residual after an ROI-sized Gaussian blur, divided by `ROI area * 255`. The selected connected component is not what gets integrated. A formula-only test with identical ROI and exactly equal integrated, unsaturated Gaussian signal changes score by 10.7x when only spot width changes.

Why it matters:

The optimizer can prefer compact speckle, edges, noise, clipping, or movement of structure inside the ROI even if coupled flux is unchanged or worse.

Required implementation:

- Keep the existing high-pass score as a diagnostic, not the sole physical objective.
- Store at least: dark-subtracted integrated counts, exposure-normalized counts, background estimate, saturation, centroid, area/shape diagnostics, and contemporaneous reference-channel power when available.
- Choose the decision metric only after a fixed-pose exposure-linearity and repeatability study against the actual desired output (preferably calibrated or relative coupled optical power).
- Version the complete formula and all preprocessing constants.

Acceptance check:

The chosen primary metric is monotonic over the commissioned unsaturated exposure range and repeatable at fixed pose; shape-only changes at equal flux are explicitly quantified.

### OPT-DATA-003 -- ROI changes alter both score scale and objective

Evidence:

The September primary sessions use four ROIs. Each of six retained initial frames was re-scored across them; the six per-image largest/smallest score ratios range from 1.13 to 1.68x, with median 1.67x. ROI size changes both the denominator and Gaussian-blur sigma.

Required implementation:

- Freeze one comparison ROI for a declared experiment/crossover set.
- Store ROI coordinates, dimensions, an ROI-definition version, and a digest in every sample/decision/result.
- Treat any ROI edit as a new experimental condition. Do not compare its raw scores with the previous condition.
- Retain lossless full frames or a sufficiently padded lossless crop so all candidates can be re-scored later with one common ROI.
- Add an offline ROI-sensitivity panel before approving a new score method.

Acceptance check:

Every algorithm trial in one comparison set has byte-identical ROI metadata, or every retained frame has been re-scored offline under one common ROI.

### OPT-DATA-004 -- Camera settings can change inside a two-frame sample

Evidence:

One retained demo sample spans exposure readbacks 1015 and 2030; the next probe is at 6090. Current validation requires finite readback fields but does not reject disagreement between frames or a recent setting transition.

Required implementation:

- Read settings before and after each grab.
- Require all frames in a sample to have the same expected exposure and illumination readbacks.
- First validate or fix the setting-timestamp semantics: retained timestamps can advance on reads even when the readback value is unchanged, so they are not presently reliable value-change clocks.
- Record trustworthy setting-command, acknowledgement, and actual-value-change times; use those to reject frames acquired before the data-derived stabilization interval.
- Return `invalid_measurement_settings_changed`; never submit such a sample to a strategy.
- Persist the rejected frames and reason for audit.

Acceptance check:

A test that deliberately changes exposure between frames produces an invalid sample and no optimizer observation.

### OPT-DATA-005 -- Warm-up and slow drift are not characterized

Evidence:

At the same requested origin and same ROI, the first hybrid score rose from 0.0003986 to 0.010173 in 35 seconds. The initial settings transition was approximately exposure/illumination `24955 / 0.9 / 0.9 / 0.3` to `1000 / 0 / 0 / 0`; the setup dwell is 50 ms.

Required implementation:

- After any laser, exposure, illumination, camera-pose, or ROI change, run a no-motion fixed-pose stationarity series.
- Estimate warm-up duration, autocorrelation, drift slope, and variance from that series.
- Determine dwell/discard counts from measured stabilization rather than assuming 50 ms is sufficient.
- Record the stability test and link it to each optimization session.
- Add laser current/output, reference power, wavelength/spectrum, polarization state, source temperature, and other available source telemetry. If a field is unavailable, record `unavailable`, not an invented value.

Acceptance check:

Optimization cannot start until the declared stability criterion passes; the criterion, observations, and timestamps are retained.

### OPT-DATA-006 -- Two adjacent frames do not measure the relevant uncertainty

Evidence:

Two-frame median is the arithmetic mean and its MAD is half the frame difference. It measures sub-second variation but misses the observed tens-of-seconds nonstationarity and cannot characterize minute-scale drift. The median within-sample ratio is 1.056; same-block center brackets have a larger tail.

Required implementation:

- Make frames-per-sample configurable and start the characterization trial with at least five frames.
- Spread some replicate frames across the measured correlation time rather than capturing only back-to-back frames.
- Store each frame timestamp and never keep only the aggregate.
- Use a robust estimate with a confidence interval and heteroscedastic noise model.

Acceptance check:

The reported sample uncertainty predicts held-out fixed-pose repeat measurements over the time interval relevant to one probe block.

### OPT-DATA-007 -- Most raw optimizer frames cannot be reprocessed

Evidence:

Historical optimizer sessions normally retain only initial/final BMPs. Intermediate metadata remain, but the raw pixels needed to test a new ROI or metric do not.

Required implementation:

- Retain every lossless ROI crop plus enough padding to support alternate background/ROI calculations.
- Prefer retaining the lossless full frame when storage allows.
- Store source path, SHA-256, pixel type, dimensions, camera ID, and frame sequence.
- Define an explicit retention policy and verify referenced files exist before sealing a session.

Acceptance check:

An offline replay can reproduce every recorded metric from retained pixels within the declared numeric precision.

## P0 complaints: motion/time attribution

### OPT-DATA-008 -- No explicit per-probe settling measurement or delay

Evidence:

The generated optical path performs `MoveStage`, waits for axis completion, records the move, and then captures. There is no explicit post-motion delay or settling measurement. The final pose receives a fresh position readback but no fresh optical score.

Required implementation:

- Measure post-move score/readback versus time at multiple move sizes and approach directions.
- Derive the settle rule from those data.
- Record command time, axis-finished time, readback time, capture time, move distance, and approach direction.
- Standardize the final approach direction where safe and approved, or model it explicitly.
- Freshly remeasure optical score at the final selected pose.

Acceptance check:

Repeated arrival at one pose from opposite directions has a reported uncertainty; the dwell rule is linked to that experiment and every final result has a post-arrival optical remeasurement.

### OPT-DATA-009 -- Deterministic probe order aliases drift into a gradient

Evidence:

The pattern probe order is deterministic, and the historical evaluator scans center, the positive branch, center, the negative branch, center. Position and time are correlated.

Required implementation:

- Randomize or counterbalance mirrored `+/-` probe order within blocks.
- Interleave repeated center/reference measurements.
- Store the planned randomization seed and actual acquisition order.
- Fit position and time/reference drift jointly.

Acceptance check:

The same condition can be replayed with the stored order; reversing/counterbalancing order does not reverse the inferred gradient beyond its uncertainty.

### OPT-DATA-010 -- Algorithm, ROI, and wall-clock order are confounded

Evidence:

There is no repeated same-algorithm, same-start, same-ROI, same-settings experiment. Algorithms were run sequentially with condition changes.

Required implementation:

- Define an immutable `comparison_condition_id` containing chip, laser, start pose, camera pose/settings, ROI digest, anchor snapshot, score version, and strategy version.
- Randomize algorithm order within that condition.
- Repeat each algorithm enough times to estimate between-run variance; choose the final count from a pilot/power analysis rather than inventing confidence from one run.
- Restore and verify the same start before every trial.

Acceptance check:

Algorithm effect is estimable separately from order and condition in the recorded design matrix.

### OPT-DATA-011 -- A raw historical maximum is treated as one exact optimum

Evidence:

The ideal Alignment Lab model has flat differential modes. Complete-session returned positions vary by up to 6.54 um, with 91.5% of between-result spread in differential modes. Current final selection compares scores obtained at different times and ends with position readback only.

Required implementation:

- At the end, run a randomized top-K tournament containing the origin/anchor pose, best candidates, and repeated controls.
- Revisit candidates from counterbalanced approach directions.
- Report a power-equivalent region or position confidence set, not only one coordinate.
- If candidates are statistically indistinguishable, choose the minimum-motion/anchor-nearest candidate and record that policy.
- A two-ball graph-Laplacian/common-differential prior may regularize unsupported differential wander, but its strength must come from measured anchor/model uncertainty. Do not force differential offset to zero because real beam tilt may require it.

Acceptance check:

The declared best wins a held-out, interleaved remeasurement or is explicitly reported as tied; its final optical score is freshly measured.

## P1 complaints: coordinates and physical model

### OPT-DATA-012 -- The optimizer result is not bound to its combined-workflow anchors

Evidence:

The final-placement evidence contains active fine/refined and coarse laser anchor zeros, but the optimizer start/result does not bind an exact anchor snapshot/hash. In the September run, active-minus-coarse stored-zero differences are:

| Anchor | dX (um) | dZ (um) | dY (um) |
| --- | ---: | ---: | ---: |
| Ball 1 | +4.0918 | +6.8206 | +182.5007 |
| Ball 2 | +196.9247 | +2.7617 | -122.1479 |

The fine/refined reference/ball capture pairs changed Camera Y substantially. Current combined geometry has no commissioned Camera-Y registration correction for this use.

Required implementation:

- Store the exact coarse and active anchor records, source capture revisions, source image hashes, coordinate conventions, and camera poses in the optimizer session/start preset.
- Emit both absolute stage coordinates and signed laser-relative coordinates.
- State signs explicitly: `Machine Z from zero`, `Machine Y from zero`, and `Y-down = -Machine-Y delta`.
- Add pair-pose validation and a commissioned registration transform before combining captures taken at materially different camera pose/zoom.
- Until calibrated, propagate coarse-versus-active and registration disagreement as anchor uncertainty.

Acceptance check:

An independent replay reconstructs every reported laser-relative coordinate from the bound anchor snapshot. A changed/missing anchor or unregistered capture pair is rejected or prominently marked non-comparable.

### OPT-DATA-013 -- Alignment Lab geometry does not match the combined workflow

Evidence:

Alignment Lab default surface gaps are 39/200/39 um. The current combined run records 89/150/39 um: Ball 1 is shifted from center 289 to 339 um, while Ball 2 remains at 989 um. Changing only that geometry in the ideal model changes center power from 77.49 to 14.83 mW and steep-mode widths substantially. Those values are model outputs, not machine measurements.

Required implementation:

- Make Alignment Lab consume a versioned geometry snapshot from the combined run or an explicitly selected scenario.
- Record source/taper axial reference definitions and uncertainty.
- Reconcile the 50 um Ball-1 shift before applying old benchmark numbers.
- Treat source/taper lateral offset and angle as unknown nuisance parameters. Fit them only after stable unsaturated data exist.
- Do not automatically enable Machine X optimization; the current transverse optimizer cannot safely infer axial motion from these data.

Acceptance check:

Every simulation/report prints the exact geometry source and refuses to label a model as run-specific when required geometry/coordinate fields are missing.

### OPT-DATA-014 -- The decisive physical directions are not measured

Evidence:

The historical evaluator completed Z-common, Z-differential, and Y-common only. Y-differential is missing. It also uses saturated exposure 10010 and ordered branches. The 1D profiles cannot prove a 4D Gaussian or separable surface.

Required implementation:

- First repeat all four common/differential profiles under stable unsaturated conditions and randomized/counterbalanced order.
- Include repeated centers throughout and a held-out rescan.
- Use ranges adapted to observed curvature: steep common directions and broad differential directions need different ranges. Derive exact ranges from safe machine limits and pilot data; do not copy uncommissioned model widths into motion.
- Only after the 1D study, run a sparse randomized 4D design with interaction coverage.
- Compare log-quadratic, asymmetric/skew, spline, mixture, and time-aware robust GP models using time-blocked validation.

Acceptance check:

All four modes have unsaturated raw frames, repeats, uncertainty, and held-out predictive error. A Gaussian/non-Gaussian conclusion is tied to optical/reference-normalized data, not just image texture.

### OPT-DATA-015 -- Laser-to-waveguide angle is plausible but unidentifiable

Evidence:

The far hybrid result moves mainly in differential directions and, after the initial transient, achieves a higher camera score. Differential ball motion can steer a beam and could compensate source/taper angular mismatch. The same directions are also the flattest and most easily moved by noise/clipping.

Required implementation:

- In an unsaturated randomized tournament, compare the anchor pose, retained hybrid pose, and a near-anchor/Bayesian pose.
- Add independent beam centroid/angle or far-field information if available.
- Fit source and taper offset/tilt as nuisance parameters only if the far pose wins repeatably on an optical/reference metric.
- Preserve an explicit `unknown` value when no angle measurement exists.

Acceptance check:

A claimed tilt has an independent measurement or a repeatable predictive improvement on held-out optical data. No offset/angle is inferred only from one optimizer coordinate.

## P1 complaints: live contract and strategy audit

These are repository defects to resolve before trusting a schema-10 machine trial. They are not fixed by this document.

### OPT-DATA-016 -- Strategy assumptions do not match the anisotropic ridge

- Pattern methods are mostly shape-agnostic, but deterministic probe order aliases drift.
- Quadratic trust fits a local log quadratic without a required concavity/conditioning/adequacy gate.
- Bayesian trust uses a fixed isotropic squared-exponential kernel even though Alignment Lab predicts rotated common/differential widths spanning roughly 2-31 um for the combined geometry.

Required implementation:

- Keep the simple pattern method as a baseline.
- Add design-rank, condition, Hessian-definiteness, residual, and held-out adequacy checks before accepting a quadratic proposal.
- For a probabilistic model, use common/differential coordinates, anisotropic learned length scales, robust/heteroscedastic noise, and time/reference covariates. A Matern family is a reasonable hypothesis to validate, not a pre-proven truth.
- Fall back safely when model adequacy fails.

### OPT-DATA-017 -- Intermediate review behavior disagrees with operator documentation

The active code auto-approves intermediate `move`, `refine`, `repeat`, and `escalate` recommendations with `automatic_until_final`, while operator documentation says every completed block is reviewed. A transient block can redirect the path without inspection.

Required implementation:

- Choose and document one behavior explicitly: operator-reviewed blocks or declared automatic mode.
- If automatic, expose live stability/saturation/settings gates and an immediate stop path.
- Test documentation, UI text, event records, and generated XSEQ against the same policy.

### OPT-DATA-018 -- Schema-10 and best-score provenance are internally inconsistent

Confirmed active issues:

- The v10 schema includes `bestPositionScore` but its `schema_version` property is `const: 9`.
- `sessionStart` defines `comparison_roi` without requiring it.
- The session required list omits `rois` and `comparison_roi`, and the schema does not declare `software_provenance`, although active source emits all three.
- `best_position_score_record` can attach lighting/readback evidence from the geometrically closest sample rather than the exact measurements whose candidate/confirmation average produced the accepted score.
- `samples.csv` receives an export-time sequence, but the JSON sample used by the best-score lighting-evidence writer does not persist `sequence`, so `sample_sequence` is null there.

Required implementation:

- Correct and validate the v10 schema against every emitted record type.
- Make comparison condition, ROI, source/anchor provenance, and exact contributing sample IDs required.
- Bind accepted aggregate scores to all contributing frames/samples, not a nearest-pose surrogate.
- Add sequence identifiers at sample creation and preserve them through tables/results.

Acceptance check:

Every emitted v10 artifact validates against the v10 schema, and a result can trace its accepted score and settings to exact contributing frame hashes without a nearest-neighbor guess.

## Minimum future-trial sequence

1. **Offline metric/ROI replay:** use retained full images and synthetic equal-flux cases to reject obviously shape/ROI-biased metrics.
2. **No-motion camera/source characterization:** dark, laser-on, exposure sweep, setting transition, warm-up, and long fixed-pose time series.
3. **No-motion repeatability gate:** choose unsaturated settings and quantify the time correlation/reference normalization.
4. **Motion-settling characterization:** repeated return to one pose from both directions, with time-resolved readbacks and images.
5. **Four modal scans:** Z/Y common and differential, randomized/counterbalanced, repeated centers, held-out rescan.
6. **Candidate tournament:** anchor pose, retained hybrid pose, near-anchor/Bayesian pose, randomized and opposite-approach repeats.
7. **Algorithm crossover:** identical immutable condition, randomized algorithm order, repeated trials, final independent tournament.
8. **Only then:** select/tune a time-aware anisotropic optimizer or infer source/taper tilt.

Each phase must be separately operator-approved under the existing machine safety/limit/interlock procedures. Repository tests, replay, hashes, and this analysis do not substitute for supervised physical commissioning.

## Required data fields

At minimum, make these immutable or per-frame traceable:

- `experiment_id`, `comparison_condition_id`, `trial_id`, `randomization_seed`, run/session/algorithm/schema versions
- chip and laser identifiers; source current/output, reference power, wavelength/spectrum, polarization, temperatures, and explicit unavailable markers
- camera ID/pose/zoom, commanded settings, before/after readbacks, and validated command/acknowledgement/actual-value-change timestamps
- ROI coordinates/dimensions/version/digest; score formula/version/constants
- raw-frame/crop path, SHA-256, pixel type/dimensions, frame/sample/sequence IDs
- stage command/readback timestamps, target and actual pose, move distance, approach direction, axis-finished time, settle interval
- exact combined-anchor snapshot/hash, source capture IDs/revisions/hashes, coordinate conventions, coarse/active variants, registration status/uncertainty
- every raw metric, validity gate/result, rejection reason, aggregate estimate, uncertainty, and contributing frame IDs
- final candidate set, randomized revisit order, tie/selection rule, final fresh optical score and readback

## Stop conditions for a data-collection trial

Stop collecting optimizer decisions and preserve evidence if any of these occur:

- saturation or exposure-linearity gate fails;
- exposure/illumination changes within a sample or before stabilization;
- ROI/score/condition changes without a new condition ID;
- source/reference stability gate fails;
- required raw frame or hash cannot be retained;
- anchor snapshot is missing, changed, or uses an unregistered capture pair;
- stage readback/settling evidence fails the separately commissioned rule;
- schema/provenance validation fails.

These are data-validity stops. They do not replace the machine's existing motion interlocks, travel limits, collision checks, operator confirmations, or emergency procedures.
