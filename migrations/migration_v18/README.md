# Migration V18 - Intended Cleanroom Behavior Package

Migration V18 is the self-contained schema-3 deployment package frozen from
the intended `cleanroom code/` implementation on 2026-08-17. It includes the
V17 core placement geometry plus the reviewed Ball 2 entry, camera framing,
lighting, autofocus, saved-run, ROI-default, vision-lab, final-evidence, and
manual safe-position changes documented in `V18_CHANGES.md`.

The package does not import another migration at runtime or during generation.
The V13 pose metadata, reviewed coarse images, and deployed TestMaster
statement prototypes under `provenance/` are immutable evidence only.

Repository validation is not physical commissioning. Python proposes and
records; YASE validates returned actions and owns guarded movement.

## Included deployment tree

- `python_env/`: loose TMPython runtime modules, current cleanroom data,
  lighting contract, replay support, requirements, and an empty log skeleton.
- `SUB_cleanroom_vision_workflow/`: exactly six workflow XSEQs.
- `SUB_cleanroom_manual/`: exactly twelve manual XSEQs, including Load Run,
  Resume, Saved-Run Replay, and Move Both Balls To Safe Position.
- `reference_data/`: 55 reviewed schema-3 ROI defaults and 13 bundled reference
  images. Operational run folders and default-backup history are excluded.
- `data/`: the twelve canonical workflow images generated from reference data.
- `tools/`: package-local generator, role setter, offline demos, active-change
  validator, and V18 package validator.
- `machine_config/` and `provenance/`: configuration fragments and immutable
  evidence retained with the archive, not copied over live runtime data.
- `file_manifest_sha256.json`: the exact path and SHA-256 inventory for every
  other package file.

## Validate

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v18\tools\validate_migration_v18.py"
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v18_package.py -o addopts="" --basetemp .pytest_tmp_migration_v18
```

The validator checks exact inventory and hashes, package-local imports,
schema/data/ROI contracts, intended V18 behavior, safe-position relative moves,
recognizer inventory, XML/preflight contracts, tools, and isolated regeneration.

## Deploy

The machine process root is:

```text
D:\TestMasterData\Process\Python_Automation
```

Stop TestMaster/YASE and create a timestamped backup first. Replace the two
live `SUB_cleanroom_*` directories as complete directories; do not overlay them.
Copy the named files from `python_env/`, `reference_data/`, `data/`, `tools/`,
and `measurement_plan.json` to matching locations. Preserve the machine's
existing `python_env/.venv` and operational `python_env/log` evidence; copy only
the tracked log skeleton into a new/empty installation.

Do not deploy role-default backups, role-setter result JSON, old run folders,
prototype-development folders, pytest data, caches, or another migration.

## Machine-side gate

With TestMaster/YASE stopped and the deployment backed up:

```powershell
cd "D:\TestMasterData\Process\Python_Automation\python_env"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe patch_tmpython_stdout.py
.\.venv\Scripts\python.exe cleanroom_preflight_check.py --require-tmpython --require-yase-json-statements
```

Then open, save, close, and reopen every copied XSEQ. Confirm the installed
TMPython registration, JSON statement path, axis-wait sequence, controller
limits/interlocks, velocities, fiducials, Camera-Y autofocus direction, the
Ball 2 `+400 um` entry bias, camera midpoint movement, and the first supervised
route. V18 is repository-tested but not physically commissioned until that
evidence exists.
