# Migration V14 - Audited Cleanroom Deployment Package

V14 is an explicit, self-contained deployment snapshot of the active
`cleanroom code` tree audited on 2026-08-07. It does not copy V13 workflow code
as a baseline. The only trusted V13 inputs are the four August 4 manual-save
metadata records for stored positions 1.1, 2.1, 3.1, and 4.1; byte-identical
copies and their SHA-256 hashes are bundled under `provenance/`.

The later 2.4/2.5/4.4/4.5 Camera_Y, zoom, and exposure values are explicitly
provisional seeds for supervised tuning. They are not part of that trusted
four-record entry-pose provenance.

Repository validation is not physical machine commissioning. V14 contains the
complete staged payload, but the commissioning gates in
`package_manifest.json`, `MACHINE_CONFIGURATION.md`, and
`CLEANROOM_MOVEMENT_LOGIC.md` remain mandatory.

## Audited movement contract

- Entry: target the active tower Y at the trusted stored 2.1/4.1 entry Y plus
  the daily calibration offset plus `20000 um`, then move Z, then X, then
  lower exactly `20000 um` to that offset-adjusted 2.1/4.1 target.
- Each ball can create that calibrated entry plan only once per active run; a
  repeat request is rejected rather than overwriting the plan or reusing the
  offset.
- Entry planning also requires the active tower's fresh X/Y/Z readback to be
  within `1 um` of its live calibrated 1.1/3.1 pickup pose.
- Coarse ball 1 trench approach: place the ball surface `150 um` right of the
  left trench wall. The center offset is `250 + 150 = 400 um`.
- Raised clearance: place the lower ball surface `700 um` above the trench
  top. The center target is `-(700 + 250) = -950 um` in `side_y_down`.
- Rise order: Y, then X, then Z. Final placement order: X, Z, Y.
- Final ball order: ball 2 first, then ball 1.

The four trusted stored poses are independently rechecked by the V14 validator
against the bundled metadata and fixed source hashes.

## YASE/TMPython hardening

The eight Python-backed XSEQ files use the verified interpreter
`Python_310_PYTHON_AUTOMATION_INTERPRETER`, bare loose-module names, and
`ParamIn`/`ParamOut`; the four CameraOnly XSEQs are pure motion sequences. The
preflight rejects unknown statement names, libraries, parameter prototypes,
missing TMPython modules/classes, invalid Goto targets, unapproved stages, and
unexpected extra XSEQ files.

Python-proposed tower moves are not executed merely because Python returned
`ok=true`: YASE checks the action/move-count pair, restricts the stage to the
active tower, and presents an `Abort` / `Move` dialog before every absolute
move. Returned camera-centering output must contain exactly two fixed-stage
targets (Camera_X then Camera_Z), each separately confirmed. Every move is
followed by the established site axis-finish subsequence and timeout check.
The fresh post-move `QueryStage` must also be within `1 um` of the proposed
absolute target before Python records the move and allows the next axis.

The official `SetAnalogOut` prototype is emitted as Library `IO` with
`Analog Line`, `Value`, and a bound `LastChangeTime` output. The autofocus ROI
dialog provides a live-previewed, operator-adjustable scored-band half-width
in full-resolution pixels; that value is locked for the complete session.

V14 intentionally excludes the hardcoded 1.0/3.0 move utilities. Their saved
coordinates were not included in the explicitly trusted V13 provenance set.

The operator dialogs use the documented Standard-library
`DisplayExtdSelectionDialog`: Button 1/OK is labelled `Abort` and executes the
immediate abort Goto; Button 2/Skip is labelled `Move` and skips only that
Goto. Do not reverse those button labels without re-auditing the control flow.

## Validate before copying

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v14\tools\validate_migration_v14.py"
```

The validator checks the SHA-256 file manifest, exact package layout, trusted
position provenance, JSON/data synchronization, imports, real bundled-image
detection, TMPython module/class contracts, all XSEQ/preflight contracts, and
isolated regeneration from a temporary folder named `Python_Automation`.

## Deployable paths

Machine process root:

```text
D:\TestMasterData\Process\Python_Automation
```

| V14 source | Machine destination |
|---|---|
| `python_env\*` | `...\Python_Automation\python_env\` |
| `SUB_cleanroom_vision_workflow\*.xseq` | `...\Python_Automation\SUB_cleanroom_vision_workflow\` |
| `SUB_cleanroom_manual\*.xseq` | `...\Python_Automation\SUB_cleanroom_manual\` |
| `reference_data\` | `...\Python_Automation\reference_data\` |
| `data\` | `...\Python_Automation\data\` |
| `tools\` | `...\Python_Automation\tools\` |
| `measurement_plan.json` | `...\Python_Automation\measurement_plan.json` |

The `provenance/` and root documentation are audit records, not runtime files.
Keep them with the migration archive. `python_env\log\` must exist and remain
writable; do not replace the machine `.venv` with a development environment.

After backing up the current deployment, replace the two cleanroom XSEQ
directories exactly; do not overlay-copy them. In particular, V14 deliberately
contains no 1.0/3.0 hardcoded mover, and its preflight fails if an old extra
XSEQ remains callable in either directory.

## Machine-side gate

With TestMaster/YASE stopped and the current deployment backed up:

```powershell
cd "D:\TestMasterData\Process\Python_Automation\python_env"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
.\.venv\Scripts\python.exe cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

Then open, save, close, and reopen every copied XSEQ in YASE and recheck its
statement parameters. Confirm the installed site axis-wait subsequence,
controller limits, interlocks, fiducials, camera/axis signs, and each dialog.
Perform a supervised route before approving V14 for production motion.

Do not call the package machine-complete until all provisional camera settings
(including 2.4/2.5/4.4/4.5), autofocus direction, requested 20000/150/700 um
geometry, camera centering, and final two-ball placement have been recorded in
a guarded hardware evidence run.
