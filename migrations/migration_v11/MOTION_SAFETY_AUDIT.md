# Migration V11 Motion Safety Audit

This document records the evidence used for V11's axis mapping and movement
order. It is not a substitute for machine-side checkout with real limits and
interlocks.

## Evidence Read

- `MACHINE_CONFIGURATION.md`
- `COMMON_MISTAKES.md` (all entries, in particular items 18-25)
- Direct confirmation from the machine operator (2026-07-31) of two facts
  neither documentation nor any test could independently verify: (1) a
  larger `Align_Y` value is physically higher, and (2) on the real machine,
  `trench_top_surface` sits at a *larger* pixel-y than `trench_bottom_floor`
  in the side-view image.
- `cleanroom code/python_env/cleanroom_workflow.py` (read in full)
- `cleanroom code/python_env/cleanroom_review_ui.py` (final-target and
  preview-relevant sections)
- The real captured demo images at `cleanroom code/data/standard_images/
  newhead/` (`2.1.1`/`4.1.1` coarse views, `2.4.1`/`4.4.1` fine views),
  cross-referenced against the auto-detected shapes in
  `migrations/migration_v9/standard_positions_v4/vision_role_defaults.json`
- `migrations/migration_v10/python_vision_geometry/v10_offset_workflow.py`
  and `migrations/migration_v10/measurement_plan.json` -- read for
  comparison only. **Per explicit instruction, migration_v9/v10 are not
  trusted as a correctness reference for this audit** ("many errors and
  double countings"); they were consulted only for their originally-intended
  high-level motion principle, independently re-verified against this
  migration's own code below.

## Axis Conclusions

- `tower_1` = ball_1 (`Align_X1`/`Y1`/`Z1`), `tower_2` = ball_2
  (`Align_X2`/`Y2`/`Z2`); the `camera` stage (`Camera_X`/`Y`/`Z`) is shared
  by both towers.
- Fine top X/Z view: `image_x_px -> machine_x_um` (positive toward the laser
  rectangle's long axis, image right); `image_y_px -> negative machine_z_um`.
- Side Y view: `side_y_down_um` is measured from `trench_top_surface` toward
  `trench_bottom_floor` (positive = further into the trench, i.e. toward the
  floor); scale is `300 um / (floor_y_px - top_y_px)`, signed, so this holds
  regardless of which line has the larger raw pixel-y. `machine_y_um`
  increases **upward**, physically confirmed against the real machine, not
  derived from image direction -- these two quantities move in *opposite*
  physical directions (see Movement-Order Conclusions below and
  `COMMON_MISTAKES.md` item 25). No mirror ROI or mirror-point transform in
  this migration (unlike v9/v10).
- Confirmed by direct pixel measurement against the real `2.1.1` and `4.1.1`
  demo images (same stored camera position for both, per
  `DEFAULT_CLEANROOM_DATA` -- camera pose differs by only 0.75 um in Y): the
  `laser_reference` rectangle's right short edge sits within ~20-35 um of
  `trench_side_left` in both coarse views, at coarse-view resolution -- i.e.
  the rectangle borders the trench at its left wall in both towers' shared
  framing, consistent with "ball 1 enters the trench from the left, ball 2
  from the right, both approaching the same laser rectangle."

## Movement-Order Conclusions

- `ordered_tower_moves()` (`cleanroom_workflow.py:806-836`), used only for
  the calibrated entry move: raises `machine_y_um` first only if the target
  is a rise (physically higher, i.e. numerically **larger**, since
  `machine_y_um` increases **upward**); otherwise `machine_y_um` moves last,
  after `machine_x_um`/`machine_z_um`. This is the original comparison
  (`target_y > current_y`) and it was correct all along. It was briefly
  changed to fire on numerically-*smaller* targets during the same day's
  investigation, based on an unverified reading of `machine_y_um`'s
  direction, then reverted once that reading was directly disproven by the
  operator -- see `COMMON_MISTAKES.md` items 23 and 25 for the full story:
  a "verified by direct execution" fix can still be wrong if the thing it
  was checked against was itself wrong. Every other transition kind below
  always used the correct fixed order, so this only ever affected the entry
  move.
- `build_transition_plan()` (`cleanroom_workflow.py:1508-1539`) axis order by
  transition kind:
  - `coarse_to_trench`: X, Z, **Y last** (descend into the trench only once
    laterally placed)
  - `rise_and_clear_laser`: **Y first**, X, Z (clear the laser device before
    repositioning near it)
  - `final_place`: X, Z, **Y last** (commit to the final descent only after
    lateral position is exact)
- Each transition plan captures one fixed anchor position
  (`anchor_machine_positions_um`) and pre-computes absolute `target_um`
  values once, at plan-build time. `next_transition_move()` reuses a
  pending plan rather than rebuilding it, and `record_applied_move()` only
  advances an index. No code path recomputes or re-adds a delta after a
  move has already been planned -- this is the concrete evidence behind the
  "no double counting" claim in `README.md`'s Known Follow-Up Items.
- `final_place`'s own X/Z/Y deltas are computed from the position-anchor
  system (see `README.md`'s Position Anchors section and
  `cleanroom_workflow.py:1047-1134`), not by re-deriving from old captures
  each time -- this replaced an earlier design where Y tracking was written
  via move-application metadata and was unconditionally cleared by the very
  next capture recording, meaning `final_place` could never actually
  succeed. Confirmed broken and then confirmed fixed by direct execution;
  see `COMMON_MISTAKES.md` item 24.
- `invalidate_downstream_for_capture()` (`cleanroom_workflow.py:1010-1044`)
  purges any transition whose source captures include a re-recorded
  (retaken) capture, and now scopes position-anchor invalidation to only
  the anchor's own source capture(s), forcing a fresh anchor/plan on the
  next relevant call rather than continuing a stale one -- and, just as
  importantly, *not* clearing an anchor that an unrelated capture for the
  same target has no bearing on.
- `LASER_CLEARANCE_UM` (100 um) and the final 39/200/39/50 um clearance
  model (`FINAL_SURFACE_GAPS_UM`) are carried forward as code constants;
  this audit did not re-derive them from a fresh machine measurement.

## Remaining Machine-Side Checks

- No guarded move from this migration has been run on real hardware in this
  session. Everything above is a static-code and demo-image audit.
- Soft limits, collision clearance Y, gripper/trench/camera swept volumes,
  and axis-wait timeout margins are not validated here (the same boundary
  migration_v9/v10 documented and never closed out).
- Capture `4.2.2` has no auto-detected default ROI in the upstream
  `vision_role_defaults.json` (ball_1's mirror capture `2.2.2` does) -- an
  operator will need to draw or auto-detect that one ROI by hand. This does
  not block the workflow but is worth confirming during commissioning.
- `cleanroom_preflight_check.py`'s three `[warning]` results (TMPython
  import, stdout safety, `Sequencer.ini` registration) are expected
  off-machine and must be re-run with `--require-tmpython
  --require-yase-json-statements` on the actual machine venv before
  trusting a clean preflight.
