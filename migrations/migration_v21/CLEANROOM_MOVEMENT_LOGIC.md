# Current Combined Movement and Measurement Logic

The executable source of truth is `python_env/cleanroom_workflow.py`; generated
YASE comes from `tools/generate_cleanroom_yase.py`. This document describes only
the active cleanroom tree.

## Complete sequence

```text
require active run
require Ball 1 calibration
require Ball 2 calibration
Ball 1 entry
2.1.1R -> 2.1.1B -> 2.1.2R -> 2.1.2B
2.2.0 coarse transition -> 2.2.1 visual confirmation
3.1.1R -> 3.1.1B -> 3.1.2R -> 3.1.2B
4.1.0 rise and clear
4.1.1R -> 4.1.1B -> 4.1.2R -> 4.1.2B -> 4.1.3R -> 4.1.4B
4.2.0 Ball 1 Align_Z1 +500 um park
mark Ball 1 ready
Ball 2 entry
6.1.1R -> 6.1.1B -> 6.1.2R -> 6.1.2B
6.2.0 coarse transition -> 6.2.1 visual confirmation
7.1.1R -> 7.1.1B -> 7.1.2R -> 7.1.2B
8.1.0 rise and clear
8.1.1R -> 8.1.1B -> 8.1.2R -> 8.1.2B -> 8.1.3R -> 8.1.4B
mark Ball 2 ready
9.1.0 place Ball 2
9.2.0 place Ball 1
final camera inspection
9.3.0 complete run
```

The individual Ball 1 and Ball 2 sequences use the identical target blocks.
The separate Final Placement sequence uses the identical final-placement block.

## Movement ownership at R and B

R owns the existing view setup. Depending on the view this may include the
remembered Camera X/Z centering target, Camera Y seed, and Zoom. R never gains a
new movement formula from the split.

B inherits R's live Camera X/Z and Zoom and introduces no tower movement. B has
its own visible review and may independently move Camera Y through the existing
autofocus loop. There is no new R/B pose-comparison guard. Both R and B capture
fresh before/after stage and settings readbacks for evidence.

## Axis orders

| Phase | Axis order |
| --- | --- |
| Ball 1/Ball 2 chip entry | Y up, Z, X, Y down |
| Coarse trench transition | X, Z, Y |
| Rise and rectangle clearance | Y, X, Z |
| Ball 1 park `4.2.0` | Z only |
| Final placement | X, Z, Y |

Every generated move keeps the existing wait, fresh query, allowed-stage check,
move-count contract, and applied-readback record.

## Viewing clearance and park

The pre-fine rectangle viewing target uses the independently reviewed coarse R
rectangle frame and B ball measurement:

```text
Ball 1 target Z = reviewed rectangle top + 250 + 100 um
Ball 2 target Z = reviewed rectangle bottom - 250 - 100 um
```

This replaces the previous 50 um viewing gap with 100 um. It does not change
final placement.

After accepted `4.1.4B`, transition `4.2.0` reads the current pose and creates
one absolute move whose target is current `Align_Z1 + 500 um`. No Align_X1 or
Align_Y1 move is created. There is no Ball 2 park. The park happens before Ball
2 entry, so subsequent Ball 2 images are taken with Ball 1 moved away.

## R/B measurement combination

R and B remain separate evidence records. Calculations construct a temporary
in-memory session containing the R lines and B circle. That object is never
saved as a combined capture.

- Coarse top X/Z anchors combine the paired coarse-top R lines with B ball.
- Side Y anchors combine the paired side R lines with B ball.
- Camera predictions bind the source R and B revisions/hashes.
- Fine X/Z combines `4.1.3R` with `4.1.4B`, or `8.1.3R` with `8.1.4B`.
- The reviewed R 500 um line separation supplies top scale; the B circle radius
  is not used as scale.

Camera X/Z and Zoom are preserved, but Camera-Y autofocus differences are
deliberately ignored: raw R and B pixels are treated as one frame. This is a
known development assumption, not a newly verified geometric fact.

## Existing geometry and final placement

Side geometry still uses the lasing edge, air edge, and short edge. Their
lasing-to-air separation supplies the fixed 150 um scale. The lasing/short
intersection is `side_y_down_um = 0`; Machine Y has the opposite sign.

The coarse transition still aligns the ball center in Machine Z to the reviewed
laser bottom line. Fine top still uses the top/bottom long edges and left
reference line; the left reference is Machine X/source zero.

Final placement remains Ball 2 first and Ball 1 second. The final target values,
650 um center spacing, final camera pose, illumination preset, inspection UI,
and run completion checks are unchanged.

## Separate post-placement optical alignment

`SUB_CleanroomOpticalAlignment_Guarded.xseq` is not part of the complete
sequence above. It is a separately started commissioning tool that begins from
the current post-placement pose and stores separate evidence.

The initial UI requires an explicit algorithm and one editable grating-light
ROI. Machine X is the fixed optical axis; optimization is only in the Machine
Z/Y cross-section, ordered `(Z1, Y1, Z2, Y2)`. All seven strategies share the
exact `1 -> 0.5 -> 0.25 um` schedule, two fresh frames per sample, the measured
noise/drift threshold, and the 1600-sample complete-block budget guard.

Every completed decision block is reviewed. Multi-coordinate probes are one
conceptual measurement but YASE executes absolute targets in `Align_Z1`,
`Align_Y1`, `Align_Z2`, `Align_Y2` order and captures only after the final move.
The review shows measured-only sparse maps and overlays; unmeasured values are
never interpolated. Approve follows the strategy's move/refine/repeat/escalate/
stop recommendation, Finish uses only the best confirmed pose, and Cancel
restores the original post-placement pose. Contract schema 7 rejects every
older optimizer schema. Requested probe offsets remain as identities, while
every numerical strategy calculation uses offsets derived from fresh stage
readbacks. Finish/Stop/Cancel require explicit review of the final four-axis
readback; rejection stops through the zero-move error path. Python never moves hardware; the
generated YASE retains waits, fresh readbacks, and the literal four-stage
allowlist.

## Separate common/differential profile evaluation

`SUB_cleanroom_manual/SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq`
is independent from both Combined and the optimizer. The operator confirms the
current good-alignment centre, draws the grating ROI, and enters divisible
common/differential ranges and increments. The four scans are Z common
`(+Z1,+Z2)`, Z differential `(+Z1,-Z2)`, Y common `(+Y1,+Y2)`, and Y
differential `(+Y1,-Y2)`; Machine X is never proposed.

Here `d = (ball1_coordinate - ball2_coordinate)/2`. A differential placement
therefore changes that signed coordinate difference by `2d`. The software does
not call this a physical separation change: whether positive `2d` increases or
decreases real ball-to-ball separation depends on independently commissioned
positive directions, and that physical sign is currently uncommissioned.

Each mode follows centre, positive arm, centre, negative arm, centre with three
fresh frames per placement. A review can accept the measured profile, extend
it symmetrically using the existing increment, or cancel. Normal completion
and cancellation both schedule the original starting pose. Target/readback
error is recorded, then schema 2 requires a mandatory operator review of the
fresh readbacks. Confirmation accepts the return; rejection enters the
zero-move error path. No sub-micron acceptance tolerance is invented.

The saved PNG/CSV/JSON evidence plots actual modal readbacks and two explicitly
named camera responses: the optimizer's local high-pass score and ROI-border
brightness excess. Both receive visual quadratic and offset-Gaussian fits.
Those fits are never connected to motion and are not a model verdict.

## Validation boundary

Offline tests verify the generated order, stage allowlists, waits, readbacks,
new names, one Z-only park, 100 um constants, pair provenance, and unchanged
final order. They do not validate real focus response, physical clearance,
controller clamping, or machine signs. Those require supervised commissioning.
