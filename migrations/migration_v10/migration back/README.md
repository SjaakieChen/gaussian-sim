Snapshot taken 2026-07-30, during live v10 commissioning/testing on the
real machine. Same purpose as `Migration/migration_v9/migration back/`: a
point-in-time backup of what's worth investigating and learning from, not
the source of truth. The live copies remain in their normal locations
(deployed under `python_env/`) and keep changing after this snapshot.

- `SESSION_2026-07-30_V10_FIXES.md` - the full write-up: everything fixed,
  confirmed-already-correct, and still open from this session, with the
  reasoning and verification behind each one. Start here.
- `changed_python_files/` - copies of the two Python files with real logic
  changes this session: `v10_offset_workflow.py` (the double-counting
  bugs, mirror ROI removal, clearance-raise-before-lateral, max_step_um
  removal, disabled detector-wall check) and `tools/vision_role_setter.py`
  (the broken import, the pre-confirmed-roles bug).
- `docs_snapshot/` - copy of `python_env/COMMON_MISTAKES.md` (now includes
  entry #19 on today's time/distance-abort regression) and
  `python_env/MACHINE_CONFIGURATION.md` as of this date.
- `calibration_positions/` - the corrected 1.1/2.1/3.1/4.1 tower coordinates
  (see its own README for the old-vs-new table) and the
  `saved_position_references.json` delta file that actually drives the
  1.1->2.1.1/3.1->4.1.1 entry move.

Not included here (see SESSION_2026-07-30_V10_FIXES.md for why): the dozens
of `.xseq` files that had the time/distance-abort checks stripped out - the
change is mechanical and fully described in the session write-up rather than
worth snapshotting file-by-file.
