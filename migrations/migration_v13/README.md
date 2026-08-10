# Migration V13 - Self-Contained Cleanroom Deployment Package

V13 is a staging package of the current root cleanroom workflow. Its runtime
Python files use the verified machine convention: loose modules directly under
`python_env`, called by YASE with bare module name `cleanroom_workflow`.

V13 does not import V12 or any earlier migration. It carries the same
detection/manual-save modules as V12 (`cleanroom_detection_support.py`,
`vision_recognition_lab.py`, `cleanroom_manual_save.py`); nothing in that part
of the workflow changed.

## What changed since V12

See `package_manifest.json`'s `changes_since_v12` for the full list. In short,
`tools/cleanroom_role_setter.py` is now a run-aware tool instead of a
single-image one:

- it opens a run chooser (newest first) discovered from `manifest.json` files
  under a configurable evidence root, instead of requiring a fixed image path;
- one review-UI window now has a capture dropdown covering every readable,
  hash-verified capture in the selected run;
- the save action is `Save this capture's ROIs`: it saves immediately, keeps
  the window open, and prompts before discarding unsaved edits on capture
  switch or window close;
- saved ROI defaults also record source run ID, capture ID, revision, and the
  raw-image SHA-256 as non-operational provenance;
- `cleanroom_workflow.new_run_id()` now generates an 8-character random
  suffix instead of a full 32-character UUID hex, to keep deep
  `cleanroom_run_evidence/<run_id>/captures/<capture_id>/revision_###/...`
  paths further under the Windows/OneDrive path-length ceiling.

`--image-path` is still accepted as the one-image fallback, and running the
tool with no arguments opens the run selector.

## Known gap: detection dependencies on the machine

`requirements.txt` lists `opencv-python-headless` and `scikit-image` (used by
`vision_recognition_lab.py` for real shape detection). `MACHINE_CONFIGURATION.md`
in this package records that, as of the last verified checkout, the machine's
`.venv` has only `numpy` and `testmaster-pyexec` installed -- **not** OpenCV or
scikit-image. Role-setter ROI drawing/saving works without them, but the
production review UI's live detection step will raise `ROI detection
unavailable` until `pip install -r requirements.txt` has actually been run
inside the machine's `.venv`. Do that as part of this package's install step
before relying on live detection during a real review.

## Validate the staging folder first

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v13\tools\validate_migration_v13.py"
```

The validator imports all loose runtime modules from V13 and from a temporary
copy renamed to `Python_Automation`,
runs a real coarse-ball detection on the bundled `2.1.1` image, validates all
XSEQ contracts, checks role/data synchronization, runs both local UI listing
tools and preflight from both locations, and regenerates the renamed copy to
prove that imports and generation do not depend on the migration path.

## Files to deploy

Machine process root:

```text
D:\TestMasterData\Process\Python_Automation
```

Copy the V13 folders into that process root as follows:

| V13 source | Machine destination |
|---|---|
| `python_env\*` | `D:\TestMasterData\Process\Python_Automation\python_env\` |
| `SUB_cleanroom_vision_workflow\*.xseq` | `D:\TestMasterData\Process\Python_Automation\SUB_cleanroom_vision_workflow\` |
| `SUB_cleanroom_manual\*.xseq` | `D:\TestMasterData\Process\Python_Automation\SUB_cleanroom_manual\` |
| `reference_data\` | `D:\TestMasterData\Process\Python_Automation\reference_data\` |
| `data\` | `D:\TestMasterData\Process\Python_Automation\data\` |
| `tools\` | `D:\TestMasterData\Process\Python_Automation\tools\` |
| `measurement_plan.json` | `D:\TestMasterData\Process\Python_Automation\measurement_plan.json` |

`python_env\log\` must exist and be writable. Do not copy a development
`.venv`; retain or create the machine environment at:

```text
D:\TestMasterData\Process\Python_Automation\python_env\.venv
```

The `reference_data`, `data`, and `tools` folders make role-setting, the local
review demo, and regeneration self-contained. Runtime TMPython calls need the
loose files in `python_env`, `cleanroom_data.json`, the writable log folder,
and the deployed XSEQ files.

## Verified machine configuration

The YASE files use exactly:

```text
Interpreter: Python_310_PYTHON_AUTOMATION_INTERPRETER
Module:      cleanroom_workflow
Classes:     CleanroomWorkflowStep or CleanroomVisionReviewStep
Inputs:      ParamIn variable
Outputs:     ParamOut variable
```

The independent manual saver uses the same interpreter and parameter names,
with module `cleanroom_manual_save` and class
`CleanroomManualSavePositionStep`.

The global `TMPython.ini` section must match
[`TMPython.ini.fragment`](machine_config/TMPython.ini.fragment). The global
`Sequencer.ini` must register the JSON statements named in
[`Sequencer.ini.requirement.txt`](machine_config/Sequencer.ini.requirement.txt).
These global machine files are prerequisites and are not overwritten by V13.

## Install and preflight on the machine

With TestMaster/YASE stopped and the machine files backed up:

```powershell
cd "D:\TestMasterData\Process\Python_Automation\python_env"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
.\.venv\Scripts\python.exe cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

`testmaster-pyexec 2020.1.10+7804` is a vendor package and must already be
installed in that Python 3.10 environment; it is not installed from public
`requirements.txt`.

After copying an XSEQ, open it in YASE, save it, close it, reopen it, and check
the Interpreter/Module/Class/ParamIn/ParamOut fields again. An open YASE editor
can rewrite the on-disk file from an older buffer.

## First operational order

1. Run `SUB_CleanroomStartRun_ReadOnly.xseq` and record the displayed run ID.
2. Optionally run `SUB_CleanroomMoveToPosition_1.0.xseq` / `_3.0.xseq` to approach
   the hardcoded pickup poses before calibration or camera-only setup.
3. Record/reuse the two read-only pickup calibrations as appropriate.
4. Run ball 1 and ball 2 workflows in either order under that active run.
5. Run final placement only after both workflows are ready in that same run.

`SUB_CleanroomManualSavePosition_ReadOnly.xseq` is independent of this order
and may be used whenever you want to archive the current positions/settings
and one fresh `CAM_12` image without changing machine state or run memory.

Repository and isolated-package tests do not constitute physical machine
commissioning. The first machine use still requires the guarded preflight,
operator review, interlocks, and staged checkout described in
`MACHINE_CONFIGURATION.md` and `CLEANROOM_WORKFLOW.md`.

## No `migration back` folder yet

Unlike V12, this package has no `migration back/` evidence snapshot: no
physical-hardware run has been recorded against V13's role-setter changes yet.
Add one, following V12's `migration back/working_run_.../README.md` layout,
once a real run has been captured and copied through on this machine.
