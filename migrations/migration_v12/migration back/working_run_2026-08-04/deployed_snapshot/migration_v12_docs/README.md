# Migration V12 - Self-Contained Cleanroom Deployment Package

V12 is a staging package of the current root cleanroom workflow. Its runtime
Python files use the verified machine convention: loose modules directly under
`python_env`, called by YASE with bare module name `cleanroom_workflow`.

V12 does not import V11 or any earlier migration. In particular, the coarse
top-ball detector is bundled as `python_env/cleanroom_detection_support.py`,
and its review dependency `vision_recognition_lab.py` is present beside it.
V10's independent manual position/image saver is ported as the loose module
`cleanroom_manual_save.py`; it has no import back into V10.

The folder is designed to be unpacked into the normal Python Automation
process layout. It is not intended to remain under a `migration_v12` directory
on the machine.

## Validate the staging folder first

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v12\tools\validate_migration_v12.py"
```

The validator imports all loose runtime modules from V12 and from a temporary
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

Copy the V12 folders into that process root as follows:

| V12 source | Machine destination |
|---|---|
| `python_env\*` | `D:\TestMasterData\Process\Python_Automation\python_env\` |
| `SUB_cleanroom_vision_workflow\*.xseq` | `D:\TestMasterData\Process\Python_Automation\SUB_cleanroom_vision_workflow\` |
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
These global machine files are prerequisites and are not overwritten by V12.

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

1. Run `SUB_CleanroomStartRun_ReadOnly.xseq` and record the displayed UUID.
2. Record/reuse the two read-only pickup calibrations as appropriate.
3. Run ball 1 and ball 2 workflows in either order under that active run.
4. Run final placement only after both workflows are ready in that same run.

`SUB_CleanroomManualSavePosition_ReadOnly.xseq` is independent of this order
and may be used whenever you want to archive the current positions/settings
and one fresh `CAM_12` image without changing machine state or run memory.

Repository and isolated-package tests do not constitute physical machine
commissioning. The first machine use still requires the guarded preflight,
operator review, interlocks, and staged checkout described in
`MACHINE_CONFIGURATION.md` and `CLEANROOM_WORKFLOW.md`.
