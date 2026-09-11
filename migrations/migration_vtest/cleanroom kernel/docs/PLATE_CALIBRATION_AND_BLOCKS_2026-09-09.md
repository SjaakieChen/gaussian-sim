# Plate calibration from reusable Python operations

**Calibrate Plate** locates the four corners of the **100 × 100 mm base plate**,
focuses and centers each accepted corner, then moves to the measured plate
center and saves the calibration for other programs.

The entry is [SUB_CalibratePlate.xseq](../SUB_cleanroom_manual/SUB_CalibratePlate.xseq).
It uses the production YASE command loop, TMPython host and database. The same
program files are copied into the emulator project. Calibration uses actual
image pixels and readbacks; it does not read emulator geometry, known focus
coordinates or scene objects.

## Program ownership

[plate_calibration.py](../python_env/plate_calibration.py) owns the order of
operations and the branches for acceptance, retake, autofocus, recovery and
completion. [program_blocks.py](../python_env/program_blocks.py) provides the
reusable operations. The registry points directly to the Python entry.

The JSON program-definition layer has been removed. Existing retained YASE
workflows are read from their XSEQ source files by the production adapter;
the plate workflow runs its Python step function. Normal JSON configuration,
kernel messages and stored data still have their existing roles, but there
is no separate JSON file defining this program.

The shared operations are the starting abstraction for constructing other
programs: capture, autofocus, review, measure image response, center, move
and save. They return ordinary kernel commands or completed results. No
graphical program editor is included in this change, and an ordinary Python
entry needs no extra authoring format.

## What the operator sees

1. **Approach a corner and focus.** Approximate coordinates put the corner near
   the camera view. The program captures actual images and searches a bounded
   Camera_Y range for focus.
2. **Review the corner once.** Accept the proposal, draw or adjust its outline,
   retake, retake with autofocus, or cancel.
3. **Center automatically.** Small X and Z moves measure the image response.
   The program tracks the accepted corner, corrects its position and checks a
   new image. It does not reopen the dialog after every successful move.
4. **Verify focus at the centered corner.** Focus again at the measurement
   location, remeasure the image response when needed, and verify centering.
   Remember that corner after its position and focus checks succeed.
5. **Repeat and finish.** After four corners, fit the plate mapping and focus
   plane, move to the fitted center at the calibration zoom, capture and verify
   the final pose, then publish the calibration.

The review reopens when the operator requests another image or when tracking
cannot establish reliable correspondence. A manual outline remains the
tracking reference; subsequent images follow its accepted corner instead of
silently replacing that selection with a new detector guess.

```mermaid
flowchart TD
    A[Approach next corner] --> B[Capture image and read axes]
    B --> F[Autofocus at current position]
    F --> C[Capture fresh image and read axes]
    C --> R[Review outline and corner]
    R --> U[Read current axes and settings]
    U -->|Retake or camera moved| C
    U -->|Retake with autofocus| F
    U -->|Cancel| X[Stop and keep previous calibration]
    U -->|Later corner has different zoom| Z{Repeat all corners?}
    Z -->|Cancel| X
    Z -->|Yes, read current zoom| A
    U -->|Accept current image| M[Measure image response when needed]
    M -->|Tracking lost or geometry changed| R
    M -->|Response measured| E{Corner centered?}
    E -->|No, within correction budget| V[Move a small measured correction]
    V --> T[Capture and track accepted corner]
    T -->|Reliable correspondence| M
    T -->|Needs operator review| R
    E -->|Yes| Q{Final focus verified?}
    Q -->|No| H[Autofocus at centered corner]
    H --> T
    Q -->|Yes| S[Remember this corner]
    S -->|More corners| A
    S -->|Four complete| P[Fit plate mapping and focus plane]
    P --> K[Move to fitted center, capture and verify]
    K --> W[Publish calibration.plate.base]
```

The [standalone diagram](PLATE_CALIBRATION_WORKFLOW.mmd) contains the same flow.
Uncertain autofocus requires another autofocus attempt or cancellation before
acceptance. Failed evidence checks or exhausted search budgets stop with a
reason; the diagram shows the normal flow and recoverable review paths.

## Manual positioning while review is open

Every completed review first returns to YASE for **fresh axis queries and
settings readbacks**, including Accept, Retake, Retake with autofocus and
Cancel. A dialog answer cannot authorize movement based on an old pose.

If the camera moved, the program captures again at its **current position**.
Retake neither restores the earlier position nor resets the operator's light
and exposure settings. Retake with autofocus reads the current axes before
choosing its new focus range. Changes that invalidate the old focus or image
response clear those results before the corner can be saved.

The first remembered corner establishes the zoom for the calibration. Later
corners use that same zoom. If the operator changes zoom after a corner has
been remembered, the program offers **Repeat corners** or **Cancel**. Repeating
reads the current zoom again, discards only this run's unfinished corner set,
and measures all four corners at that zoom. The fit rejects mixed zoom values,
and the final center proof also verifies zoom.

Each capture is bracketed by camera readbacks. Its camera transfer file is
copied immediately into a run-owned file with a short unique name and verified
SHA-256. Later captures can reuse the machine's transfer filename without
overwriting previous review or tracking evidence. Autofocus sample images and
the final verification image are retained separately as well.

## Information shared by the operations

| Information | Contents |
| --- | --- |
| Image and pose | Retained image, hash, and camera readbacks before and after capture. |
| Reviewed corner | Accepted outline, selected image point, and detected/manual origin. |
| Image response | Measured relationship between camera X/Z travel and pixel movement. |
| Focus result | Sampled Camera_Y values, image scores, verified focus position and uncertainty reason. |
| Calibration | Four corner measurements, plate mapping, fitted focus plane, zoom, center proof and images. |

These records and the current **workflow_step** are durable program state in
SQLite. Named memory receives only the completed, verified plate result.
Repeated receipts do not repeat completed operation work; repeat-safe
readbacks may be queried again during recovery. An already answered image
review reuses its response only for the same request and image bytes.

## Implementation map

| Piece | Owner |
| --- | --- |
| YASE entry and action execution | SUB_CalibratePlate.xseq and the common production kernel commands. |
| Entry registration | program_entries.json maps SUB_CalibratePlate to its Python function. |
| Workflow | plate_calibration.py orders operations and selects outcomes. |
| Reusable operations | program_blocks.py combines ordinary commands and their results. |
| Capture, tracking, centering and fit | camera_operations.py uses retained pixels and measured readbacks. |
| Focus | autofocus_operation.py performs a bounded coarse/fine search and reports uncertainty. |
| Detection and native review | plate_vision.py, image_review.py and its separate Tk process. |
| Host and storage | standard_cleanroom_host.py and program_api.py own command receipts, run files and named memory. |

## Measurements, limits and saved results

Camera X/Y/Z positions use **micrometres**, speed uses micrometres per second,
and image points use **pixels**. Zoom remains a controller value. The fitted
height is a **Camera_Y controller coordinate at focus on the base plate**; it
does not establish a physical lens-to-plate distance. The extra gray plate is
not the surface being calibrated.

The rough approach coordinates are search estimates. Defaults include a
2-pixel centering tolerance, five corrections per corner, a 3,000 µm maximum
local correction and a 500 µm image-response dither. Autofocus has a maximum
of 64 samples per operation, and the final focus/centering loop permits at
most three final focus checks per corner. These are software budgets and
program settings, **not verified machine travel or clearance limits**.

The plate fit rejects inconsistent, collapsed or nearly one-dimensional
measurements. Cancellation or failure retains the previous published record.
The finished calibration is published under **calibration.plate.base**;
another program can read it by that name. Concurrent replacement causes a
revision conflict rather than silently overwriting a newer calibration.

## Verification status

The direct Python entry passed focused production-host recovery checks for
review-time axis/light changes, stale dither recovery, autofocus invalidation,
fit/publication guards, receipt retries and host reopening. Additional zoom
checks cover repeat/cancel, fresh readbacks and consistent final calibration.

Capture, tracking and autofocus tests cover retained image hashes, reuse of
the camera transfer filename, manual outlines and ambiguous correspondence.
The source contains no emulator imports in those production operations.

The complete **direct Python** workflow passed its final image regression
suite: **11 tests passed in 767.30 seconds**. The two complete workflows use
the production host, real image analysis, synthetic camera pixels and SQLite;
operator responses at the native review boundary are scripted in these tests.

These workflow tests ran under Python 3.11.11. All 39 production Python files
also compile under Python 3.10.4. A separate runtime check in the older
repository environment could not collect the vision tests because its NumPy
installation is missing a DLL; it is not counted as a Python 3.10 runtime pass.
The independent emulator environment is unchanged and passed the tests above.

| Scenario | Commands | Captures | Review calls |
| --- | ---: | ---: | ---: |
| Ordinary four-corner calibration | 521 | 166 | 4 Accept |
| Retake, autofocus-retake, manual outline and manual X/Y/Z repositioning during review | 544 | 178 | 1 Retake, 1 Autofocus, 4 Accept |

Both workflows finished at the Python **publish** step with no recipe state,
saved calibration revision 1, and verified the fitted center including Zoom.
Every corner finished within approximately 0.71 pixels. Retained image hashes
were checked, and the completed record and terminal result survived reopening
the host. These counts were verified from the
[ordinary evidence](<C:/Users/chenj/OneDrive - Imperial College London/Imec/Cleanroom Emulator/evidence/plate_python/ordinary.json>)
and
[interactive evidence](<C:/Users/chenj/OneDrive - Imperial College London/Imec/Cleanroom Emulator/evidence/plate_python/retakes_manual_outline.json>)
files retained in the independent emulator's OneDrive evidence directory;
its [summary](<C:/Users/chenj/OneDrive - Imperial College London/Imec/Cleanroom Emulator/evidence/plate_python/summary.json>)
records the verification together.

The source audit also passed **14 wrappers, 27 statement contracts and 159
serialized command/receipt round trips**. A separate installed-emulator audit
completed **nine retained programs and 138 actions**, with no preflight source
differences. Its recorded evidence is
[python_program_audit/summary.json](<C:/Users/chenj/OneDrive - Imperial College London/Imec/Cleanroom Emulator/evidence/python_program_audit/summary.json>).
This audit covers the retained programs it executed, not every interactive
production workflow.

**Native Run 59 completed in 544 turns, 178 captures and six actual Tk reviews:**
Retake, Retake with autofocus, a manually drawn rectangle accepted for corner
1, then one acceptance for each of corners 2, 3 and 4. There were no extra
review dialogs. While the first Tk review was open, the browser manual panel
moved Camera_X by +250 µm; Retake then read the fresh position and captured
a new image there.

The run published **calibration revision 2**, replacing revision 1 only after
the final center proof. Requested and verified center readbacks matched:
Camera_X **−39000.877849 µm**, Camera_Y **−45095.750000 µm**,
Camera_Z **−97706.362403 µm**, and **Zoom 0**. The fit residual was
15.988372 µm in the synthetic fixture. The
[native run evidence](<C:/Users/chenj/OneDrive - Imperial College London/Imec/Cleanroom Emulator/evidence/native_python_run.json>)
records the real UI actions, image hash, matching center poses and revision
change. These results establish the native plate-calibration workflow; other
interactive program checks are separate.

Earlier native Run 55 exercised the preceding workflow and is historical
evidence only. Its 22 accepted reviews are not the behavior or validation of
this revision. All of these camera tests use synthetic base-plate texture,
tilt and blur; they establish neither physical camera standoff nor
real-machine commissioning.
