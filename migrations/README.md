# Migrations

Machine-facing migration bundles live here by version:

```text
migration_v1\
migration_v2\
migration_v3\
migration_v4\
migration_v5\
migration_v6\
migration_v8\
migration_v9\
migration_v10\
migration_v11\
migration_v12\
migration_v13\
migration_v14\
migration_v15\
```

Each version keeps its YASE files, Python helpers, dev-side files, and
`Migration back` machine snapshots inside that version folder. Check each
version's own `README.md` for its current review/verification status - a
higher version number does not by itself mean more thoroughly verified.

`migration_v15` is the newest package. It is the audited, self-contained
deployment-staging snapshot of the current cleanroom workflow. It trusts only
the V13 August 4 manual-save metadata for legacy 1.1, 2.1, 3.1, and 4.1, mapped
to active 1.1, 2.1, 5.1, and 6.1; it does not use edited V13 workflow code as a
correctness baseline. Its own `README.md`, `package_manifest.json`, and
validator describe the exact movement contracts, autofocus ring-width and
seven-position search, independent deployed-statement checks, exclusions, and
remaining machine-commissioning gates.

`migration_v14` is the preceding machine-reference snapshot. It partly worked
on the machine and is useful as configuration/behavior evidence, but it is not
kept synchronized with V15 and is not treated as a correctness baseline.

`migration_v13` is an earlier staging snapshot of the current
`cleanroom code\` tree (same `python_env`/`SUB_cleanroom_vision_workflow`
layout as `migration_v12`) and does not import V12 or any earlier migration.
Relative to V12, `tools/cleanroom_role_setter.py` is now a run-aware tool: it
opens a run chooser discovered from evidence `manifest.json` files, offers a
capture dropdown in one review-UI window, saves each capture's ROIs
immediately with source-run/capture/revision/hash provenance, and prompts
before discarding unsaved edits. `cleanroom_workflow.new_run_id()` also
shortens its random suffix (32 hex chars -> 8) to keep evidence paths further
under the Windows/OneDrive path-length ceiling. See
`migration_v13\package_manifest.json`'s `changes_since_v12` and `known_gaps`
for the full list, including that `opencv-python-headless`/`scikit-image`
are not yet confirmed installed on the machine venv and that no physical-
hardware run has been recorded against V13 yet (no `migration back\` folder).

`migration_v11` was built from a fresh `cleanroom code\` reimplementation and
carries a corrected ball-to-laser reference-point fix over `migration_v10`
(see the repository-root `COMMON_MISTAKES.md` items 21-22).
`migration_v11\MOTION_SAFETY_AUDIT.md` documents what has and has not been
confirmed on real hardware; `migration_v9` and `migration_v10` are not a
trusted correctness reference (see `migration_v11\MOTION_SAFETY_AUDIT.md`'s
Evidence Read section).

For current machine configuration and recurring YASE/TMPython mistakes, use
the repository-root `MACHINE_CONFIGURATION.md` and `COMMON_MISTAKES.md` rather
than migration-local copies.
