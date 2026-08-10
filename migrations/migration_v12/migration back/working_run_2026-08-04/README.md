# V12 working-run rollback snapshot — 2026-08-04

This is a point-in-time copy of the files and evidence used for the completed
cleanroom run on 2026-08-04. The complete working run is:

- run ID: `20260804T091750Z_a044597ce26e4bc0af0a41a7f2a164b4`
- started: `2026-08-04T09:17:50Z`
- final placement recorded: `2026-08-04T09:38:00Z`
- completed: `2026-08-04T09:38:00Z`
- accepted captures: all 12 workflow captures at revision 1

## Contents

- `deployed_snapshot/SUB_cleanroom_vision_workflow/` contains the exact 11
  `.xseq` files saved in the live process folder when this snapshot was made.
- `deployed_snapshot/System/` contains the called
  `SUB_SYS_AxisWaitFinishList.xseq` system dependency.
- `deployed_snapshot/python_env/` contains the complete live Python source,
  cleanroom data, geometry package, helper scripts, and documentation. Runtime
  logs, caches, and the path-bound virtual environment are stored or described
  separately.
- `deployed_snapshot/python_runtime_vendor/` preserves the installed
  TestMaster `tmpython` source package that is not listed in the ordinary
  project requirements.
- `deployed_snapshot/tools/` contains the YASE generator, role setter, demo,
  and V12 validator used with this code.
- `deployed_snapshot/data/` and `deployed_snapshot/reference_data/` contain
  every standard and reference image/data file in the live project.
- `deployed_snapshot/process_root_files/`, `PanelSettings/`, `config/`, and
  `migration_v12_docs/` preserve the current process configuration and V12
  documentation. `config/TMPython.ini` is the live TMPython configuration.
- `run_archives_2026-08-04/cleanroom_run_evidence/` contains both evidence
  archives created today: the earlier partial run and the complete working run.
- `run_archives_2026-08-04/operational_json/` contains the current cleanroom
  inputs, results, run memory, calibration, camera-centering, final-placement,
  completion, and manual-save JSON files.
- `run_archives_2026-08-04/manual_saved_position_images/` preserves the
  original `1.0` manual-save folder without modification.
- `final_position_image/final_placement_image_1.0_2026-08-04.bmp` is the
  requested renamed copy of that post-run image. Its matching renamed metadata
  file preserves the exact live coordinates, lighting, exposure, original
  label, timestamp, and image SHA-256.
- `PYTHON_RUNTIME.txt` records the exact interpreter and installed package
  versions. `VALIDATION.md` records the snapshot verification, and
  `SHA256SUMS.csv` covers every archived file except itself.

## Restore guidance

Close YASE before restoring files. Preserve the current deployment separately,
then copy the required directories from `deployed_snapshot/` back to the same
relative locations under `D:/TestMasterData/Process/Python_Automation`.
Restore `System/SUB_SYS_AxisWaitFinishList.xseq` and `config/TMPython.ini` only
if those shared machine files also need to be rolled back.

The `.venv` directory is deliberately not copied: it is path-bound, ignored by
the repository, and is not a reliable deployment artifact. Recreate it with
Python 3.10.4 and the exact package versions in `PYTHON_RUNTIME.txt`; retain or
install the archived `tmpython` package required by TestMaster. YASE `.lock`
files, Python bytecode/cache folders, and transient TMPython `.log` files are
also excluded because they are not executable source or run evidence.

Do not copy `run_archives_2026-08-04/` into operational memory as part of a
normal rollback. Those files are immutable diagnostic evidence.
