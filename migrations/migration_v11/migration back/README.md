Snapshot taken 2026-07-31, during the first-ever live deployment of the
cleanroom migration (v11) to real hardware. Same purpose as
`Migration/migration_v9/migration back/` and
`Migration/migration_v10/migration back/`: a point-in-time backup of what's
worth investigating and learning from, not the source of truth. The live
copies remain in their normal locations (deployed under `python_env/`, and
kept in sync under `Migration/migration_v11/` itself) and keep changing
after this snapshot.

- `SESSION_2026-07-31_V11_FIXES.md` - the full write-up: six real bugs found
  and fixed while getting v11 running on real hardware for the first time
  (a nonexistent YASE statement, a JSON key prefix mismatch, a shared-variable
  overwrite bug, the camera never moving during the guarded workflow, a
  broken cross-migration import, and a ~25% Y-scale calibration error), plus
  two known-open issues deliberately left unsolved this session. Start here.
- `changed_python_files/` - copies of the three files with real logic
  changes this session: `cleanroom_workflow.py` (JSON key prefixing, the
  camera position data, the Y-scale self-calibration), `cleanroom_review_ui.py`
  (the broken import, the same Y-scale change in its preview indicators),
  and `tools/generate_cleanroom_yase.py` (the `RETURN` statement, the
  `s_MovesResponseJson` snapshot, the camera-move generation, the JSON-key
  prefix logic).
- `docs_snapshot/` - copy of `python_env/COMMON_MISTAKES.md` (now includes
  entries #20-#26 from today) and `python_env/MACHINE_CONFIGURATION.md` as
  of this date.
- `deployed_snapshot/` - every file actually needed to run these YASE
  sequences on the machine, as deployed at the end of this session:
  `SUB_cleanroom_vision_workflow/` (all 9 `.xseq` entry points) and
  `python_env/` (`cleanroom_workflow.py`, `cleanroom_review_ui.py`,
  `cleanroom_data.json`, `cleanroom_preflight_check.py`,
  `patch_tmpython_stdout.py`, `vision_recognition_lab.py` - the detection
  dependency `cleanroom_review_ui.py` imports, fixed this session - and
  `requirements.txt`). This is a snapshot, not the live copy: the real
  deployed tree is `python_env/` at the process root plus
  `Migration/migration_v11/SUB_cleanroom_vision_workflow/`, both of which
  keep changing after this backup was taken.

**Before continuing v11 work, read the "Open / not fixed" section of the
session write-up first** - retake currently re-moves the camera when it
shouldn't (a regression from this session's own camera-move fix), and there's
an unconfirmed operator report about the lights not behaving as expected
around camera settings.
