# Common YASE, TMPython, JSON, and Image-Bridge Mistakes

Last updated: 2026-07-27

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
