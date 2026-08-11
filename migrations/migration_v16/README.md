# Migration V16 - Schema-3 Cleanroom Deployment Package

V16 is a self-contained deployment-staging snapshot of the current root
`cleanroom code/` implementation at Git HEAD `1c35c93`. It contains the guarded
workflow implementation (`6b7b8ba`), the offline loaded-run emulator
(`3e1cbf3`), and the loaded-run operator-control hardening (`1c35c93`).

V16 deliberately provides no backward-compatibility converter. It accepts only
the current schema-3 run/evidence contracts; older run schemas and the old
combined-view role layout fail closed. Historical migration directories remain
independent snapshots and are not deployment dependencies.

Repository validation is not physical commissioning. No claim in this package
authorizes unsupervised machine motion.

## Package inventory

- `python_env/`: 15 runtime Python modules/requirements plus
  `cleanroom_data.json` and an empty operational-log skeleton.
- `SUB_cleanroom_vision_workflow/`: exactly 6 workflow XSEQs.
- `SUB_cleanroom_manual/`: exactly 10 operator-invoked XSEQs, including Load
  Run and Resume.
- `reference_data/` and `data/`: current schema-3 role defaults and canonical
  demo/reference images.
- `tools/`: generator, role-setter, demo UI, and the V16 validator.
- `provenance/`: trusted manual-coordinate records, the independently captured
  deployed statement prototypes, and archived reviewed coarse images.

The V16 role-default file is intentionally clean. Older V15 ROI defaults are
not converted. The archived coarse images remain provenance only; an operator
must review and promote current schema-3 roles before relying on saved defaults.

## Motion and settings contract

- `1.0` and `5.0` restore the trusted calibration pose. The active tower first
  goes to final Y `+20000 um`; Camera X, Camera Z, Zoom, Camera Y, active-tower
  Z, and active-tower X are restored while elevated; the active tower then
  descends exactly `20000 um` to final Y.
- Those two utilities command exposure `1E4` and
  `Illu_Coax = Illu_1 = Illu_2 = 0.9`, settle for `500 ms`, and verify all
  setting readbacks.
- Chip entry applies the daily calibration offset once per run, elevates the
  active tower by `20000 um` above the offset-adjusted target, moves Z then X,
  and lowers Y last.
- The first ball-workflow capture (`2.1.1` or `6.1.1`) commands exposure
  `2E5`, `Illu_Coax = 0.05`, and `Illu_1 = Illu_2 = 0` before capture.
- Coarse top and coarse side are separate reviews at the same live pose. Their
  split introduces no tower, Camera X/Z, or Zoom move; optional autofocus may
  move Camera Y only.
- Half-zoom centering retains its explicit operator overhang input (default
  `50 um`). When the workflow returns to the final zoom using the same reviewed
  circle ROI, autofocus runs before the final image.
- A completed multi-peak autofocus result is named `focused` and may be
  accepted. Autofocus moves Camera Y only and every scored position requires a
  successful move/readback first.
- Final placement remains Ball 2 then Ball 1, with X, Z, then Y for each ball.

The complete capture, geometry, sign, autofocus, and evidence contracts are in
`CLEANROOM_WORKFLOW.md` and `CLEANROOM_MOVEMENT_LOGIC.md`.

## Load Run and Resume

`SUB_CleanroomLoadRun_MoveToPosition_Guarded.xseq` launches the schema-3 run
loader in its own Python subprocess. Loading and capture selection are
read-only. Move remains disabled until the selected run and capture validate.
Changing the run invalidates the old selection, and the final confirmation is
parented to the loader and defaults to **No**.

After confirmation, YASE alone executes and validates this eight-stage route:

1. active-arm Y to at least loaded final Y `+20000 um`;
2. Camera X;
3. Camera Z;
4. Zoom;
5. Camera Y;
6. active-arm Z;
7. active-arm X;
8. active-arm Y to the loaded final height.

The inactive arm is untouched. Every stage is queried after movement. Recorded
exposure and illumination setpoints are restored, settled for `500 ms`, and
verified before the loaded position becomes resumable.

`SUB_CleanroomResumeFromLoadedCheckpoint_Guarded.xseq` is a separate action. It
revalidates the exact source run, capture revision, image hash, and completed
checkpoint; creates a new child run ID; imports prerequisite evidence only;
then requires a fresh same-checkpoint capture/review before continuation.

YASE intentionally waits while a Python review/loader window is open. Cancel,
the window close button, or Escape returns without proposing motion. Generated
XSEQs contain no competing modal YASE dialog.

## Validate before copying

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v16\tools\validate_migration_v16.py"
```

The validator checks exact inventory and SHA-256 hashes, schema/data contracts,
trusted coordinate provenance, deployed statement signatures, TMPython
module/class paths, motion constants and ordering, load/resume UI invariants,
preflight results, and isolated regeneration.

## Deployment layout

The machine process root is:

```text
D:\TestMasterData\Process\Python_Automation
```

Copy `python_env/`, both `SUB_cleanroom_*` directories, `reference_data/`,
`data/`, `tools/`, and `measurement_plan.json` to matching locations. Keep
package documentation and `provenance/` with the migration archive.

Back up the current deployment and **replace both XSEQ directories exactly**.
Do not overlay-copy them: stale callable sequences from an older package must
not remain.

Do not copy a development `.venv`, `__pycache__`, pytest data, demo results,
operational run evidence, or any historical `migration back` directory.

## Machine-side gate

With TestMaster/YASE stopped and the deployment backed up:

```powershell
cd "D:\TestMasterData\Process\Python_Automation\python_env"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
.\.venv\Scripts\python.exe cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

Then open, save, close, and reopen every copied XSEQ. Confirm the exact TMPython
fields, JSON statement registration, site axis-wait sequence, controller
limits/interlocks, fiducials, velocity variables, signed axes, Camera Y focus
direction, and the guarded clearance routes. V16 remains repository-tested but
not physically commissioned until supervised machine evidence records those
checks.
