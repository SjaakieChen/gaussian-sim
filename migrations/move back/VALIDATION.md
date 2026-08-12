# Move-back snapshot validation

Validation date: 2026-08-12 (Europe/Paris local time)

Validation targets the staged root snapshot and saved-run archive. It confirms
byte-copy integrity, parseability, expected inventory, and the root software
contracts. It does not physically commission movement and did not issue any
machine command.

## Inventory

- 10 manual XSEQ entry points and 6 workflow XSEQ entry points.
- 16 selected root-level runtime files (14 Python modules plus the data and
  requirements files), the 2 required manual-save log-layout files, 13 tool
  files, 12 standard images, 14 reference-data files, 2 PanelSettings files,
  and `measurement_plan.json`.
- 12 saved-run evidence directories containing 324 files.
- 420 total saved-run/current-state files after adding operational JSON,
  autofocus state/result, manual-save image-layout scaffolding, and the
  quarantined schema-2 memory archive.
- 7 source Markdown files collected under `md_files/`; the V16 complaints file
  is also duplicated at package root for visibility.
- 509 entries in `SOURCE_COPY_MANIFEST.csv`; all 509 staged files matched their
  live sources by byte length and SHA-256 when the package was sealed.

## Checks passed

- Staged and live cleanroom preflight passed all workflow/manual XSEQ,
  canonical-data, TMPython import/stdout-safety, and JSON-statement registration
  checks. Registration was checked against the active machine file
  `D:/TestMasterData/config/Sequencer.ini`; the small root-local `Sequencer.ini`
  retained under `machine_context` is context, not a replacement for that
  active configuration.
- Staged geometry, autofocus, and detection regressions passed.
- The staged autofocus unit suite passed all 5 tests.
- Every archived Python, JSON, and XSEQ file parsed successfully.
- The deployed TMPython installation passed `patch_tmpython_stdout.py --check`.
- No `.venv`, `.lock`, `__pycache__`, `.pyc`, TMPython text log, historical
  Migration subtree, or `cleanroom_autofocus_evidence` image corpus was copied.
- The final `SHA256SUMS.csv` was generated over every package file except
  itself and then re-verified.

## Known defect intentionally preserved

Manual Save Position remains blocked: its YASE request uses schema version 3
while `cleanroom_manual_save.py` requires schema version 2. The confirmed
failure and required migration are recorded as complaint 30. This move-back is
a faithful point-in-time snapshot, not a fix for that defect.
