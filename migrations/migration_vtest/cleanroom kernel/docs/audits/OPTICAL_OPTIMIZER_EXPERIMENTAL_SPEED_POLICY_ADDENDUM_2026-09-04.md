# Experimental optimizer speed-policy addendum

Status: parallel experimental architecture only; not a change to the working
`cleanroom code` process and not machine commissioning evidence.

This file supplements the copied
`OPTICAL_OPTIMIZER_DATA_COLLECTION_COMPLAINTS_2026-09-04.md`.  The copied
complaints document is retained verbatim as the investigation record.  Where
that document proposes slower characterization gates, this addendum records
the deliberately faster policy selected for the experimental universal-YASE
implementation.

## Selected acquisition policy

- Optimizer contract schema: `11`.
- Strategy implementation: `4`.
- Default strategy: `pattern_bracketed_fast`; all seven schema-10 algorithms
  remain selectable through the copied strategy adapter.
- Raw-axis order: `Align_Z1`, `Align_Y1`, `Align_Z2`, `Align_Y2`.
- Step schedule: `2`, `1`, `0.5`, and `0.25 um`.
- Each block takes one centre-before frame, eight counterbalanced signed
  single-axis probe frames, and one centre-after frame.
- Only an initially promising best probe receives one additional independent
  confirmation frame.  A block therefore has 10 or 11 one-frame visits; it
  never takes five images at one position.
- The signed probe order is deterministic from the retained session seed and
  block serial.  Every axis has exactly one positive and one negative probe,
  with two axes positive-first and two negative-first.
- The bracket baseline is the mean of centre-before and centre-after.  The
  required improvement is `max(1e-6, abs(center_after - center_before))`.
  Both the original best-probe score and its confirmation must exceed baseline
  plus that improvement.  Otherwise the strategy halves the step; a failed
  `0.25 um` block stops at the last confirmed centre.

## Experimental camera and score policy

- Commanded exposure is `500`; `Illu_Coax`, `Illu_1`, and `Illu_2` are `0`.
- The post-setting delay remains `50 ms`.
- The four setting writes and their immediately following `50 ms` delay are
  one persisted `set_optics` action, preserving write-then-delay order without
  an extra Python round trip.
- Each optimizer frame uses one closed `capture_frame` action that performs
  the four fresh setting readbacks, one grab/write, and the ten post-capture
  stage readbacks in that exact order.
- Every visit uses score-definition v2. The full ROI definition is retained at
  session scope, and both its frame and sample record carry that bound
  session-ROI SHA-256 digest.
- Saturated fraction, brightness excess, centroid, blob area, bounding box,
  fill fraction, residual-weighted major/minor width, axis ratio, orientation,
  peak residual, image minimum, and image maximum are recorded as secondary
  diagnostics. They do not reject a frame, change exposure automatically, or
  add a new operator gate.
- A differing ROI digest is retained and marked non-comparable for analysis;
  it is not turned into a machine-execution stop.

## Coordinate policy

- When an exact same-run combined-workflow snapshot is available, both balls'
  full active and coarse X/Z and Y anchor records, conventions, source-document
  hash, snapshot hash, and source revision/hash fields actually present in the
  Combined evidence are copied into the optimizer session. Missing explicit
  registration status remains `unknown`.
- Relative coordinates are derived only as
  `Y_down = zero_machine_y_um - Align_Yn` and
  `Z_relative = Align_Zn - zero_machine_z_um`.
- Ball 1 and Ball 2 remain separate rough run-local frames.  No shared rigid
  transform or camera-pose registration correction is inferred.
- A missing, partial, or different-run snapshot leaves relative coordinates
  explicitly unavailable while absolute machine coordinates remain recorded.

The self-contained historical fixture for run
`20260903T112347_laser_fix` binds the finalized Combined anchor document and
same-run optimizer light-in start preset. It reconstructs Ball 1
`Y_down +0.0255323 um`, `Z -0.1343428 um` and Ball 2
`Y_down -0.0009245 um`, `Z +0.0150751 um`. These are start-preset coordinates,
not that older procedure's final optimized pose.

## Intentional difference from the complaint recommendations

The experiment prioritizes runtime speed and architectural parity.  It does
not implement five-frame samples, a warm-up/stationarity prerequisite,
saturation rejection, automatic exposure adjustment, or new setting-quality
stops.  Those remain valid future characterization recommendations in the
copied complaint document, not hidden claims about the quality of this faster
trial.  Existing machine interlocks, allowlists, limits, waits, and operator
controls are unaffected.
