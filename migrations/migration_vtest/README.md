# Migration vtest

Historical cleanroom kernel snapshot from the saved checkpoint before the Python refactor.

- Commit: `245293070368dec8f373e30c1500ade1835949e0`
- Tag: `checkpoint/pre-python-refactor-20260910T190943`
- Saved: September 10, 2026, 21:12:33 +02:00
- Commit subject: Checkpoint active cleanroom and emulator source before Python refactor

`cleanroom kernel/` contains the complete committed kernel tree, with original relative paths and unchanged bytes: YASE wrappers, retained XSEQ workflow sources, Python adapter/runtime, configuration, reference data, tools, tests and documentation. The root machine configuration and common mistakes documents are from the same commit. `SOURCE_MANIFEST.json` records every payload file's Git blob and SHA-256 hash.

This is a source migration snapshot. It does not contain an installed Python environment, machine-global configuration, the standalone emulator, or untracked runtime data. Tracked data in the selected tree is preserved exactly. Deployment context is in `cleanroom kernel/README.md`; the outer folder name is not a machine process path. Keep this historical runtime and its wrappers together.

Validation: all payload bytes match the recorded commit; Python, XSEQ XML and JSON files parse successfully. No machine execution or functional workflow test was performed. The active source checkout was not restored or changed by this export.
