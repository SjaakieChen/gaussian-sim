# Migration V21 changes - 2026-08-30

V21 supersedes V20 as the current staged package. V18 and V20 remain retained
historical predecessors. The package is a point-in-time copy of the active
Cleanroom deployment and is not hardware commissioning evidence.

## Unified optical optimizer

- Retires the separate exhaustive-grid and randomized-first-improvement
  entrypoints. The sole optimizer launcher remains
  `SUB_CleanroomOpticalAlignment_Guarded.xseq`.
- Uses schema 7 and strategy implementation 2 only. Old optimizer schemas,
  old strategy states, numeric strings, and fractional version values fail
  closed with `move_count: 0` before Python proposes motion.
- Shares seven deterministic strategies through
  `cleanroom_optical_strategies.py`: full grid, two pattern searches, the
  recommended pattern/quadratic hybrid, SPSA, quadratic trust, and Bayesian
  trust.
- Fixes Machine X and orders every conceptual probe as absolute
  `Align_Z1`, `Align_Y1`, `Align_Z2`, `Align_Y2` commands. YASE captures only
  after the final changed stage and records fresh readbacks after every move.
- Uses the exact `1 -> 0.5 -> 0.25 um` schedule, two frames per sample, a
  1600-sample ceiling, and measured readback coordinates for numerical fits.
- Separates `best_observed_pose` from operator-confirmed poses. Finish, Stop,
  Cancel, and restoration are completion-gated by explicit review of fresh
  four-stage readbacks; no uncommissioned numeric motion tolerance is claimed.
- Adds measured-only sparse current, accumulated overlay, Z/Y slice, and score
  history views. Later/finer cells draw over earlier/coarser measurements.

## Measured coupling-profile evaluation

- Adds the manual-only
  `SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq` and
  `cleanroom_optical_optimization_evaluation.py`.
- Uses schema 2 only and scans Z common, Z differential, Y common, and Y
  differential from an operator-confirmed good alignment.
- Requires operator-entered exactly divisible ranges, increments of at least
  `0.25 um`, four increments per arm, three frames per placement, and the
  1600-placement ceiling. No physical scan range default is invented.
- Plots actual readback displacement, individual frames, placement medians,
  MAD bars, centre drift, additive-offset Gaussian and quadratic fits, both
  residuals, log-score diagnostics, commanded/readback error, and off-mode
  motion. Fits never control machine motion or issue a model verdict.
- Defines differential as `(ball1_coordinate - ball2_coordinate)/2`. Its `2d`
  output is only a signed coordinate-difference change; the physical
  ball-separation sign remains uncommissioned.
- Normal completion and cancellation return to the original readback pose and
  require explicit operator confirmation of the restored readbacks.

## Other synchronized active changes

- Packages Manual Save contract 3, which rejects contract 2 and single-pose
  fallback requests while retaining its no-motion/no-light-write behavior.
- Synchronizes the active Combined workflow, detector/profile work, review UI,
  generator, preflight, movement documentation, and machine-configuration
  boundaries present in the active tree on the package date.
- Keeps the verified TMPython interpreter
  `Python_310_PYTHON_AUTOMATION_INTERPRETER`, `ParamIn`/`ParamOut`, literal
  stage allowlists, stage waits, fresh readbacks, and CAM_12 bridge.

## Commissioning boundary

Static inspection, package hashes, generated-file identity, offline simulation,
and repository tests do not establish physical signs, limits, repeatability,
clearance, illumination stability, scoring validity, or optimizer convergence.
The first machine use of V21 must be supervised.
