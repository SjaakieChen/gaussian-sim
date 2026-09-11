# Move-back deployment — 2026-09-08

Source: `migrations/move_back_current_20260908/cleanroom_kernel`.
Destination: `cleanroom kernel` in this repository.
Rollback backup: `migrations/mb_backup_20260908_182712`.

## Applied

All 84 runtime payload files were deployed; 23 differed and 61 already matched.
The workflow, manual and programs directories were replaced exactly. Every
explicit retired path is absent. Previous affected files were copied and
SHA-256 verified before overwriting; complete previous callable directories
are also retained under `replaced_directories` in the backup. No permanent
deletion was used. Logs, databases, virtual environments and unrelated files
were preserved. Package docs remain source-machine context in the original
bundle; repository machine configuration was not overwritten by that context.

The supplied behavior includes Combined-owned run start and final placement,
editable laser overhead/focal length, Retake/Autofocus review controls, revised
feature labels/overlays, recommended adaptive compass and exposure-floor
stop-to-best behavior.

## Verification

- Original package: 95 sealed files passed inventory, byte count and SHA-256 checks.
- Payload: 27 Python files compiled in memory, 23 JSON and 15 XSEQ files parsed.
- Installed payload: all 84 SHA-256 values match, including after focused tests.
- Exact replacement inventories match; all retirement paths are absent.
- Focused callback-thread and run-storage tests: 15 passed, 1 failed.
- Failed test: `test_repeated_invocations_and_other_runs_cannot_overwrite_each_other`.
  It expected 3 unique runtime projection targets but received 2. This is an
  unresolved validation finding in the supplied runtime; no corrective changes
  were made as part of this exact deployment.
- Broad preflight reproduces the package's recorded failures in the five
  sequences below. It also warns that local TMPython and machine Sequencer.ini
  validation are unavailable. File integrity is verified; behavioral checks
  are not all passing.

- `SUB_CleanroomCameraOnly_To_2.1.xseq`
- `SUB_CleanroomCombinedWorkflow_Guarded.xseq`
- `SUB_CleanroomMoveToPosition_1.0.xseq`
- `SUB_CleanroomMoveToPosition_5.0.xseq`
- `SUB_CleanroomOpticalAlignment_Guarded.xseq`

Full outputs: `installed_preflight.txt` and `focused_tests.txt` in the backup.
The source package's `VALIDATION.md` is retained there as `PACKAGE_VALIDATION.md`.

No TestMaster sequence or hardware command was executed.

## Recovery

`before_manifest.json` records affected paths and their previous existence and
hashes. `before/` holds verified old files. Restore the three callable trees
from `replaced_directories/` as complete directories and restore other affected
files from `before/`; remove deployment-added paths marked `existed: false` only
when intentionally rolling back. Preserve runtime state during recovery.
