# Cleanroom V16 Ball Placement Workflow

This is the active V16 move-back implementation in the working
`cleanroom code/` tree. It is generated and validated from the sources in this
folder. Historical migration folders are snapshots: this complaint-fix pass
does not synchronize them. Active workflow, autofocus, role-default, manual
save, run-memory, and evidence contracts use schema 3; existing schema-2
archives remain historical evidence and are not reinterpreted as schema 3.

The current tree is repository-tested, not physically commissioned. Before a
machine run, verify the installed TMPython package, `Sequencer.ini` JSON
statement registration, stage limits/interlocks, velocity variables, camera
signs, and the complete guarded route on the real machine.

## Canonical workflow IDs

| Purpose | Ball 1 | Ball 2 |
| --- | --- | --- |
| Guarded calibration approach/final | `1.0` | `5.0` |
| Calibration | `1.1` | `5.1` |
| Enter chip | `1.2.0` | `5.2.0` |
| Coarse top view | `2.1.1` | `6.1.1` |
| Coarse side view | `2.1.2` | `6.1.2` |
| Coarse trench move | `2.2.0` | `6.2.0` |
| Wide side capture | `2.2.1` | `6.2.1` |
| Fine side captures | `3.1.1`, `3.1.2` | `7.1.1`, `7.1.2` |
| Fine top entry/move | `4.1.0` | `8.1.0` |
| Fine top captures | `4.1.1`-`4.1.4` | `8.1.1`-`8.1.4` |
| Final Ball 2 placement | `9.1.0` | shared final sequence |
| Final Ball 1 placement | `9.2.0` | shared final sequence |
| Run complete | `9.3.0` | shared final sequence |

The Ball 2 calibration and entry positions are `5.1` and `6.1`. There is no
alternate Ball 2 calibration position name in active data, UI choices, source
logic, or generated filenames.

For each ball the coarse top step is accepted first, then the coarse side step,
then transition `2.2.0`/`6.2.0`. The split adds no tower, Camera X/Z, or Zoom
move. Each capture has its own review and optional autofocus; that autofocus
may move Camera Y only.

## Operator entry points

Run workflow files from `SUB_cleanroom_vision_workflow`:

1. `SUB_CleanroomStartRun_ReadOnly.xseq`
2. `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
3. `SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq`
4. `SUB_CleanroomBall1Workflow_Guarded.xseq`
5. `SUB_CleanroomBall2Workflow_Guarded.xseq`
6. `SUB_CleanroomFinalPlacement_BothBalls_Guarded.xseq`

The camera-only entries never move either ball tower.

Manual utilities in `SUB_cleanroom_manual` are:

1. `SUB_CleanroomManualSavePosition_ReadOnly.xseq`
2. `SUB_CleanroomMoveToPosition_1.0.xseq`
3. `SUB_CleanroomMoveToPosition_5.0.xseq`
4. `SUB_CleanroomCameraOnly_To_1.1.xseq`
5. `SUB_CleanroomCameraOnly_To_2.1.xseq`
6. `SUB_CleanroomCameraOnly_To_5.1.xseq`
7. `SUB_CleanroomCameraOnly_To_6.1.xseq`
8. `SUB_CleanroomAutofocus_Guarded.xseq`
9. `SUB_CleanroomLoadRun_MoveToPosition_Guarded.xseq`
10. `SUB_CleanroomResumeFromLoadedCheckpoint_Guarded.xseq`

All generated YASE paths are non-modal. Python review windows own review,
retake, autofocus setup, and cancellation. YASE validates Python action and
move-count outputs, checks the permitted stage names, performs movement, and
queries the stage afterward.

## Trusted coordinates and manual approach

Only the operator-trusted manual saves are used for the four entry anchors:

- `1.1`: Ball 1 calibration
- `2.1`: Ball 1 chip entry
- `5.1`: Ball 2 calibration
- `6.1`: Ball 2 chip entry

Edited historical workflow logic is not assumed correct. The exact trusted
coordinates are stored in `python_env/cleanroom_data.json` and generated from
`python_env/cleanroom_workflow.py`.

The `1.0` and `5.0` utilities use the corresponding calibration save. They
first move the active tower Y to saved calibration Y plus 20000 um and verify
that clearance. While elevated they restore Camera X/Z, Zoom, Camera Y, then
active tower Z/X, and finally descend to saved calibration Y plus 5000 um.
They apply exposure `1E4` and `Illu_Coax = Illu_1 = Illu_2 = 0.9`, wait 500 ms,
and verify exposure within 1 and each illumination readback within 0.001.

## Chip-entry clearance

Each ball's chip entry starts from the active tower's fresh, arbitrary current
pose and may be created only once in a run. The daily calibration offset is
applied to the trusted chip-entry target. Movement is absolute and ordered:

1. active-tower Y to the final entry Y plus 20000 um; final entry Y is the
   offset-adjusted stored target, with an additional +400 um Machine-Y bias
   for Ball 2 only;
2. active-tower Z to the offset-adjusted entry Z;
3. active-tower X to the offset-adjusted entry X;
4. active-tower Y down by exactly 20000 um to that final entry Y.

Thus the first workflow move gains 20000 um of Y clearance relative to the
final entry height. The calibration offset and Ball-2-only bias change the
target position; neither changes the 20000 um clearance or descent distance.

## Review UI

- Detection runs only inside an operator-drawn feature ROI; there is no
  full-image detection fallback.
- A role is not current-session confirmed until reviewed. Saved defaults are
  grey, explicitly reviewed roles are yellow dotted, saved-position references
  are blue, camera-only frame previews are blue, and geometry is red.
- Selecting the already active hand-draw mode does not erase its points.
- Retake changes no stage, Zoom, exposure, or illumination setting and carries
  current confirmed roles into the replacement-image review, where they
  remain editable and the new image still needs the normal review gate.
- Steps whose focus policy is enabled show `Autofocus+Retake` beside `Retake`.
  The autofocus setup view uses a simple operator-drawn rectangular box; the
  displayed box is exactly the scored pixel region. Cancel causes no motion.
  Success moves only Camera_Y and then takes a fresh image with the same capture
  ID. The pre-autofocus image cannot be submitted afterward.
- The UI displays physical scale references on coarse and measurement reviews.
  A movement Preview button appears only when the next operation moves a tower
  or camera. Zoom is reported in the next-step text but does not create a
  movement marker by itself. The final-placement preview appears at `4.1.4` or
  `8.1.4`, after the fine ball is accepted.
- The first top capture for each ball commands exposure `200000`, coax `0.05`,
  and Illu 1/2 `0`. The matching coarse-side step inherits and verifies those
  settings without re-commanding them.

## Autofocus

The live algorithm scans seven positions per complete window:

`center - 3s`, `center - 2s`, `center - s`, `center`,
`center + s`, `center + 2s`, `center + 3s`.

The initial step is 400 um, the maximum is 500 um, and the refinement floor is
50 um. A unique interior peak moves the camera to that measured sample, halves
the step, and centers the next seven-position scan there. An endpoint peak
means the peak is outside the window: scanning continues from that measured
outer edge in that direction and doubles the step, capped at 500 um. If a
smaller rescan loses the peak at an endpoint, the same directional expansion
rule recovers it. Ties, invalid scores, invalid readbacks, incomplete windows,
and inconsistent state stop for review. The camera is placed only at an
exactly measured position; it does not interpolate.

After every complete window the camera is moved to the unique measured best
position. Ordinary unique-peak windows continue automatically until the
50 um refinement floor is reached. A window with multiple local peaks stops
on its unique tallest measured peak and asks whether to stop there or continue;
Continue centers the next window on that tallest sample and uses the already
halved spacing. A later multiple-peak window asks again. Equal-best ties remain
uncertain and have no invented target. Every target and actual Camera_Y
readback, source-image hash, score, window, and decision is written to
autofocus evidence.

## Side-view geometry and physical signs

Fine side review uses three laser lines and, where overhang is needed, one
trench line:

- lasing edge;
- air edge;
- short edge;
- trench left edge in the side view.

The short-edge intersection with the lasing edge is `P_lasing_short`; its
intersection with the air edge is `P_air_short`; and the trench-edge
intersection with the lasing line is `P_lasing_trench`. The accepted
`P_lasing_short -> P_air_short` segment supplies the 150 um scale and the
`P_lasing_trench -> P_lasing_short` segment supplies overhang. The detected
ball is not used as the fine-side scale.

### ROI defaults

The current role-default file starts clean. The role setter can promote one
selected compatible role at a time from hash-verified current-contract run
evidence. Promotion merges the selected role, preserves every unselected role,
records provenance, and creates a timestamped before-image. Deletion is a
separate explicitly confirmed action. Promoted defaults remain grey until
reviewed in a future run.

`side_y_down_um` is positive from `P_air` toward `P_lasing`. Machine Y is the
opposite direction and increases upward. Therefore a ball center 700 um above
the trench surface is:

`side_y_down = -(700 + 250) = -950 um`.

The minus sign means the center is 950 um opposite the down direction: 700 um
surface clearance plus the 250 um ball radius. For Ball 2's 150 um fine-side
surface gap, the center target is `150 + 250 = +400 um` in the labeled down
direction. Raw image up/down is never used to infer either sign.

## Fine top and final placement

Fine top uses three reviewed lines: top long edge, bottom long edge, and left
reference. The two long-edge intersections with the left line are the 500 um
scale; the left reference is Machine X/source zero. Ball 2's
`8.1.3` camera move adds Camera_Z equal to 40 pixels converted with the
rectangle scale measured at `8.1.2`; Camera_X is unchanged by that extra
correction. The resulting lateral camera pose and Zoom are preserved through
`8.1.4`.

Final placement requires current-run, latest-revision workflow-ready anchors
for both balls. It places Ball 2 first, then Ball 1, using X/Z/Y order and fresh
post-move readbacks. The final X targets are 989 um and 339 um from the laser
source-zero line respectively, giving 650 um center spacing. After both ball
moves, the final sequence moves to Camera X -37467.750, Camera Y -44196.750,
Camera Z -97566.750, Zoom 1000.000 um, takes a fresh image, and presents that
image with the fresh readbacks in the final inspection UI.

The coarse top-to-trench calculation aligns each ball center in Machine Z to
the accepted laser-rectangle bottom line. It no longer asks for or uses a
chip-edge role in either ball's coarse-top capture.

## Manual Save Position

The read-only Manual Save Position tool uses schema 3 throughout. Its choices
cover the canonical capture names, `1.0`, `1.1`, `5.0`, `5.1`, and final
position `9.0`. Choosing `custom` enables an operator-entered archive name.
It stores the fresh pose, settings readbacks, image, hashes, and metadata but
never returns a movement target or changes workflow memory.

## Load Run and resume

`Load Run` validates a schema-3 evidence manifest, capture contracts, revisions,
raw hashes, checkpoints, pose, and setting evidence. Loading and selecting a
position are read-only. A separate confirmed move restores Camera X/Z, Zoom,
Camera Y, and only the selected ball's active arm. Its order is active-arm Y to
`max(current Y, loaded final Y + 20000)`, Camera X, Camera Z, Zoom, Camera Y,
active-arm Z, active-arm X, then final active-arm Y. The inactive arm is never
moved. Recorded command setpoints are applied only after pose restoration and
the complete final pose/settings are verified.

Resume is separate again. It requires a fully completed capture checkpoint,
rejects pending or ambiguous transitions, creates a new child run ID, leaves
the parent immutable, and imports only prerequisite references. The selected
checkpoint is immediately recaptured and reviewed with parent geometry shown
as blue editable seeds; later workflow steps remain blocked until that fresh
child-run review is accepted.

## Offline production-UI demo

Double-click `OPEN_CLEANROOM_DEMOS.cmd` in this folder. It opens the same
image-first review window and right-hand control rail used by the cleanroom
workflow; there is no separate launcher dashboard. All paths are derived from
the command file and Python launcher's location, so the terminal's current
directory does not matter.

It automatically searches only:

1. the working folder's `python_env/log/cleanroom_run_evidence`;
2. `migrations/move back/saved_runs_*/cleanroom_run_evidence` archives.

It does not search or synchronize migration V17 and does not create V18. The
compact **Offline testing** group in the normal right-hand rail adds only:

- saved-run and capture selectors;
- a detection-algorithm selector;
- **Run detection** for the current operator-drawn ROI;
- **Advanced lab** for the full experimental vision window; and
- **Load Run / saved positions** for current-compatible runs.

Current-compatible and older accepted runs are both listed. Older runs are
clearly marked `vision-only`; their Load Run button is disabled. Every selected
`raw_image.bmp` is hash-verified before it enters the UI. Advanced-lab ROI and
result JSON are written to the ignored, writable folder
`python_env/log/offline_vision_sessions`.

For a terminal-only path check from any directory:

```powershell
& "C:\path\to\Gaussian sim\cleanroom code\OPEN_CLEANROOM_DEMOS.cmd" --list
& "C:\path\to\Gaussian sim\cleanroom code\OPEN_CLEANROOM_DEMOS.cmd" --check --run-id 20260813T104310_local_p0200_86329307 --capture-id 8.1.1
```

The lower-level single-source demo remains available for testing bundled
standard images and placeholders without querying or moving the machine:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\demo_cleanroom_review_ui.py" --capture-id 2.1.1
```

Every canonical capture is selectable. The launcher resolves images in this
order:

1. newest hash-verified `python_env/log/cleanroom_run_evidence` capture with
   the exact current root capture contract;
2. newest hash-verified `python_env/log/manual_saved_position_images` capture
   with the same contract;
3. bundled canonical standard image;
4. an explicitly labelled placeholder from
   `tools/demo_capture_placeholders.json`.

Placeholders make incomplete steps usable for UI practice, but their title and
source panel say `PLACEHOLDER`; their measurements and move previews are not
evidence. Once a matching real run/manual save exists it is selected
automatically. Historical evidence lacking the current capture contract is
rejected even if it reuses the same numeric capture ID.

The right-hand **Offline testing** group contains **Load Run / saved
positions**. It opens the loaded-run chooser in a separate process with an
unmistakable `OFFLINE DEMO - NO MOTION` title. The emulator shows the selected
image, canonical camera/Zoom location, active-arm location, target settings,
current-to-target deltas, the exact eight-stage elevation-first route,
inactive-arm policy, and the separate resumable-child-run behavior. Grey dotted
boxes are current configured ROI defaults; blue shapes are reviewed locations
carried by the loaded run. The clean-schema root currently has no promoted ROI
defaults, so the emulator states `Grey defaults: 0` until defaults are saved.
Roles confirmed during the current demo session are passed into the loader as
blue practice seeds so this behavior can still be inspected safely.

For camera-only positions whose active-arm coordinates are determined from
live vision rather than hardcoded data, the emulator labels its entry-pose arm
coordinates as illustrative. A real compatible run supplies the exact recorded
arm pose. The integrated button does not write operational run memory, connect
to TestMaster, or execute a stage/settings command.

The review controls use an explicit movement-aware acceptance gate in both the
demo and machine-launched UI:

1. Confirm every required role. `Accept selected detection` advances to and
   opens the next unconfirmed required role.
2. If the next operation moves a camera or tower, click `Preview`; this binds
   the displayed destination and scaling geometry to the current image,
   accepted roles, and fresh readbacks. If no camera/tower move follows, no
   Preview button is shown and Execute is enabled from the confirmed review.
3. Review the result, then click `Execute`. This closes the Python UI and
   returns the accepted result to YASE, which remains responsible for any
   guarded move.

Changing a confirmed role or the overhang value invalidates a required
movement preview and disables `Execute` until `Preview` is clicked again.
Automatic demo previews are orientation-only and never unlock submission.

List all discovered runs and their captures with:

```powershell
& ".\cleanroom code\OPEN_CLEANROOM_DEMOS.cmd" --list
```

The tracked `python_env/log` skeleton preserves these copy-back-relative
layouts while keeping runtime images and logs out of Git:

```text
log/cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###/
log/manual_saved_position_images/<save_label>/copy_###_<timestamp>/
```

Manual-save metadata records both machine absolute paths and these portable
paths relative to `python_env`.

## Generation and validation

Regenerate active data and sequences with:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\generate_cleanroom_yase.py"
```

Run the repository preflight with:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\python_env\cleanroom_preflight_check.py"
```

On the cleanroom controller, additionally pass the real `Sequencer.ini` path
and require TMPython/JSON registration. Repository success alone does not
verify installed vendor software or physical motion.

The preflight accepts exact UTF-8 generator output and the observed
Windows-1252-compatible bytes produced by YASE after `Ctrl+S`; it still parses
and validates XML, prototypes, stages, labels, and forbidden content.
