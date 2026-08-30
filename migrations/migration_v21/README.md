# Migration V21 - Unified Cleanroom Optical Optimizer

This directory is the self-contained, hash-sealed V21 deployment package made
from the active Cleanroom tree on 2026-08-30. It carries the current Combined
R/B workflow, Manual Save contract 3, the unified schema-7 optical optimizer,
and the separate schema-2 common/differential profile evaluation.

V21 has repository/static evidence only. It has not commissioned stage signs,
limits, repeatability, optical scoring, or any motion on the physical machine.
Before deployment, stop TestMaster/YASE, replace both XSEQ directories exactly,
copy the runtime and reference files to their matching locations, recreate the
path-bound Python environment, run the package validator and preflight, then
perform supervised commissioning under `MACHINE_CONFIGURATION.md`.

Operational logs, manual-save images, Vision Lab authority data and galleries,
inspection output, caches, local environments, and transient machine state are
deliberately excluded.

## Packaged active Cleanroom code

This folder contains the active cleanroom implementation. The primary operator
sequence is `SUB_cleanroom_vision_workflow/SUB_CleanroomCombinedWorkflow_Guarded.xseq`.
It performs Ball 1, parks Ball 1, performs Ball 2, completes the existing final
placement in Ball 2 then Ball 1 order, shows the final inspection, and completes
the run.

This checkout has repository and offline validation only. It has not commissioned
the new sequence, autofocus lifecycle, or motion on the physical machine. Before
machine use, follow [MACHINE_CONFIGURATION.md](../MACHINE_CONFIGURATION.md) and verify TMPython/JSON
registration, limits/interlocks, velocity variables, camera signs, illumination,
and every move under supervision.

## Operator order

Run these generated sequences in order:

1. `SUB_CleanroomStartRun_ReadOnly.xseq`
2. `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
3. `SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq`
4. `SUB_CleanroomCombinedWorkflow_Guarded.xseq`

The individual Ball 1, Ball 2, and Final Placement XSEQs remain available as
development entry points. They are generated from the same workflow blocks as
Combined; Combined is the primary complete path.

`SUB_CleanroomOpticalAlignment_Guarded.xseq` is a separate experimental entry
point that the operator may start after final placement. It is not called by
Combined and does not rewrite the completed cleanroom-run record. It opens a
single setup UI with an initially unselected algorithm picker and one editable
grating-light ROI, then keeps timestamped evidence under
`log/cleanroom_optical_alignment`. Start remains disabled until both choices
are valid; Cancel exits before any optical-stage motion.

The optimizer fixes Machine X (the optical axis) and explores the Machine Z/Y
cross-section in ordered `(Z1, Y1, Z2, Y2)` coordinates. The seven registered
strategies are the complete 81-cell grid, eager and confidence-guarded pattern
search, the recommended pattern/quadratic hybrid, SPSA, quadratic trust region,
and Bayesian trust region. Every sample uses two fresh frames. The exact shared
step schedule is `1 -> 0.5 -> 0.25 um`; 0.25 um is the final algorithmic step so
refinement is always an exact halving. This repository does not establish that
0.25 um is a repeatable physical increment; it must be checked during supervised
machine commissioning.

The active optimizer contract is schema 7 only and strategy implementation 2
only. Schemas 4, 5, and 6 are rejected before any move is proposed; persisted
states from those contracts are not upgraded in place. Version fields must be
exact integer JSON numbers; numeric strings and
fractional values are rejected rather than coerced. Every observation keeps
both the requested normalized probe and the normalized coordinate calculated
from fresh `(Z1,Y1,Z2,Y2)` readbacks. The requested probe is used only for
identity/classification; gradients, quadratic fits, SPSA estimates, and
Bayesian acquisitions use the measured coordinate.

Score definition 2 keeps two named quantities from the same ROI. The optimizer
still decides with `positive_local_highpass_residual_fraction`, which measures
positive local high-pass residual per ROI pixel and 8-bit range. Evidence and
the profile diagnostic also retain
`border_median_positive_excess_mean_graylevel`, the mean positive pixel excess
above the ROI-border median. Neither is calibrated optical power, and changing
the score used for motion requires another explicit contract/version change.

Every completed decision block opens the same review window. It displays only
measured data: the current sparse 4D neighborhood, accumulated coarse-to-fine
overlay, measured Z/Y slices, score/stage history, probe class, threshold, gain,
and the algorithm recommendation. The only actions are Approve Recommendation,
Finish at Confirmed Best, and Cancel and Restore Original. A high unconfirmed
measurement is retained as `best_observed_pose` evidence but is never used as
the automatic final target. The 1600-sample ceiling is checked before a complete
block begins. Finish, Stop, and Cancel do not report completion immediately
after their final move: a second operator gate displays the fresh four-axis
readbacks and blocks completion until they are confirmed. Rejection enters the
existing zero-move error path; no recovery move or invented tolerance is used.

`SUB_cleanroom_manual/SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq`
is a separate, manually started profile diagnostic. From an operator-confirmed
good alignment it scans Z common, Z differential, Y common, and Y differential
one dimension at a time, using operator-entered ranges and increments of at
least 0.25 um. It takes three fresh frames per placement, records actual stage
and exposure/illumination readbacks, reviews each mode, and returns to the
starting pose on completion or cancellation.

The active evaluation contract is schema 2 only; schema 1 is rejected, and the
schema field is subject to the same exact-integer rule. Its restoration is also
completion-gated by explicit review of fresh readbacks.
Closing or rejecting that review is an error with no additional motion.
Differential `d` is the signed half-difference
`(ball1_coordinate - ball2_coordinate)/2`, so `2d` is stored as a coordinate-
difference change. It is not called physical separation because the physical
sign of the two positive stage directions has not been commissioned.

Its reports preserve individual frames and measured placement medians, then
overlay descriptive quadratic and offset-Gaussian fits with residuals and a
log-score diagnostic. They show both the optimizer's local high-pass score and
the independent border-median brightness-excess profile, including separate fit
residuals. These are measured camera quantities, not calibrated optical power;
the fits never select or propose a move.
Four one-dimensional profiles can reveal directional non-Gaussian behaviour
but cannot prove the full four-dimensional coupling is Gaussian or separable.

## Active capture names

There is no combined R+B recognition record and no runtime translation from an
old numeric capture name. `R` means rectangle/laser lines only. `B` means the
matching ball circle only.

| Logical view | Ball 1 | Ball 2 |
| --- | --- | --- |
| Coarse top | `2.1.1R` then `2.1.1B` | `6.1.1R` then `6.1.1B` |
| Coarse side | `2.1.2R` then `2.1.2B` | `6.1.2R` then `6.1.2B` |
| Wide side, visual only | `2.2.1` | `6.2.1` |
| Intermediate side | `3.1.1R` then `3.1.1B` | `7.1.1R` then `7.1.1B` |
| Refined side | `3.1.2R` then `3.1.2B` | `7.1.2R` then `7.1.2B` |
| Wide top | `4.1.1R` then `4.1.1B` | `8.1.1R` then `8.1.1B` |
| Half-zoom top | `4.1.2R` then `4.1.2B` | `8.1.2R` then `8.1.2B` |
| Fine top | `4.1.3R` then `4.1.4B` | `8.1.3R` then `8.1.4B` |

R and B each have their own image, revision, SHA-256, readbacks, Camera-Y
autofocus evidence, and accepted review. R records contain line roles only; B
records contain one ball role only.

## Recognition and autofocus lifecycle

Every recognition capture uses the same visible lifecycle:

```text
view movement for R, or inherited R pose for B
-> fresh unfocused image
-> R or B review UI with independent cyan and supported yellow
-> operator starts autofocus or adjusts the existing manual ROI
-> UI closes while YASE runs the existing Camera-Y autofocus
-> fresh same-ID image
-> the same UI recalculates and displays cyan/yellow
-> operator reviews and submits the focused measurement
```

Yellow seeds the autofocus box when it exists. If yellow is missing, the
existing editable ROI controls remain available. Detector status and confidence
are diagnostic display values; they do not create a motion or submission gate.
Starting autofocus returns `memory_updated = false`, so the pre-focus frame
cannot become accepted capture or movement evidence.

Cyan is always the independently segmented target. Yellow is fitted from that
cyan support and cannot replace it. See the
[cyan/yellow vision document](VISION_SYSTEM_CURRENT_STATE.md) for the
algorithms, assumptions, and current fragile points.

## R/B pose and measurement contract

R performs the existing camera/view setup. Its paired B step issues no Camera
X/Z, Zoom, or tower setup movement. B inherits the live Camera X/Z and Zoom;
only the existing Camera-Y autofocus may move during B.

R and B may finish autofocus at different Camera-Y values. The current
development contract deliberately ignores any resulting scale/registration
difference and combines raw pixels directly:

- rectangle lines and 500 um laser scale come from R;
- the matching ball center comes from B;
- anchors and camera-centering plans bind both capture revisions and hashes.

No new detector-confidence, identity, pair-pose, or supported-yellow motion
blocker was added. Existing run, revision, image-hash, preview-binding, stage,
move-count, wait, and readback safeguards remain in their existing locations.

## Intended movement changes

Only these two process changes were introduced:

1. Pre-fine rectangle viewing clearance is now 100 um:

   ```text
   Ball 1 Z target = rectangle top + 250 um radius + 100 um gap
   Ball 2 Z target = rectangle bottom - 250 um radius - 100 um gap
   ```

2. After `4.1.4B` and before Ball 2 entry, transition `4.2.0` commands exactly
   `Align_Z1 = current Align_Z1 + 500 um`. It moves no Ball 1 X/Y axis. Ball 2
   is never parked.

Final targets, final Ball 2 then Ball 1 order, final inspection pose/settings,
entry calculations, camera-centering signs, and all other movement formulas are
unchanged. The detailed sequence is in
[CLEANROOM_MOVEMENT_LOGIC.md](CLEANROOM_MOVEMENT_LOGIC.md).

## Evidence, defaults, and demos

### Modern Manual Save Position

`SUB_cleanroom_manual/SUB_CleanroomManualSavePosition_ReadOnly.xseq` is the
current contract-3 operator archive. It remains read-only: it performs no
`MoveStage` or `SetAnalogOut`. It reads the four live camera/light outputs,
queries all ten camera/tower/Zoom axes immediately before the CAM_12 grab,
queries the same ten axes immediately afterward, and archives both pose vectors
plus their observed after-minus-before difference. That difference is evidence
only; no invented drift threshold blocks the save.

The Python selector offers the current R/B capture IDs, calibration/approach
positions, final position `9.0`, and a custom label. Each archive contains the
lossless BMP copy, SHA-256 identity, schema-3 metadata, capture-contract
provenance where applicable, live settings, and the pose bracket. V21 packages
this exact contract-3 implementation; the retained V20 package remains on its
self-contained historical contract 2.

Only evidence already captured with the new R/B ID and current capture contract
can be operational evidence for that step. Old combined-name images are not
renamed or mapped. Therefore the active bundled standard-image folder currently
contains only the same-name visual captures `2.2.1.PNG` and `6.2.1.PNG`; new R/B
screens need new same-ID run evidence or manual saves.

The role setter, manual save choices, replay filter, cleanroom data, UI labels,
and measurement plan all use the new names. A changed chip process, Zoom,
camera resolution, or expected geometry requires a newly calibrated detector
profile; the detector must not silently reuse an incompatible size profile.

## Optical-alignment heatmaps

The separate optical-alignment review uses two compact, measured-data-only
heatmaps:

- **Current 4D heatmap:** Ball 2 Z/Y forms the outer 3 x 3 grid and Ball 1 Z/Y
  forms each inner 3 x 3 tile. Color is a monotonic-lightness viridis-style
  score scale. A cyan ring marks the centre, a white diamond marks the best
  measured cell, and separate cyan/orange arrows show the Ball 2 and Ball 1
  components of the ascent. Missing measurements are crossed out instead of
  being filled with predicted values.
- **Heatmap history:** every chronological camera measurement is one column.
  The first row is light score; the next four rows are signed Z1, Y1, Z2, and
  Y2 displacement. The score trace, best/latest lines, and magenta revisit
  disagreement markers make regression, wrong-axis motion, oscillation, and
  measurement drift visible without expanding the history into scrolling
  nested tiles. Hovering either heatmap reveals exact values.

The layout is based on dimensional stacking for discretized high-dimensional
fields, perceptually uniform sequential color guidance, and heatmap hover/path
patterns:

- https://dl.acm.org/doi/10.5555/949531.949568
- https://matplotlib.org/stable/users/explain/colors/colormaps.html
- https://plotly.com/python/hover-text-and-formatting/

These are review displays only. They do not fit or invent unmeasured cells and
do not change optimizer motion, convergence, or machine contracts.

## Generation and validation

Regenerate the active cleanroom artifacts:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\generate_cleanroom_yase.py"
```

Run repository preflight:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\python_env\cleanroom_preflight_check.py"
```

Run the cleanroom tests with a workspace-local temp folder:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --basetemp .pytest_tmp\combined_rb
```

Repository success proves generation, parsing, contracts, and offline behavior.
It does not prove physical clearance, focus quality, stage signs, controller
limits, or machine commissioning.

The [cleanroom documentation map](docs/README.md) identifies the owner of each
active contract and keeps dated audits separate from operating instructions.
