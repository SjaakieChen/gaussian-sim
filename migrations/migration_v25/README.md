# Migration V25 - emulator process programs

Snapshot taken directly from the installed Cleanroom Emulator on 2026-09-10.
The `Python_Automation` folder contains its Python handlers, YASE entry points,
registration/configuration JSON, retained executable XSEQ sources, and static
vision reference inputs. Includes Calibrate Plate, Vision Push Square, the four
authored programs, and the thirteen retained cleanroom entries.

This is a programs-only package. The emulator engine, browser UI, virtual
Python environment, machine state, databases, run history, camera captures,
and historical reference snapshots are excluded. It does not preserve saved
plate calibration: that belongs to the existing machine database.

## Using the snapshot

Run `python -B validate_package.py` to verify exact bytes and syntax.
For an emulator update, stop it normally and back up the existing process.
Copy the packaged Python files and static resources into
`machine/Process/Python_Automation`. Replace each packaged `SUB_*` directory
as a complete directory so obsolete YASE entries do not survive. Preserve the
existing `python_env/log` directory to retain machine memory and run evidence.
Restart with the installation's existing `START_EMULATOR.cmd`.

The payload has the process-relative layout used at
`D:\TestMasterData\Process\Python_Automation`, but this package is a snapshot of
emulator programs, including demos. The checks recorded in VALIDATION_RESULTS.md
are offline checks and do not establish physical-machine readiness.

`source_manifest.json` records the exact installed source bytes;
`file_manifest_sha256.json` seals the complete package except itself.
