# Migration V9 Reviewed Vision Workflow

Read these repository-root files before copying or editing machine-facing files:

```text
MACHINE_CONFIGURATION.md
COMMON_MISTAKES.md
```

Also read `MOTION_SAFETY_AUDIT.md` and `TRANSITION_LOGIC.md` in this folder -
the latter is the full derivation for the placement math summarized below.

V9 replaces migration_v8 with three changes, all in one pass:

1. **No YASE popups anywhere.** Every `DisplayExtdSelectionDialog` (the
   per-position move-confirm, the per-capture image gate, and the
   move-apply confirm) has been removed from the generator
   (`tools/generate_v9_yase.py`). The descriptive text those dialogs used to
   show is still displayed, just via non-blocking `DisplayStatus`, so the
   operator still sees stage/target/delta/predicted-time - it just never
   blocks manual positioning. Every real safety check (fiducial validation,
   stage allowlist, bounded deltas, timeout budget, convergence caps,
   collision ordering, pose-staleness) is untouched and still fails closed;
   none of it ever depended on the popups. The operator's act of running a
   specific guarded subsequence after manual positioning is now the
   confirmation.
2. **Real vision-derived placement**, implementing `TRANSITION_LOGIC.md`
   instead of migration_v8's fixed-rebase transition targets (see
   "Placement Math" below).
3. **Review UI swap.** `open_v9_vision_review_ui()` now launches
   `tools/vision_role_setter.py`'s zoom/hand-drawn review mode instead of the
   old `vision_recognition_lab.VisionRecognitionLab` lab. Same
   `vision_session_payload()`-shaped output contract, so
   `review_and_record_capture()` needed no changes.

The active V9 machine interface is
`python_vision_geometry.v9_offset_workflow`.

## Operator Entry Point

For a normal complete run, start:

```text
SUB_v9_vision_workflow\SUB_V9MainWorkflow_Guarded.xseq
```

Do not rerun the memory initializer between normal steps. Reinitializing clears
the active records, history, convergence state, and anchored transition plans.

## Independent Subsequence Types

- `SUB_V9MoveToPosition_*.xseq`: move to one hardcoded standard position and
  apply its zoom/exposure/illumination. No dialog; a status line shows the
  planned move before it runs.
- `SUB_V9ArmCalibration_tower_{1,2}_ReadOnly.xseq`: day-to-day arm
  calibration (`TRANSITION_LOGIC.md`'s Step 1/Step 3). Run after manually
  engaging the vacuum at position `1.1`/`3.1`. Takes a picture first (for the
  operator's own record), then reads the live tower X/Z directly and records
  `today_actual - default` into memory as `arm_calibration_offset`. See
  "Known Follow-Up Items" - this offset is recorded but not yet applied
  anywhere automatically.
- `SUB_V9CaptureReviewRecord_*_ReadOnly.xseq`: query the pose, grab the
  image, query the pose again, and open the review UI. Taking the picture is
  the first physical action after only the fiducial check and re-applying
  the position's exposure/illumination - no popup gates it.
- `SUB_V9OffsetCorrection_*_Guarded.xseq` / `SUB_V9Converge_*_Guarded.xseq`:
  unchanged in kind from migration_v8 - bounded slow corrections from the
  latest reviewed capture, repeated until convergence, divergence, a bound
  rejection, or eight attempts.
- `SUB_V9TransitionMove_*_Guarded.xseq`: either a camera-only reconfiguration
  (rebased fixed defaults, unchanged from v8) or a vision-computed placement
  move (new - see below). Both are driven by the same generic
  `next_transition_move` command; the `kind` field on each
  `TRANSITION_SPECS` entry selects which.
- `SUB_V9FinalVerification_ReadOnly.xseq`: verify both final ball centers
  and their spacing without moving hardware.

These pieces are independently runnable after manual positioning: every
subsequence validates against memory-file content plus a current-pose-matches-
recorded-pose check, never against "did MainWorkflow call me in order."
Camera-only manual adjustment between subsequence runs needs no special
support - every capture subsequence re-anchors with a fresh grab. Whether the
operator can jog the camera *while* the review UI's subprocess window is open
is untested; the safe fallback that always works is to cancel the review,
adjust manually, and rerun the same capture subsequence.

## Placement Math (replaces migration_v8's fixed-rebase transitions)

Ball 1's chain, mirrored for ball 2 (`2.x` -> `4.x`, roles `ball_1_* ->
ball_2_*`):

```text
2.1 (coarse capture 2.1.1, converges X/Z)
  -> 2.1_to_2.2  [vision_chip_edge_and_trench_drop]
       Step 1: top view, move ball center to the chip edge (machine X)
       Step 2: side view, drop to 100 um above the trench floor (machine Y)
       X completes before Y (never drag the ball sideways while lowered).
2.2 (captures 2.2.1 confirmation, 2.2.2 refined-zoom re-look reusing 2.6's
     camera settings - replaces 2.2.1 as the side-view measurement basis)
  -> 2.2_to_2.3  [vision_rise_and_clear_laser]
       Step 1: side view, rise to 100 um above the chip (measured fresh from
               2.2.2, not 2.2.1)
       Step 2: top view, clear the laser rectangle in Z - above it for ball 1,
               below it for ball 2 (opposite-side pickup tube)
       Y completes before Z.
2.3 (capture 2.3.1 confirmation)
  -> 2.3_to_2.4 -> 2.4 (capture 2.4.1) -> 2.4_to_2.5 -> 2.5 (capture 2.5.1,
     converges fine X/Z)              [camera_only, no vision math]
  -> 2.5_to_final  [vision_final_descent]
       Settles Y to the tracked value from 2.2.2 down to 0 (ball center level
       with the trench top / laser surface), using the analytically-tracked
       Y position - no fresh side-view capture, since the chain never
       revisits the side view after 2.2.2.
```

There is **no separate final `2.6`/`4.6.2` revisit** - `2.2.2`/`4.2.2` already
capture the precise, `2.6`-zoom side view early, at zero extra motion cost.
`verify_final_geometry()` sources its Y measurement from that tracked value,
not a fresh capture.

Implemented in `python_vision_geometry/v9_offset_workflow.py`:
`chip_edge_x_move`, `trench_drop_y_move`, `trench_rise_y_move`,
`clear_laser_z_move`, `final_descent_y_move`, `right_short_edge_feature`
(always the right short edge of the laser rectangle - deliberately different
from `selected_rectangle_short_edge()`'s ball-proximal rule, since a
transition needs a physical anchor that doesn't shift with the ball).

## Capture Review And Memory

The review UI (`tools/vision_role_setter.py`'s review mode) preloads the
prior session's selections. The operator can, per required role:

- confirm the preloaded detection;
- draw a new ROI and pick a different auto-detected shape;
- hand-draw a shape directly;
- assign or change the feature role.

Then: **Submit review** (writes the reviewed session and closes), **Cancel
review** (no memory update), or - for the two coarse captures `2.1.1`/`4.1.1`
only - **Skip - assume aligned**.

Re-recording the same capture ID moves the old active record into history and
invalidates all downstream correction plans, convergence states, transitions,
and final verification.

## Canonical Axes

```text
image right                 -> positive machine_x_um -> Align_X*
image up                    -> positive machine_z_um -> Align_Z*
mirror-corrected vertical   -> machine_y_um          -> Align_Y*
```

## Motion Policy

- Standard approaches and vision-computed transitions use medium velocities;
  offset corrections use slow velocities. No close-to-chip sequence uses a
  fast velocity.
- Before every generated `MoveStage`, V9 rejects a predicted duration above
  `40 s`, leaving a `5 s` margin below the observed `45 s` axis-wait timeout.
- Every move is bounded (`MaxSingleMoveUm`), stage-allowlisted, and
  fiducial-gated - independent of the popup removal above.
- Python does not directly move hardware; YASE `MoveStage` is the only
  motion boundary.

## Known Follow-Up Items

Flagged explicitly rather than guessed at, since this is a physical-motion
system:

- **Arm calibration is recorded but not applied.** `record_arm_calibration`
  stores `arm_calibration_offset[tower]` in memory, but nothing yet adds that
  offset to the hardcoded absolute `2.1`/`4.1` standard-position targets that
  `TRANSITION_LOGIC.md` says need it. Until this is wired in, the day-to-day
  drift calibration is informational only.
- **Two unspecified clearance constants.** `CLEAR_OF_LASER_RECTANGLE_UM`
  (how far "just above"/"just below" the laser rectangle actually is, in the
  `2.2_to_2.3`/`4.2_to_4.3` Z-clear step) uses a placeholder default
  (150 um) - `TRANSITION_LOGIC.md` itself flags this as not yet specified.
  Confirm against the real machine before relying on it.
- **Move ordering safety** (X-before-Y-drop, Y-rise-before-Z-clear) follows
  from the existing generic transition sort key, but per
  `TRANSITION_LOGIC.md`, still needs confirming against the real machine.
- **Photo needed at `3.1`** (`pickup_ball_2_vac`) before the ball-2 arm
  calibration reference can be used - none exists yet.
- Everything in `MOTION_SAFETY_AUDIT.md`'s "Remaining Machine-Side Checks"
  still applies unchanged (soft limits, clearance-Y safety, collision
  envelopes, axis sign confirmation via small guarded moves).

## Commissioning Boundary

Repository validation covers Python tests, XML parsing, and configured
settings. It is not physical machine validation. Actual correction signs,
soft limits, collision clearance Y, gripper/trench/camera swept volumes, wait
timing, camera stability tolerance, and mirror Y behavior must be
commissioned with guarded small moves on the target machine before
operational use.
