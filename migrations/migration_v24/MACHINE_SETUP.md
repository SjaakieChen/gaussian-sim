# V24 installation

The deployment source is `cleanroom kernel/`. The emulator is not packaged.
The machine paths and interpreter name remain as recorded
in the copied [MACHINE_CONFIGURATION.md](MACHINE_CONFIGURATION.md); its older
layout descriptions are historical. This file describes the V24 layout.

1. Validate the package. Stop the sequence and close TestMaster/YASE and its
   TMPython worker before replacing code or resetting SQL state.
2. Keep a rollback copy of the deployed code. Replace the two directories
   `SUB_cleanroom_manual` and `SUB_cleanroom_vision_workflow` exactly with V24's
   versions. Do not overlay older XSEQ entries.
3. Copy the root files from `python_env`, the complete `programs` directory,
   `measurement_plan.json`, `data`, and the required reference data to matching
   paths under `D:\TestMasterData\Process\Python_Automation`. Keep `programs`
   beside `python_env`. The `diagnostics` folder contains the standalone YASE
   axis test and its operator instructions. Development tests, historical
   fixtures, compiler inputs, tools and emulator are not shipped. The package
   root contains installation instructions and integrity checks; do not copy
   that root into the machine process.
4. Retain the machine's manual-save images and run evidence as data. Do not
   replace the entire `python_env/log` directory with the package skeleton.
   Ensure that this directory exists and is writable. No SQL file or run-state
   file is supplied by V24.
5. Reuse or recreate the machine-local Python 3.10 environment and install the
   application requirements plus the compatible `testmaster-pyexec` package.
   Reconcile the supplied `machine_config` notes into the existing global
   configuration; do not replace global INI files wholesale. The interpreter
   stays `Python_310_PYTHON_AUTOMATION_INTERPRETER`, with variable `ParamIn` and
   `ParamOut` and module `standard_cleanroom_host`.
6. Apply `python_env/patch_tmpython_stdout.py` to the installed TMPython package
   as documented, then restart TestMaster. The global JSON statement path and
   installed `SUB_SYS_AxisWaitFinishList` remain required machine dependencies.
7. Save/reopen the YASE files and verify their actual statement fields. Start
   with the standalone axis diagnostic in its default read-only mode and verify
   CAM_12 capture. The new yaw/pitch/roll axes, native units, controller limits,
   signs, velocities, waits, and interlocks need supervised machine verification.

## Fresh SQL state

A new installation starts with a newly created database. SQL preservation is
optional when intentionally abandoning old sessions; it is not a requirement
for a fresh V24 run. The SQL store is **not just an image cache**: it owns pending
commands, receipts, revision history and shared state/projections used across
entries. Deleting it loses resume/recovery information and SQL-only state. Do
not try to continue an old pending command after resetting it.

For an existing installation, finish or deliberately abandon the old session
and stop TestMaster and every TMPython worker first. Locate the configured
database (normally `python_env/log/standard_cleanroom_state.sqlite3`) and remove that
database together with any matching `-wal` and `-shm` sidecars. Never remove
these while a worker has the database open. Start a **new** named run afterward;
re-establish any calibration or shared state that existed only in SQL. Do not
assume JSON projections fully restore a deleted SQL journal. Manual-save
archives and completed file-based run evidence are separate and can stay.

This package does not automatically delete machine SQL or evidence and does not
add periodic cleanup. Run folders, manual archives, SQLite history, and vendor
logs can still accumulate. V24 caps its debug logs per location and limits
autofocus/optimizer/evaluation camera snapshots, but those are not a total disk
quota. Verify the TMPython log redirection in the installed worker.
