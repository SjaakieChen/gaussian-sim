# Migration V11 Transition Logic

This derives the placement math referenced by `README.md` and
`MOTION_SAFETY_AUDIT.md` from the actual functions in
`python_env/cleanroom_workflow.py`. It is documentation, not a second copy
of the contract -- if this file and the code disagree, the code is right and
this file is stale.

## Per-ball pipeline

Each ball (`ball_1` on `tower_1`, `ball_2` on `tower_2`) goes through the
same four transition kinds, in order, driven by `build_transition_plan()`
(`cleanroom_workflow.py:1508-1539`):

1. `coarse_to_trench` (`2.1_to_2.2` / `4.1_to_4.2`)
2. `rise_and_clear_laser` (`2.2_to_2.3` / `4.2_to_4.3`)
3. `final_place` (`ball_1_final` / `ball_2_final`, run only from
   `SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq`, ball 1 then ball 2)

Plus one calibrated entry move (`next_entry_move`, before step 1) and one
shared verification call (`final_ball_to_laser`, after step 3 for both
balls).

## 1. `coarse_to_trench_deltas()` (`cleanroom_workflow.py:1273-1315`)

Brings the ball from its coarse position into the trench, using the `2.1.1`/
`4.1.1` capture:

- `machine_x_um`: ball center placed `DEFAULT_BALL_RADIUS_UM +
  TRENCH_SIDE_SURFACE_GAP_UM` (250 + 50 = 300 um) inside the near trench
  wall -- `trench_side_left` for ball_1, `trench_side_right` for ball_2.
- `machine_z_um`: aligned to `chip_reference`.
- `machine_y_um`: dropped to `TRENCH_COARSE_FLOOR_CLEARANCE_UM` (100 um)
  above `trench_bottom_floor`, measured via `side_geometry()`
  (`cleanroom_workflow.py:1224-1245`). The gap math is computed in
  `side_y_down_um` terms (positive = deeper into the trench) and then
  **negated** before being returned as the `machine_y_um` delta, since
  `machine_y_um` increases upward -- the opposite physical direction; see
  `COMMON_MISTAKES.md` item 25.

Axis order X, Z, then Y (`build_transition_plan`'s
`"coarse_to_trench"` branch) -- laterally position while still above the
trench, then descend.

## 2. `rise_and_clear_deltas()` (`cleanroom_workflow.py:1384-1421`)

Rises clear of the laser device and pre-positions near it, using the side
ball from `X.2.2` and the top ball/rectangle from `X.1.1`:

- `machine_y_um`: risen to `TRENCH_RAISED_TOP_CLEARANCE_UM +
  DEFAULT_BALL_RADIUS_UM` (100 + 250 = 350 um) above `trench_top_surface`.
  Same `side_y_down_um`-then-negate pattern as `coarse_to_trench_deltas`
  above.
- `machine_x_um`: ball's right edge aligned to the `laser_reference`
  rectangle's `right_short_edge_x_um` (see `rectangle_frame()` below),
  i.e. ball center at `right_short_edge_x_um - DEFAULT_BALL_RADIUS_UM`.
- `machine_z_um`: `LASER_CLEARANCE_UM + DEFAULT_BALL_RADIUS_UM` (100 + 250 =
  350 um) beyond the rectangle's top edge (ball_1) or bottom edge (ball_2).

Axis order Y, then X, Z (`build_transition_plan`'s
`"rise_and_clear_laser"` branch) -- rise first, then approach the laser
device only once clear of it vertically.

## 3. `final_place_deltas()` -- targets, the edge-relative fix, and position anchors

`final_place_deltas()` (`cleanroom_workflow.py:1467-1486`) compares the
ball's *currently tracked* position (see Position Anchors in `README.md`)
against `FINAL_TARGETS_UM` (`cleanroom_workflow.py:47-50`):

```text
ball_1.machine_x_um = 289.0   #  39 um source gap + 250 um ball radius
ball_2.machine_x_um = 989.0   #  1278 um source-to-taper span
                               #  - 39 um taper gap - 250 um ball radius
FINAL_CENTER_SPACING_UM = 700.0   #  989 - 289
```

`FINAL_SURFACE_GAPS_UM` (`cleanroom_workflow.py:52-57`) records the model
those numbers were built from: `source -[39]- ball_1 -[200]- ball_2
-[39]- taper`, with `39 + 500 (ball_1 diameter) + 200 + 500 (ball_2
diameter) + 39 = 1278`.

**Where the X/Z target comes from:** both `machine_x_um` values are
measured from the `laser_reference` rectangle's **right short edge** (the
physical source reference), not its centroid. `rectangle_frame()`
(`cleanroom_workflow.py:1318-1360`) computes a rectangle's centroid
(`center_px`) and its `right_short_edge_x_um` as a *centroid-relative*
offset (using the short edge's known real-world length,
`LASER_RECTANGLE_SHORT_EDGE_UM` = 500 um, to establish `um_per_pixel`, and
normalizing so positive local X points along the long axis toward the
rectangle's own right side in-frame). `top_ball_measurement()`
(`cleanroom_workflow.py:1424-1464`) does:

```text
measured_machine_x_um = (ball position, projected into the rectangle's
                          local frame, relative to its centroid)
                         - right_short_edge_x_um
```

so that a fresh measurement and `FINAL_TARGETS_UM`'s `machine_x_um` are
expressed in the same edge-relative frame. Before this fix, the comparison
used a raw centroid-relative measurement against an edge-relative target --
self-consistent as numbers (`289 = 39 + 250` checks out) but wrong by the
rectangle's own centroid-to-edge distance (measured at 627-634 um against
the real `2.4.1`/`4.4.1` demo images). See `COMMON_MISTAKES.md` item 21.

**Where the *current* X/Z/Y actually comes from:** `top_ball_measurement()`
only runs once per ball, inside `update_position_anchors_after_capture()`
(`cleanroom_workflow.py:1047-1097`), at the moment `X.5.1` is recorded --
its result is combined with `X.5.1`'s own recorded raw tower X/Z into a
fixed **zero point** (`zero_machine_x_um`/`zero_machine_z_um`: the raw
coordinate at which the ball would read exactly 0, i.e. sitting on the
rectangle's right edge / centered on its short axis). The Y zero point
(`zero_machine_y_um`) is computed the same way from `X.2.2`, but as a
**sum**, not a difference -- `machine_y_um` increases upward while
`side_y_down_um` increases toward the floor, opposite physical directions,
so the zero point is `measured_machine_y_um + measured_side_y_down_um`; see
`COMMON_MISTAKES.md` item 25. `final_place_deltas()` never re-runs
`top_ball_measurement()` and never re-reads `X.2.2`/`X.4.1`/`X.5.1`; it
calls `current_tracked_xz_um()` / `current_tracked_side_y_down_um()`
(`cleanroom_workflow.py:1099-1134`), which combine the fixed zero point
with a *fresh* `current_positions` argument (the `QueryStage` result
`next_transition_move` already queried for this call) to get the ball's
actual current position -- correct regardless of what moved the tower
between the anchor capture and now. See `README.md`'s Position Anchors
section and `COMMON_MISTAKES.md` item 24.

Axis order X, Z, then Y (`build_transition_plan`'s `"final_place"` branch)
-- fine-tune lateral position while still at the raised clearance height
from step 2, then commit to the final descent only once X/Z are exact.

## `final_ball_to_laser` -- shared verification

After both balls reach `final_place`,
`SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq` queries stages fresh
and calls `final_ball_to_laser()` (`cleanroom_workflow.py:1641-1671`), which
reads the *same* position anchors via `current_tracked_xz_um()` /
`current_tracked_side_y_down_um()` against that fresh query, and reports
`coordinate_residuals_um` (current minus `FINAL_TARGETS_UM`, per axis) and
`spacing_residual_um` (current center-to-center X spacing minus
`FINAL_CENTER_SPACING_UM`). This is a read-only report, written to
`cleanroom_final_ball_to_laser.json`; it does not issue a move. Because it
reuses the same anchors the move itself was computed from (rather than an
independent fresh photo), it verifies "did the commanded move actually
land the tower where we intended," not "does the ball still visually
look right" -- a genuinely independent optical check would need a fresh
top-view capture of both the ball and the rectangle at this point, which
this migration does not take.
