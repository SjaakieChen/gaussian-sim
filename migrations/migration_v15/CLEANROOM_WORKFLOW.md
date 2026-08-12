# Cleanroom V15 Ball Placement Workflow

This is the active, copy-ready cleanroom implementation. It is generated and
validated from the root `cleanroom code/` sources. Historical migration
folders are snapshots: they do not need to be kept in sync and must not be
edited when this tree changes. The historical V14 snapshot is useful only as
evidence of machine configuration and behavior that partly worked; it is not
the active source of truth.

The current tree is repository-tested, not physically commissioned. Before a
machine run, verify the installed TMPython package, `Sequencer.ini` JSON
statement registration, stage limits/interlocks, velocity variables, camera
signs, and the complete guarded route on the real machine.

## Canonical workflow IDs

| Purpose | Ball 1 | Ball 2 |
| --- | --- | --- |
| Manual approach, 5000 um above calibration | `1.0` | `5.0` |
| Calibration | `1.1.1` | `5.1.1` |
| Enter chip | `1.2.0` | `5.2.0` |
| Coarse dual view | `2.1.1` | `6.1.1` |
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

The `1.0` and `5.0` utilities use the corresponding calibration save. Camera
X/Y/Z, Zoom, tower X, and tower Z are exact saved values. Only the active
tower Y changes: it stops at saved calibration Y plus 5000 um. It does not
descend the extra 5000 um.

## Chip-entry clearance

Each ball's chip entry starts from the active tower's fresh, arbitrary current
pose and may be created only once in a run. The daily calibration offset is
applied to the trusted chip-entry target. Movement is absolute and ordered:

1. active-tower Y to offset-adjusted entry Y plus 20000 um;
2. active-tower Z to the offset-adjusted entry Z;
3. active-tower X to the offset-adjusted entry X;
4. active-tower Y down by exactly 20000 um to the offset-adjusted entry Y.

Thus the first workflow move gains 20000 um of Y clearance relative to the
final offset-adjusted entry height. The calibration offset changes the target
position; it does not change the 20000 um clearance or descent distance.

## Review UI

- Automatic detection runs when a capture opens and when its role changes;
  there are no separate Detect buttons.
- A role is not current-session confirmed until reviewed. Saved defaults are
  grey, explicitly reviewed roles are yellow dotted, saved-position references
  are blue, camera-only frame previews are blue, and geometry is red.
- Selecting the already active hand-draw mode does not erase its points.
- Retake changes no stage, Zoom, exposure, or illumination setting.
- Ball captures show `Autofocus+Retake` beside `Retake`. It first opens the
  autofocus setup view with the detected ball, editable circle, visible focus
  ring, and editable full-resolution ring half-width. Cancel causes no motion.
  Success moves only Camera_Y and then takes a fresh image with the same capture
  ID. The pre-autofocus image cannot be submitted afterward.

## Autofocus

The live algorithm scans seven positions per complete window:

`center - 3s`, `center - 2s`, `center - s`, `center`,
`center + s`, `center + 2s`, `center + 3s`.

The initial step is 400 um and the maximum is 500 um. A unique interior peak
moves the camera to that measured sample, halves the step, and centers the next
seven-position scan there. An endpoint peak means the peak is outside the
window: scanning continues from the last peak in that direction and doubles
the step, capped at 500 um. If a smaller rescan loses the peak at an endpoint,
the same directional expansion rule recovers it. Ties, invalid scores, invalid
readbacks, incomplete windows, and inconsistent state fail closed. The camera
is placed only at an exactly measured position; it does not interpolate.

After every complete window the camera is moved to the unique measured best
position before one Python review. The UI can continue the adaptive search or
accept focus. Every target and actual Camera_Y readback, source-image hash,
score, window, and decision is written to autofocus evidence.

## Side-view geometry and physical signs

Fine side review uses four labeled lines:

- rectangle top horizontal edge;
- rectangle trench-surface horizontal edge;
- rectangle vertical end edge;
- trench left edge in the side view.

The vertical/end intersection with the rectangle top is `P_top`; its
intersection with the rectangle surface is `P_surface`; and the trench-edge
intersection with that surface line is `P_trench`. `P_top` to `P_surface` is
the labeled 150 um scale. `P_surface` to `P_trench` is the overhang direction;
the operator-entered overhang defaults to 50 um. The detected ball is not used
as the fine side scale.

### ROI defaults and returned V14 provenance

The active ROI defaults are rebuilt from the exact operator-accepted
`review.json` records in returned run `20260807T125925Z_3ed78ab4`, using the
old-to-new capture mapping recorded in the consolidated V14 requirements.
Every accepted ROI is enlarged about its center to 130% of its original width
and 130% of its original height. The old side-view rectangle is converted into
three narrow search boxes around its accepted top, surface, and end edges.

`trench_left_edge_sideview` did not exist in that V14 run. Its initial search
box for `3.1.2` and `7.1.2` is therefore placed from geometry: starting at the
accepted rectangle surface endpoint, it is one third of the accepted 150 um
height-edge pixel length outward, matching the default 50 um overhang. The
returned images show the intended region but do not show a sufficiently crisp
new trench edge to claim image confirmation. The operator must confirm or
redraw that line on a fresh, correctly illuminated machine image; downstream
geometry continues to fail closed until it is explicitly accepted.

Rebuild the defaults and full-resolution QA overlays with:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\migrate_v14_role_defaults.py" --write --qa-dir ".pytest_tmp\v14_roi_qa"
```

The tool reads the returned migration evidence but never writes or synchronizes
historical migration folders.

`side_y_down_um` is positive from `P_top` toward `P_surface`. Machine Y is the
opposite direction and increases upward. Therefore a ball center 700 um above
the trench surface is:

`side_y_down = -(700 + 250) = -950 um`.

The minus sign means the center is 950 um opposite the down direction: 700 um
surface clearance plus the 250 um ball radius. For Ball 2's 150 um fine-side
surface gap, the center target is `150 + 250 = +400 um` in the labeled down
direction. Raw image up/down is never used to infer either sign.

## Fine top and final placement

Fine top uses the accepted rectangle reference and ball center. Ball 2's
`8.1.3` camera move adds Camera_Z equal to 40 pixels converted with the
rectangle scale measured at `8.1.2`; Camera_X is unchanged by that extra
correction. The resulting lateral camera pose and Zoom are preserved through
`8.1.4`.

Final placement requires current-run, latest-revision workflow-ready anchors
for both balls. It places Ball 2 first, then Ball 1, using X/Z/Y order and fresh
post-move readbacks. The final X targets are 989 um and 289 um from the laser
source edge respectively, giving 700 um center spacing.

## Offline production-UI demo

Launch the same review UI used by the generated workflow without querying or
moving the machine:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\demo_cleanroom_review_ui.py" --capture-id 2.1.1
```

Every canonical capture is selectable. The launcher resolves images in this
order:

1. newest hash-verified `python_env/log/cleanroom_run_evidence` capture with
   the exact current V14 capture contract;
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

The review controls use an explicit two-step acceptance gate in both the demo
and machine-launched UI:

1. Confirm every required role, then click `Preview`. This binds the
   displayed prediction/geometry to the current image, accepted roles,
   camera/zoom readbacks, and overhang value. A preview that still uses a grey
   saved default is for orientation only and cannot unlock submission.
2. Review the displayed result, then click the now-enabled `Execute`.
   This accepts the already-previewed result, closes the Python UI, and returns
   it to YASE. YASE remains responsible for validation and any guarded move.

Changing a confirmed role or the overhang value invalidates the preview and
disables `Execute` until `Preview` is clicked again. Automatic
demo previews are also orientation-only and never unlock submission.

List the exact resolved source for every capture with:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\demo_cleanroom_review_ui.py" --list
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
