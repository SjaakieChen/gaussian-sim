# Migration V11 Cleanroom Ball Placement Workflow

Before changing anything here, read the repository-root:

```text
MACHINE_CONFIGURATION.md
COMMON_MISTAKES.md
```

And in this folder:

```text
MOTION_SAFETY_AUDIT.md
TRANSITION_LOGIC.md
```

Migration V11 packages the `cleanroom code/` reimplementation (see that
folder's own `README.md`) as the next reviewed migration. It does not import
`migration_v10` runtime code, and this folder does not depend on anything
outside itself at generation or run time -- `tools/generate_cleanroom_yase.py`
sources its role-default ROI data from the locally bundled
`reference_data/`, not from `migrations/migration_v9/`. The active machine
interface is `python_env.cleanroom_workflow`.

V11's one functional change versus the `cleanroom code/` snapshot it was cut
from: `top_ball_measurement()`'s final ball-to-laser `machine_x_um` is now
measured from the laser rectangle's right short edge (the physical source
reference), not its centroid -- see `COMMON_MISTAKES.md` item 21 and
`TRANSITION_LOGIC.md` below.

## Operator Entry Points

Run these top-level YASE files from `SUB_cleanroom_vision_workflow/`:

1. `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
2. `SUB_CleanroomCalibrateBall2_At_3.1_ReadOnly.xseq`
3. `SUB_CleanroomCameraOnly_To_1.1.xseq`
4. `SUB_CleanroomCameraOnly_To_2.1.xseq`
5. `SUB_CleanroomCameraOnly_To_3.1.xseq`
6. `SUB_CleanroomCameraOnly_To_4.1.xseq`
7. `SUB_CleanroomBall1Workflow_Guarded.xseq`
8. `SUB_CleanroomBall2Workflow_Guarded.xseq`
9. `SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq`

The four camera-only files do not move tower axes. The two `*Workflow_Guarded`
files each carry one ball from its calibrated entry position through its
fine top-laser capture (`X.4.1`) and are independently safe to (re)run for
their own ball. `SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq` must run
after both ball workflows have reached `X.4.1`/`X.5.1`: it places ball 1
first, then ball 2, each via `next_transition_move("ball_{1,2}_final")`.

## Independent Subsequence Types

- `*_ReadOnly.xseq` -- never calls `MoveStage`; safe to run at any time.
- `SUB_CleanroomCameraOnly_To_*.xseq` -- moves only `Camera_X/Y/Z` and `Zoom`;
  never moves a tower.
- `*Workflow_Guarded.xseq` / `*Placement_*_Guarded.xseq` -- issue tower
  `MoveStage` calls only after `StageCheckAllFiducialed` passes and only
  using targets TMPython returned for the exact live machine pose just
  queried (see `cleanroom code/README.md`'s Retake Rule, reproduced below).

## Placement Math

See `TRANSITION_LOGIC.md` for the per-phase axis order and the source-edge
measurement convention. Summary: `ordered_tower_moves()`
(`cleanroom_workflow.py:806-836`) and `build_transition_plan()`
(`cleanroom_workflow.py:1493-1524`) both implement "raise to clearance Y
before lateral X/Z motion; lower Y only after lateral motion is committed,"
phase-appropriately rather than as a fixed axis order.

## Position Anchors

The ball's height (Y) and its X/Z position relative to the laser rectangle
are each only directly *photographed* once per ball -- Y at `X.2.2`'s side
view, X/Z from `X.4.1` (rectangle) plus `X.5.1` (ball). Every later step
that needs "where is the ball right now" (most importantly `final_place`,
run in a separate `.xseq` invocation well after those captures) cannot
re-photograph either one, so it tracks them as anchors instead:

- `update_position_anchors_after_capture()` (`cleanroom_workflow.py:1047-1097`)
  runs inside `record_capture()` immediately after `X.2.2` or `X.5.1` is
  successfully recorded. It combines that capture's own vision measurement
  with that *same capture's own recorded raw tower position* into a single
  **zero point**: the raw machine coordinate at which the ball would read
  exactly 0 (level with `trench_top_surface` for Y; on the rectangle's right
  edge / centered on its short axis for X/Z). Stored in memory as
  `zero_machine_y_um` (`y_position_tracking`) and `zero_machine_x_um` /
  `zero_machine_z_um` (`xz_position_tracking`).
  - X/Z: `zero = measured_raw - measured_edge_relative` (the two move in the
    same physical direction).
  - Y: `zero = measured_raw + measured_side_y_down` (the two move in
    **opposite** physical directions -- `machine_y_um` increases upward,
    `side_y_down_um` increases toward the floor -- so this is a sum, not a
    difference; see `COMMON_MISTAKES.md` item 25).
- `current_tracked_side_y_down_um()` / `current_tracked_xz_um()`
  (`cleanroom_workflow.py:1108-1134`) compute "where is the ball right now"
  from that zero point and a **fresh** `current_positions` argument --
  `zero - current_raw_y` for Y, `current_raw_x/z - zero` for X/Z -- where
  "fresh" is always a `QueryStage` result passed in by the caller, never a
  cached one. Because raw stage encoder units map 1:1 to physical
  displacement, this is correct regardless of *what* moved the tower since
  the anchor was taken -- a commanded transition move, or an operator
  manually jogging the stage for a better-focused review image. There is
  deliberately no separate mechanism to detect or guard against manual
  jogs; recomputing from a fresh query makes one unnecessary.
- An anchor is invalidated (and will be freshly re-established the next time
  its source capture is recorded) only when *its own* source capture is
  re-recorded, or purged as downstream of an earlier retake -- not by
  recording an unrelated capture for the same target. See
  `COMMON_MISTAKES.md` item 24 for the bug this replaced: an earlier,
  move-metadata-based version of Y tracking was wiped by the very next
  ordinary capture recording, so `final_place` could never succeed at all.

## Capture Review And Memory

Every capture is confirmed through `cleanroom_review_ui.py` before it is
recorded (`record_capture` in `cleanroom_workflow.py`); a retake returns
`{"action": "retake_requested"}` without touching memory and YASE re-queries
fresh stage coordinates before the next grab (see Retake Rule below). Runtime
memory lives at `D:/TestMasterData/Process/Python_Automation/python_env/log/
cleanroom_vision_memory.json` (`log/` also holds one `cleanroom_*_result.json`
per JSON command call, per `generate_cleanroom_yase.py`'s `LOG_DIR`).

## Canonical Axes

- Fine top X/Z view: `image_x_px -> machine_x_um` (positive toward the laser
  rectangle's long axis, image right); `image_y_px -> negative machine_z_um`.
- Side Y view: `side_y_down_um` is measured from `trench_top_surface` toward
  `trench_bottom_floor` (positive = further into the trench), using a signed
  pixel calculation that is self-correcting regardless of which line has the
  larger raw pixel-y (on the real machine, `trench_top_surface` sits at a
  *larger* pixel-y than `trench_bottom_floor`). `machine_y_um` increases
  **upward** -- confirmed directly against the real machine -- which is the
  opposite physical direction from `side_y_down_um`; see `COMMON_MISTAKES.md`
  item 25. There is no mirror ROI, mirror region, or mirror-point transform
  in this migration.

## Motion Policy

- `coarse_to_trench`: X, Z, then Y (descend into the trench only once
  laterally placed).
- `rise_and_clear_laser`: Y first, then X, Z (clear the laser device before
  repositioning near it).
- `final_place`: X, Z, then Y (commit to the final descent only after
  lateral position is exact).
- Entry move: Y moves first only if it is a rise (target is physically
  higher, i.e. a numerically **larger** `machine_y_um`, since `machine_y_um`
  increases upward), otherwise Y moves last -- same "never descend before
  lateral motion is committed" principle as every fixed-order transition
  above. See `COMMON_MISTAKES.md` items 23 and 25: this comparison was
  briefly (and incorrectly) flipped to fire on a smaller target during the
  same day's investigation, then reverted to this original, correct form
  once the real machine's Y direction was confirmed.
- Guarded moves use `VelocityAlignMedium`; camera/zoom moves use
  `VelocityCameraMedium`/`VelocityZoom`. Every `MoveStage` is followed by
  `SEQ::SUB_SYS_AxisWaitFinishList` and a `Timeout` check.

## Calibration Rule

Calibration is only used for the first entry move:

- Ball 1: `target = stored 2.1 + (live 1.1 - stored 1.1)`
- Ball 2: `target = stored 4.1 + (live 3.1 - stored 3.1)`

No later transition uses this calibration offset.

## Side-View Rule

The side view uses raw image coordinates. The code derives its scale and
sign from whichever `trench_top_surface`/`trench_bottom_floor` lines are
actually drawn (a signed pixel-separation calculation), so it does not
depend on which line has the larger pixel-y. On the real machine,
`trench_top_surface` sits visually **below** `trench_bottom_floor` in the
image (a larger pixel-y than the floor line) -- confirmed against the real
machine on 2026-07-31; see `COMMON_MISTAKES.md` item 25.

- `machine_y_um` increases **upward** (a larger `Align_Y` value is
  physically higher) -- confirmed directly against the real machine, not
  derived from image direction.
- scale is `300 um / (floor_y_px - top_y_px)`, signed; `side_y_down_um` is
  always positive from `trench_top_surface` toward `trench_bottom_floor`
  regardless of which line has the larger raw pixel-y.

## Retake Rule

The review UI retake button does not grab an image itself. It returns
`retake_requested` to YASE. YASE then loops back through:

```text
QueryStage before grab -> Grab -> QueryStage after grab -> IMAQWriteFile -> review
```

That means a retaken image also gets fresh tower, camera, and zoom
coordinates.

## Known Follow-Up Items

- The final ball-to-laser reference-point fix (this migration's reason for
  existing) has been verified by this repository's test suite and by
  re-measuring the real `2.4.1`/`4.4.1` demo images, but **not** by a guarded
  move on real hardware.
- `LASER_CLEARANCE_UM` (100 um, used by `rise_and_clear_laser`) and the
  39/200/39/50 um final clearance model are code constants carried forward
  from the prior migration's reasoning, not independently re-derived from a
  fresh machine measurement in this migration.
- `cleanroom_preflight_check.py`'s XML parsing crashes with an unhandled
  `UnicodeDecodeError` instead of a clean `[fail]` line if a `.xseq` is not
  valid UTF-8 (see `COMMON_MISTAKES.md` item 22) -- regenerate rather than
  hand-edit any `.xseq` in this folder.

## Regeneration

Regenerate every generated file in this migration (`.xseq` workflow files,
`python_env/cleanroom_data.json`, `measurement_plan.json`,
`data/standard_images/`) from `reference_data/` and `python_env/
cleanroom_workflow.py` with:

```powershell
.\.venv\Scripts\python.exe "migrations\migration_v11\tools\generate_cleanroom_yase.py"
```

This does not read or write anything outside `migrations/migration_v11/`.

Run the focused validation with:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_cleanroom_workflow.py -q
```

(That suite currently imports `cleanroom code/python_env`, the development
copy this migration was cut from -- both copies share the same fix.)

## Local Review UI Demo

Open the review UI on the copied standard images with:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v11\tools\demo_cleanroom_review_ui.py" --capture-id 2.1.1
```

The UI has two explicit input modes:

- `ROI detection`: draw or reuse a role ROI, select a detected shape, then
  confirm it.
- `Hand-draw shape`: draw the role shape directly. Circle drawing starts at
  the circle center and drags to the edge.

## Cleanroom Preflight

Run the read-only deployment checks before copying or running this migration
on the machine:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v11\python_env\cleanroom_preflight_check.py"
```

On the machine venv, include the TMPython vendor-package check:

```powershell
.\.venv\Scripts\python.exe -B cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

If the preflight reports `tmpython_stdout_safety` as unsafe, run:

```powershell
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
```

Then restart TestMaster so the patched TMPython adapter is loaded.

## Commissioning Boundary

This migration's tests and static preflight checks validate ordering,
reviewed common-frame geometry, and `.xseq` structural correctness -- not the
raw stage-to-object collision envelope. Soft limits, collision clearance Y,
gripper/trench/camera swept volumes, wait-timeout margins, and the final
39 um source/taper clearances require guarded machine commissioning before
this migration is trusted for unattended operation.
