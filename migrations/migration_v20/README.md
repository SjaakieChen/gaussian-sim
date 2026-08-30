# Migration V20 - Combined R/B Cleanroom Workflow

This directory is the self-contained, hash-sealed V20 deployment package
created from the active cleanroom tree on 2026-08-26 and refreshed with Manual
Save contract 2 on 2026-08-27. It has repository and offline validation only;
it has not been commissioned on the physical machine.

For deployment, stop TestMaster/YASE and replace both
`SUB_cleanroom_manual` and `SUB_cleanroom_vision_workflow` as complete
directories. Copy the package root/runtime/data files to matching paths under
`D:/TestMasterData/Process/Python_Automation`; do not overlay only the new
XSEQs. Recreate the path-bound Python environment, apply
`patch_tmpython_stdout.py`, run the package validator and machine preflight,
then perform supervised commissioning described below.

Deliberate exclusions are operational run evidence, manual-save images,
role-default backup history, experimental Vision Lab galleries/datasets,
authority-run images, `autofocus_prototype`, `inspection_output`, local virtual
environments, caches, and other migration packages. The deployable detector
uses its frozen `cleanroom_rb_step_profiles_v1.json`; the excluded authority
corpus is calibration provenance, not a runtime dependency.

This folder contains the active cleanroom implementation. The primary operator
sequence is `SUB_cleanroom_vision_workflow/SUB_CleanroomCombinedWorkflow_Guarded.xseq`.
It performs Ball 1, parks Ball 1, performs Ball 2, completes the existing final
placement in Ball 2 then Ball 1 order, shows the final inspection, and completes
the run.

This checkout has repository and offline validation only. It has not commissioned
the new sequence, autofocus lifecycle, or motion on the physical machine. Before
machine use, follow `MACHINE_CONFIGURATION.md` and verify TMPython/JSON
registration, limits/interlocks, velocity variables, camera signs, illumination,
and every move under supervision.

## Operator order

Run these generated sequences in order:

1. `SUB_CleanroomStartRun_ReadOnly.xseq`
2. `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq`
3. `SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq`
4. `SUB_CleanroomCombinedWorkflow_Guarded.xseq`

The individual Ball 1, Ball 2, and Final Placement XSEQs remain available as
development entry points. They are generated from the same workflow blocks as
Combined; Combined is the primary complete path.

`SUB_CleanroomOpticalAlignment_Guarded.xseq` is a separate experimental entry
point that the operator may start after final placement. It is not called by
Combined and does not rewrite the completed cleanroom-run record. It opens a
fresh two-box UI for the trench target and expected grating light, then keeps
its own timestamped evidence under `log/cleanroom_optical_alignment`.

The optical sequence uses the top-view axis convention explicitly: image-right
is positive Align X, while image-up is positive Align Z (therefore increasing Z
decreases pixel Y). When the trench spot is missing, it scans ten additional
Ball 2 Y levels at 1 um spacing across a centered 10 um span. It then follows a
visible spot in Ball 2 Z at 1 um steps until the point reaches the drawn line
box; losing the spot restarts the cycle instead of triggering a blind Z search.
The operator-reviewed six-axis gradient has no invented software position box.
Scores are medians of three fresh frames and the gradient step
refines from 1 um to 0.1 um. Every iteration first returns to the current best
pose and freshly remeasures its centre score. A combined proposal must beat the
best centre or single-axis probe measured in that iteration; otherwise the
sequence restores that winner and halves the step. The repository does not
establish that 0.1 um is a repeatable physical stage increment; that must be
checked on the supervised machine run.

No active-run, detector-confidence, pose-identity, settings-lock, or saturation
gate was added. The sequence retains the existing fiducial, velocity, timeout,
stage-allowlist, wait, and fresh-readback pattern. Ambiguous light detections
remain visible and operator-reviewable.

## Active capture names

There is no combined R+B recognition record and no runtime translation from an
old numeric capture name. `R` means rectangle/laser lines only. `B` means the
matching ball circle only.

| Logical view | Ball 1 | Ball 2 |
| --- | --- | --- |
| Coarse top | `2.1.1R` then `2.1.1B` | `6.1.1R` then `6.1.1B` |
| Coarse side | `2.1.2R` then `2.1.2B` | `6.1.2R` then `6.1.2B` |
| Wide side, visual only | `2.2.1` | `6.2.1` |
| Intermediate side | `3.1.1R` then `3.1.1B` | `7.1.1R` then `7.1.1B` |
| Refined side | `3.1.2R` then `3.1.2B` | `7.1.2R` then `7.1.2B` |
| Wide top | `4.1.1R` then `4.1.1B` | `8.1.1R` then `8.1.1B` |
| Half-zoom top | `4.1.2R` then `4.1.2B` | `8.1.2R` then `8.1.2B` |
| Fine top | `4.1.3R` then `4.1.4B` | `8.1.3R` then `8.1.4B` |

R and B each have their own image, revision, SHA-256, readbacks, Camera-Y
autofocus evidence, and accepted review. R records contain line roles only; B
records contain one ball role only.

## Recognition and autofocus lifecycle

Every recognition capture uses the same visible lifecycle:

```text
view movement for R, or inherited R pose for B
-> fresh unfocused image
-> R or B review UI with independent cyan and supported yellow
-> operator starts autofocus or adjusts the existing manual ROI
-> UI closes while YASE runs the existing Camera-Y autofocus
-> fresh same-ID image
-> the same UI recalculates and displays cyan/yellow
-> operator reviews and submits the focused measurement
```

Yellow seeds the autofocus box when it exists. If yellow is missing, the
existing editable ROI controls remain available. Detector status and confidence
are diagnostic display values; they do not create a motion or submission gate.
Starting autofocus returns `memory_updated = false`, so the pre-focus frame
cannot become accepted capture or movement evidence.

Cyan is always the independently segmented target. Yellow is fitted from that
cyan support and cannot replace it. See `VISION_SYSTEM_CURRENT_STATE.md` for the
algorithms, assumptions, and current fragile points.

## R/B pose and measurement contract

R performs the existing camera/view setup. Its paired B step issues no Camera
X/Z, Zoom, or tower setup movement. B inherits the live Camera X/Z and Zoom;
only the existing Camera-Y autofocus may move during B.

R and B may finish autofocus at different Camera-Y values. The current
development contract deliberately ignores any resulting scale/registration
difference and combines raw pixels directly:

- rectangle lines and 500 um laser scale come from R;
- the matching ball center comes from B;
- anchors and camera-centering plans bind both capture revisions and hashes.

No new detector-confidence, identity, pair-pose, or supported-yellow motion
blocker was added. Existing run, revision, image-hash, preview-binding, stage,
move-count, wait, and readback safeguards remain in their existing locations.

## Intended movement changes

Only these two process changes were introduced:

1. Pre-fine rectangle viewing clearance is now 100 um:

   ```text
   Ball 1 Z target = rectangle top + 250 um radius + 100 um gap
   Ball 2 Z target = rectangle bottom - 250 um radius - 100 um gap
   ```

2. After `4.1.4B` and before Ball 2 entry, transition `4.2.0` commands exactly
   `Align_Z1 = current Align_Z1 + 500 um`. It moves no Ball 1 X/Y axis. Ball 2
   is never parked.

Final targets, final Ball 2 then Ball 1 order, final inspection pose/settings,
entry calculations, camera-centering signs, and all other movement formulas are
unchanged. The detailed sequence is in `CLEANROOM_MOVEMENT_LOGIC.md`.

## Evidence, defaults, and demos

### Modern Manual Save Position

`SUB_cleanroom_manual/SUB_CleanroomManualSavePosition_ReadOnly.xseq` is the
contract-v2 operator archive included in this package. It performs no
`MoveStage` or `SetAnalogOut`. It reads four live camera/light outputs, queries
all ten camera/tower/Zoom axes immediately before one CAM_12 grab, queries the
same ten axes immediately afterward, and archives both pose vectors plus their
observed after-minus-before difference. The difference is diagnostic evidence;
there is no drift threshold or save gate.

The selector uses the current R/B capture IDs, calibration and approach
positions, final position `9.0`, and a custom label. Each archive contains the
lossless BMP copy, SHA-256 identity, schema-3 metadata, current capture-contract
provenance where applicable, live settings, and the before/after pose bracket.
The runtime, subprocess bridge, generator, preflight, generated XSEQ, and layout
placeholder are synchronized with the active contract-v2 implementation.

Only evidence already captured with the new R/B ID and current capture contract
can be operational evidence for that step. Old combined-name images are not
renamed or mapped. Therefore the active bundled standard-image folder currently
contains only the same-name visual captures `2.2.1.PNG` and `6.2.1.PNG`; new R/B
screens need new same-ID run evidence or manual saves.

The role setter, manual save choices, replay filter, cleanroom data, UI labels,
and measurement plan all use the new names. A changed chip process, Zoom,
camera resolution, or expected geometry requires a newly calibrated detector
profile; the detector must not silently reuse an incompatible size profile.

## Generation and validation

Regenerate the active cleanroom artifacts:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\tools\generate_cleanroom_yase.py"
```

Run repository preflight:

```powershell
.\.venv\Scripts\python.exe "cleanroom code\python_env\cleanroom_preflight_check.py"
```

Run the cleanroom tests with a workspace-local temp folder:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --basetemp .pytest_tmp\combined_rb
```

Repository success proves generation, parsing, contracts, and offline behavior.
It does not prove physical clearance, focus quality, stage signs, controller
limits, or machine commissioning.
