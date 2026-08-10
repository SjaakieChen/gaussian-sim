# Common YASE, TMPython, JSON, and Image-Bridge Mistakes

Last updated: 2026-07-31 15:45

Record every confirmed integration mistake here when it is discovered. Include
the visible error, actual cause, correction, and a prevention check. Machine
paths and full bridge details remain in `MACHINE_CONFIGURATION.md`.

## 1. Goto and destination labels must match exactly

Observed error:

```text
50002: Parse error in sequence
<Goto> Label <L_Error_Fiducial> not found
```

Cause: generated default-position sequences used targets such as
`L_Error_Fiducial` but declared the destination as `@L_Error_Fiducial`.
YASE treats those as different names. Parsing fails before any stage query,
popup, or hardware motion.

Correction applied on 2026-07-17: destination declarations in every file under
`SUB_default_positioning` were normalized to the existing plain `L_...` Goto
targets. This included the move helper, exposure helper, and positions 1-6.

Prevention:

- Compare every constant Goto target with the complete set of statement labels.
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

For movement XSEQ changes, validate XML, labels, Goto targets, parameters, and
referenced files without running `MoveStage` or `SetAnalogOut`. A real run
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
`VelocityCameraXFast = 20000 um/s` for Camera_X/Camera_Z and
`VelocityCameraFast = 10000 um/s` for Camera_Y.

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

## 11. Installed JSON statements must also be registered in Sequencer.ini

Observed error:

```text
Parse error in sequence
Step 82: 'JSON_GetFieldValueBoolean' not found!
Step 85: 'JSON_GetFieldValueNumeric' not found!
```

Cause confirmed on 2026-07-23: the JSON statement VIs existed under
`C:\TestMaster\TestMaster\Functions\JSON\JSON_Statements`, but that folder was
not included in the global TestMaster statement search path. Having the VIs on
disk is not sufficient; TestMaster must be told to load their folder.

Correction applied on 2026-07-23: append this entry to the comma-separated
`[Statements] Path` value in `D:\TestMasterData\config\Sequencer.ini`:

```text
#SM_ROOT#\\Functions\\JSON\\JSON_Statements
```

For example, the end of the value must contain:

```text
...,#SM_ROOT#\\core\\Master_Progs\\Sequencer.llb\\TMPython\\Statements,#SM_ROOT#\\Functions\\JSON\\JSON_Statements"
```

Then reload or restart TestMaster/YASE so the statement folders are loaded
again. This registration was proven by the V6 run at 14:13 local time: the
capture and offset sequences parsed and executed their JSON extraction steps.
The later offset abort was a separate residual-bound rejection.

Prevention:

- Check the global `Sequencer.ini` statement path before using
  `JSON_GetFieldValueBoolean`, `JSON_GetFieldValueNumeric`, or
  `JSON_GetFieldValueString`.
- Do not rename the XSEQ statements when the installed VI names already match.
- Do not hand-edit generated `prototypes.xml` files. Reload the configured
  statement folders instead.
- Parse-check every migrated sequence before allowing it to reach hardware.

## 12. A modal YASE popup blocks the manual positioning it asks for

Observed behavior: a YASE operator popup asks the operator to adjust camera or
tower focus and framing, but the open popup blocks the TestMaster/YASE manual
positioning controls. The requested adjustment cannot be performed while that
modal dialog remains open.

Cause: the current operator gate is a modal YASE dialog, not a non-modal pause
with live positioning controls. Dismissing the dialog immediately lets the
sequence continue, so it also does not create a safe adjustment interval.

Current operating rule:

- Do not assume camera or tower positioning can be changed while this popup is
  open.
- If positioning is wrong, cancel/abort the gate. Confirm that the sequence
  has stopped and that no previously issued stage command is still moving.
- Make the required manual adjustment only after the modal dialog is closed
  and normal positioning controls are available.
- Rerun only the appropriate capture/convergence subsequence from its expected
  physical position while retaining the correct V6 memory. Do not restart the
  full main workflow while a ball is already held unless performing the
  documented physical restart.
- If the captured image is acceptable and only the vision ROI or selected
  feature is wrong, correct it inside the vision-review window; no stage
  adjustment or new image is required.

Future sequences must not promise in-popup positioning unless they provide a
verified non-modal positioning mechanism. Otherwise the instruction must say
to cancel, position manually, and re-enter the capture step.

## 13. The standard-geometry bypass does not prove live alignment

`TEST: Use Standard + Close` intentionally copies the official geometry and
does not measure the current image. It exists only to exercise later guarded
workflow steps while the recognizers are being developed. A zero correction
after using it means “the standard geometry was assumed,” not “the live part
was measured at the standard location.”

The resulting review session, V6 memory record, and YASE-facing capture result
are marked `TEST BYPASS`/`testing_bypass`. Do not use a bypassed run as
production alignment evidence. For a temporary operator-supplied ball
measurement, use `Manual circle (no vision)` instead and draw from the ball
center to its outside edge.

## 14. TMPython can block when its stdout pipe fills

Observed twice on 2026-07-23: the V6 workflow stopped indefinitely at
`TMPython_ExecuteScript` during transition `2.1_to_2.4`. Both runs stopped at
the same boundary. The transition input file had been written, but neither the
Python transition result nor the YASE-copied result existed. Running the same
transition calculation directly completed in approximately 0.002 seconds, so
the transition planner itself was not still loading and no transition move had
been issued.

Confirmed cause with the installed `testmaster-pyexec 2020.1.10+7804`: the
TMPython worker printed every complete input dictionary to stdout before it
started the statement:

```python
print(pformat(self.input_params))
```

TestMaster uses stdout for the initial host connection information but does not
continuously drain the pipe. Repeated Python calls can therefore fill it. The
worker then blocks in `print()` before producing a result, while YASE waits
inside `TMPython_ExecuteScript`. This exactly matches the log stopping after
`Statement execution thread instance initialized` and before
`Statement execution thread started`.

Applied fix: the unsafe `print()` was removed from the active TMPython package;
the existing file-based debug logger still records the input. The versioned
`patch_tmpython_stdout.py` utility reapplies this repair after a virtual
environment rebuild or package reinstall. The cleanroom runtime check now
reports `tmpython_stdout_safety: ok` only when the active adapter is safe.

Diagnostic checks:

- Confirm the input JSON exists but both expected result files are absent.
- Inspect the newest `tmpython_*.log`; check whether it stops between thread
  initialization and thread start.
- Run the same pure Python workflow function outside TMPython and measure
  whether it returns promptly.
- Check for accumulated TMPython `python.exe -m tmpython.lv_interfaces`
  processes from previous runs.

Safe recovery: abort the sequence first and verify that no stage is moving. If
the Python call does not release, restart TestMaster to close its TMPython
hosts. A TestMaster restart is required once after applying the repair because
an already-running host has the old adapter loaded in memory. Before restarting
the full main workflow, account for the current physical state; in particular,
do not blindly start from the beginning while a ball is still held.

Validation performed after the repair:

- A TMPython statement returned successfully even when stdout was deliberately
  made unusable.
- The V6 cleanroom runtime check completed with zero failures and
  `tmpython_stdout_safety: ok`.

## 15. The vision review window can go blank/"Not Responding" even though the code is correct

Observed on 2026-07-23: `SUB_V6CaptureReviewRecord_2.4.1_ReadOnly.xseq` (and any
other capture review step) reached `TMPython_ExecuteScript` for
`V6VisionReviewRecordStep`, opened a `Vision Recognition Lab v3` window with a
blank/black canvas, and Windows marked it `(Not Responding)`. The TMPython log
showed the call had started normally and never showed an exception; the
worker was not blocked on the stdout pipe (issue 14's fix was already applied
and verified `safe`).

Cause confirmed on 2026-07-23: TestMaster's TMPython bridge (`tmpython`)
always calls statement code from a background worker thread
(`TMPythonSTMTThread`), never the process's true main thread. `open_v6_vision_review_ui`
in `python_vision_geometry/v6_offset_workflow.py` called
`run_vision_recognition_lab_session` (in `vision_recognition_lab.py`)
in-process, so the review window's `tkinter` `root.mainloop()` ran on that
background thread. Tkinter's `mainloop()` is unreliable off the true process
main thread on Windows: the window can be created and even draw once, but the
OS message pump for it stops being serviced reliably, which is exactly the
blank-canvas-then-"Not Responding" symptom. Reproducing the exact same call
directly (replaying the saved `v6_2_4_1_capture_input.json` from
`python_env/log`) confirmed it: called from the main thread the window worked
correctly every time; called from a background thread with `faulthandler`
watching, the window was created but Windows immediately reported it as not
responding, with no Python-level exception or deadlock in the review code
itself — the recognizer algorithms, image loading, and baseline data were
never at fault.

A second, related but distinct anomaly was present at the same time: TestMaster
was also seen running a *second* `python.exe -u -m tmpython.lv_interfaces`
process using the system-wide interpreter
(`C:\Users\NST\AppData\Local\Programs\Python\Python310\python.exe`) as a child
of the correctly-configured `.venv` worker, rather than the `.venv` interpreter
itself. No code anywhere in the vendored `tmpython` package or this project's
Python files spawns a subprocess, so this is happening below the Python
source level (most likely inside a native/compiled component reading the
venv's `pyvenv.cfg` `home` field). This was not root-caused, but the fix below
makes it moot for the review UI: the review GUI's interpreter is now chosen
explicitly.

Applied fix: `open_v6_vision_review_ui` no longer calls
`run_vision_recognition_lab_session` in-process. It now launches
`python_env/_vision_review_subprocess_runner.py` as a fresh subprocess via
`subprocess.run([sys.executable, ...])`, passing the call arguments through a
temporary JSON file and reading the result back the same way. `sys.executable`
guarantees the correct `.venv` interpreter regardless of whatever the
in-process ambiguity was, and the subprocess gets its own real main thread, so
`mainloop()` always runs where Tkinter expects it. The function's return
value and the existing `roi_output_path`/`result_output_path` file-writing
contract are unchanged; only the mechanism used to reach the GUI changed. The
old two-path import fallback (`migrations.migration_v6.vision_recognition_lab`
then bare `vision_recognition_lab`) is gone; the runner always imports
`vision_recognition_lab` directly relative to `python_env`.

Validation performed after the repair:

- Replayed the exact saved capture-2.4.1 input from a background thread
  (matching TestMaster's real call pattern) against the fixed code: the
  spawned `Vision Recognition Lab v3` window reported `Responding: True` with
  a normal ~155 MB working set (numpy/cv2/skimage loaded), where the
  in-process version reproduced the blank/unresponsive window every time.
- `py_compile` clean on both changed files; kept the `python_env` and
  `Migration\migration_v6` copies of `v6_offset_workflow.py` identical, per
  the existing convention for this file.

Prevention:

- Any TMPython statement that opens a `tkinter` window must run that window
  in its own subprocess (`sys.executable`, not a bare `"python"` string), not
  on the calling thread. TMPython statement code always executes on a
  background thread, never the process main thread.
- Do not treat a blank/black review window plus Windows "Not Responding" as
  proof of an infinite loop or a bad image; reproduce the exact call outside
  TestMaster first (the saved `*_capture_input.json` files in `python_env/log`
  are exact replays) before assuming the recognizer or capture logic is at
  fault.
- If a second, wrongly-interpreted `tmpython.lv_interfaces` process appears as
  a child of the correctly-configured `.venv` worker, do not assume it is the
  cause of a given hang without checking the TMPython log's `Actual
  interpreter` line for that specific call first; here it was a real,
  separate anomaly that turned out not to be what was freezing the review
  window.

## 16. MaxSingleMoveUm delta bound removed from v9 guarded moves (operator decision, not a bug fix)

Observed error:

```text
Planned absolute move delta exceeds MaxSingleMoveUm.
```

YASE error `33.0` (`L_Error_Delta`), raised by the `InRange` step inside
`SUB_V9ApplyOffsetCorrectionMove_Guarded`/`SUB_V9ApplyApproachMove_Guarded`.

Cause confirmed on 2026-07-30: `SUB_V9ArmCalibrationCorrection_tower_1_Guarded.xseq`
computed a real X-axis correction of about `-400 um` at position `2.1`
(`v9_arm_calibration_correction_tower_1_result.json`), because today's
manually-engaged position at `1.1` differed from the stored default by that
much in X (`v9_arm_calibration_tower_1_result.json`; Y drift was ~0 um at the
same time, consistent with ordinary hand-positioning tolerance, not a
measurement error). The correction move is applied through
`SUB_V9ApplyOffsetCorrectionMove_Guarded`, which borrowed its `350 um`
`MaxSingleMoveUm` bound from ordinary vision-based offset corrections (much
smaller deltas by nature) rather than a bound sized for manual-engagement
drift. The rejection was the safety bound doing exactly what it was built to
do, not a bug in the check itself.

Correction applied on 2026-07-30, by explicit operator decision after this was
flagged and discussed: removed the `MaxSingleMoveUm`/`InRange` distance bound
project-wide from v9, rather than sizing it for the calibration-correction
call site specifically.

- `validate_delta_statements()` in `Migration/migration_v9/tools/generate_v9_yase.py`
  no longer gates on `MaxSingleMoveUm` (it still computes and displays the
  planned delta on the operator status line - only the enforcement was
  removed).
- `L_Error_Delta`/`33.0` was removed from `success_and_error_end`.
- The equivalent Python-side `max_single_move_um` enforcement in
  `first_transition_move`/`tower_clearance_move_before_lateral_motion`
  (`python_vision_geometry/v9_offset_workflow.py`) was also removed.
- All v9 `.xseq` files were regenerated from the generator and redeployed to
  `SUB_v9_standard_positions`/`SUB_v9_vision_workflow`.

Current state / prevention:

- There is now no distance safety net on any v9 guarded move
  (`SUB_V9ApplyApproachMove_Guarded`, `SUB_V9ApplyOffsetCorrectionMove_Guarded`,
  arm-calibration-correction, transitions). A bad measurement, wrong
  reference, or sign error will be applied to hardware without a bound check
  catching it first.
- The stage allowlist, fiducial check, velocity check, and axis-wait timeout
  (see #10) are unaffected by this change - those still fail closed.
- If this needs revisiting: the arm-calibration-correction path was the one
  that actually needed a *larger* bound, not zero. Consider giving that call
  site its own cap sized for manual-engagement drift instead of reusing the
  vision-offset-correction cap, rather than leaving every guarded move
  unbounded.

## 17. The v9 review UI never had a way to draw the mirror ROI, so every first-time side-mirror review fails downstream

Observed error:

```text
Python transition planner returned ok=false or unsupported schema.
```

The transition result log (`v9_2_1_to_2_2_transition_result_from_yase.json`)
had the real reason: `"ok": false, "status": "side review must include a
reviewed mirror_roi; no Y correction was planned"`. This happened after a
2.1.1 review where the operator confirmed all 8 available feature roles
(ball_1_gross_ball, ball_1_side_ball, both trench lines, both trench sides,
chip_reference, laser_reference) - correctly. The saved session
(`v9_2.1.1_reviewed_session.json`) simply had no top-level `mirror_roi` key at
all, because there is no such role in the operator-facing role list; it is a
separate concept.

Cause confirmed on 2026-07-30: `mirror_roi_for_session()` in
`v9_offset_workflow.py` requires a `mirror_roi` rectangle (the boundary of the
mirrored/reflected sub-image showing the side view within the same captured
frame) to transform pixel coordinates into mirror-corrected space for any
Y-axis calculation. `tools/vision_role_setter.py` (the production review UI)
already had a `self._review_mirror_roi` attribute that gets read into the
saved session output, but the only place that ever *set* it was
`initial_session.get("mirror_roi")` at load time - i.e. it could only ever be
inherited from a prior session that already had one. No button, drawing mode,
or menu anywhere in the file let the operator define it in the first place,
and `standard_positions_v4/vision_role_defaults.json` (authored by the same
tool's standalone dev mode) never had one either. On a first-ever review of
any capture with side-mirror content, there was nothing to inherit, so this
always failed. This is a missing feature, not a bug to route around - the
underlying check is a real, necessary input to the Y-axis math, not an overly
strict bound like #16 above.

Correction applied on 2026-07-30: added a third "Mirror ROI (side-view
boundary)" input mode to `tools/vision_role_setter.py`, alongside the existing
"Draw ROI"/"Hand-drawn shape" modes - a plain click-drag rectangle (no
role assignment, no auto-detection) that sets `self._review_mirror_roi` and
renders as a persistent orange overlay. `capture_requires_mirror_roi()`
identifies which captures need one (any capture with a `trench_top_surface`,
`trench_bottom_floor`, or `*_side_ball` role - the 11 side-mirror captures:
2.1.1, 2.2.1, 2.2.2, 2.3.1, 2.6.1, 4.1.1, 4.2.1, 4.2.2, 4.3.1, 4.6.1, 4.6.2).
`_on_submit_review` now warns (with an explicit "submit anyway?" override,
matching the existing missing-roles prompt) if a required capture's mirror
ROI is still unset. Deployed identically to `python_env/tools/`, per the
existing convention for this file.

Validation performed after the repair:

- `capture_requires_mirror_roi()` checked against all 15 capture ids;
  correctly True for all 11 side-mirror captures and False for the 4
  top-only ones (2.4.1, 2.5.1, 4.4.1, 4.5.1).
- Simulated a full press/drag/release on the real saved 2.1.1 capture image;
  `self._review_mirror_roi` ended up correctly normalized (x2>x1, y2>y1) and
  survived through to `vision_session_payload()`'s `mirror_roi` field.
- Isolated the new submit-time gate from the pre-existing "roles not
  confirmed" gate by preloading the real saved 2.1.1 session (all 8 roles
  already confirmed): confirmed the dialog blocks submission when declined,
  allows it when accepted, and never appears once a mirror ROI is drawn.

Prevention:

- Any capture with a side-mirror role needs its mirror ROI drawn every
  session (it is not saved as a per-position default, and the operator
  confirmed on 2026-07-30 this can genuinely shift between captures) - check
  `roles confirmed: n / n | mirror ROI: SET` in the Review panel before
  submitting, not just the role count.
- If a transition/offset step aborts with a vague `ok=false` status, always
  read the actual `v9_<transition_id>_transition_result_from_yase.json` (or
  equivalent `_result.json`) in `python_env/log` - the YASE-visible status
  line is truncated/generic, but the JSON `status` field has the real reason.

## 18. There is no direct side view anywhere in this system - it is always through the mirror

This machine has no second camera pointed at the side of the ball/chip. Every
"side view" capture (`CAPTURE_REVIEW_CONTEXT_LABELS` literally names every one
of them `"... SIDE MIRROR VIEW ..."` - 2.1.1, 2.2.1, 2.2.2, 2.3.1, 2.6.1,
4.1.1, 4.2.1, 4.2.2, 4.3.1, 4.6.1, 4.6.2, and their v6 equivalents) is the same
top camera seeing the side profile secondhand, reflected through a physical
mirror in the frame. Raw pixel coordinates from that region are mirror-image
coordinates, not true vertical positions - see the Canonical Axes note in
`Migration/migration_v9/README.md`: `mirror-corrected vertical -> machine_y_um
-> Align_Y*`.

Why this matters beyond #17 above: #17 was one specific symptom (the review UI
had no way to *record* the mirror boundary at all). The broader, easy-to-repeat
mistake is writing or modifying *any* side-view geometry code - a new
measurement, a new transition, a debugging script, a quick sanity check - using
raw `image_y_px` (or line/circle coordinates from a side-mirror capture)
directly, without first passing them through `mirror_point_transform()` (or
`reviewed_trench_geometry()`/`mirror_roi_for_session()`, which call it) in
`python_vision_geometry/v9_offset_workflow.py`. Skipping that transform does
not raise an error - it just silently produces a flipped/wrong Y value, because
nothing about a raw pixel coordinate looks invalid on its own.

Prevention:

- Before writing or trusting any calculation that touches a side-mirror
  capture's pixel coordinates, confirm it goes through
  `mirror_point_transform()` (or a function that already does, like
  `reviewed_trench_geometry()`) - never treat `image_y_px` from a
  `SIDE MIRROR VIEW` capture as a direct, already-correct vertical position.
- If a capture is coarse/top-only (2.4.1, 2.5.1, 4.4.1, 4.5.1 -
  `capture_requires_mirror_roi()` returns `False` for these), this does not
  apply - there is no mirror content to transform.
- A silently wrong (e.g. sign-flipped or offset) Y measurement is a more
  dangerous failure mode than the `ok=false` abort in #17, because nothing
  stops the sequence - always sanity-check a new side-view calculation's sign
  and magnitude against a known-good manual measurement before trusting it on
  real hardware.

## 19. The #16 pre-flight abort removal did not carry over to v10 - both the distance bound and a new duration bound came back

Observed error:

```text
Predicted constant-speed move time exceeds 40 s for the 45 s wait timeout. No
new move was issued. Confirm the correct reviewed velocity or split the move
before continuing.
```

YASE error `37.0` (`L_Error_Duration`), raised by the `InRange` step inside
`validate_move_duration_statements()`/`move_stage_and_wait()` in
`Migration/migration_v10/tools/generate_v10_yase.py`, present in every
`SUB_V10MoveToPosition_*`, `SUB_V10ApplyApproachMove_Guarded`,
`SUB_V10ApplyOffsetCorrectionMove_Guarded`, and
`SUB_V10EntryDailyCalibration_Guarded` sequence.

Cause confirmed on 2026-07-30: when the v10 generator was written, it did not
carry forward the #16 decision. Worse, `validate_delta_statements()` brought
the `MaxSingleMoveUm`/`L_Error_Delta` distance bound back into
`SUB_V10ApplyApproachMove_Guarded`/`SUB_V10ApplyOffsetCorrectionMove_Guarded`,
and a `MAX_PREDICTED_MOVE_SECONDS` (`AXIS_WAIT_TIMEOUT_SECONDS -
AXIS_WAIT_MARGIN_SECONDS` = `45 - 5` = `40` s) duration bound was added
project-wide that v9 never had at all. Operator direction remains: no
pre-flight "no new move was issued" abort on either distance or predicted
duration - see #16.

Correction applied on 2026-07-30:

- `validate_delta_statements()` in `generate_v10_yase.py` no longer gates on
  `MaxSingleMoveUm` (`InRange`/`ifnum`/`Goto L_Error_Delta` removed; the delta
  calc that feeds the operator status line was kept).
- `validate_move_duration_statements()` no longer gates on predicted duration
  (`InRange`/`ifnum`/`Goto L_Error_Duration` removed; the
  `d_PredictedMoveSeconds` calc that feeds the operator status line was kept).
- `L_Error_Delta`/`33.0` and `L_Error_Duration`/`37.0`, and the now-unused
  `AXIS_WAIT_TIMEOUT_SECONDS`/`AXIS_WAIT_MARGIN_SECONDS`/
  `MAX_PREDICTED_MOVE_SECONDS` constants, were removed from
  `success_and_error_end()`.
- The already-deployed `SUB_V10MoveToPosition_*`, `SUB_V10ApplyApproachMove_Guarded`,
  `SUB_V10ApplyOffsetCorrectionMove_Guarded`, and
  `SUB_V10EntryDailyCalibration_Guarded` sequences (both under the top-level
  `SUB_v10_*` folders and their `Migration/migration_v10/SUB_v10_*` mirror)
  were patched directly to drop the same three-statement gates and error
  labels, rather than regenerated - regenerating would have discarded the
  editor-populated `Description` text those files had already picked up.

Current state / prevention:

- There is now no distance or predicted-duration safety net on any v10 guarded
  move, matching v9 per #16. The stage allowlist, fiducial check, velocity
  check, and the real axis-wait completion timeout (`L_Error_Timeout`, see
  #10) are unaffected - those still fail closed after a move is issued.
- Any future `generate_v10_yase.py` (or a `generate_v11_yase.py` derived from
  it) must not reintroduce `validate_delta_statements()`'s `InRange` gate or
  add a new predicted-duration gate without an explicit, separate operator
  decision - copying v9/v10 generator code forward is exactly how this
  regressed the first time.

## 20. v11's generator invented a `RETURN`/`XSEQFlowControl` statement that does not exist on this TestMaster install

Observed error, on real hardware, loading the freshly-deployed v11 sequences
(2026-07-31):

```text
50002: Parse error in sequence: SUB_CleanroomCameraOnly_To_1.1.xseq
Step 43: 'RETURN' not found!
Step 47: 'RETURN' not found!
...
```

The same error appeared for all 9 `SUB_Cleanroom*.xseq` files, at every
success/error exit point in each file, and - notably - for **both** copies
TestMaster loaded: the deployed `SUB_cleanroom_vision_workflow\` at the
process root *and* the dev-source copy under
`Migration\migration_v11\SUB_cleanroom_vision_workflow\`. TestMaster parses
`.xseq` files it finds anywhere under the process tree, including archived
migration folders, not just the live root folders - a stale or malformed
archived sequence can therefore produce real load-time parse errors even
though it is never meant to run.

Cause confirmed 2026-07-31: `success()` and `error_label()` in
`Migration/migration_v11/tools/generate_cleanroom_yase.py` each emitted an
inline `Statement Name="RETURN" Library="XSEQFlowControl"` at every exit
point, and `end()` emitted nothing but a bare `L_End` label - no file this
generator produced ever reached a real sequence-terminating statement.
`RETURN`/`XSEQFlowControl` does not appear anywhere in any other `.xseq` file
in this repository (v2/v4/v6/v9/v10, `SUB_default_positioning`, etc.); it was
never a real installed TestMaster statement. Every verified migration instead
routes every success/error branch through `Goto L_End` to one shared exit
block that performs, in order: `DisplayStatus` (Label="L_End") ->
`ReturnNumParam` (Library="XSEQDefinition", Name="ErrorType") ->
`ReturnStrParam` (Library="XSEQDefinition", Name="ErrorMessage") -> `EndSeq`
(Library="Standard").

Correction applied 2026-07-31: rewrote `success()`/`error_label()` to
`goto("L_End")` instead of the inline `RETURN` statement, and rewrote `end()`
to emit the real `DisplayStatus`/`ReturnNumParam`/`ReturnStrParam`/`EndSeq`
block (matching the verified v10 pattern exactly, including dropping the
now-redundant per-branch `DisplayStatus` call - status is displayed once, at
`L_End`). Regenerated all 9 files via `generate_cleanroom_yase.py` and
redeployed to both `SUB_cleanroom_vision_workflow\` (root) and
`Migration\migration_v11\SUB_cleanroom_vision_workflow\` (archive).
`cleanroom_preflight_check.py --require-tmpython
--require-yase-json-statements` passes with 0 failures against both copies.

Prevention:

- Never invent a YASE statement name/library pair. Before using one in a
  generator, grep every other `.xseq` file in the repository for that exact
  `Name="..." Library="..."` pair first; if it appears nowhere else, it is
  not verified to exist on this installation.
- A subsequence's only valid way to end is to reach a real terminating
  statement (`EndSeq`, optionally preceded by `ReturnNumParam`/
  `ReturnStrParam` for values the caller needs) - not a per-branch
  "return early" statement. Route every branch through `Goto` to one shared
  end label instead.
- Any future migration generator's self-test/preflight check should assert
  that `EndSeq` is actually reachable (e.g. present at least once in the
  generated statement list), not just that XML parses and Goto targets
  resolve - `cleanroom_preflight_check.py` did not catch this because
  `RETURN` parsed as syntactically valid XML with a resolvable-looking
  structure; only TestMaster's own statement-name validation caught it.
- Remember that TestMaster parses `.xseq` files under archived
  `Migration\migration_vN\` folders too, not only the live root folders -
  when regenerating a fix, redeploy to every location TestMaster's load log
  names, not just the live root copy.

## 21. v11's generator sent `current_`/`aftermove_`-prefixed JSON keys that `cleanroom_workflow.py` never reads

Observed error, on real hardware, running `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
after item 20's parse-error fix (2026-07-31), 15:52 local time - the sequence
now loaded and ran, but TMPython returned a real failure:

```text
{"ok": false, "action": "error", "status": "machine_positions_um.camera.machine_x_um is required"}
```

Cause confirmed 2026-07-31 by replaying the actual captured
`python_env/log/cleanroom_calibration_ball_1_input.json` directly against
`cleanroom_workflow.CleanroomWorkflowStep` outside TestMaster (same technique
as item 17's prevention note): `flat_fields()` in
`Migration/migration_v11/tools/generate_cleanroom_yase.py` built every JSON
key with a lowercased-prefix (`current_camera_machine_x_um`,
`aftermove_camera_machine_x_um`, ...), but `required_machine_positions_payload()`
in `cleanroom_workflow.py` is called with **no prefix** at every one of its
call sites (`record_calibration`, `require_calibration_command`,
`next_transition_move`, `record_applied_move`, `final_ball_to_laser`) - it
only ever looks for bare keys like `camera_machine_x_um`. The one place a
prefix genuinely is expected is `capture_pose_pair()` (used by
`record_capture`, for the grab-timing before/after pair), which explicitly
matches `before_`/`after_` - and the generator's `"Before"`/`"After"`
`flat_fields()` calls happened to already agree with that by coincidence.
Every other command (i.e. most of the guarded workflow) was affected: this
was not a calibration-only bug.

Correction applied 2026-07-31: `flat_fields()` now only emits a JSON-key
prefix for `before`/`after`; every other prefix (`Current`, `AfterMove`, or
any future one) emits bare keys, while the local YASE variable name
(`d_CurrentCameraXUm`, `d_AfterMoveCameraXUm`, ...) keeps its distinguishing
prefix unchanged - the two were conflated by using a single `prefix` argument
for both purposes. Regenerated all 9 files and redeployed to both
`SUB_cleanroom_vision_workflow\` (root) and
`Migration\migration_v11\SUB_cleanroom_vision_workflow\` (archive). Verified
by replaying the real captured (failing) input with the `current_` prefix
stripped directly against `cleanroom_workflow.CleanroomWorkflowStep.run()`:
returned `{"ok": true, "action": "calibration_recorded", ...}` with a
plausible `daily_offset_um` (tens-to-hundreds of um, consistent with ordinary
manual-engagement drift). Also verified `capture_pose_pair()` still accepts
`before_`/`after_`-prefixed keys unchanged (no regression on the
`record_capture` path).

Prevention:

- When a generator and its Python consumer are developed together but the
  wiring is never actually exercised end-to-end before real hardware (per
  this migration's own README: verified only by unit tests against
  hand-built payloads, never by the generated `.xseq`'s actual JSON shape),
  a field-name/prefix mismatch like this will not show up in either side's
  own tests. Before trusting a new generator, replay at least one real (or
  realistically-shaped) generated JSON payload directly against the Python
  dispatch function outside TestMaster, for every distinct command the
  generator emits - not just one.
- `cleanroom_preflight_check.py`'s static XML/label checks cannot catch a
  JSON-schema mismatch between the generator and the Python side; they parse
  and validate structure, not payload semantics. This class of bug needs a
  payload-level check (e.g. asserting the flat field names each command
  builds are exactly the set the corresponding Python handler's
  `required_machine_positions_payload`/`machine_positions_from_flat_params`
  call actually reads) or the replay technique above.
- If a `_result.json` in `python_env/log` reports a vague `ok: false` for a
  field that "should obviously be there," check the exact key name the
  Python code reads (`grep` the consumer function) against the exact key
  name the generator wrote, before assuming the data itself is wrong - see
  item 17's identical advice, which applies again here.

## 22. `apply_returned_moves()` overwrote its own moves-list response with each per-move confirmation, crashing on move 2

Observed error, on real hardware, running `SUB_CleanroomBall1Workflow_Guarded.xseq`
after item 21's fix (2026-07-31, 16:03 local time) - move 1 (`Align_X1`)
applied successfully, then TestMaster raised a LabVIEW-level runtime error
(not a parse error - the sequence was already executing):

```text
50003 - Variant To Data in STMT_JSON_GetFieldValueString.vi
```

`cleanroom_vision_memory.json`'s `transitions.entry_ball_1` confirmed the
physical state at the moment of the crash: `"next_index": 1` with 3
`planned_moves` but only 1 entry in `applied_moves` (`Align_X1`) - the tower
had already physically moved on X and stopped there, mid-sequence, before
`Align_Z1`/`Align_Y1`.

Cause confirmed 2026-07-31: `apply_returned_moves()`
(`Migration/migration_v11/tools/generate_cleanroom_yase.py`) reads
`stage{index}`/`target{index}_um`/`confirm_text{index}` from
`s_PythonResultJson` for every one of the (up to 4) moves in a plan, via
`json_get()`, which always hardcoded `s_PythonResultJson` as its source
variable. But every `tmpython()` call - including each move's own
`record_applied_move` confirmation call, issued inside the same loop -
writes its `ParamOut` to that identical variable. So move 1 correctly read
`stage1`/`target1_um` from the original `next_entry_move` response, but its
own `record_applied_move` call then overwrote `s_PythonResultJson` with a
response that has no `stage2`/`target2_um` fields at all; move 2's read of
those fields against the wrong JSON object is what LabVIEW's `Variant To
Data` conversion rejected. This affects `apply_returned_moves()` everywhere
it is used: the calibrated entry move and every guarded transition
(`2.1_to_2.2`, `2.2_to_2.3`, `ball_1_final`, `ball_2_final`, and their ball_2
equivalents) - not just this one entry move.

Correction applied 2026-07-31: `json_get()` gained an optional `source_var`
parameter (defaults to `s_PythonResultJson`, unchanged everywhere else).
`call_python_for_moves()` now snapshots the moves-list response into a
dedicated `s_MovesResponseJson` variable immediately after receiving it (via
`set_string()`), before `apply_returned_moves()`'s per-move TMPython calls
get a chance to overwrite `s_PythonResultJson`. `apply_returned_moves()`'s
three per-move field reads (`stage{index}`, `target{index}_um`,
`confirm_text{index}`) now pass `source_var="s_MovesResponseJson"`.
Regenerated all 9 files and redeployed to both `SUB_cleanroom_vision_workflow\`
(root) and `Migration\migration_v11\SUB_cleanroom_vision_workflow\` (archive);
`cleanroom_preflight_check.py` passes with 0 failures against both.

**Recovering from the partial entry move was safe without any manual
correction**, confirmed by reading `next_entry_move()`
(`cleanroom_workflow.py:750-794`): it always recomputes its plan from a
*fresh* `QueryStage` reading of the tower's actual current position against
a fixed absolute target (stored entry position plus the daily calibration
offset) - it never accumulates deltas or depends on `applied_moves` history.
Simply re-running the guarded sequence from the start was safe: the
already-applied axis re-plans to a near-zero correction, and the two moves
that never got applied are correctly planned and executed.

Prevention:

- A YASE variable that is both a "final answer to read fields from" and a
  "scratch output of a TMPython call I'm about to make again in the same
  loop" cannot safely be the same variable. Snapshot the one you still need
  to read from into its own variable before issuing another call that reuses
  the shared `ParamOut`.
- `cleanroom_preflight_check.py`'s static checks cannot catch this either
  (same limitation noted in item 21) - it does not model which variable a
  `JSON_GetFieldValue*` statement reads relative to the TMPython calls
  around it, only that each individual statement's parameters are wired to
  variables at all.
- When a real hang/crash happens mid-guarded-sequence, check
  `python_env/log/cleanroom_vision_memory.json`'s relevant `transitions.*`
  entry (`next_index` vs `len(planned_moves)`/`len(applied_moves)`) before
  assuming a restart is either necessary or unsafe - for an absolute-target
  planner like this one, confirm from the actual code (not assumption)
  whether restarting recomputes safely from the real current position, as it
  does here, before advising an operator either way.

## 23. v11's main guarded workflow never moved the camera - it only moved tower axes

Observed on real hardware (2026-07-31, after items 20-22's fixes let the
workflow run past calibration and the entry move): the operator cancelled
the review at capture `2.1.1` because the framing was wrong.
`cleanroom_2_1_1_capture_input.json` showed why -
`before_camera_machine_x_um`/`y`/`z` were exactly the same values as the
*1.1 calibration* position, not position `2.1`'s: the camera had never moved
away from wherever the entry/calibration step left it.

Cause confirmed 2026-07-31: `capture_block()`
(`Migration/migration_v11/tools/generate_cleanroom_yase.py`) only ever
called `setting_statements(settings)` (exposure/illumination) before
grabbing - it never emitted a `MoveStage` for `Camera_X`/`Camera_Z`/`Zoom`/
`Camera_Y`. The camera-only entry-point files
(`SUB_CleanroomCameraOnly_To_*.xseq`) do this correctly, but they are
separate, manually-run sequences (per README's "Operator Entry Points") -
nothing in the guarded ball workflow itself ever called into that logic.
This was compounded by a second, deeper gap: `DEFAULT_CLEANROOM_DATA`'s
`stored_positions` entries for `2.2`-`2.5` and `4.2`-`4.5` (`cleanroom_workflow.py`)
had `camera_settings` (exposure/illumination/zoom value) but **no
`machine_positions_um.camera` coordinates at all** - only the four
camera-only entry positions (`1.1`/`2.1`/`3.1`/`4.1`) had them. So even a
correct generator change would have had nothing to move to for 8 of the 12
capture positions.

Correction applied 2026-07-31: added the missing `machine_positions_um.camera`
`{machine_x_um, machine_y_um, machine_z_um}` coordinates for all 8 positions
to `DEFAULT_CLEANROOM_DATA` in both `python_env/cleanroom_workflow.py` and
`Migration/migration_v11/python_env/cleanroom_workflow.py` (kept identical,
per this repository's existing convention for files shared between the two
locations). Source: `Migration/migration_v10/standard_positions_v10/standard_positions.json`
(the notebook-transcribed values also used to seed `1.1`/`2.1`/`3.1`/`4.1`
originally - v9/v10 are read-only reference per this migration's own
`MOTION_SAFETY_AUDIT.md`, but static position/geometry data transcribed
from the physical notebook is not "v9/v10 code logic," so reusing these
specific numbers does not conflict with that caveat). Extracted the shared
move logic into a new `camera_move_statements(position_id, settings)`
helper (used by both `camera_only_sequence()` and `capture_block()`), and
call it at the top of `capture_block()`'s retake loop, before
`query_stage("Before")` - so `Camera_X`/`Camera_Z`/`Zoom` move first (via
`d_Vel_Camera_Medium`/`d_Vel_Zoom`, already queried once per sequence by
`get_velocities()`), then `Camera_Y`, then exposure/illumination, exactly
mirroring `camera_only_sequence()`'s order. The physical camera X/Y/Z
target always comes from the capture's **position's** stored coordinates;
the zoom/exposure/illumination values still come from
`settings_for_capture(capture_id)`, which already correctly resolves
per-capture overrides (e.g. `2.2.2`'s distinct mirror-capture
exposure/zoom, at the same physical position as `2.2`). Regenerated all 9
files and redeployed `.xseq`/`cleanroom_data.json`/`cleanroom_workflow.py`
to both the root and archive locations; `cleanroom_preflight_check.py`
passes with 0 failures against both.

Prevention:

- When a generator has two similar entry points (a standalone "move to
  position X" sequence and a "do the real workflow which passes through
  position X" sequence), a shared helper used by both is not just DRY - it's
  the only way to guarantee the second one doesn't silently omit a step the
  first one already got right. Check for this class of duplication whenever
  a new sequence is meant to "do what an existing verified one does, plus
  more."
- Before trusting any `stored_positions`/similar per-position data table,
  check that *every* position referenced by the workflow actually has the
  fields the workflow needs (here: `machine_positions_um.camera`), not just
  the subset that happens to have a standalone entry point already built
  around it - a partially-populated data table is easy to miss because nothing
  fails to parse or import; it just quietly makes a physically-required move
  impossible to generate.
- If an operator cancels a review because the image looks physically wrong
  (wrong framing, wrong location, wrong focus) rather than reporting an
  error, do not assume the vision/ROI logic is at fault - check what
  actually moved (or didn't) immediately before the grab first, via the
  capture's own `_capture_input.json` `before_`/`after_` position fields.

## 24. `cleanroom_review_ui.py` imported detection code from a nonexistent `migrations.migration_v9` path

Observed on real hardware (2026-07-31), with the camera-move fix (item 23)
now working and the review window showing a correctly-framed `2.1.1` image:
clicking "Run ROI detection" (or any detection button) popped
`ROI detection unavailable: ModuleNotFoundError: No module named 'migrations'`.

Cause confirmed 2026-07-31: `cleanroom_review_ui.py` computed
`ROOT = Path(__file__).resolve().parents[2]` and then imported
`from migrations.migration_v9.vision_recognition_lab import (...)`. This
repeats the exact `migrations` (nonexistent lowercase plural) vs `Migration`
(real, capital, singular) folder-name mistake already recorded against
`generate_v9_yase.py`/`generate_v6_yase.py`/`tools/vision_role_setter.py` in
the "Migration v9 configuration" section above - and it was *also* wrong on
two further counts: `parents[2]` from `python_env/cleanroom_review_ui.py`
resolves to `D:\TestMasterData\Process\` (one level above the process root,
not two), and even a corrected path would have made v11's review UI depend
on `migration_v9`'s copy of `vision_recognition_lab.py` at runtime - directly
contradicting this migration's own stated design ("this folder does not
depend on anything outside itself at generation or run time", `README.md`)
and the operator's explicit expectation that the vision script needs no
`migrations`/`Migration` path at all.

Correction applied 2026-07-31: replaced the broken `ROOT`/`sys.path`/
`migrations.migration_v9...` import with a plain
`from vision_recognition_lab import (...)` - the same bare-module-in-
`python_env` convention every other file in this repository already uses,
importing the copy already deployed at the process root (currently v10's,
per "Migration v10 configuration" above). Verified every one of the 16
imported names (`VisionROI`, `recognize_shapes`,
`recognize_coarse_top_ball`, `COARSE_TOP_CAPTURE_IDS`, etc.) actually exists
in the deployed `vision_recognition_lab.py` before making the change, and
that its `COARSE_TOP_CAPTURE_IDS` value already matched the local fallback
constant `cleanroom_review_ui.py` itself used when the import failed -
so this fix does not change behavior, it only makes the real
detection code path available instead of always silently falling back.
Applied identically to both `python_env/cleanroom_review_ui.py` (root) and
`Migration/migration_v11/python_env/cleanroom_review_ui.py` (archive, kept
in sync per existing convention). Confirmed by import: `DETECTION_IMPORT_ERROR`
is now `None` and `recognize_shapes`/`recognize_coarse_top_ball` are callable.

Prevention:

- The `migrations` (plural, lowercase) vs `Migration` (singular, capital)
  mistake has now recurred in a fourth file across two different migrations
  (v9's three dev-tool files, and now v11's runtime review UI). Grep the
  whole `Migration/migration_v11/` tree for the literal string `migrations.`
  (lowercase, with the trailing dot) before considering any new v11 file
  ready - `cleanroom_preflight_check.py` does not catch this, since it only
  validates `.xseq` files, not the `.py` files they call into.
  Python's import system is case-sensitive even on this case-insensitive
  Windows filesystem, so this always fails loudly (`ModuleNotFoundError`)
  rather than silently finding the real folder - but only once the code path
  that imports it actually runs, which for a try/except-wrapped optional
  feature (like this one) can be much later than deployment or preflight.
- A file that catches its own import error and silently degrades (like this
  one's `DETECTION_IMPORT_ERROR` fallback) will not surface a broken
  dependency until an operator manually exercises the exact feature that
  needs it - deploying a migration is not evidence that every optional
  code path inside it actually works. Prefer testing every button/feature a
  new review UI exposes, not just that it opens and displays an image.
- Before writing a cross-file import in a new migration, check whether the
  target already exists as a plain, already-deployed `python_env/*.py`
  module (as `vision_recognition_lab.py` did here) before reaching into any
  `Migration\migration_vN\` path at all - a runtime dependency on another
  migration's dev-source folder is almost never the intended design (see
  this migration's own README on the point), and the already-deployed
  process-root copy is both simpler and matches every other file's import
  convention in this repository.

## 25. Y-direction sign, reconstructed (this item was referenced by v11's README/TRANSITION_LOGIC/MOTION_SAFETY_AUDIT before it was ever actually written here)

`README.md`, `TRANSITION_LOGIC.md`, and `MOTION_SAFETY_AUDIT.md` (all dated
2026-07-31, the day migration_v11 was created) all cite "COMMON_MISTAKES.md
item 25" for the same fact, but no item 25 existed in this file until now -
this entry reconstructs it from those three documents so the references are
no longer dangling.

The story, as recorded in those documents: `machine_y_um` (the `Align_Y*`
YASE stage variable) increases **upward**, while `side_y_down_um` (the
side-view vision measurement) increases toward the trench floor - the two
move in *opposite* physical directions. This is why every Y delta in
`cleanroom_workflow.py` is computed in `side_y_down_um` terms and then
negated, and why `zero_machine_y_um` is a **sum**
(`measured_machine_y_um + measured_side_y_down_um`), not a difference, in
`update_position_anchors_after_capture()`. During the same day's
investigation, the `next_entry_move`/`ordered_tower_moves()` comparison for
"should Y rise before or after X/Z" was briefly (and incorrectly) changed to
fire on a numerically *smaller* Y target, based on an unverified reading of
which direction `machine_y_um` increases - then reverted back to firing on a
numerically *larger* target once the machine operator directly confirmed,
against the real machine, that a larger `Align_Y` value is physically
higher. The same direct confirmation also established that on the real
machine, `trench_top_surface` sits at a *larger* pixel-y than
`trench_bottom_floor` in the side-view image (used by `side_geometry()`, see
item 26 below).

Prevention (as already captured in `MOTION_SAFETY_AUDIT.md`): a fix that is
"verified by direct execution" can still be wrong if the assumption it was
checked against was itself never independently confirmed - here, the
direction `machine_y_um` moves needed a direct operator confirmation against
the real machine, not just a passing test or a plausible-looking successful
run.

## 26. Side-view (Y) scale trusted two short manually-drawn lines instead of the ball's own known size, inflating every Y move by roughly 25%

Observed on real hardware (2026-07-31): during the `2.1_to_2.2`
(`coarse_to_trench`) guarded transition for ball_1, the ball dropped by
roughly double what the operator expected (estimated ~300um expected vs
~600um actual; the logged delta was `-894.04um`).

Cause confirmed 2026-07-31, by hand-recomputing `coarse_to_trench_deltas()`
from the actual reviewed `2.1.1` ROIs recorded in
`cleanroom_vision_memory.json` and matching the code's logged delta to 4
decimal places (ruling out any arithmetic/sign bug like item 25's - the
formula `delta_side_y_down_um = target_side_y_um - current_side_y_um` is a
plain, correct difference, applied once): `side_geometry()` derived its
side-view `um_per_pixel` scale *only* from the pixel separation between the
manually-drawn `trench_top_surface`/`trench_bottom_floor` lines, divided
into the assumed constant `TRENCH_TOP_TO_FLOOR_UM` (300um) - unlike the top
view, whose `um_per_pixel_top` is self-calibrated from the ball's own known
radius via `ball_um_per_pixel()` (`DEFAULT_BALL_DIAMETER_UM` / measured
radius px), and is therefore immune to any single ROI being drawn
imprecisely.

In the actual reviewed session, the two trench lines were only ~54.5px
apart - shorter than the ball's own ~57-63px diameter in the same image -
so trusting them for *scale* let a small amount of drawing imprecision
produce a large proportional scale error, which then got amplified further
because that scale was extrapolated over ~171.5px (over 3x the calibration
baseline) to reach the ball's actual position. Cross-checking the same
image's `ball_1_side_ball` ROI (measured radius 57.011px) against its known
250um physical radius implied a *correct* side-view scale of `4.385 um/px`,
not the `5.505 um/px` `side_geometry()` was actually using - a ~25.5%
inflation, consistent with the observed roughly-doubled drop once combined
with how far this particular ball happened to sit above the trench.

Correction applied 2026-07-31, by explicit operator decision (asked directly
rather than assumed, since this is a measurement-method change on a
safety-relevant axis): `side_geometry()` now takes the relevant `ball_role`
and self-calibrates `um_per_pixel` from that ball's own known radius via
`ball_um_per_pixel()`, exactly like the top view - the
`trench_top_surface`/`trench_bottom_floor` lines are now used **only** to
determine *direction* (which of the two has the larger image-y, per item 25
above), never magnitude. Updated all four call sites across both files kept
in sync (`python_env/cleanroom_workflow.py` and
`Migration/migration_v11/python_env/cleanroom_workflow.py`:
`side_center_y_down_um()` and `coarse_to_trench_deltas()`; and
`python_env/cleanroom_review_ui.py`/its archive copy:
`_coarse_to_trench_image_indicators()` and `_rise_side_image_indicator()`,
both preview-only indicator functions but which shared the same call
signature and would otherwise have raised `TypeError` immediately).
Verified by replaying the same real `2.1.1` session data: the corrected
delta is `-702.05um`, about 21.5% smaller, consistent with the measured
scale correction. Regenerated and redeployed to both `SUB_cleanroom_vision_workflow\`
locations; `cleanroom_preflight_check.py` passes 0 failures.

**Not yet confirmed on real hardware** - this changes the actual magnitude
of every guarded Y move (`coarse_to_trench`, `rise_and_clear_laser`, and the
Y anchor used by `final_place`), so re-verify the next guarded Y move lands
close to its intended target before proceeding further, the same as any
other not-yet-hardware-verified change in this migration.

Prevention:

- Any measurement that derives its *scale* from a manually-drawn ROI whose
  own extent is short relative to another already-known-size feature in the
  same frame (here, the ball) is fragile by construction - a few pixels of
  drawing imprecision on a 54px baseline is a much larger relative error
  than the same few pixels on a 60px+ baseline. Prefer self-calibrating from
  a known physical size whenever one is visible in the same frame, and
  reserve manually-drawn ROIs for *direction*/*position*, only using them for
  *scale* when no better-conditioned reference (like a known ball size) is
  visible in the same frame.
- When a real physical move comes out roughly N times too large or too
  small, check every distinct *scale* (um/px) feeding that axis for a
  plausible 1/N or N factor before assuming the delta *formula* itself is
  wrong - here the formula was exactly correct and matched its own logged
  output; the bug was entirely in one of its inputs.
- A same-day docs cross-reference (like `README.md` pointing at "item 25"
  before it existed) is easy to lose track of across a long, multi-fix
  session - when writing a new `COMMON_MISTAKES.md` entry, grep the other
  v11 docs for any existing reference to the number you're about to use
  before assuming it's unclaimed.
