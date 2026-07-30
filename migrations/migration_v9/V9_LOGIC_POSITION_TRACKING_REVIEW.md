# V9 Logic, Position Tracking, And Calibration Review

Review date: 2026-07-27

This review checks the current repository state for migration v9 workflow
ordering, geometry math, sequence-memory tracking, arm calibration behavior,
and likely failure modes. It is a repository and developer-machine review, not
a physical commissioning approval.

## Evidence Checked

- `MACHINE_CONFIGURATION.md`
- `COMMON_MISTAKES.md`
- `migrations/migration_v9/README.md`
- `migrations/migration_v9/TRANSITION_LOGIC.md`
- `migrations/migration_v9/MOTION_SAFETY_AUDIT.md`
- `migrations/migration_v9/python_vision_geometry/v9_offset_workflow.py`
- `migrations/migration_v9/tools/generate_v9_yase.py`
- Generated workflow files under `migrations/migration_v9/SUB_v9_vision_workflow`
- Generated standard-position files under `migrations/migration_v9/SUB_v9_standard_positions`
- v9 standard-position data and reviewed baselines under
  `migrations/migration_v9/standard_positions_v4`
- Focused v9 tests under `tests/test_migration_v9_*`

Validation run in this repository:

```text
.\.venv\Scripts\python.exe -m pytest `
  tests/test_migration_v9_transition_math.py `
  tests/test_migration_v9_cleanroom_runtime_check.py `
  tests/test_migration_v9_vision_role_setter.py `
  tests/test_migration_v9_vision_review_ui.py -q

Result: 122 passed, 2 skipped in 33.94 s
```

Additional checks:

```text
cleanroom_runtime_check.run_checks(
    runtime_root=migrations/migration_v9,
    require_tmpython=False,
    check_tk=False,
    yase_workflow_dir=migrations/migration_v9/SUB_v9_vision_workflow,
)

Result: ok True
Warnings: local TMPython package unavailable, TMPython stdout-source check
skipped, machine Sequencer.ini unavailable locally.
```

```text
XML parsed:
  migrations/migration_v9/SUB_v9_vision_workflow/*.xseq
  migrations/migration_v9/SUB_v9_standard_positions/*.xseq

Result: 59 XML files checked, 0 XML parse errors.
```

## Bottom Line

The repository-side v9 logic is internally consistent:

- The workflow order is correct for the current design.
- Per-ball memory tracking is scoped by capture, target, and tower.
- Re-recording a capture invalidates downstream same-ball plans without
  destroying the other ball's already-recorded state.
- Coarse correction tolerance is 10 um and fine correction tolerance is 2 um.
- `2.2.2` and `4.2.2` now have v9-local standard images and baselines, so the
  role setter and machine review mode no longer use stand-in image labels.
- Final Y descent is split into `SUB_V9EntryFinalPlacement_Guarded.xseq` and is
  gated on both balls having reached their `X.5.1` fine holding state.

The main remaining risks are physical commissioning risks, not missing Python
logic:

- Arm calibration offset application is not yet machine-confirmed.
- The operator must put the correct tower/ball in the correct calibration
  pose before recording calibration; Python cannot prove that from live
  coordinates alone.
- `3.1` has no standard photo, so ball-2 calibration has weaker visual
  reference evidence than ball 1.
- The constant-offset assumption from pickup calibration (`1.1`/`3.1`) to
  first placement approach (`2.1`/`4.1`) still needs a guarded real-machine
  test.
- Soft limits, swept volumes, clearance-Y safety, camera/gripper/trench
  collision envelopes, and local TestMaster/TMPython deployment remain
  machine-side checks.

## Operator Workflow Ordering

The intended entry-point order is:

```text
1. SUB_V9EntryDailyCalibration_Guarded.xseq
2. SUB_V9EntryBall1Workflow_Guarded.xseq and SUB_V9EntryBall2Workflow_Guarded.xseq
   in either order
3. SUB_V9EntryFinalPlacement_Guarded.xseq
4. SUB_V9EntryFinalVerification_ReadOnly.xseq
```

Generated workflow call order was inspected from the current `.xseq` files:

```text
SUB_V9EntryDailyCalibration_Guarded
  -> SUB_V9SequenceMemoryInit_ReadOnly
  -> SUB_V9ArmCalibration_tower_1_ReadOnly
  -> SUB_V9ArmCalibration_tower_2_ReadOnly

SUB_V9EntryBall1Workflow_Guarded
  -> require_fresh_arm_calibration(tower_1)
  -> SUB_V9MoveToPosition_2.1_dual_view_focus
  -> SUB_V9ArmCalibrationCorrection_tower_1_Guarded
  -> SUB_V9CaptureReviewRecord_2.1.1_ReadOnly
  -> SUB_V9OffsetCorrection_2.1.1_Guarded
  -> SUB_V9TransitionMove_2.1_to_2.2_Guarded
  -> SUB_V9CaptureReviewRecord_2.2.1_ReadOnly
  -> SUB_V9CaptureReviewRecord_2.2.2_ReadOnly
  -> SUB_V9TransitionMove_2.2_to_2.3_Guarded
  -> SUB_V9CaptureReviewRecord_2.3.1_ReadOnly
  -> SUB_V9TransitionMove_2.3_to_2.4_Guarded
  -> SUB_V9CaptureReviewRecord_2.4.1_ReadOnly
  -> SUB_V9TransitionMove_2.4_to_2.5_Guarded
  -> SUB_V9CaptureReviewRecord_2.5.1_ReadOnly
  -> SUB_V9OffsetCorrection_2.5.1_Guarded

SUB_V9EntryBall2Workflow_Guarded
  -> require_fresh_arm_calibration(tower_2)
  -> SUB_V9MoveToPosition_4.1_dual_view_focus_ball
  -> SUB_V9ArmCalibrationCorrection_tower_2_Guarded
  -> SUB_V9CaptureReviewRecord_4.1.1_ReadOnly
  -> SUB_V9OffsetCorrection_4.1.1_Guarded
  -> SUB_V9TransitionMove_4.1_to_4.2_Guarded
  -> SUB_V9CaptureReviewRecord_4.2.1_ReadOnly
  -> SUB_V9CaptureReviewRecord_4.2.2_ReadOnly
  -> SUB_V9TransitionMove_4.2_to_4.3_Guarded
  -> SUB_V9CaptureReviewRecord_4.3.1_ReadOnly
  -> SUB_V9TransitionMove_4.3_to_4.4_Guarded
  -> SUB_V9CaptureReviewRecord_4.4.1_ReadOnly
  -> SUB_V9TransitionMove_4.4_to_4.5_Guarded
  -> SUB_V9CaptureReviewRecord_4.5.1_ReadOnly
  -> SUB_V9OffsetCorrection_4.5.1_Guarded

SUB_V9EntryFinalPlacement_Guarded
  -> SUB_V9TransitionMove_2.5_to_final_Guarded
  -> SUB_V9TransitionMove_4.5_to_final_Guarded
```

This ordering matches the current design:

- Daily calibration initializes memory once and records both tower offsets.
- Each ball workflow first proves that its tower has today's calibration.
- Each ball then moves to the first coarse approach, applies its recorded
  calibration correction, and only then starts one-pass vision correction.
- Each ball stops after `X.5.1` fine one-pass correction is accepted, holding above final height.
- Final placement moves both balls down only after both fine holds exist.

## Arm Calibration Review

### What Calibration Records

`record_arm_calibration()` uses the current live tower X/Y/Z and compares it to
the stored default for:

```text
tower_1 -> position 1.1
tower_2 -> position 3.1
```

It records:

```text
offset_machine_x_um = live_machine_x_um - default_machine_x_um
offset_machine_y_um = live_machine_y_um - default_machine_y_um
offset_machine_z_um = live_machine_z_um - default_machine_z_um
```

Tower Y is included, so entry calibration records the complete pickup-pose
offset rather than only top-plane drift.

The calibration read-only sequence takes a picture first, but the Python
calibration calculation does not recognize the image. The picture is
operational evidence for the operator, not a machine-verified pose check.

### How The Offset Is Applied

Each ball workflow performs:

```text
plain hardcoded move to 2.1 or 4.1
then arm calibration correction
then first one-pass vision correction
```

`next_arm_calibration_correction()` adds the recorded offset to the stored
first coarse placement target:

```text
tower_1 offset -> position 2.1 X/Y/Z
tower_2 offset -> position 4.1 X/Y/Z
```

The returned correction is applied through
`SUB_V9ApplyOffsetCorrectionMove_Guarded`, so it inherits the slow close-in
move path and the 350 um move bound.

### Calibration Failure Modes

| Failure mode | Current behavior | Residual risk |
| --- | --- | --- |
| Daily calibration skipped | Ball workflow calls `require_fresh_arm_calibration` and fails closed. | Uses UTC date, so late local sessions near midnight can surprise operators. |
| Daily calibration rerun mid-day | Memory init clears active progress. README warns not to rerun it mid-day. | Operator can still run it manually and erase progress. |
| Only one tower correctly positioned before daily calibration | Python records both offsets anyway. | Wrong tower can receive a plausible but wrong offset if the operator put it in the wrong pose. |
| Tower not actually at `1.1`/`3.1` when calibration is recorded | Python cannot prove this from coordinates alone. | If the resulting offset is within the 350 um correction bound, it could be applied as if valid. |
| Offset exceeds 350 um | Guarded apply sequence rejects the move. | This prevents a large correction but does not diagnose the root cause automatically. |
| Wrong sign or non-constant offset from pickup to placement | Not proven by repository tests. | Must be commissioned with a small guarded real-machine test. |
| Missing ball-2 `3.1` photo | The numeric default exists, but visual reference evidence is weak. | Higher operator-positioning risk for tower_2 calibration. |

Calibration conclusion: the recording and fail-closed freshness gates are
implemented correctly, but physical trust in the recorded offset still depends
on operator positioning and commissioning. The document should not claim the
calibration is machine-proven until a real guarded offset test confirms sign
and applicability.

## Geometry Review

### Coarse Top Correction

Coarse captures:

```text
ball_1 -> 2.1.1
ball_2 -> 4.1.1
```

The code compares the reviewed live gross ball center to the reviewed
standard gross ball center. Scale comes from the reviewed ball diameter
(`500 um`) unless the live circle radius is missing, in which case the
standard radius is used.

Axis convention:

```text
image right -> +machine_x_um
image up    -> +machine_z_um
image down  -> -machine_z_um
```

The code computes residuals so that a ball right of target produces a
negative X correction and a ball lower in the image produces a positive Z
correction. Tests cover the sign convention and one-pass acceptance behavior.

### Drop Into The Trench

The first trench drop is calculated from the same reviewed coarse capture:

```text
ball_1 drop: 2.1.1
ball_2 drop: 4.1.1
```

Required reviewed side-view features:

```text
ball_*_side_ball
trench_top_surface
trench_bottom_floor
```

The side scale is:

```text
um_per_pixel_side = 300 / abs(floor_flipped_y_px - top_flipped_y_px)
```

The drop calculation is:

```text
current_gap_center_to_floor_um =
  (floor_flipped_y_px - ball_flipped_y_px) * um_per_pixel_side

current_gap_surface_to_floor_um =
  current_gap_center_to_floor_um - ball_radius_um

required_additional_drop_um =
  current_gap_surface_to_floor_um - 100

delta_machine_y_um = -required_additional_drop_um
```

This is correct for the documented convention that machine `+Y` is upward
and dropping is negative `Align_Y`.

### Refined Side Measurement

After the first drop:

```text
2.2.1 / 4.2.1 = confirmation side capture
2.2.2 / 4.2.2 = refined zoom side measurement basis
```

The v9-local standard image set now includes:

```text
2.2.2.PNG copied from old 2.6.1.PNG
4.2.2.PNG copied from old 4.6.2.PNG
```

The role setter loads these as real v9 images, not stand-ins. Baselines exist
for both refined captures.

The rise out of the trench is measured fresh from `2.2.2` or `4.2.2`, not
from `2.2.1`/`4.2.1`.

### Rise And Clear Laser

The `2.2_to_2.3` / `4.2_to_4.3` transition combines:

1. Side-view Y rise, measured from the refined `X.2.2` side capture.
2. Top-view Z laser clearance, reusing the top-view geometry from `X.1.1`
   because there is no top-view capture at `X.2`.

The order is Y first, then Z. That is the correct safety ordering for leaving
the trench before moving laterally/toward the laser in top view.

The laser clearance is 100 um. This is explicitly operator-specified and not
machine-measured. It remains a commissioning item.

### Fine Top Measurement

Fine measurement pairs:

```text
ball_1: 2.4.1 laser rectangle, 2.5.1 ball
ball_2: 4.4.1 laser rectangle, 4.5.1 ball
```

The code checks that view/zoom/image dimensions match, then measures ball
relative to the laser rectangle. It adds camera X/Z displacement between the
reference and ball captures before calculating tower correction. This is the
right distinction from `2.1.1`, where both top and side features are in one
capture and no camera compensation is needed.

### Final Y Tracking

There is no final side-view revisit. Y is tracked analytically after the last
real refined side measurement:

```text
base measurement: 2.2.2 / 4.2.2
after rise: current_estimated_y_um = base_measured_y_um + rise_delta_um
final descent: delta_machine_y_um = 0 - current_estimated_y_um
```

`final_descent_y_move()` updates `y_position_tracking` while Python anchors
the descent plan. This is earlier than physical motion completion, but final
verification is still blocked until the corresponding transition record is
marked complete. `verify_final_geometry()` reads final X/Z from fine top
measurements and final Y from the tracked value.

This is internally consistent, but it means final Y correctness depends on:

- Correct `X.2.2` side measurement.
- Correct recorded Y move execution.
- No untracked Y motion after `X.2.2`.
- The final descent transition actually completing.

The code mitigates this by requiring both fine holds before final descent and
requiring all transitions before final verification.

## Position Tracking And Memory Review

Memory schema 2 stores:

```text
capture_records
capture_history
correction_plans
correction_history
convergence (legacy key; stores one-pass offset acceptance state)
transition_records
y_position_tracking
arm_calibration_offset
final_targets_um
final_center_spacing_um
```

Reviewed capture records include:

```text
machine_positions_before_grab_um
machine_positions_after_grab_um
machine_positions_um
capture_stability
camera_settings
session
revision
```

The capture path validates that the before/after pose is stable within the
configured tolerance. Correction planning validates that the current pose
still matches the reviewed capture pose before planning a move.

Important fail-closed behavior:

- Requesting correction twice from the same capture revision after a move was
  already planned raises an error.
- If an operator deliberately records a fresh capture after a planned move and
  the residual is larger, the offset state is marked `diverged` and the request
  fails closed.
- Generated workflows do not repeat images for a correction loop; they plan at most
  one capture-derived correction and then require post-move acceptance.
- Re-recording a capture archives the old record and invalidates downstream
  same-target correction/offset-acceptance/transition/final-verification state.
- Transition targets are anchored once in memory and reused until complete,
  avoiding repeated rebasing after one-axis moves.
- Final descent requires both fine captures to have accepted offsets and to be at their
  expected hold poses.

One important design tradeoff:

- Ball workflows are intentionally independent. Ball 1 and ball 2 can run in
  either order. Some collision/clearance helpers therefore fall back to
  current tower pose when a fine measurement is not yet available. This keeps
  the workflow runnable independently, but it means current pose must be
  accurate and complete whenever those checks run.

## Movement Boundary And YASE Review

Python proposes moves only. It does not call hardware APIs. YASE remains the
motion boundary through `MoveStage`.

Generated move safeguards reviewed:

- Fiducial checks before guarded motion.
- Stage allowlist in generated apply-move sequences.
- Max single move bounds.
- Slow velocity for offset corrections.
- Medium velocity for approach/transition moves.
- Predicted move-duration check before issuing `MoveStage`.
- One `SUB_SYS_AxisWaitFinishList` completion path.
- No modal confirmation popups blocking manual controls.

The removal of modal popups is consistent with `COMMON_MISTAKES.md`: modal
YASE dialogs block the manual controls they ask the operator to use. In v9,
the operator's act of running the named guarded subsequence is the confirmation.

## Failure Modes To Watch

| Area | Failure mode | Current protection | Still needs |
| --- | --- | --- | --- |
| Daily calibration | Wrong or stale calibration | Freshness gate by tower and UTC date | Operator discipline; machine-side commissioning |
| Daily calibration | Wrong physical calibration pose | None beyond operator procedure and bounded correction | Visual/operational checkout, especially `3.1` |
| Calibration correction | Bad offset sign or non-constant offset | 350 um bound, slow guarded move | Small real guarded test move |
| Capture review | Wrong feature role selected | Role-scoped UI, required roles, baseline preload | Operator review discipline |
| Side geometry | Reversed or implausible trench lines | Fails closed on missing, duplicate, reversed, out-of-ROI, implausible separation | Real-image review quality |
| Coarse correction | Wrong top-view sign or scale | Tests plus machine sign conclusion in `MOTION_SAFETY_AUDIT.md` | Continue small-step commissioning |
| Transition planning | Rebase drift after one-axis move | Anchored transition record in memory | Do not manually delete active memory mid-transition |
| Lateral motion while low | X/Z move below reviewed safe Y | Lateral-height prerequisite and clearance move before lateral transition | Confirm derived clearance Y on machine |
| Ball 2 collision | Ball 2 X/Z path crosses ball 1 | Projected common-frame clearance, choose safer axis order | Full swept-volume commissioning |
| Final descent | One ball seated before other is ready | Final placement split, both fine holds required | Operator must run final placement only after both workflows |
| Final verification | Missing records or incomplete transitions | Requires all accepted offsets/transitions | It is read-only; does not physically measure Y again |
| TMPython/Tk | Tk mainloop hangs under TMPython worker thread | Review UI runs in subprocess | Must verify on cleanroom copy |
| Deployment | Local repo differs from copied machine files | Cleanroom check and XML parse available | Run on machine with `--require-tmpython` and saved YASE files |

## Commissioning Gates Before Operational Use

Do not treat repository success as machine readiness. Before live use:

1. Copy the v9 Python runtime, `standard_positions_v4`, baselines, and all
   generated `SUB_v9_vision_workflow` / `SUB_v9_standard_positions` files to
   the correct TestMaster process folders.
2. Save and reopen the copied YASE files in the editor so the disk state and
   live editor state match.
3. Run the cleanroom check from the machine `python_env` with TMPython
   required and the deployed YASE workflow directory supplied.
4. Verify global `Sequencer.ini` still has the JSON statement path.
5. Confirm the daily calibration procedure with both towers deliberately
   placed at their correct vacuum-engaged calibration poses.
6. Run a small guarded calibration-correction test to prove offset sign and
   constant-shift applicability from `1.1`/`3.1` to `2.1`/`4.1`.
7. Confirm the derived clearance-Y values are physically safe.
8. Confirm the 100 um laser-clearance choice with a guarded move.
9. Confirm soft limits, gripper/trench/camera swept volumes, and timeout
   margins on the actual machine.

## Review Conclusion

The v9 migration is logically coherent in the repository. The ordering,
memory tracking, geometry calculations, role-review path, and generated YASE
structure match the current design and pass focused validation.

The migration is not yet fully machine-approved. The biggest remaining
machine-facing risk is calibration: the code correctly records and applies
the intended offset, but it cannot prove that the operator put both towers in
the correct calibration pose or that the recorded pickup offset transfers
perfectly to the first placement position. That must be proven with guarded
machine commissioning before operational use.
