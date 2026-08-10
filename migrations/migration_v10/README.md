# Migration V10 Reviewed Vision Workflow

Read these repository-root files before copying or editing machine-facing files:

```text
MACHINE_CONFIGURATION.md
COMMON_MISTAKES.md
```

Also read `MOTION_SAFETY_AUDIT.md` and `TRANSITION_LOGIC.md` in this folder -
the latter is the full derivation for the placement math summarized below.

V10 replaces migration_v8 with three changes, all in one pass:

1. **No YASE popups anywhere.** Every `DisplayExtdSelectionDialog` (the
   per-position move-confirm, the per-capture image gate, and the
   move-apply confirm) has been removed from the generator
   (`tools/generate_v10_yase.py`). The descriptive text those dialogs used to
   show is still displayed, just via non-blocking `DisplayStatus`, so the
   operator still sees stage/target/delta/predicted-time - it just never
   blocks manual positioning. Every real safety check (fiducial validation,
   stage allowlist, bounded deltas, timeout budget, one-pass acceptance gates,
   collision ordering, pose-staleness) is untouched and still fails closed;
   none of it ever depended on the popups. The operator's act of running a
   specific guarded subsequence after manual positioning is now the
   confirmation.
2. **Real vision-derived placement**, implementing `TRANSITION_LOGIC.md`
   instead of migration_v8's fixed-rebase transition targets (see
   "Placement Math" below).
3. **Review UI swap.** `open_v10_vision_review_ui()` now launches
   `tools/vision_role_setter.py`'s zoom/hand-drawn review mode instead of the
   old `vision_recognition_lab.VisionRecognitionLab` lab. Same
   `vision_session_payload()`-shaped output contract, so
   `review_and_record_capture()` needed no changes.

The active V10 machine interface is
`python_vision_geometry.v10_offset_workflow`.

## Operator Entry Points

Four stages, run in this order:

```text
1. SUB_v10_vision_workflow\SUB_V10EntryDailyCalibration_Guarded.xseq   (once per day)
2. SUB_v10_vision_workflow\SUB_V10EntryBall1Workflow_Guarded.xseq      (either order,
   SUB_v10_vision_workflow\SUB_V10EntryBall2Workflow_Guarded.xseq       independent)
3. SUB_v10_vision_workflow\SUB_V10EntryFinalPlacement_Guarded.xseq     (after both)
4. SUB_v10_vision_workflow\SUB_V10EntryFinalVerification_ReadOnly.xseq (after 3)
```

`SUB_V10EntryDailyCalibration_Guarded.xseq` (re)initializes v10 memory and then runs
`TRANSITION_LOGIC.md`'s Step 1/Step 3 arm calibration for both towers.
**It never moves either tower itself.** Before running it, manually position
and physically engage the vacuum on both towers - `1.1` for ball 1 on
`tower_1`, `3.1` for ball 2 on `tower_2` (optionally using
`SUB_V10MoveToPosition_1.0`/`1.1`/`3.0`/`3.1_....xseq` individually for a rough
approach, then fine-adjusting by hand). This is deliberate, not an
oversight: calibration measures how far today's real engaged position has
drifted from the stored default, so an automatic move to that same default
right before measuring would make every reading ~0 and defeat the whole
point. A guarded sequence also can't pause mid-run for manual jogging - a
modal popup would block the very manual controls it's asking the operator to
use (see `COMMON_MISTAKES.md` item 14), and a non-blocking status line
doesn't pause execution at all - so the manual positioning has to happen
*before* the sequence starts, not inside it.

**Run it exactly once per day, before either ball workflow.** Memory init
clears the active records, history, offset-acceptance state, and anchored
transition plans, so rerunning it mid-day would discard whichever ball's
progress has already been recorded. If a single tower's calibration needs
refreshing later the same day (for example after a dropped ball), manually
re-position and re-engage that tower, then rerun only that tower's
`SUB_V10ArmCalibration_tower_{1,2}_ReadOnly.xseq` directly - it updates just
the offset without reinitializing memory, and without needing the other
tower re-engaged too.

Ball 1 and ball 2 are separate guarded workflows - each tower picks up and
places its own ball independently, so either can be run on its own, in either
order, and rerunning one does not touch the other's recorded progress. Each
one calls `require_fresh_arm_calibration` first and fails closed (error
`38.0`) if its tower's calibration is missing or was not recorded today (UTC
calendar date), instead of silently reusing a stale offset. **Each ball
workflow stops after its `X.5.1` fine one-pass correction is accepted, holding ~100 um above its
final resting height - it does not do the final Y descent.** That last step
is deliberately not part of either ball's own workflow: it runs from
`SUB_V10EntryFinalPlacement_Guarded.xseq`, which settles *both* balls (`2.5_to_final`
then `4.5_to_final`) only once both ball workflows have reached their `X.5.1`
holding point. This keeps either ball from ever being seated at its exact
final height while the other ball's workflow might still be doing gross
motion nearby. Run `SUB_V10EntryFinalVerification_ReadOnly.xseq` last, once
`SUB_V10EntryFinalPlacement_Guarded.xseq` has completed; it validates that every
capture, accepted offset correction, and transition for *both* balls exists before reporting
a result.

## Independent Subsequence Types

- `SUB_V10MoveToPosition_*.xseq`: move to one hardcoded standard position and
  apply its zoom/exposure/illumination. No dialog; a status line shows the
  planned move before it runs.
- `SUB_V10ArmCalibration_tower_{1,2}_ReadOnly.xseq`: day-to-day arm
  calibration (`TRANSITION_LOGIC.md`'s Step 1/Step 3), called once per day
  from `SUB_V10EntryDailyCalibration_Guarded.xseq`. Run after manually engaging the
  vacuum at position `1.1`/`3.1`. Takes a picture first (for the operator's
  own record), then reads the live tower X/Y/Z directly and records
  `today_actual - default` into memory as `arm_calibration_offset`. The same
  Python record step also saves the picture and a metadata sidecar under
  `python_env/log/v10_recorded_evidence/arm_calibration/...`.
- `SUB_V10SavedEntryReferenceMove_tower_{1,2}_Guarded.xseq`: the first
  post-pickup move for each ball workflow. It reads today's live X/Y/Z pickup
  calibration record, adds the copied saved-position archive delta to the
  first V10 capture pose, and applies the resulting camera/zoom/tower targets
  through `SUB_V10ApplyApproachMove_Guarded`. Camera and zoom stay tied to
  the static V10 standard position; only the tower target is shifted by the
  saved pickup-to-first-capture delta.
- `SUB_V10EntrySavePosition_ReadOnly.xseq`: independent operator archive
  tool. It queries the current pose, reads live `cam_12_ExpTime`, `Illu_Coax`,
  `Illu_1`, and `Illu_2` with `GetAnalogOut`, grabs one CAM_12 BMP through the
  verified `IMAQWriteFile` bridge, then opens a subprocess Python UI for the
  operator to choose the V10 save label. It writes `image.bmp` plus
  `metadata.json` under
  `python_env/log/v10_saved_position_images/<save_label>/copy_###_<utc_time>/`
  and does not update standard positions, V10 memory, or calibration data.
- `SUB_V10CaptureReviewRecord_*_ReadOnly.xseq`: query the pose, grab the
  image, query the pose again, and open the review UI. Taking the picture is
  the first physical action after only the fiducial check and re-applying
  the position's exposure/illumination - no popup gates it. On successful
  record, Python copies the exact BMP and writes coordinate/lighting metadata
  under `python_env/log/v10_recorded_evidence/captures/...`.
- `SUB_V10OffsetCorrection_*_Guarded.xseq`: bounded slow correction from the
  latest reviewed capture. It plans at most one capture-derived X/Z correction,
  lets YASE apply the guarded move, then records offset acceptance from the
  reported post-move stage pose. There is no generated correction-repeat loop and no
  fresh post-move image in the main workflow.
- `SUB_V10TransitionMove_*_Guarded.xseq`: either a camera-only reconfiguration
  (rebased fixed defaults, unchanged from v8) or a vision-computed placement
  move (new - see below). Both are driven by the same generic
  `next_transition_move` command; the `kind` field on each
  `TRANSITION_SPECS` entry selects which.
- `SUB_V10EntryFinalVerification_ReadOnly.xseq`: verify both final ball centers
  and their spacing without moving hardware.
- `SUB_V10EntryDailyCalibration_Guarded.xseq`: the once-per-day entry point above -
  memory init plus both towers' Step 1/Step 3 arm calibration.
- `SUB_V10EntryBall1Workflow_Guarded.xseq` / `SUB_V10EntryBall2Workflow_Guarded.xseq`: the
  per-ball entry points above - a calibration-freshness gate
  (`require_fresh_arm_calibration`), the saved-entry reference move, then
  that ball's full
  capture/transition/one-pass-correction chain up to accepted `X.5.1` fine positioning. Does
  **not** include the `X.5_to_final` descent.
- `SUB_V10EntryFinalPlacement_Guarded.xseq`: the final Y descent for both balls,
  `2.5_to_final` then `4.5_to_final` - see "Operator Entry Points" above for
  why this is split out from the per-ball workflows.

These pieces are independently runnable after manual positioning: every
subsequence validates against memory-file content plus a current-pose-matches-
recorded-pose check, never against "did some orchestrator call me in order."
That is also what makes splitting ball 1 and ball 2 into separate workflows
safe: each one only ever reads/writes its own tower's captures, corrections,
and transitions, so running `SUB_V10EntryBall1Workflow_Guarded.xseq` and
`SUB_V10EntryBall2Workflow_Guarded.xseq` in either order, or rerunning just one of
them, cannot disturb the other ball's already-recorded progress. Camera-only
manual adjustment between subsequence runs needs no special support - every
capture subsequence re-anchors with a fresh grab. Whether the operator can jog
the camera *while* the review UI's subprocess window is open is untested; the
safe fallback that always works is to cancel the review, adjust manually, and
rerun the same capture subsequence.

## Placement Math (replaces migration_v8's fixed-rebase transitions)

Ball 1's chain, mirrored for ball 2 (`2.x` -> `4.x`, roles `ball_1_* ->
ball_2_*`):

```text
2.1 (coarse capture 2.1.1, one-pass X/Z correction)
  -> 2.1_to_2.2  [vision_trench_entry_xz_and_trench_drop]
       Step 1: top view, move ball center 50 um past the relevant trench side
               (machine X) and to the chip-edge level (machine Z)
       Step 2: side view, drop to 100 um above the trench floor (machine Y)
       top-view X/Z complete before Y (never drag the ball sideways while lowered).
2.2 (captures 2.2.1 confirmation, 2.2.2 refined side re-look using
     V10-native settings - replaces 2.2.1 as the side-view measurement basis)
  -> 2.2_to_2.3  [vision_rise_and_clear_laser]
       Step 1: side view, rise to 100 um above the chip (measured fresh from
               2.2.2, not 2.2.1)
       Step 2: top view, align the ball right edge to the laser rectangle's
               right short edge in X, and clear the laser rectangle in Z:
               ball 1 bottom surface 100 um above the rectangle top, ball 2
               top surface 100 um below the rectangle bottom
       Y completes before X/Z.
2.3 (capture 2.3.1 confirmation)
  -> 2.3_to_2.4 -> 2.4 (capture 2.4.1) -> 2.4_to_2.5 -> 2.5 (capture 2.5.1,
     one-pass fine X/Z correction)    [camera_only, no vision math]
     ^ SUB_V10EntryBall1Workflow_Guarded.xseq stops here (holding ~100 um above
       final height); SUB_V10EntryBall2Workflow_Guarded.xseq stops the same way
       at 4.5.1. Only once BOTH have reached this point:
  -> 2.5_to_final  [vision_final_descent, from SUB_V10EntryFinalPlacement_Guarded.xseq]
       Settles Y to the tracked value from 2.2.2 down to 0 (ball center level
       with the trench top / laser surface), using the analytically-tracked
       Y position - no fresh side-view capture, since the chain never
       revisits the side view after 2.2.2.
```

The chain has no separate final side-view revisit. `2.2.2`/`4.2.2` already
capture the precise refined side view early, at zero extra motion cost.
`verify_final_geometry()` sources its Y measurement from that tracked value,
not a fresh capture.

Implemented in `python_vision_geometry/v10_offset_workflow.py`:
`trench_entry_xz_move`, `trench_drop_y_move`, `trench_rise_y_move`,
`clear_laser_top_xz_move`, `final_descent_y_move`, `laser_rectangle_top_frame`,
`right_short_edge_feature`
(for laser-clearance anchoring, always the right short edge of the laser
rectangle - deliberately different from `selected_rectangle_short_edge()`'s
ball-proximal rule). Coarse trench entry uses the reviewed gross-ball diameter
for scale, `trench_side_left` / `trench_side_right` for machine X, and
`chip_reference` for machine Z.
Laser clearance, fine X/Z correction, and final verification use the laser rectangle's local
frame, so a slanted reviewed rectangle rotates the final ball-coordinate
measurement instead of being treated as an axis-aligned raster feature.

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
invalidates all downstream correction plans, offset-acceptance states, transitions,
and final verification.

Each successful capture record now has a durable evidence folder:

```text
D:\TestMasterData\Process\Python_Automation\python_env\log\v10_recorded_evidence\
|-- captures\<capture_id>\revision_###\
|   |-- image.bmp
|   `-- metadata.json
`-- arm_calibration\<tower>\recorded_<utc_time>\
    |-- image.bmp
    `-- metadata.json

D:\TestMasterData\Process\Python_Automation\python_env\log\v10_saved_position_images\
`-- <save_label>\copy_###_<utc_time>\
    |-- image.bmp
    `-- metadata.json
```

This deliberately keeps the documented image bridge unchanged: YASE grabs
`CAM_12`, writes the current in-memory `r_Image_Ref` with
`IMAQWriteFile(FileName=python_vision_input.bmp, FileType=BMP)`, and passes
`D:/TestMasterData/data/Python_Automation/python_vision_input.bmp` to Python.
Python then creates the permanent evidence folder, copies that BMP, verifies
the copied SHA-256 hash, and writes `metadata.json`. The metadata sidecar
contains the recorded machine coordinates, the before/after capture pose for
normal captures, configured exposure/zoom, `Illu_Coax`, `Illu_1`, `Illu_2`,
and the saved image hash. If the requested evidence folder is configured but
the BMP cannot be copied or the hash does not match, the Python record call
fails and v10 memory is not updated.

The saved-position archive is separate from reviewed workflow evidence. Its
metadata records the operator-selected V10 label, copy number, timestamp, all
queried stage coordinates, zoom, live exposure/light readbacks, and image
hashes, but it never changes workflow memory or standard-position JSON.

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
- Before every generated `MoveStage`, V10 rejects a predicted duration above
  `40 s`, leaving a `5 s` margin below the observed `45 s` axis-wait timeout.
- Standard approaches and vision-computed transitions are stage-allowlisted,
  duration-gated, and fiducial-gated - independent of the popup removal above.
- Image-derived offset corrections remain bounded by the guarded 350 um
  one-pass correction limit.
- Python does not directly move hardware; YASE `MoveStage` is the only
  motion boundary.

## Known Follow-Up Items

Flagged explicitly rather than guessed at, since this is a physical-motion
system:

- **Saved entry-reference motion is not yet machine-confirmed.**
  `next_saved_entry_reference_move` combines today's recorded live pickup X/Y/Z
  with the copied saved-position archive delta to the first V10 capture. It
  then returns ordered absolute moves through `SUB_V10ApplyApproachMove_Guarded`.
  `require_fresh_arm_calibration` (called by both ball workflows) still only
  checks that today's pickup record was recorded on the correct date. The
  archive-derived deltas and clearance ordering still require real guarded
  machine commissioning.
- **Laser-rectangle clearance is operator-specified, not machine-confirmed.**
  `CLEAR_OF_LASER_RECTANGLE_UM` (the surface gap between the ball and laser
  rectangle in the `2.2_to_2.3`/`4.2_to_4.3` top-view X/Z clear step) is set
  to 100 um for both balls. The center target includes the 250 um ball radius:
  ball 1 bottom surface is 100 um above the rectangle top, and ball 2 top
  surface is 100 um below the rectangle bottom. Both balls align their right
  edge to the rectangle right short edge in X. The 100 um value was decided by
  the operator on 2026-07-27, not derived from a machine measurement.
  `2.3.1.PNG`/`4.3.1.PNG` (the confirmation photos for this step) were checked
  first as a possible source of a measured value, but neither reliably shows an
  identifiable ball, so the value is a reasoned decision rather than
  photographic evidence.
  Confirm it against the real machine with a guarded test move before relying
  on it operationally.
- **Move ordering safety** (X/Z-before-Y-drop, Y-rise-before-X/Z-clear) follows
  from the existing generic transition sort key, but per
  `TRANSITION_LOGIC.md`, still needs confirming against the real machine.
- **Photo needed at `3.1`** (`pickup_ball_2_vac`) before the ball-2 arm
  calibration reference can be used - none exists yet.
- `MOTION_SAFETY_AUDIT.md`'s "Remaining Machine-Side Checks" still applies
  for soft limits, clearance-Y safety, collision envelopes, and the wait-
  timeout/duration-budget margins. Image-right/`Align_X*`, image-up/
  `Align_Z*`, and the side-view mirror Y sign are now confirmed (2026-07-27,
  real guarded test move) - see that file's "Axis Conclusions".

## Commissioning Boundary

Repository validation covers Python tests, XML parsing, and configured
settings. It is not physical machine validation. The core image-right/
image-up/mirror-Y correction signs are now machine-confirmed (see
`MOTION_SAFETY_AUDIT.md`), but the arm-calibration offset's sign convention
is a separate, still-unconfirmed item (see "Known Follow-Up Items" above).
Soft limits, collision clearance Y, gripper/trench/camera swept volumes, wait
timing, camera stability tolerance, and mirror Y behavior must be
commissioned with guarded small moves on the target machine before
operational use.
