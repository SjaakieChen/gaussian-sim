# Migration V15 - Audited Cleanroom Deployment Package

V15 is a self-contained snapshot of the active `cleanroom code` tree audited
on 2026-08-10. Historical migration folders remain independent snapshots and
do not need to be synchronized or edited. V14 is retained only as evidence of
the machine configuration and behavior that partly worked; V15 does not assume
that V14 or edited V13 workflow logic is correct.

The only trusted V13 inputs are the four August 4 manual-save metadata records
for legacy positions `1.1`, `2.1`, `3.1`, and `4.1`. V15 maps them to active
positions `1.1`, `2.1`, `5.1`, and `6.1` respectively. Byte-identical copies
and fixed SHA-256 hashes are under `provenance/`.

The two reviewed coarse-source images are also bundled under `provenance/` so
the active renamed Ball 1/Ball 2 coarse detectors are tested against the exact
images and ROI hashes from which their settings were derived. They are audit
fixtures, not a substitute for a fresh machine capture.

Repository validation is not physical machine commissioning. This package is
ready for staged deployment, but the machine-side gates below remain required.

## Audited motion and geometry contract

- `1.0` and `5.0` are manual guarded approaches derived from active calibration
  positions `1.1` and `5.1`. Only the active tower Y changes, by exactly
  `+5000 um`; tower X/Z, camera X/Y/Z, Zoom, and exposure remain at the saved
  calibration values.
- Entry uses the daily calibration offset to form the absolute `2.1` or `6.1`
  target. It raises active-tower Y to target Y `+20000 um`, moves Z, moves X,
  then lowers Y by exactly `20000 um` to the offset-adjusted target.
- Each ball can create its entry plan only once per active run. Python proposes
  the four absolute targets; YASE validates the action, stage, move count,
  readback, and order before advancing.
- Coarse trench placement uses a `150 um` surface gap from the applicable
  trench wall, so a 500 um ball center is `250 + 150 = 400 um` from that wall.
- Raised clearance uses a lower-ball-surface gap `700 um` above the trench top.
  In the signed `side_y_down` frame the center target is
  `-(700 + 250) = -950 um`: negative means above the trench top.
- The refined side view uses three labeled rectangle lines. `P_top` to
  `P_surface` is the known `150 um` height; the user-adjustable overhang
  defaults to `50 um` from `P_surface` to the trench-left-edge intersection.
- Ball 2 fine-side placement uses a `150 um` surface gap, so its center target
  is `150 + 250 = 400 um` on the signed overhang axis.
- Final targets are X `989 um` for Ball 2 and X `289 um` for Ball 1 relative to
  the laser rectangle's right short edge, giving `700 um` center spacing.
  Final motion order is Ball 2 then Ball 1; each ball moves X, Z, then Y.

## Review UI and autofocus contract

- V15 contains no YASE modal-dialog statement. Operator decisions occur in the
  Python review/autofocus UI; YASE still fails closed on invalid Python output.
- `Preview` computes and displays the proposed result. `Execute` starts disabled
  and is enabled only after every required role has been explicitly confirmed
  and a fresh preview has been generated. Changing a role or overhang value
  invalidates the preview.
- Eligible captures show `Autofocus + Retake` beside `Retake`. It first opens
  the existing ball-circle/ring editor, including the full-resolution pixel
  ring-half-width field and live ring preview.
- Autofocus evaluates complete seven-position Camera_Y windows centered on the
  current position. An interior peak becomes the next center and halves the
  step. An edge/outside peak enters directional recovery and doubles the step,
  capped at `500 um`, from the last defensible peak/anchor. Every commanded
  focus position is read back and recorded before a score is accepted.
- Retake changes no camera setting, Zoom, illumination, or tower/camera pose.

## YASE/TMPython audit

All 14 XSEQ files use statement names, libraries, parameter names, types, and
directions that match the bundled deployed `prototypes.xml` snapshot from the
2026-08-04 working machine run. Python-backed calls use:

```text
Python_310_PYTHON_AUTOMATION_INTERPRETER
ParamIn
ParamOut
```

Modules are loose files directly under `python_env`. Every generated
`MoveStage` is followed by `SEQ::SUB_SYS_AxisWaitFinishList`, timeout handling,
a fresh `QueryStage`, and Python readback validation.

## Validate before copying

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v15\tools\validate_migration_v15.py"
```

The validator checks the exact file inventory and SHA-256 manifest, V13 manual
coordinate provenance and active renaming, 1.0/5.0 derivation, movement
constants/formulas, independent deployed statement prototypes, TMPython
module/class names, paths, UI/autofocus invariants, real-image detection,
preflight results, and isolated regeneration.

## Deployment layout

The machine process root is:

```text
D:\TestMasterData\Process\Python_Automation
```

Copy `python_env/`, both `SUB_cleanroom_*` folders, `reference_data/`, `data/`,
`tools/`, and `measurement_plan.json` to the matching locations. Keep root
documentation and `provenance/` with the migration archive. Do not copy a
development `.venv`, returned-run evidence, demo results, `__pycache__`, the
V14 ROI-construction utility, or any historical `migration back` tree.

Back up the current deployment and replace the two XSEQ directories exactly;
do not overlay-copy them, because stale callable XSEQ files are rejected.

## Machine-side gate

With TestMaster/YASE stopped and the deployment backed up:

```powershell
cd "D:\TestMasterData\Process\Python_Automation\python_env"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
.\.venv\Scripts\python.exe cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

Then open/save/reopen every copied XSEQ and confirm its parameters. Verify the
site axis-wait subsequence, controller limits, interlocks, fiducials, velocity
variables, signs, Camera_Y autofocus direction, and the actual 20,000/5,000/
700/150/50 um motions under supervision. V15 is not physically commissioned
until a guarded hardware run records those checks.
