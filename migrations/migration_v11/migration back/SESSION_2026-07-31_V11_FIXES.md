# V11 session log - 2026-07-31

Record of everything fixed, changed, and left open during the 2026-07-31
live v11 deployment/commissioning session (first-ever deployment of the
cleanroom migration to real hardware). Written for the next person (or
agent) who touches this code, so open items aren't silently re-discovered
and closed items aren't silently re-broken - see COMMON_MISTAKES.md #19 for
why that matters.

Scope note: both `python_env/` (the deployed tree) and
`Migration/migration_v11/` (the dev-source archive) were kept in sync all
session - every fix below was applied to the generator/data/code, then
`tools/generate_cleanroom_yase.py` was re-run and both `SUB_cleanroom_vision_workflow/`
copies plus `python_env/cleanroom_data.json` were redeployed. Treat the two
trees as equivalent as of this session; check `diff` before assuming
otherwise later.

---

## Fixed

### 1. Load-time parse failure: `'RETURN' not found!`
The generator's `success()`/`error_label()` ended every branch with an
invented `Statement Name="RETURN" Library="XSEQFlowControl"` that does not
exist on this TestMaster install - it appears in no other `.xseq` in this
repository. Every verified migration instead routes every branch through
`Goto L_End` to one shared exit block:
`DisplayStatus` (Label=`L_End`) -> `ReturnNumParam` -> `ReturnStrParam` ->
`EndSeq`. Rewrote `success()`/`error_label()`/`end()` to match. Notably,
TestMaster parses `.xseq` files under archived `Migration\migration_vN\`
folders too, not only the live root folders - the parse error was reported
for both copies. See `COMMON_MISTAKES.md` #20.

### 2. Calibration (and every other guarded command) returned `ok:false`
After the parse fix, `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq` ran
but TMPython returned `"machine_positions_um.camera.machine_x_um is
required"`. `flat_fields()` sent JSON keys prefixed `current_`/`aftermove_`,
but `cleanroom_workflow.py`'s `required_machine_positions_payload()` is
always called with no prefix (bare keys) except inside `capture_pose_pair()`,
which genuinely wants `before_`/`after_`. Fixed `flat_fields()` to only
prefix for `before`/`after`. Verified by replaying the real captured failing
input directly against `cleanroom_workflow.CleanroomWorkflowStep.run()`
outside TestMaster. See `COMMON_MISTAKES.md` #21.

### 3. Guarded workflow crashed applying move 2 of a multi-move plan
`SUB_CleanroomBall1Workflow_Guarded.xseq`'s entry move applied `Align_X1`,
then TestMaster raised `50003 - Variant To Data in
STMT_JSON_GetFieldValueString.vi` before `Align_Z1`/`Align_Y1` could apply.
`apply_returned_moves()` read `stage{index}`/`target{index}_um`/
`confirm_text{index}` from `s_PythonResultJson` for every move in a plan,
but each move's own `record_applied_move` confirmation call also writes its
`ParamOut` to that same variable - move 2's read hit move 1's response,
which has no `stage2` field. Fixed by snapshotting the moves-list response
into a dedicated `s_MovesResponseJson` variable right after it arrives.
Confirmed fixed on real hardware: re-running completed all 3 planned entry
moves for ball_1. `cleanroom_vision_memory.json`'s `next_index` vs.
`len(planned_moves)`/`len(applied_moves)` is the fast way to check this
class of problem later. See `COMMON_MISTAKES.md` #22.

### 4. Guarded workflow never moved the camera
The operator correctly cancelled the review at capture `2.1.1` because the
camera was still sitting at the calibration position, not `2.1`.
`capture_block()` never emitted a camera/zoom move at all - only the
standalone `SUB_CleanroomCameraOnly_To_*.xseq` entry points did. Compounded
by 8 of 12 capture positions (`2.2`-`2.5`, `4.2`-`4.5`) missing
`machine_positions_um.camera` data entirely in `DEFAULT_CLEANROOM_DATA`
(only exposure/illumination settings were present). Added the missing
coordinates (sourced from
`Migration/migration_v10/standard_positions_v10/standard_positions.json`,
the notebook-transcribed values also used to originally seed
`1.1`/`2.1`/`3.1`/`4.1`) and extracted a shared `camera_move_statements()`
helper (used by both `camera_only_sequence()` and `capture_block()`).
Confirmed on real hardware: the `2.1.1` review image showed correct framing
after this fix. **This fix introduced open item B below - see "Open / not
fixed."** See `COMMON_MISTAKES.md` #23.

### 5. ROI detection failed: `ModuleNotFoundError: No module named 'migrations'`
`cleanroom_review_ui.py` computed a broken `ROOT` (`parents[2]`, one level
too high) and imported `from migrations.migration_v9.vision_recognition_lab
import (...)` - the same `migrations` (nonexistent) vs `Migration` (real)
mistake already recorded against v9's dev tools, and a dependency this
migration's own README says it shouldn't have at all. Replaced with a plain
`from vision_recognition_lab import (...)`, reusing the module already
deployed at the process root. Verified every one of the 16 imported names
exists there first, and that its `COARSE_TOP_CAPTURE_IDS` already matched
the local fallback constant, so this is a pure availability fix, not a
behavior change. See `COMMON_MISTAKES.md` #24.

### 6. Side-view (Y) drop inflated by ~25%
Operator observed ball_1 dropping roughly double the expected ~300um during
`2.1_to_2.2` (logged delta `-894.04um`). Hand-recomputed
`coarse_to_trench_deltas()` from the real reviewed `2.1.1` ROIs and matched
the code's logged output to 4 decimal places - the delta formula itself
(`target_side_y_um - current_side_y_um`, then negated for the opposite
`machine_y_um`/`side_y_down_um` direction) is correct and not double-counted.
The actual bug: `side_geometry()`'s scale came only from the manually-drawn
`trench_top_surface`/`trench_bottom_floor` line separation (~54.5px,
shorter than the ball's own diameter in the same frame) divided into the
assumed `TRENCH_TOP_TO_FLOOR_UM` (300um) - unlike the top view, which
self-calibrates from the ball's own known radius via `ball_um_per_pixel()`.
Cross-checking the same image's ball radius against its known 250um size
showed the trench-line scale was inflated ~25.5% (`5.505 um/px` vs a
correct `4.385 um/px`). By explicit operator decision, changed
`side_geometry()` to self-calibrate from the ball's own radius the same way
the top view does; the two trench lines are now used only for *direction*
(which one has the larger image-y), never magnitude. Updated all four call
sites: `side_center_y_down_um()`/`coarse_to_trench_deltas()` in
`cleanroom_workflow.py`, and two preview-indicator functions in
`cleanroom_review_ui.py` (`_coarse_to_trench_image_indicators()`,
`_rise_side_image_indicator()`) that shared the same signature. Verified by
replaying the real `2.1.1` session data: delta improved from `-894.04um` to
`-702.05um` (~21.5% smaller, matching the measured scale correction) - the
remainder reflects how far above the trench this particular ball actually
was, not a further bug. **Not yet confirmed on real hardware** - re-verify
the next guarded Y move (`coarse_to_trench`, `rise_and_clear_laser`, or the
`final_place` Y anchor) lands close to its intended target. See
`COMMON_MISTAKES.md` #25 (a reconstruction of the Y-direction sign story
other v11 docs already referenced but was never actually written down) and
#26 (this fix).

### 7. Stray non-UTF-8 byte in a deployed `.xseq`
`SUB_CleanroomCameraOnly_To_2.1.xseq` picked up an invalid UTF-8 byte
(`0xb5`, likely a `µ` written in the system codepage) at some point after
deployment - almost certainly from TestMaster/YASE re-saving the file
during operator use, matching the already-documented "Known Follow-Up Item"
in `Migration/migration_v11/README.md` about `cleanroom_preflight_check.py`
crashing instead of failing cleanly on this. Fixed by regenerating (per
that same README's own advice: "regenerate rather than hand-edit any
`.xseq` in this folder") rather than hand-patching the encoding.

---

## Open / not fixed

Per explicit operator instruction, these two are documented only - **do not
fix without picking this back up deliberately**.

### A. Camera setting: turning off the lights doesn't behave as expected
Reported by the operator, not yet independently diagnosed or reproduced by
an agent. Likely area: `setting_statements()`
(`Migration/migration_v11/tools/generate_cleanroom_yase.py:495-502`), which
emits `SetAnalogOut` for `cam_12_ExpTime`/`Illu_Coax`/`Illu_1`/`Illu_2` from
whatever `camera_settings` dict it's given. The only place lights are
currently supposed to go fully off is the `2.2.2`/`4.2.2`
`capture_settings_overrides` in `DEFAULT_CLEANROOM_DATA`
(`cleanroom_workflow.py`, both copies) - `Illu_Coax`/`Illu_1`/`Illu_2` all
`0.0` there. Starting points for whoever picks this up:
- Confirm exactly what "wrong" looks like on the real machine (lights stay
  off after `2.2.2`/`4.2.2` when they should come back on for the next
  capture? lights don't actually turn off when `0.0` is sent? something
  else?) - the operator's own words are the only description captured so
  far.
- Check whether `setting_statements()`/`camera_move_statements()` (item 4
  above) changed the *order* lighting statements run in relative to the
  camera move, since item 4 is the most recent change to this area.
- `SetAnalogOut`'s real hardware behavior for these three lines has not
  been independently verified in this migration.

### B. Retake re-moves the camera (should move neither camera nor tower)
Root cause is understood precisely - this is a real regression introduced
by item 4 above, not a pre-existing bug. `capture_block()`
(`Migration/migration_v11/tools/generate_cleanroom_yase.py:248-267`) opens
with:

```python
statements = [label(f"L_Capture_{safe}_Start")]
statements.extend(camera_move_statements(position_id, settings))
statements.extend(display_literal(...))
statements.extend(query_stage("Before"))
```

`L_Capture_{safe}_Start` is the label a retake loops back to
(`parse_ok_allow_retake()` goto's back to it). Because
`camera_move_statements()` sits *after* that label, every retake re-issues
`Camera_X`/`Camera_Z`/`Zoom`/`Camera_Y` `MoveStage` commands - but the
documented Retake Rule (`README.md`, "Capture Review And Memory") is that a
retake should only be `QueryStage before grab -> Grab -> QueryStage after
grab -> IMAQWriteFile -> review`, with **no motion at all**, camera or
tower. (Tower was never moved by `capture_block()` either way; the
operator's "should move neither" confirms the camera move on retake is the
actual problem, not a tower move that doesn't exist here.)

The fix, when picked up: move the `camera_move_statements(position_id,
settings)` call to run once, **before** `label(f"L_Capture_{safe}_Start")`
is emitted (i.e. before the retake loop's entry point), so the initial
approach to a capture still positions the camera correctly exactly once,
but looping back on retake skips straight to the query/grab without moving
anything. Regenerate, redeploy to both `SUB_cleanroom_vision_workflow/`
copies, and re-run `cleanroom_preflight_check.py` afterward, same as every
other fix this session.
