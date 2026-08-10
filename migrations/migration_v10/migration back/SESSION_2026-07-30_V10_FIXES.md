# V10 session log - 2026-07-30

Record of everything fixed, changed, and left open during the 2026-07-30 live
v10 commissioning session. Written for the next person (or agent) who touches
this code, so open items aren't silently re-discovered and closed items
aren't silently re-broken - see COMMON_MISTAKES.md #19 for why that matters.

Scope note: only `python_env/` (the deployed tree) was kept up to date during
this session. `Migration/migration_v10/` was kept in sync for the earlier
fixes but was explicitly *not* kept in sync from the "no correction on non-
entry moves" work onward (operator instruction: "you dont have to keep v10 in
sync"). Anyone reconciling the two trees later should treat `python_env/` as
authoritative for everything below.

---

## Fixed

### 1. Inaccurate hardcoded tower coordinates for 1.1->2.1 / 3.1->4.1
`standard_positions_v10/standard_positions.json` had old, rough (integer,
un-measured) tower_1/tower_2 coordinates for positions 1.1, 2.1, 3.1, 4.1.
Replaced with the real machine-measured values recorded in
`Migration/migration_v9/migration back/v9_saved_position_images/` (the same
source `saved_position_references.json` already used for its transition
deltas). Updated in `python_env/standard_positions_v10/standard_positions.json`
and (at the time) both `Migration/migration_v10/` mirrors.

### 2. Unwanted pre-flight "time and distance" move aborts
Two YASE-side pre-flight checks were rejecting otherwise-good moves before
they were even issued:
- `MaxSingleMoveUm`/`InRange` distance bound (`L_Error_Delta`, error 33).
- Predicted-constant-speed-duration bound vs. the 45 s axis-wait timeout
  (`L_Error_Duration`, error 37): `"Predicted constant-speed move time
  exceeds 40 s..."`.

Per COMMON_MISTAKES #16, the distance bound had already been deliberately
removed from v9 project-wide; the v10 generator (`generate_v10_yase.py`)
never carried that decision forward, and additionally introduced a brand-new
duration bound v9 never had at all. Removed both from the generator and from
every deployed `.xseq` that had them: all 14 `SUB_V10MoveToPosition_*`,
`SUB_V10ApplyApproachMove_Guarded`, `SUB_V10ApplyOffsetCorrectionMove_Guarded`,
`SUB_V10EntryDailyCalibration_Guarded`. Left untouched: the stage allowlist,
fiducial check, velocity check, and the real post-move axis-wait completion
timeout (`L_Error_Timeout`) - that one is a genuine hardware-fault detector,
not a prediction, and stays. Documented as COMMON_MISTAKES #19.

Two `SUB_V10MoveToPosition_1.0`/`1.1` files were found reverted (by the
in-progress v9->v10 migration process, using a stale pre-fix generator copy)
partway through the session and were re-patched.

### 3. Same duration-abort bug in an unrelated, older file
`SUB_default_positioning/SUB_ApplyDefaultPositionMove.xseq` (last touched
2026-07-17, unrelated to today's v9/v10 work) had a `Goto L_Error_Duration`
with no matching label ever defined - a parse error that made the whole
sequence unloadable. Per the same "no pre-flight time/distance abort" policy,
removed the check (and the now-pointless `d_PredictedMoveSeconds` calc feeding
it) rather than restoring the missing label. Left the fiducial check, stage
allowlist, `L_Error_Delta`/`MaxSingleMoveUm` distance bound, and velocity
check in that file untouched (wasn't asked to touch those).

### 4. Broken import blocking every v10 capture/review call
`python_env/tools/vision_role_setter.py` had `from migrations.migration_v10...`
(wrong plural "migrations", wrong `ROOT` depth - pointed at `Process/`
instead of `Process/Python_Automation/`). This has probably never worked;
every real capture/review call was failing with `ModuleNotFoundError: No
module named 'migrations'`. Fixed the import to `from Migration.migration_v10...`
and corrected `ROOT` to `parents[2]`. Verified by reproducing the exact
`sys.path` setup `_vision_review_subprocess_runner.py` uses.

### 5. Review UI silently pre-confirming every role
`vision_role_setter.py`'s `_load_review_capture()` wrote preloaded/baseline
shapes directly into `_reviewed_roles` - the same dict the "roles confirmed:
X/N" status and the submit-time "N roles not confirmed, submit anyway?"
warning both read from. A window with a full baseline could show every role
already "confirmed" the instant it opened, so **Submit review** with zero
clicks would go through silently using stale/default geometry, never having
looked at the live image. Fixed: preloaded shapes still render as a starting
point (so the operator isn't drawing from a blank canvas), but a role only
counts as reviewed once the operator explicitly selects it, picks its role,
and clicks **Confirm role** - same as a freshly hand-drawn shape.

### 6. Mirror ROI boundary was pure overhead with no effect on any real value
The "mirror ROI" the operator draws/reviews for side-view captures did two
jobs: (a) reject a shape if its endpoint fell outside the drawn rectangle,
and (b) anchor the Y-flip math (`mirror_flipped_y = roi.y2 - y`). Traced every
real caller of that flip and confirmed (b) is never used except as part of a
*difference* between two flipped values from the same capture - and the
`roi.y2` term always cancels algebraically in that difference. So the ROI
contributed zero information to any real result; it only ever produced
false-positive rejections (e.g. `trench_top_surface` rejected for landing
26 px outside a boundary that didn't affect the actual math). Removed the ROI
entirely from `mirror_point_transform()` (now just negates the raw pixel Y)
and from `validate_reviewed_line()` (dropped the boundary check, kept the
length/horizontal sanity checks). Deleted the now-dead
`mirror_roi_for_session()`, `normalize_roi()`, `mirror_ball_reference_delta_px()`.

### 7. Ungrounded "detector wall" collision check disabled
`validate_side_insertion_clearance()` (called only for `2.1_to_2.2`/
`4.1_to_4.2`) rejected moves based on `DEFAULT_LAYOUT_TAPER_MACHINE_X_UM =
1278.0`, an unexplained constant, unchanged since v6, shared across
tower_1 and tower_2 despite those towers having completely different
absolute X coordinate ranges (~5000s vs. ~35000s) - meaning it couldn't have
been physically correct for both at once. Operator confirmed it's meant to
represent a real detector to the right of the trench, but the number/frame
is wrong and not important at this early stage. Removed the call site in
`validate_transition_source_prerequisite()`; left the function itself
defined (not deleted) with a comment on what a correct re-enable would need
(a real, per-tower measured detector position).

### 8. Vision-based corrections were artificially clamped into multiple steps
`moves_from_axis_corrections()` (used by the 2.1.1/2.5.1/4.1.1/4.5.1 offset
corrections) capped every correction to `max_step_um` (350/150 µm) per call,
forcing a larger correction to be split across several re-runs instead of
reaching the computed target in one move. Operator wanted these treated as
direct "compute the target, go there" moves, not bounded incremental
offsets - the only thing that should be a genuinely blind/bounded offset is
the calibration-based entry move (1.1->2.1.1/3.1->4.1.1). Removed the
`max_step_um` clamp and all its plumbing (`OFFSET_SPECS`, `next_offset_
correction`, `correction_response`). Kept `max_total_residual_um` exactly as
it was - a measurement-sanity check (reject an implausibly large residual
outright), not a step cap, per explicit confirmation not to touch it.

### 9. Offset-correction moves ran at Slow velocity
`SUB_V10ApplyOffsetCorrectionMove_Guarded.xseq` fetched `VelocityAlignXSlow`/
`VelocityAlignSlow` for its tower moves. Now that corrections go straight to
target (item 8) rather than crawling in small steps, changed it to fetch and
use `VelocityAlignMedium` for all six tower stages - matching the pattern
already used by `SUB_V10MoveToPosition_*` and `SUB_V10ApplyApproachMove_
Guarded`.

### 10. X/Z double-counted an intervening offset correction (real ~50-120 µm misplacement)
`trench_entry_xz_move()` (2.1_to_2.2/4.1_to_4.2) and `clear_laser_top_xz_move()`
(2.2_to_2.3/4.2_to_4.3) each compute an X/Z delta from the ball's pixel
position *as recorded at that capture's own time*. `vision_placement_target_
positions()` was adding that delta onto the **live current position** -
which, by the time the transition runs, had already moved because the same
capture's own offset correction (coarse_top) had already shifted X/Z in
between. This silently double-counted the correction's own delta. Confirmed
with real numbers from the logs: a coarse correction of -118 µm in X produced
almost exactly a 118 µm error in the following transition's target. Fixed by
having both functions also return the capture-time recorded tower position
(`capture_machine_positions_um`) and anchoring the X/Z target on that instead
of live `current_positions`. Verified numerically against the live memory
file (computed target moved from the buggy 5955.33 to the correct ~6070.78,
matching an independent hand calculation).

### 11. Offset corrections moved X/Z with no clearance-raise safety (unlike transitions)
Transitions already raise the tower to a safe clearance height before any
lateral (X/Z) move (`tower_clearance_move_before_lateral_motion`). The
coarse/fine offset corrections had no equivalent - they moved Z then X
directly at whatever height the tower already happened to be at, since a
top-view correction has no Y component to trigger the existing logic at all.
Added `clearance_move_before_correction()`, which reuses the same
`tower_clearance_move_before_lateral_motion()` transitions use: if the
correction's planned X/Z moves require lateral motion, a Y-raise-to-clearance
move is now prepended (sorted first via the existing `offset_move_sort_key`
priority, since it's a positive-delta Y move). Does not also plan a return to
the original Y afterward - the following transition already handles an
already-raised tower correctly.

### 12. Y-drop also double-counted, caused by fix #11 itself
Adding the clearance-raise in #11 meant Y can now change between a capture
and the transition that follows it - which broke the previously-safe
assumption in `trench_drop_y_move()`'s target calculation (anchored on live
`current_positions`, which had been fine only because nothing used to move Y
in between). Same double-counting bug as #10, just newly introduced by #11.
Fixed the same way: `trench_drop_y_move()` now also returns
`capture_machine_positions_um`, and the Y target anchors on that instead of
live current position. Verified by simulating the buggy scenario directly
(forced current Y to 17000): target came out as 11796.99, correctly close to
capture-time-Y-minus-drop, not anywhere near the wrong 16200-ish a
live-anchored calculation would have given.
`trench_rise_y_move()` (2.2_to_2.3/4.2_to_4.3) did not need this fix - nothing
moves Y between its source capture (2.2.2/4.2.2) and that transition.

---

## Investigated, confirmed already correct - no change made

- **Calibration offset scope**: confirmed via code search that
  `arm_calibration_offset` is read in exactly one place
  (`next_saved_entry_reference_move`, the 1.1->2.1.1/3.1->4.1.1 entry move)
  and nowhere else - already matched "offset only on the first move."
- **Review UI identity**: confirmed the capture/review window is always
  `VisionRoleSetter` in `review_mode=True` (title "Vision Review
  (migration_v10) - <capture_id>"), launched via `_vision_review_subprocess_
  runner.py` for every single capture. No alternate/old UI exists anywhere in
  the path.
- **Rise-reposition-descend transition sequencing**: the `+Y (raise), Z, X,
  -Y (drop)` move order is deliberate collision-avoidance design
  (`transition_move_sort_key`'s priority ordering), not random motion.
- **"Roll setter" vs. production review**: same file, same Tk window class,
  just parameterized differently (`review_mode=True` vs. standalone dev
  tool).

---

## Open / not fixed

### "Skip coarse (assume aligned)" leaves the following transition with no data
Clicking **Skip coarse (assume aligned)** during the 2.1.1/4.1.1 review
bypasses the offset correction (a supported, intentional feature), but
`trench_entry_xz_move()` for the `2.1_to_2.2`/`4.1_to_4.2` transition right
after it *also* needs that same capture's `chip_reference` and
`trench_side_left`/`trench_side_right` lines - which were never drawn if
coarse review was skipped. Result: the transition correctly refuses to plan
a move ("session must contain a selected chip_reference line") and nothing
moves. Not a code bug so much as two features that were never reconciled.
Two options were presented and a decision is still pending:
1. Disable "Skip coarse" for 2.1.1/4.1.1 entirely, since the transition
   needs real measured data anyway and the skip no longer saves anything
   meaningful there.
2. Keep the skip button; operator must not use it on 2.1.1/4.1.1 and should
   redo the review with the ball, chip_reference, and both trench-side lines
   actually drawn and confirmed.

### Migration/migration_v10 mirror is stale from item 8 onward
Per explicit instruction, `Migration/migration_v10/` was not kept in sync
starting with the "no correction on non-entry moves" work (items 8-12
above only exist in `python_env/`). Anyone diffing the two trees later should
expect this and treat `python_env/` as the live source of truth.
