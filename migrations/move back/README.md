# Move-back package - root snapshot - 2026-08-12

This is a point-in-time recovery snapshot of the root cleanroom deployment and
saved run evidence present on 2026-08-12 at approximately 17:58 CEST. It is a
recovery/evidence package, not a physically commissioned release.

## Safety and compatibility

Read `MIGRATION_V16_COMPLAINTS_2026-08-12.md` before restoring or running this
snapshot. The complaint file distinguishes deployed fixes from open work.

Important current limitations include:

- Manual Save Position is broken because YASE sends schema version 3 while
  `cleanroom_manual_save.py` still requires schema version 2 (complaint 30).
- Manual moves to positions `1.0` and `5.0` remain uncommissioned complaints.
- Several autofocus, preview, ROI, camera-framing, and UI improvements remain
  open.
- Existing saved runs are diagnostic evidence. The current top-view-only X/Z
  and final-X conventions intentionally reject runs created under older
  coordinate conventions. Do not load archived state to bypass a fresh-run
  requirement.

No hardware movement was performed while preparing or validating this package.

## Contents

- `deployed_snapshot/` contains the exact root cleanroom Python runtime,
  generator/tools, generated data contract, reference/standard images, all 16
  deployed cleanroom XSEQ entry points, and PanelSettings files.
- `machine_context/` contains the current manual-position VI and local process
  configuration/prototype files. These are context; do not overwrite shared
  machine configuration blindly.
- `machine_dependencies/System/` contains the called axis-wait-list sequence.
- `saved_runs_2026-08-12/cleanroom_run_evidence/` contains all 12 saved run
  evidence directories present in root, including today's completed runs.
- `saved_runs_2026-08-12/operational_json/` contains the current memory and all
  root `cleanroom_*.json` operational/result files, including the confirmed
  manual-save schema failure.
- `saved_runs_2026-08-12/manual_saved_position_images/` and
  `legacy_schema2_archive/` preserve those root archives.
- `saved_runs_2026-08-12/autofocus_state/` preserves the latest autofocus
  state/result JSON without copying the multi-gigabyte image corpus.
- `md_files/` contains the root complaint files and Python cleanroom Markdown
  documentation. The V16 complaint file is also duplicated at package root for
  visibility.
- `SOURCE_COPY_MANIFEST.csv` maps every byte-copied package file to its source.
- `SHA256SUMS.csv` hashes the final package except itself.
- `PYTHON_RUNTIME.txt` records the active interpreter and installed packages.
- `VALIDATION.md` records the checks run against this staged package.

## Restore guidance

1. Stop TestMaster/YASE and preserve the deployment being replaced.
2. Replace the live `SUB_cleanroom_manual` and
   `SUB_cleanroom_vision_workflow` directories with the matching snapshot
   directories; do not overlay them onto stale callable XSEQ files.
3. Restore the files under `deployed_snapshot/python_env`, `tools`, `data`,
   `reference_data`, and `PanelSettings` to the same relative root paths.
4. Restore `deployed_snapshot/measurement_plan.json` at process root.
5. Restore `machine_context` or `machine_dependencies` only when those shared
   components are intentionally in scope.
6. Recreate the path-bound virtual environment described in
   `PYTHON_RUNTIME.txt`, install the archived requirements plus
   `testmaster-pyexec`, and verify the TMPython stdout patch.
7. Open/save/reopen XSEQ files in YASE as required, then rerun root preflight
   before supervised commissioning.

Do not copy `saved_runs_2026-08-12` into active runtime memory during an
ordinary restore. It is preserved evidence, not a compatibility converter.

## Deliberate exclusions

The path-bound `.venv`, `.lock` files, `__pycache__`, `.pyc`, TMPython text
logs, caches, historical Migration trees, and the approximately 6.2 GiB
`cleanroom_autofocus_evidence` image corpus are excluded. Autofocus state/result
JSON and all cleanroom run-evidence images are retained.
