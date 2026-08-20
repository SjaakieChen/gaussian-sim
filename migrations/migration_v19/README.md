# Current Cleanroom Ball Placement Workflow

This is the active move-back implementation in the working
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
9. `SUB_CleanroomReplaySavedRun_Guarded.xseq`
10. `SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq`

Guarded Replay is the single saved-run operator path. The former Load Run /
Move To Loaded Position and Resume From Loaded Checkpoint utilities were retired
as redundant entry points.

The safe-position utility first raises `Align_Y1` and `Align_Y2` by
`+20000 um`. It then separates Ball 1 with `Align_X1 -40000 um` and
`Align_Z1 +40000 um`, followed by Ball 2 with `Align_X2 +40000 um` and
`Align_Z2 -40000 um`. Every command is a literal relative move with an axis
wait and a fresh before/after readback.

Those displacements are requests, not guarantees. The machine owns the real
travel limits, so an axis that stops short has still reached its safe extreme.
Every observed result is accepted: the readbacks are recorded with
`clamped_by_controller_limit` and the sequence continues to the next axis. The
utility relies on the machine's own limits, signs, and interlocks, and still
requires supervised commissioning.

All generated YASE paths are non-modal. Python review windows own the ordinary
review, retake, autofocus setup, and cancellation. YASE validates Python action
and move-count outputs, checks the permitted stage names, performs movement,
and queries the stage afterward.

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
They apply exposure `1E4` and `Illu_Coax = Illu_1 = Illu_2 = 0.9`,
and record the actual readbacks. The active setting wait is 200 ms and finite
lighting differences are evidence, not a rejection condition.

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

- Detection runs only inside the current feature ROI; there is no full-image
  detection fallback. When a canonical saved default exists for the current
  capture and role, the UI loads it and runs detection automatically. The
  operator may adjust it before review. A missing default still requires an
  operator-drawn ROI; the program never invents one.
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
- Each capture commands exposure, coax, Illu 1, and Illu 2 once, before its
  first image, then waits 200 ms. Retake and Autofocus keep whatever the
  operator has since selected. The exact table and non-blocking readback policy
  are documented in `python_env/CLEANROOM_LIGHTING_REGIME.md`.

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

Fine side review uses three laser lines:

- lasing edge;
- air edge;
- short edge.

The short-edge intersection with the lasing edge is `P_lasing_short` and its
intersection with the air edge is `P_air_short`. The accepted
`P_lasing_short -> P_air_short` segment supplies the 150 um scale, and nothing
else: `P_lasing_short` alone is the `side_y_down_um` zero and the final
placement `Y = 0`. The detected ball is not used as the fine-side scale, and its
diameter is never drawn or described as one. Legacy saved sessions may still carry
`trench_left_edge_sideview`; it is parsed only for inspection and is excluded
from active review controls and motion calculations.

### ROI defaults

The current role-default file contains only explicitly promoted schema-3 roles
from hash-verified current-contract run evidence. The role setter can promote
one compatible role at a time. Promotion merges the selected role, preserves
every unselected role, records provenance, and creates a timestamped
before-image. Deletion is a separate explicitly confirmed action. Promoted
defaults remain grey until reviewed in a future run. A promoted default is
loaded and recognition is run when its role becomes current; this is only a
starting ROI and does not confirm the role.

To inspect or finish only absent defaults without opening unrelated captures:

```powershell
& .\.venv\Scripts\python.exe "cleanroom code/tools/cleanroom_role_setter.py" --list-missing
& .\.venv\Scripts\python.exe "cleanroom code/tools/cleanroom_role_setter.py" --missing-only
```

`--missing-only` still requires the operator to draw or adjust each absent ROI;
it never derives one from an old detection. Existing defaults are loaded and
preserved. Offered images must match run ID, capture ID, revision, SHA-256, and
all non-role fields of the stored capture contract. The only permitted contract
drift is the `required_roles` list itself, which allows a newly added role to be
authored on the same verified pixels without treating old review roles as
current workflow evidence. Recorded lighting requests and actual readbacks stay
as provenance and are not converted into a new acceptance or rejection gate.

The cleanroom vision lab starts with only the 12 bundled current reference
pictures. Saved-run images are loaded only after the operator clicks **Load
saved run...** and chooses a run that passes the same schema-3, capture-contract,
operational-use, path, and SHA-256 validation as guarded Replay.
The lab never crawls old evidence folders into its startup library. An accepted
run image carries the same canonical default ROIs and runs them when loaded.
**Automatic (cleanroom defaults)** uses the production coarse-top detector where
required, `blur_tolerant_hough` for circle ROIs, and `skimage_hough_sized` for
edge ROIs. The authoring tools are limited to edge and ball-circle ROIs. The
only explicit detector choices are the production `skimage_hough_sized` edge
detector, the production `blur_tolerant_hough` circle detector, and the new
`large_transition_hough` and `first_edge_rake_spoke` detectors. The active
recognition result model, both vision UIs, and saved recognition results contain
only edge lines and circles.

Run the lab directly from the repository root with:

```powershell
& .\.venv\Scripts\python.exe "cleanroom code\python_env\vision_recognition_lab.py"
```

The
`First edge rake + radial spoke` dropdown option is ROI-only: median kernel 5,
3-pixel rake steps with at least 60 percent usable profiles, and 2-degree
outside-in radial spokes in a +/-10 percent annulus. Explicit top/bottom,
lasing/air, and left/right roles set their search direction; line fits more
than 5 degrees from the axis implied by that direction are rejected. Line
polarity remains all-edge until reviewed per-view polarity data exists. Every
circle annulus requires an operator-reviewed `expected_radius_px`; the role setter's
**Reviewed ball radius (px)** field adds it to an existing saved circle ROI
without redrawing that ROI. An uncalibrated circle is reported and skipped—it
is never assigned half the rough ROI size or an old Hough result. No gripper
sector is masked until per-view sector metadata is reviewed. Internal
reflections are rejected by taking the first qualified outside-in transition
and robustly refitting the result.

`side_y_down_um` is measured from `P_lasing_short` and is positive from `P_air`
toward `P_lasing`. Machine Y is the opposite direction and increases upward.
The trench top sits one 150 um side height from that zero, at
`side_y_down = -150 um`, so trench-relative targets carry the offset. A ball
center 700 um above the trench surface is:

`side_y_down = -150 - (700 + 250) = -1100 um`.

That is 700 um surface clearance plus the 250 um ball radius, taken from the
trench top. For Ball 2's 150 um fine-side surface gap, the center target is
`150 + 250 = +400 um` in the labeled down direction from the trench top. Raw
image up/down is never used to infer either sign.

## Fine top and final placement

Fine top uses three reviewed lines: top long edge, bottom long edge, and left
reference. The two long-edge intersections with the left line are the 500 um
scale; the left reference is Machine X/source zero. Ball 2's
`8.1.1` and `8.1.2` reviews also require `ball_2_top_ball`. For each following
Ball 2 zoom transition, Camera X/Z center the midpoint between that ball center
and the reviewed rectangle short-edge center; Camera X/Z move before Zoom. No
fixed 40-pixel Camera-Z correction is applied. The resulting lateral camera
pose and Zoom are preserved through `8.1.4`.

Final placement requires current-run, latest-revision workflow-ready anchors
for both balls. It places Ball 2 first, then Ball 1, using X/Z/Y order and fresh
post-move readbacks. The final X targets are 989 um and 339 um from the laser
source-zero line respectively, giving 650 um center spacing. Final ball-centre
`Y = 0` is the lasing-edge/short-edge intersection, so the centre aligns to the
lasing edge and not the air edge. After both ball moves, the final sequence
moves to Camera X -36967.500, Camera Y -45371.250, Camera Z -96066.750,
Zoom 5000.000 um, commands the final-inspection preset (exposure 24955, coax
0.3, Illu 1/2 0.9), takes a fresh image, and presents that image with the fresh
readbacks in the final inspection UI. That pose and preset are copied from the
operator's manual save `final placement top view grating side coarse`
(`2026-08-18T10:04:55Z`), with its archive path and image hash recorded in
`FINAL_INSPECTION_POSE_PROVENANCE`.

The coarse top-to-trench calculation aligns each ball center in Machine Z to
the accepted laser-rectangle bottom line. It no longer asks for or uses a
chip-edge role in either ball's coarse-top capture.

## Manual Save Position

The read-only Manual Save Position tool uses schema 3 throughout. Its choices
cover the canonical capture names, `1.0`, `1.1`, `5.0`, `5.1`, and final
position `9.0`. Choosing `custom` enables an operator-entered archive name.
It stores the fresh pose, settings readbacks, image, hashes, and metadata but
never returns a movement target or changes workflow memory.

## Saved runs

Guarded Replay is the only saved-run operator path. The former `Load Run` /
Move To Loaded Position and Resume From Loaded Checkpoint sequences, their
Python support, and their offline UI were retired: they presented redundant
entry points for recovery behaviour Replay already covers. The vision lab's
read-only loading of saved run images is retained; it is a recognition tool,
not a motion path.

Standalone saved-run replay defaults to `CHOOSE`. A Tk subprocess lists only
validated replayable runs newest-first, requires an explicit selection and a
second confirmation, and returns Cancel without creating replay state or
requesting motion. Explicit run IDs/paths and `LATEST_COMPLETED` remain valid
programmatic inputs. Replay uses each historical run's recorded settings.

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
- **Run detection** for the current saved-default or operator-adjusted ROI; and
- **Advanced lab** for the full experimental vision window.

Current-compatible and older accepted runs are both listed. Older runs are
clearly marked `vision-only`. Every selected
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

The **Load Run / saved positions** emulator was removed together with the Load
Run and Resume operator sequences. Grey dotted boxes remain the current
configured ROI defaults and blue shapes remain reviewed locations carried into a
Retake; the demo still reports how many promoted grey defaults exist for the
selected capture. No demo control writes operational run memory, connects to
TestMaster, or executes a stage/settings command.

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

Changing a confirmed role invalidates a required movement preview and disables
`Execute` until `Preview` is clicked again.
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
