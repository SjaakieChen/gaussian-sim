# Migration V17 - Complaint-Fixed Schema-3 Cleanroom Package

Migration V17 is the complete, self-contained deployment package built from
the complaint-fixed `cleanroom code/` working tree on 2026-08-12. It does not
import code or assets from another migration at runtime or during generation.
The only historical material retained is immutable provenance for the four
operator-trusted entry poses, two reviewed source images, and the deployed
TestMaster/YASE statement signatures.

V17 accepts schema 3 only. It deliberately contains no schema-2 converter and
does not inherit edited workflow logic from an older migration.

Repository validation is not physical commissioning. Python proposes and
records; YASE validates the returned action and owns guarded movement.

## Included deployment tree

- `python_env/`: all loose TMPython runtime modules, requirements, generated
  cleanroom data, and an empty portable log skeleton.
- `SUB_cleanroom_vision_workflow/`: exactly six workflow XSEQs.
- `SUB_cleanroom_manual/`: exactly ten manual XSEQs, including autofocus,
  manual save, Load Run, and Resume.
- `reference_data/` and `data/`: all role-default and image assets required by
  the runtime, generator, role setter, and offline UI demo.
- `tools/`: package-local generator, role setter, offline demo, and V17
  validator.
- `machine_config/`: the required TMPython and Sequencer configuration
  fragments.
- `provenance/`: immutable trusted-pose, image, and statement evidence.
- `CLEANROOM_WORKFLOW.md`, `CLEANROOM_MOVEMENT_LOGIC.md`, and
  `V17_COMPLAINT_FIXES.md`: the operator and implementation contracts.
- `file_manifest_sha256.json`: exact path and SHA-256 inventory for every
  other package file.

## Complaint-fixed behavior

The detailed mapping is in `V17_COMPLAINT_FIXES.md`. The deployment includes:

- `1.0` and `5.0` finish 5000 um above their saved calibration Y;
- schema 3 throughout manual and workflow payloads;
- retakes preserve explicitly confirmed roles;
- movement previews appear only when the next action moves a tower or camera,
  while zoom-only next steps are stated in the UI;
- coarse and measurement previews show their physical scaling;
- autofocus uses a drawn rectangular scoring box, automatically refines a
  unique peak down to 50 um spacing, and asks only on multiple peaks;
- accepting a detection advances to the next required role;
- coarse placement aligns each ball center to the top-view laser rectangle
  bottom line and does not use a chip-edge role;
- final inspection uses Camera X/Y/Z
  `-37467.750/-44196.750/-97566.750 um` and Zoom `1000.000 um`;
- manual save supports schema 3, final position `9.0`, and custom names.

No new motion-distance or maximum-step guard was added by the complaint pass.

## Validate

From the repository root:

```powershell
.\.venv\Scripts\python.exe -B "migrations\migration_v17\tools\validate_migration_v17.py"
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v17_package.py -o addopts=""
```

The validator checks exact inventory and hashes, schema and complaint
contracts, provenance hashes, deployed statement signatures, module/class
paths, XML and preflight behavior, package-local imports, demo/role-setter
startup, and isolated regeneration.

## Deploy

The machine process root is:

```text
D:\TestMasterData\Process\Python_Automation
```

Back up the installed process. Replace both `SUB_cleanroom_*` directories
exactly; do not overlay them. Copy `python_env/`, `reference_data/`, `data/`,
`tools/`, and `measurement_plan.json` to matching locations. Keep the package
documentation, manifests, `machine_config/`, and `provenance/` with the
migration archive.

Do not deploy `.venv`, `__pycache__`, pytest data, generated demo-result JSON,
operational run evidence, or another migration folder.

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
limits and interlocks, velocities, fiducials, signs, autofocus Camera-Y
direction, and the first supervised route. V17 remains repository-tested but
not physically commissioned until that evidence exists.
