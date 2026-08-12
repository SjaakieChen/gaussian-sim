# Common YASE, TMPython, JSON, and Image-Bridge Mistakes

Last updated: 2026-07-31

Record every confirmed integration mistake here when it is discovered. Include
the visible error, actual cause, correction, and a prevention check. Machine
paths and full bridge details remain in `MACHINE_CONFIGURATION.md`.

## 1. Goto and destination labels must match exactly

Observed error:

```text
50002: Parse error in sequence
<Goto> Label <L_Error_Fiducial> not found
```

Cause: generated default-position sequences used `Goto` targets such as
`L_Error_Fiducial` while declaring the destination statement label as
`@L_Error_Fiducial`. YASE treats those as different names. The sequence can
fail before any query, popup, or hardware motion.

Correction for new files: every label that can be reached by `Goto` is written
as the exact plain `L_...` target. Do not add a leading `@` to a destination
label unless the `Goto` target also includes it.

Prevention:

- Compare every constant `Goto` target with the complete set of statement
  labels.
- Matching is exact, including a leading `@`, spelling, spaces, and case.
- Audit generated `.xseq` files before loading them in TestMaster.
- A successful XML parse does not authorize or prove a safe machine move.

## 2. Saved files, open editor buffers, and runtime copies can differ

YASE/TestMaster may execute `$$tmp$$.xseq` and may hold a `.lock` file. An open
editor can retain old values after the source file was changed externally.

Prevention:

1. Stop the sequence.
2. Save and close the editor that owns the file.
3. Reopen the source `.xseq` from disk.
4. Verify the changed fields in YASE.
5. Rebuild only after the lock owner has released the file.

Never delete a live lock file. The owning editor can overwrite the repair with
its older in-memory copy.

## 3. The TMPython interpreter name is exact

Use `Python_310_PYTHON_AUTOMATION_INTERPRETER`. Do not use the historical
`Python_37_PYTHON_AUTOMATION_INTERPRETER` or `Python_310_ALIGNMENT_TEST`.
Error `5001` means the YASE value does not match a section in global
`D:\TestMasterData\config\TMPython.ini`.

## 4. ParamIn must contain JSON and ParamOut must be a variable

This installation uses `ParamIn` and `ParamOut`. An empty `ParamIn` produces
`10500: Expecting value: line 1 column 1 (char 0)`. Build valid, nonempty JSON
in a YASE string variable and connect a second string variable to `ParamOut`.

## 5. Use forward slashes for paths inside JSON

Single Windows backslashes can produce `10500: Invalid \escape`. Use:

```json
{"image_path":"D:/TestMasterData/data/Python_Automation/image.bmp"}
```

Inside an XSEQ XML attribute, encode JSON quotation marks as `&quot;`.

## 6. The Python module name follows the working directory

Modules directly in `python_env` use the bare filename without `.py`, for
example `vision_recognition_lab`. Do not invent a package prefix unless that
importable package actually exists below the configured working directory.

## 7. JSON writes and IMAQ image writes use different path rules

Ordinary `WriteToFile` accepts a verified absolute path under `python_env\log`,
but its parent directory must already exist.

The installed `IMAQWriteFile` wrapper works with a relative filename such as
`python_vision_input.bmp`; TestMaster resolves it below
`D:\TestMasterData\data\Python_Automation`. An absolute `python_env\log`
destination produced error `50003`.

Do not use `SaveImageToSpreadsheetFile` for the Python bridge. It treated the
`.tsv` path as a directory and attempted to create an `.imgcorr` sidecar.

## 8. An IMAQ image reference is not a filename

`r_Image_Ref` is an opaque NI/LabVIEW in-memory reference. Save the existing
reference through `IMAQWriteFile`, then pass the resolved image path to Python.

## 9. Static validation must not execute a motion sequence

For movement XSEQ changes, validate XML, labels, `Goto` targets, parameters,
and referenced files without running `MoveStage` or `SetAnalogOut`. A real run
requires fiducial checks, allowlists, bounds, operator confirmation, controller
state, and all normal machine interlocks.

## 10. Movement duration must fit the system wait timeout

Observed symptom: a system error/abort popup appeared while `Camera_X` was
still visibly moving during default position `1.0.0`.

Cause confirmed on 2026-07-17:

- `SUB_ApplyDefaultPositionMove.xseq` selected `VelocityCameraXSlow` for
  `Camera_X` and `Camera_Z`.
- Global `[MainVelocity]` defines `VelocityCameraXSlow = 500 um/s`.
- `D:\TestMasterData\System\SUB_SYS_AxisWaitFinish.xseq` has a hard-coded
  movement timeout of `45000 ms`.
- At `500 um/s`, only about `22500 um` can be travelled in 45 seconds, before
  allowing for acceleration.
- Default position `1.0.0` targets `Camera_X = -74997 um`; a delta greater
  than `22500 um` therefore times out even though the controller is still
  executing a valid move.

The timeout enters `SUB_SYS_ErrorHandler`. Aborting the YASE sequence did not
stop the already-issued stage command on this machine, so the stage continued
moving while the popup was visible. Never interpret a sequence-abort popup as
proof that physical motion has stopped.

The working Microcombsys absolute camera-position sequences use
`VelocityCameraXFast = 20000 um/s` for `Camera_X`/`Camera_Z` and
`VelocityCameraFast = 10000 um/s` for `Camera_Y`.

Prevention:

- Compute `abs(delta_um) / velocity_um_per_s` before issuing a move.
- Require predicted movement time plus margin to remain below the active wait
  timeout, or use a reviewed timeout appropriate for the planned move.
- For V10 standard-position, transition, and saved-entry-reference approach
  moves, do not add a large distance-failure branch just to decide whether the
  move is allowed. These moves are controlled by stage allowlists, fiducials,
  reviewed velocities, operator confirmation, and the duration check above.
  Keep the tight 350 um bound only for image-derived one-pass offset
  corrections.
- Use the machine-approved fast/slow velocity for the operation rather than
  selecting slow velocity unconditionally.
- Keep one reviewed completion mechanism. Do not stack
  `SUB_SYS_AxisWaitFinishList` and `SUB_SysCheckAxisMove` without a documented
  reason and compatible timeout behavior.
- A sequence abort must invoke an explicit, verified controller stop if the
  safety requirement is to halt physical motion.

## 11. Do not use fast speed for close-to-chip correction moves

Migration v4 proved the direct hardcoded-position XML shape, but it used fast
stage velocities. Fast approach can be appropriate for reviewed long camera
moves, but it is too aggressive once the camera, towers, chip, ball, trench, or
mirror are already close.

Prevention:

- Use medium speed for reviewed approach moves between nearby standard vision
  positions.
- Use slow speed for image-derived offset corrections.
- Never use `VelocityAlignFast`, `VelocityCameraFast`, or
  `VelocityCameraXFast` in a close-to-chip correction subsequence.
- Still check movement duration against the active wait timeout. Slow speed can
  time out on long moves, so do not blindly replace every approach move with
  slow speed.

## 12. Do not rebase a multi-step transition after every one-axis move

Observed during migration v6 audit:

- A transition helper can be called repeatedly by YASE, applying one returned
  move per loop.
- If Python recalculates `target = current + standard_delta` on every loop,
  the target drifts after the first axis moves. The same standard delta can be
  applied repeatedly even though the final coordinate looked correct on the
  first call.
- If tower X/Z motion is requested while the tower is still low, the tower can
  move laterally near the trench before reaching the final safe coordinate.

Prevention:

- Anchor the transition target once at the start of the transition and store
  it in sequence memory until the transition completes.
- Before tower X/Z motion, raise the active tower Y to a reviewed clearance
  coordinate; only lower Y after lateral axes are at target.
- Treat direct hardcoded-position subsequences the same way, because operators
  can run them independently from an unknown current position.

## 13. Installed JSON statements must also be registered in Sequencer.ini

Observed error:

```text
Parse error in sequence
Step 82: 'JSON_GetFieldValueBoolean' not found!
Step 85: 'JSON_GetFieldValueNumeric' not found!
```

Cause confirmed on 2026-07-23: the JSON statement VIs existed under
`C:\TestMaster\TestMaster\Functions\JSON\JSON_Statements`, but that folder was
not included in the global TestMaster statement search path. Files existing on
disk does not make their statements available to YASE.

Correction confirmed in the cleanroom: append this entry to the comma-separated
`[Statements] Path` value in `D:\TestMasterData\config\Sequencer.ini`, then
restart or reload TestMaster/YASE:

```text
#SM_ROOT#\\Functions\\JSON\\JSON_Statements
```

The V6 cleanroom runtime check now verifies this registration when called with
`--require-yase-json-statements`.

Prevention:

- Check global `Sequencer.ini` before using `JSON_GetFieldValueBoolean`,
  `JSON_GetFieldValueNumeric`, or `JSON_GetFieldValueString`.
- Do not rename XSEQ statements when the installed VI names already match.
- Do not hand-edit generated `prototypes.xml`; reload the configured statement
  folders.
- Parse-check every migrated sequence before allowing hardware motion.

## 14. A modal YASE popup blocks the positioning it asks for

Confirmed on 2026-07-23: a modal YASE capture dialog blocked the normal manual
camera and tower controls. Closing the popup immediately continued the
sequence, so it was not a valid positioning interval.

V6 capture dialogs must not claim that positioning is possible while they are
open. The guarded capture flow now provides two honest choices:

- `Capture current`: capture only if the displayed image is already ready and
  all motion has stopped.
- `Cancel to adjust`: stop the capture before the grab, verify that no stage is
  moving, adjust manually after the dialog closes, then rerun only that capture
  or convergence subsequence with the same V6 memory.

If only a vision ROI or selected feature is wrong, correct it in the Tk review
window without changing the stage pose or taking a new image.

## 15. Standard-geometry test bypass is not live alignment evidence

A control such as `TEST: Use Standard + Close` copies official geometry and
does not measure the live image. A zero residual from that data means the
standard geometry was assumed, not that the current part was aligned.

The repository V6 guarded record boundary rejects sessions marked
`TEST BYPASS` or `testing_bypass`; they cannot enter production V6 memory or
support final verification. The returned cleanroom note also references a
`Manual circle (no vision)` control that is not present in this repository
snapshot. Do not rely on that control until its source is copied back, reviewed,
and tested.

## 16. TMPython can block when its stdout pipe fills

Observed twice on 2026-07-23: V6 stopped indefinitely inside
`TMPython_ExecuteScript` during transition `2.1_to_2.4`. Both runs stopped at
the same boundary. The input file existed, but neither expected result file
existed. The same pure Python transition calculation completed in about
`0.002 s`, so the transition planner itself was not still loading and no
transition move had been issued.

Confirmed cause with the installed `testmaster-pyexec 2020.1.10+7804`: the
TMPython worker prints every complete input dictionary to stdout before it
starts the statement:

```python
print(pformat(self.input_params))
```

TestMaster uses stdout for the initial host connection information but does
not continuously drain the pipe afterward. Repeated Python calls can
therefore fill it; the worker then blocks in `print()` before producing a
result, while YASE waits inside `TMPython_ExecuteScript`. This matches the log
stopping after `Statement execution thread instance initialized` and before
`Statement execution thread started`.

Applied fix: the unsafe `print()` is removed from the installed TMPython
package with `patch_tmpython_stdout.py` (in the migration's Python working
directory); the existing file-based debug logger still records the input.
Re-run this script after any virtual environment rebuild or package
reinstall, then restart TestMaster once, because an already-running host has
the old adapter loaded in memory. The V6 cleanroom runtime check now reports
`tmpython_stdout_safety: ok` only when the active package is patched, and
`fail` (not just a warning) when the unsafe print is still present.

Diagnostics and recovery:

- Check that the input JSON exists while both result files are absent.
- Inspect the newest `tmpython_*.log`; note whether it stops between thread
  initialization and thread start.
- Run the same pure Python workflow function outside TMPython and confirm it
  returns promptly.
- Check for accumulated `python.exe -m tmpython.lv_interfaces` processes.
- Abort the sequence and verify that no stage is moving. If the call does not
  release, restart TestMaster to close its TMPython hosts. Before restarting
  the full main workflow, account for the current physical state; do not
  blindly start from the beginning while a ball is still held.

## 17. The vision review window can go blank/"Not Responding" even though the code is correct

Observed on 2026-07-23: `SUB_V6CaptureReviewRecord_2.4.1_ReadOnly.xseq` (and
any other capture review step) reached `TMPython_ExecuteScript` for
`V6VisionReviewRecordStep`, opened a `Vision Recognition Lab v3` window with a
blank/black canvas, and Windows marked it `(Not Responding)`. The TMPython log
showed the call had started normally with no exception, and issue 16's stdout
fix was already applied and verified safe, so the worker was not blocked on
the stdout pipe.

Cause confirmed on 2026-07-23: TestMaster's TMPython bridge (`tmpython`)
always calls statement code from a background worker thread
(`TMPythonSTMTThread`), never the process's true main thread.
`open_v6_vision_review_ui` in `python_vision_geometry/v6_offset_workflow.py`
used to call `run_vision_recognition_lab_session` in-process, so the review
window's `tkinter` `root.mainloop()` ran on that background thread. Tkinter's
`mainloop()` is unreliable off the true process main thread on Windows: the
window can be created and even draw once, but the OS message pump for it
stops being serviced reliably, which is exactly the
blank-canvas-then-"Not Responding" symptom. Replaying the exact same call
(the saved `*_capture_input.json` files under `python_env/log` are exact
replays) confirmed it: called from the main thread the window worked every
time; called from a background thread the window was created but Windows
immediately reported it as not responding, with no Python-level exception or
deadlock in the review code itself.

Applied fix: `open_v6_vision_review_ui` no longer calls
`run_vision_recognition_lab_session` in-process. It launches
`_vision_review_subprocess_runner.py` as a fresh subprocess via
`subprocess.run([sys.executable, ...])`, passing the call arguments through a
temporary JSON file and reading the result back the same way. `sys.executable`
guarantees the correct interpreter, and the subprocess gets its own real main
thread, so `mainloop()` always runs where Tkinter expects it. The function's
return value and the existing `roi_output_path`/`result_output_path`
file-writing contract are unchanged; only the mechanism used to reach the GUI
changed.

Prevention:

- Any TMPython statement that opens a `tkinter` window must run that window in
  its own subprocess (`sys.executable`, not a bare `"python"` string), not on
  the calling thread. TMPython statement code always executes on a background
  thread, never the process main thread.
- Do not treat a blank/black review window plus Windows "Not Responding" as
  proof of an infinite loop or a bad image; reproduce the exact call outside
  TestMaster first (the saved `*_capture_input.json` files in `python_env/log`
  are exact replays) before assuming the recognizer or capture logic is at
  fault.
- If a second, wrongly-interpreted `tmpython.lv_interfaces` process appears as
  a child of the correctly-configured `.venv` worker, do not assume it is the
  cause of a given hang without checking the TMPython log's `Actual
  interpreter` line for that specific call first; that has turned out to be a
  real, separate anomaly unrelated to this freeze.

## 18. `standard_positions.json` exists in multiple unsynced copies

Observed on 2026-07-27: a real correction to standard position `3.1`
(`tower_2.x`, `camera.x`) was applied to
`migrations/migration_v9/standard_positions.json` and the migration's
generator was re-run. All migration_v9 tests passed. Running the *full*
suite afterward failed two unrelated-looking tests in
`test_migration_v6_yase_vision_workflow.py` that assert
`migrations/migration_v6/standard_positions.json` is an exact copy of
`Standard position images/v4/standard_positions.json`.

Cause: this repository accumulated at least six independent copies of the
same v4-notebook-transcribed position dataset, none of them kept in sync by
any generator:

```text
Standard position images/v4/standard_positions.json         <- canonical source
migrations/migration_v6/standard_positions.json              <- manual copy
migrations/migration_v6/standard_positions_v4/standard_positions.json  <- manual copy
migrations/migration_v9/standard_positions.json               <- manual copy
migrations/migration_v9/standard_positions_v4/standard_positions.json <- manual copy
```

Each migration's generator (`generate_v6_yase.py`, `generate_v9_yase.py`)
only *reads* its own migration-root copy to bake numeric targets into
generated `.xseq` files; none of them write the `_v4` mirror or the
top-level canonical copy. The `_v4` mirror path is only referenced as a
string (the machine-side deployment path baked into generated JSON
payloads), so nothing catches drift between it and the root copy except a
human, or a test written specifically to compare them.

Correction: before editing any position value, `grep` the whole repository
for the exact numeric value being changed (not just the one file assumed to
be "the" source) to find every copy, and edit all of them together.

Prevention:

- Treat a position-data edit as incomplete until a full-repo `grep` for the
  old value returns nothing.
- Run the full test suite (not just the migration being edited) after any
  `standard_positions.json` change - the cross-copy consistency check lives
  in a different migration's test file than the one being edited.
- Do not assume "the generator regenerated cleanly" means the data is fully
  applied; the generator only ever reads its own migration's root copy.

## 19. A safety guard's invariant can silently stop being true after a workflow restructure

Observed on 2026-07-27 in migration_v9: `validate_no_ball_1_reentry_after_ball_2`
blocked any ball_1 transition move whenever memory contained *any* ball_2
capture record, on the theory that ball_2 records existing meant ball_1 must
already be fully placed and must not be disturbed again. That was a correct
proxy under the original single-`MainWorkflow` design, which always ran
ball_1 to completion before ball_2 started.

Cause: splitting the workflow into independent `SUB_V9Ball1Workflow_Guarded.xseq`
/ `SUB_V9Ball2Workflow_Guarded.xseq` (explicitly supporting either run order)
made the proxy false in the "ball_2 first" case - ball_2 records now exist
long before ball_1 has moved at all, so the guard blocked a fully safe,
intended operation. The guard's code did not change; the surrounding
workflow's shape did, and nobody re-derived whether the guard's assumption
still held.

Correction: removed the guard from migration_v9 (`migrations/migration_v6`
keeps its own copy, since v6 still runs strictly in order and the assumption
still holds there). The actual physical concern it was gesturing at - don't
re-disturb a ball that is already seated at its exact final height - is now
handled structurally instead of by a memory-content proxy: neither ball
workflow performs the final Y descent at all (`SUB_V9FinalPlacement_Guarded.xseq`
does both, only after both ball workflows have reached their `X.5.1` holding
point), so there is no "already finally placed" state for either ball to
disturb until both are ready together.

Prevention:

- When restructuring a workflow's control flow (splitting an orchestrator,
  changing call order, allowing steps to run in a new order), explicitly
  re-check every existing guard whose condition depends on cross-step or
  cross-target memory state, not just guards on the specific step being
  changed. A guard testing "does X exist" is often really testing "did step Y
  already happen," and restructuring can break that equivalence silently.
- Prefer expressing a safety invariant in terms of the actual physical state
  it protects (e.g. "is this ball already at its final height") over a proxy
  condition (e.g. "does the other ball have any records"), since the proxy
  can stop tracking the real thing after a restructure while the guard
  keeps compiling and running without complaint.

**Follow-up (2026-07-27, same audit pass):** three more instances of this
exact pattern were found by deliberately re-checking every hard-coded
capture/transition-ID reference in `v9_offset_workflow.py` against the new
either-order call graph, rather than assuming the one fix above was the only
one:

- `CORRECTION_PREREQUISITES["4.1.1"]` required ball_1's entire `2.5_to_final`
  transition to be complete before ball_2 could run its first correction -
  circular under the new split (that transition now only runs from
  `SUB_V9FinalPlacement_Guarded.xseq`, which itself needs both balls at
  `X.5.1` first). Fixed to match `"2.1.1"`'s empty entry.
- `validate_side_insertion_clearance` and `collision_ordered_offset_moves`
  both unconditionally required ball_1's fine `2.4.1`/`2.5.1` measurement to
  already exist (real collision-clearance code, not just a gate) -
  impossible if ball_2 runs first. `validate_side_insertion_clearance` also
  had a *second*, self-referencing version of the same bug: it required
  ball_2's own `4.4.1`/`4.5.1`, at a point in ball_2's own chain
  (`4.1_to_4.2`) before those captures exist in *any* run order. Fixed by
  adding `common_frame_reference_position()`, a shared helper that prefers
  the precise fine measurement when available and otherwise falls back to
  the tower's current raw pose - generalizing the fallback
  `validate_side_insertion_clearance`'s ball_1 branch already used for
  itself, to cover ball_2 and the self-reference case too.
- `invalidate_dependent_plans`/`clear_downstream_transition_records` used a
  single flat `WORKFLOW_CAPTURE_IDS` tuple (every ball_1 id before every
  ball_2 id) and an index comparison to decide what counts as "downstream"
  of a re-recorded capture - so re-recording an early ball_1 capture wrongly
  invalidated ball_2's unrelated, already-converged state. Fixed by adding a
  same-`target` filter to the existing "downstream" computation.

Prevention (in addition to the above): when a bug of this shape is found,
don't assume it's isolated - grep for every other hard-coded ID reference in
the same file and check each one's reachability under the new call graph
before considering the restructure done.

## 20. An automated move to a measurement's own reference point makes the measurement meaningless

Observed on 2026-07-27 in migration_v9: `SUB_V9DailyCalibration_Guarded.xseq`
called `SUB_V9MoveToPosition_1.0`/`1.1` (hardcoded `MoveStage` to the stored
default `1.1` coordinate) immediately before calling
`SUB_V9ArmCalibration_tower_1_ReadOnly.xseq`, and the mirrored `3.0`/`3.1`
before `tower_2`'s calibration. Nothing crashed, no test caught it - the
sequence ran cleanly and produced a number every time.

Cause: `SUB_V9ArmCalibration_tower_{1,2}_ReadOnly.xseq`'s whole purpose is to
measure `today's actual live tower X/Z` minus `the stored default`, at the
moment the vacuum is manually engaged on the ball - that's the entire
definition of "day-to-day drift." Automatically driving the tower to that
same stored default via `MoveStage` right before taking the reading means
the "live" position *is* the default, by construction, every single day. The
calibration would compute `offset ≈ 0` regardless of any real physical
drift, silently defeating its own purpose while still returning a
plausible-looking, successfully-recorded value. This is a different failure
shape from the "stale reference" bugs (items 18-19 above): those produce a
wrong answer from old data; this one produces a *content-free* answer from
data that was never independent of what it's being compared against.

Correction: removed the `SUB_V9MoveToPosition_*` calls from
`SUB_V9DailyCalibration_Guarded.xseq` entirely. It now only does memory init
plus the two read-only calibration calls - it never issues a `MoveStage` for
either tower. The operator must manually position and physically engage
each tower's vacuum (optionally using `SUB_V9MoveToPosition_1.0/1.1/3.0/3.1`
individually for a rough approach, then fine-adjusting by hand) before
running the calibration sequence, exactly the same "operator positions,
then runs a read-only guarded sequence" pattern already established for
`SUB_V9CaptureReviewRecord_*_ReadOnly.xseq` and every other capture step in
this migration - it just hadn't been applied consistently to this one yet.

Prevention:

- Before automating any step that leads into a measurement, ask what the
  measurement is *for*. If the answer is "to detect a difference from some
  reference," never let the automation put the thing being measured
  deliberately at that same reference first - the tell is a comparison whose
  two sides can only ever be forced equal, not a comparison against
  independently-arrived-at data.
- A sequence that needs the operator to manually position or jog the machine
  mid-workflow cannot be one continuous guarded `.xseq` chain: a modal popup
  blocks the very manual controls it's asking the operator to use (item 14
  above), and a non-blocking status line doesn't pause execution at all. The
  manual step has to happen *before* the sequence starts (as its own,
  separately-invoked step), not embedded inside it.
- A test asserting "the expected subsequences are called" is not enough to
  catch this - `SUB_V9DailyCalibration_Guarded.xseq` had a passing test for
  exactly that. The missing check was the *absence* of an unwanted
  `MoveStage`/`SUB_V9MoveToPosition_*` call, not the presence of a wanted one.

## 21. Final ball-to-laser target was measured from the laser rectangle's centroid instead of its source edge

Observed on 2026-07-31 in `cleanroom code`: the final-placement preview in
`cleanroom_review_ui.py` drew the "final target" marker overlapping the laser
rectangle's printed fiducial grid instead of clearing it, and
`top_ball_measurement()`'s output put ball 1's surface 588 um *inside* the
rectangle instead of the intended 39 um clear of it (verified against the
real `2.4.1` demo image's detected rectangle, whose centroid sits 627 um from
its own right edge).

Cause: `FINAL_TARGETS_UM["ball_1"]["machine_x_um"] = 289.0` and
`["ball_2"]["machine_x_um"] = 989.0` were built as `<gap> + <ball radius>`
and `<source-to-taper span> - <gap> - <radius>` - i.e. as offsets from the
laser rectangle's right short edge, the physical source reference. But
`top_ball_measurement()` computed the ball's position relative to
`rectangle_frame()`'s `center_px` (the rectangle's centroid), not its edge.
The two reference points only coincide if the rectangle's long-axis
half-length is zero, which it never is - the mismatch is not a rounding
error, it is the entire 627-634 um offset.

Correction: `top_ball_measurement()` (`cleanroom_workflow.py:1294-1335`) now
subtracts `frame["right_short_edge_x_um"]` before returning
`measured_machine_x_um`, and the review UI's `_laser_frame_indicator()`
(`cleanroom_review_ui.py:326-333`) adds it back before projecting to pixels
for the preview. `FINAL_TARGETS_UM`'s values did not change - only the
reference point they are measured from.

Prevention:

- When a constant is built as `<gap> + <radius>` from a named physical
  feature ("the rectangle's edge," "the trench floor"), verify the code
  measures from that exact feature, not from a geometrically-convenient
  stand-in like a shape's centroid. The numbers can be internally
  self-consistent (289 = 39 + 250 checks out) while still being measured
  from the wrong origin.
- The same file already had the correct pattern one step earlier
  (`rise_and_clear_deltas` uses `right_short_edge_x_um`, not centroid) - when
  two nearby functions solve the same kind of "where is X relative to this
  rectangle" problem, check they use the same reference point before
  trusting the newer one.
- Where a UI draws a preview from the same constants a downstream
  calculation uses, verify the preview matches the calculation's reference
  frame too; a wrong-looking preview is what actually surfaced this bug.

## 22. Opening a generated `.xseq` in the YASE sequence editor silently rewrites it and can break UTF-8 tooling

Observed on 2026-07-31: `SUB_CleanroomBall1Workflow_Guarded.xseq` (generated
by `generate_cleanroom_yase.py`) had a `.lock` file next to it (owner
`chenj`, host `Lenovo-Jiaqi`, opened around 11:38, still present at 12:33)
and had grown from 788 KB to 1.02 MB with no corresponding change to the
generator. Running `cleanroom_preflight_check.py` against it crashed with
`UnicodeDecodeError: 'utf-8' codec can't decode byte 0xb5`.

Cause: the file sat open in the YASE/TestMaster sequence editor for about 55
minutes and auto-saved every 5 minutes (23 `<History><Entry>` lines, one per
save, versus the single generator entry every other `.xseq` file in the same
batch has). Each save had the editor auto-fill every parameter's empty
`Description=""` attribute with canned help text pulled from its statement
library - 3,974 of them, one of which ("...move distance in um.") was
written as a raw Latin-1 byte (`0xB5`) rather than UTF-8. The same saves also
dropped `<Tag>cleanroom_entry_point</Tag>` from `<SequenceTags>` and added an
unbound `LastChangeTime` output parameter to 24 `SetAnalogOut` statements.
Statement count, label count, and control-flow (`Goto`/
`TMPython_ExecuteScript`/`MoveStage` counts) were untouched - this is editor
re-serialization noise, not a hand-edited logic change, but it still broke
the one Python tool that reads these files with `encoding="utf-8"`.

Correction: re-ran `generate_cleanroom_yase.py`, which regenerates all 9
entry-point `.xseq` files from `TRANSITION_SPECS`/`CAPTURE_SPECS` and is
idempotent for files the editor never touched.

Prevention:

- Treat a generated `.xseq` with more than one generator-style `<Entry>` in
  its `<History>`, or a `.lock` file next to it, as suspect - diff its size
  and `Description` count against a sibling file generated in the same batch
  (they should be nearly identical) before trusting it, and regenerate
  rather than hand-fix.
- Do not leave a freshly-generated `.xseq` open in the GUI sequence editor
  for extended browsing; the editor's auto-save is not a no-op even when no
  field is intentionally edited.
- `cleanroom_preflight_check.py`'s `UnicodeDecodeError` crash (rather than a
  clean `[fail]` line) means an editor-corrupted file currently aborts the
  whole preflight run instead of being reported per-file - worth hardening
  later, but regeneration was sufficient here.

## 23. An axis-ordering comparison was inverted relative to the axis's own sign convention

Observed on 2026-07-31 in `cleanroom code`: `ordered_tower_moves()`
(`cleanroom_workflow.py`, used only by the calibrated entry move) raised
`machine_y_um` first when `target_y > current_y`, and moved it last
otherwise. Every other transition kind in the same file
(`coarse_to_trench`, `rise_and_clear_laser`, `final_place`) uses a fixed
axis order that always rises before lateral motion and descends only
after; this function was the only place implementing a *conditional*
order, and directly executing it before and after the fix showed it chose
the opposite of that pattern.

Cause: `machine_y_um` increases *downward* (`cleanroom code/README.md`'s
own Side-View Rule: "down the image is positive machine_y_um";
independently confirmed by a passing test asserting a +50 um delta for a
ball that needs to descend further into a trench). `target_y > current_y`
is therefore true exactly when the target is *physically lower*, not
higher. The comparison reads as if a larger `machine_y_um` meant "higher,"
which is backwards for this axis - so the function raised (moved Y) first
when the move was actually a descent, and delayed the Y move until last
when it was actually a rise: descending into unknown lateral territory
first, then staying at the lower, less-safe height for the entire lateral
traverse before finally rising.

Correction: flipped the comparison to `target_y < current_y`, verified by
calling the function directly with both a rising and a descending target
and confirming the resulting stage order in each case.

Prevention:

- When a function's axis order depends on comparing a "current" and
  "target" value, verify the comparison against the axis's *actual,
  documented* sign convention, not the comparison operator's surface
  reading. "Larger" does not always mean "more" of the
  physically-intuitive quantity.
- When one function in a file implements a *conditional* version of a
  pattern every other function in the same file implements as a *fixed*
  rule, treat the conditional one with extra suspicion - it is the one
  place a sign error can hide without an obviously-wrong fixed order to
  compare against.
- Verify axis-ordering logic by direct execution with concrete before/after
  values on both sides of the condition, not by reading the comparison and
  reasoning about which direction it "should" go.

**Follow-up (2026-07-31, same day):** the correction above was itself
backwards. It relied on `cleanroom code/README.md`'s stated rule ("down the
image is positive `machine_y_um`") plus a passing test, both of which traced
back to the same unverified assumption about image orientation - "verified
by direct execution" here only confirmed the fix was internally consistent
with that assumption, not that the assumption was true on the real machine.
Direct confirmation against the real machine showed `machine_y_um` increases
**upward**, the opposite of what this entry assumed; the comparison has been
reverted to the original `target_y > current_y`, which was correct all
along. See item 25.

## 24. A move-metadata-based position tracker was unconditionally cleared by the very next capture

Observed on 2026-07-31 in `cleanroom code`: `final_place_deltas()` needs
the ball's current height, but the only side-view (Y) measurement happens
three captures earlier (`X.2.2`); the fine top-view captures used for the
final X/Z target (`X.3.1`/`X.4.1`/`X.5.1`) cannot see height at all.
Tracing the write path showed `y_position_tracking[target]` was written
once, when the `rise_and_clear_laser` transition's Y move was applied, and
was then unconditionally cleared by `invalidate_downstream_for_capture()`
on *every* subsequent capture recording for that target - including the
very next one (`X.3.1`), which always runs immediately afterward on the
plain, non-retake happy path. Reproduced directly: recording `2.3.1` after
seeding a Y anchor left `y_position_tracking` empty, and the function
reading it raised `ValueError`.

Cause: `invalidate_downstream_for_capture()`'s job is to purge state that a
re-recorded capture invalidates. Its `y_tracking.pop(target, None)` was
unconditional - it ran for *any* capture belonging to that target, not
just the one the tracked value actually depended on. `X.3.1` has nothing
to do with the Y measurement from `X.2.2`, so recording it should not have
touched the Y tracker at all. This meant `final_place` could never succeed
even once, with zero retakes involved.

Correction: replaced the move-metadata-threaded tracker with a
position-anchor system. `X.2.2` (and, newly, `X.4.1` + `X.5.1` for X/Z)
each pair their own vision measurement with their own recorded raw tower
position at capture time, forming a fixed anchor
(`update_position_anchors_after_capture()`); the current position at any
later point is computed as `anchor value + (fresh QueryStage position -
anchor's raw position)`, never cached. `invalidate_downstream_for_capture()`
now only clears an anchor when *its own* source capture(s) are being
re-recorded or purged as downstream of an earlier retake. This also fixed
a related, previously-unnamed gap: the X/Z final-placement math had been
re-deriving from the original `X.4.1`/`X.5.1` photos every time with no
check that the tower hadn't moved since (e.g. an operator manually jogging
a stage for a better-focused review image) - the anchor system makes both
axes equally robust to that, since it always recomputes from a fresh stage
query rather than trusting a cached value.

Prevention:

- When a "downstream invalidation" function pops a piece of state, check
  that the state's *own* dependency (what it was actually computed from) is
  what is being tested for invalidation - not just "this capture belongs to
  the same target." A blanket per-target clear will fire on unrelated
  captures.
- Test the happy path end-to-end, not just retake/error paths: this bug
  meant the workflow could never reach `final_place` successfully even
  once, and nothing caught it until asked to trace exactly how a value
  survives from one capture to a step three captures later.
- When a value can only be directly measured once but needs to remain valid
  across several subsequent steps (and possibly across a separately-invoked
  `.xseq` run), prefer anchoring it to a raw, always-fresh-queryable stage
  coordinate over caching the derived value itself - the former is
  automatically correct after any intervening motion, commanded or manual;
  the latter requires threading updates through every path that could
  invalidate it, and is easy to get wrong (as item 23 above shows, in a
  different shape, in the same file, on the same day).

## 25. A documented axis sign convention was backwards, and every vision-derived Y move inherited the error

Observed on 2026-07-31: the operator corrected `cleanroom code/README.md`'s
Side-View Rule, which claimed `trench_top_surface` sits above
`trench_bottom_floor` in the image; on the real machine it is the opposite
(the top surface sits visually *lower* - a larger pixel-y - than the
floor). Investigating the implication of that correction led to also
confirming, directly against the real machine, that `machine_y_um`
increases **upward** - the opposite of what item 23 above, and every
vision-derived `machine_y_um` delta computation in this file, had assumed.

Cause: two related claims - "`trench_top_surface` above
`trench_bottom_floor`" and "down the image is positive `machine_y_um`" -
were bundled in the same README sentence and both traced back to the same
unverified assumption. The vision-side math (`side_geometry()`'s signed
pixel calculation) is self-correcting for image orientation and was never
wrong. But `coarse_to_trench_deltas()`, `rise_and_clear_deltas()`, and the
Y position anchor (`update_position_anchors_after_capture()`, item 24)
all applied a computed `side_y_down_um` delta **directly, unflipped**, as
the `machine_y_um` delta - correct only if increasing `machine_y_um` means
moving toward the floor. It does not; it means moving up, away from the
floor. Every vision-derived Y move in the system had been computing the
opposite of the needed direction. Item 23's fix is also implicated: it
relied on the same wrong "down the image is positive `machine_y_um`"
assumption, cross-checked only against a test and a documentation rule that
had both separately inherited the same error - so that fix was itself
backwards (see the follow-up note on item 23).

Correction:

- `coarse_to_trench_deltas()` and `rise_and_clear_deltas()` now negate the
  vision-computed `side_y_down_um` delta before returning it as the
  `machine_y_um` delta.
- The Y position anchor now computes `zero_machine_y_um = measured_machine_y_um
  + measured_side_y_down_um` (a sum, since the two quantities move in
  opposite physical directions) instead of the direct pass-through used
  before, and reads it back as `zero_machine_y_um - current_raw_y`.
- `ordered_tower_moves()`'s comparison was reverted to the original
  `target_y > current_y` (see item 23's follow-up).
- `cleanroom code/README.md`'s Side-View Rule now states the real trench
  orientation and cites direct machine confirmation, not image-direction
  inference, for the `machine_y_um` sign.
- The X/Z position anchor was not affected - that convention was
  independently verified against real captured images earlier the same day
  (item 21) and the operator did not raise any concern about it here.

Prevention:

- A documented "rule" that bundles two claims in one sentence can have one
  right and one wrong; verify each independently. Confirming the vision math
  is self-consistent does not confirm the hardware-facing half of the same
  sentence.
- Multiple pieces of "independent" evidence (a passing test, a stated rule,
  a self-consistency check) can all trace back to the *same* unverified
  root assumption and agree with each other while all being wrong about the
  real hardware. Only a fact obtained independently of that assumption -
  direct confirmation from someone who knows the physical machine, or
  actual hardware testing - breaks the chain.
- When a sign convention gets corrected, re-check every *other* piece of
  code that was justified using the same now-suspect reasoning, not just
  the one place the correction was requested for. Item 23's fix is exactly
  this kind of unchecked reasoning, made confidently, with tests, and still
  wrong.
- For a gravity-relevant axis (up/down), prefer asking "does a larger
  number mean physically higher or lower" as a direct, plain-physical
  question before writing or trusting any comparison that depends on the
  answer. Never infer it from image-pixel conventions, which are exactly
  the kind of thing multiple valid mental models can disagree about - and
  say so explicitly if there is any risk of an image-coordinate convention
  being assumed where none was intended.

## 26. A generator and its validator agreed on a nonexistent `SetAnalogOut` prototype

Observed on 2026-08-07 during the V14 audit: the active cleanroom generator
emitted `SetAnalogOut` as Library `Analog` with only `Analog Line` and `Value`,
and the active preflight expected that same shape. The two files therefore
validated each other while both contradicted the real TestMaster statement
prototype.

Independent evidence from `TestMaster Documentation 2020.1.10 (1).pdf`, page
887, and the 2026-08-04 deployed `prototypes.xml` agrees on the actual
contract: Library `IO`, `Analog Line` (`String`, Input), `Value` (`DBL`,
Input), and `LastChangeTime` (`DBL`, Output). The generator now emits all
three parameters and binds `LastChangeTime`; the preflight and a separate
test check the same official/deployed contract.

Prevention:

- Do not treat a generator and a validator built from the same assumption as
  independent evidence. Compare machine-facing statement signatures with an
  official manual or an exported/deployed prototype.
- For every generated YASE statement, check library name and the ordered
  parameter name/type/direction tuple, not merely the statement name or XML
  parseability.
- Keep an independent regression test for the statement contract so a future
  generator edit cannot silently teach its preflight the same mistake.

## 27. `reuse_allowed=false` metadata did not enforce single-use calibration

Observed on 2026-08-07 during the V14 movement recheck: calibrated entry plans
were labelled `calibration_offset_reuse_allowed: false`, but
`next_entry_move()` unconditionally replaced the existing `entry_ball_1` or
`entry_ball_2` transition. Re-running the same ball workflow in one active run
could therefore recreate the plan from the same daily offset. The arithmetic
did not double-add the offset, but runtime behavior contradicted the advertised
single-use contract and could restart a partially applied four-axis entry.

Correction: `next_entry_move()` now checks the persisted run-scoped entry
transition before planning anything. Any existing plan for that ball and run,
whether pending or complete, causes a fail-closed error and requires a new run.
The marker is written before YASE offers the first move, so aborting or failing
partway cannot silently make the calibration reusable.

Prevention:

- Treat safety metadata as a claim to test, not as an enforcement mechanism.
- Persist consumption before returning a motion proposal, then reject retries
  unless the workflow has an explicit, separately guarded recovery command.
- Test the same motion-producing command twice in one run and verify that the
  original persisted plan is unchanged.

## 28. Undirected Hough-line endpoints were allowed to choose a signed Machine-X axis

Observed on 2026-08-12 in Ball 1 run
`20260812T141618_local_p0200_a227e072`: the move into `4.1.1` went in the
correct leftward direction but travelled about `2264 um` too far. The hardware
reached the commanded target; the command itself was calculated from a
corrupted top-view X anchor.

Cause: `top_line_frame()` used the direction from a detected long-edge
endpoint toward its other endpoint as signed positive Machine X. A Hough line
is geometrically undirected, so the same physical edge may be returned with
either endpoint first. In the affected `2.1.1` image both long edges happened
to point image-left, turning a ball center that was approximately `-1132 um`
from trench-left zero into `+1132 um`. `coarse_to_trench_deltas()` then added a
normal image-right pixel delta to that image-left-positive coordinate. The
stored coarse target became approximately `+2649 um` instead of the intended
`+400 um`, and the later clear target of `-300 um` produced a `-2949 um` move
instead of about `-685 um` from the observed pose.

Correction:

- The named `P_bottom -> P_top` direction now defines positive Machine Z.
  Positive Machine X is constructed once as its clockwise image-plane normal,
  matching the verified image-right/increasing-Align-X machine contract.
- Top and bottom long edges validate alignment with that frame, but their
  endpoint order cannot select or reverse its sign.
- The coarse trench target is expressed directly in that canonical machine
  frame (`+400 um` from the left wall for Ball 1; the corresponding `-400 um`
  offset from the right wall for Ball 2). Raw image-X deltas are no longer
  added to a separately signed projected coordinate.
- New runs, X/Z anchors, capture contracts, and top frames carry an explicit
  top-X coordinate-convention identifier. Old or missing conventions fail
  closed and require a fresh run, so corrupted anchors are never silently
  reinterpreted.
- Regression coverage replays the exact affected `2.1.1` geometry and reverses
  every combination of the top, bottom, and trench-line endpoints. All eight
  combinations must produce the identical signed coordinate and target.

Prevention:

- Treat detected and hand-drawn line endpoints as undirected unless the UI
  explicitly asks the operator to draw from a named start point to a named end
  point.
- Construct each signed coordinate axis from named physical geometry and one
  documented machine/camera convention. Perform all target calculations in
  that frame instead of mixing screen-X/screen-Y arithmetic with projected
  machine coordinates.
- Version signed coordinate conventions in persisted operational state. A code
  correction must reject old anchors rather than applying new arithmetic to
  values created under a different sign definition.
- For sign regressions, reverse every endpoint combination. Testing only one
  convenient line ordering proves the arithmetic, not endpoint invariance.

## 29. Machine Z was incorrectly fabricated from a side-view coordinate

Observed on 2026-08-12 in completed run
`20260812T150317_local_p0200_3252754b`: both towers reached their commanded
final stage targets, but the balls did not arrive at the expected trench
locations in the top view. Machine Y height was not the failing coordinate.

Cause: the code treated horizontal refined-side geometry as Machine Z. That is
a plane-mapping error, not a motor-sign error: side view contains Machine X and
Machine Y, while Machine Z must come from top view. Ball 2's pre-fine path used
the side overhang axis for Z, and both final fine anchors mixed a top-view X
coordinate with this side-derived Z coordinate. An initial sign-inversion
hotfix was therefore conceptually invalid and was superseded.

Correction:

- Side view now supplies refined Machine Y only. Its operator-entered overhang
  remains visible for inspection but cannot command `Align_Z`.
- Pre-fine X/Z comes from coarse top captures `2.1.1` and `6.1.1`. With the
  top-view rectangle midpoint at Z zero, edges at +/-250 um, ball radius 250
  um, and a 50 um surface clearance, the centers target +550/-550 um.
- Fine X/Z comes entirely from `4.1.3 + 4.1.4` and `8.1.3 + 8.1.4`.
  Fine anchors store `zero_machine_z_um = captured Align_Z - measured top Z`;
  tracking uses fresh `Align_Z - zero_machine_z_um`.
- The top-only X/Z convention is versioned in runs, capture contracts, and fine
  anchors. Side-derived, old, or missing conventions fail closed and require a
  fresh run and captures.
- Regression coverage proves that changing the refined-side horizontal points
  cannot change any Z command, endpoint reversal cannot change top X/Z signs,
  and a manual tower move after capture is included exactly once.

Prevention:

- Declare which camera plane owns each machine coordinate: top owns X/Z; side
  owns X/Y. Reject cross-plane coordinates instead of adding a sign helper.
- Keep reviewed image coordinates and raw stage coordinates as different types.
- Test that every feature from the non-owning camera plane is absent from the
  movement provenance and cannot affect the commanded axis.
- Never use calculated regression deltas as manual recovery commands; recovery
  requires a separately reviewed clearance route and live readbacks.

## 30. Final spacing retained the wrong inter-ball gap after the overhang shift

Observed on 2026-08-12: the final-X report still advertised nominal surface
gaps of 39 um, 200 um, and 39 um even though the operator-entered side
overhang is approximately 50 um. Those figures were legacy hardcoded design
values, not distances recalculated from the current reviewed overhang.

Correction: the confirmed arrangement is `39/150/39 + 50 um`. Unshifted center
targets are 289/939 um; the one final-only +50 um shift produces 339/989 um.
The 650 um center spacing leaves 150 um between the surfaces of two 500 um
balls. The effective source-side surface clearance is 89 um (`39 + 50`), while
the opposite-wall clearance remains 39 um. Earlier X positioning and all Y/Z
targets are untouched.

New runs and capture contracts carry the final-X target convention. A run
created before this change fails closed instead of silently receiving changed
final targets after its captures were accepted.

Prevention:

- Represent an operator-requested global target adjustment as one named offset,
  not duplicated edits to independent ball constants.
- Distinguish nominal design gaps from distances measured from reviewed image
  geometry.
- Regression-test both absolute final X targets and their intended 650 um
  difference, rather than assuming a shared shift means spacing is unchanged.
- Keep final-only corrections out of coarse and intermediate movement paths.
