Snapshot taken 2026-07-30, during initial v9 commissioning/testing.

- `v9_saved_position_images/` - copy of `python_env/log/v9_saved_position_images/`
  as of this date (operator-archived position/image copies from
  `SUB_V9EntrySavePosition_ReadOnly.xseq`).
- `changed_python_files/` - copies of the Python files edited this session:
  `v9_offset_workflow.py`, `tools/vision_role_setter.py`,
  `tools/generate_v9_yase.py`, and `migration_v6/tools/generate_v6_yase.py`
  (the `InRange` parameter-name fix touched the v6 generator too). The live
  copies remain in their normal locations (`Migration/migration_v9/...`,
  `Migration/migration_v6/...`, and deployed under `python_env/`) - these are
  a point-in-time backup, not the source of truth.
- `docs_snapshot/` - copy of `python_env/COMMON_MISTAKES.md` and
  `python_env/MACHINE_CONFIGURATION.md` as of this date. The live docs in
  `python_env/` keep being updated; these are frozen at the time of this
  snapshot.
