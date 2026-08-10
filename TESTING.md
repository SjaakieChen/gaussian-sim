# Test Suites

`pytest.ini` is the single source of truth for repository test selection.
Plain `pytest` deliberately runs the current root implementation, not every
historical migration regression.

## Everyday default

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp\current
```

The default includes current optics, alignment, cleanroom, and vision tests.
It excludes tests marked `migration`, `integration`, `manual`, or `machine`.
At the time this split was introduced, the default selected 257 of the 713
tests that collected on this workstation and excluded all 456 migration
regressions. It completed as 255 passed, 3 skipped, and 456 deselected in
about 53 seconds.

Run one current domain while developing:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "core and not manual and not machine" --basetemp .pytest-tmp\core
.\.venv\Scripts\python.exe -m pytest -q -m "alignment and not integration and not manual and not machine" --basetemp .pytest-tmp\alignment
.\.venv\Scripts\python.exe -m pytest -q -m "cleanroom and not manual and not machine" --basetemp .pytest-tmp\cleanroom
.\.venv\Scripts\python.exe -m pytest -q -m "vision and not manual and not machine" --basetemp .pytest-tmp\vision
```

`tests/test_yase_integration.py` is optional and currently calls
`pytest.importorskip("yase_sim")` during collection. When `yase_sim` is not
installed, that file produces no selectable test items. When it is installed,
run its separate slice with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "integration and not manual and not machine" --basetemp .pytest-tmp\integration
```

Explicit file or node selection remains the best loop for a small change. If
the selected file is a migration test, include its migration marker because
the default marker expression intentionally excludes it:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_cleanroom_workflow.py
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v10_transition_math.py -m "migration_v10 and not manual and not machine"
```

## Migration regressions

Migration tests are not current-behaviour tests. They preserve the contract of
the particular versioned bundle named in the test filename. Run them when that
bundle, its generator, its copied runtime, or its documentation changes:

```powershell
# Every migration regression
.\.venv\Scripts\python.exe -m pytest -q -m "migration and not manual and not machine" --basetemp .pytest-tmp\migrations

# One version only
.\.venv\Scripts\python.exe -m pytest -q -m "migration_v6 and not manual and not machine" --basetemp .pytest-tmp\migration-v6
.\.venv\Scripts\python.exe -m pytest -q -m "migration_v9 and not manual and not machine" --basetemp .pytest-tmp\migration-v9
.\.venv\Scripts\python.exe -m pytest -q -m "migration_v10 and not manual and not machine" --basetemp .pytest-tmp\migration-v10
```

All `tests/test_migration_vN_*.py` files are marked automatically as both
`migration` and `migration_vN`. They also receive exactly one purpose marker:

| Purpose | Marker | Current count | Use it for |
| --- | --- | ---: | --- |
| Runtime | `migration_runtime` | 11 | Runtime dispatch and copy/preflight checks |
| Motion | `migration_motion` | 155 | Positioning, transition math, and guarded-motion structure |
| Vision | `migration_vision` | 210 | Recognition, geometry, review UI, and role selection |
| Workflow | `migration_workflow` | 80 | Workflow simulation and generated YASE contracts |
| Other | `migration_other` | 0 | New migration files not yet assigned above |

These categories partition the current 456 migration tests, so a version and
purpose can be combined without running that version's entire suite:

```powershell
# V10 transition and motion contracts only
.\.venv\Scripts\python.exe -m pytest -q -m "migration_v10 and migration_motion and not manual and not machine" --basetemp .pytest-tmp\migration-v10-motion

# Review and recognition tests across every migration
.\.venv\Scripts\python.exe -m pytest -q -m "migration_vision and not manual and not machine" --basetemp .pytest-tmp\migration-vision
```

### Keep/drop decision by migration

| Version | Tests | Decision | Reason |
| --- | ---: | --- | --- |
| V1 | 5 | Keep, explicit only | Protects its fixed-Z solver and read-only/guarded XSEQ handoff. |
| V2 | 6 | Keep, explicit only | Protects staged placement, no-go-zone behavior, and guarded apply structure. |
| V3 | 17 | Keep, explicit only | Covers both default positioning and its separately copied vision runtime. |
| V4 | 9 | Keep, explicit only | Checks the V4 copied runtime and generated default-positioning artifacts. |
| V5 | 53 | Keep, explicit only | Only suite covering V5 geometry, sequence memory, bias planning, and macro workflow. |
| V6 | 83 | Keep, explicit only | Only suite covering the V6 runtime check, simulator, and generated YASE workflow. |
| V8 | 0 | Nothing to drop | No `test_migration_v8_*.py` file exists. |
| V9 | 138 | Keep, explicit only | Not a current correctness reference, but preserves V9-specific transition, UI, runtime, and copied-asset contracts. |
| V10 | 145 | Keep, explicit only | Preserves the immediate predecessor bundle and V10-only saved-entry/transition assertions. |
| V11 | 0 independent | Gap documented below | Active cleanroom tests exercise the development source, not an independent V11 copy. |

No historical regression file was deleted. A hash and source-target audit found
no exact duplicate migration test files. The similar V9/V10 files import
different frozen source trees, and their transition/UI suites contain
version-only assertions. Deleting either version would remove evidence about
that bundle; excluding both from the everyday suite removes their recurring
cost without pretending they are interchangeable. Passing historical tests
still does not establish that an old migration is correct for the current
machine.

Migration V11 currently has no independent `test_migration_v11_*.py` suite.
`tests/test_cleanroom_workflow.py` imports the active `cleanroom code/python_env`
development copy. A V11 release therefore also requires regeneration and the
V11 preflight documented in `migrations/migration_v11/README.md`; the current
root tests alone do not prove that a V11 deployment copy is synchronized.

## Full audit

Run every automated test only for a deliberate repository-wide audit. Manual
and machine tests remain excluded:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "not manual and not machine" --basetemp .pytest-tmp\all
```

Allow at least five minutes. Earlier full runs in this checkout have exceeded
two minutes, especially when migration image/UI regressions are included.
Do not run demos or leave review windows open as part of an automated test.
An interactive test must be marked `manual`; a test requiring the real
TestMaster/YASE/TMPython installation or hardware must be marked `machine`.

## What local tests prove

- Python tests prove the exercised calculation, memory, UI-helper, and static
  XML contracts in this checkout.
- Generated-XSEQ preflight proves parsing and structural invariants only.
- Neither proves copied YASE editor state, TMPython registration, interlocks,
  collision clearance, or physical motion.

Use `MACHINE_CONFIGURATION.md` and the relevant migration preflight before a
machine checkout. Never describe a local green suite as physical commissioning.

## Adding tests

- Put current root behaviour in an existing current test file or add a new
  `tests/test_*.py` file. Unknown non-migration files remain in the `current`
  default suite automatically.
- Name versioned regression files `test_migration_vN_*.py`; collection assigns
  the two migration markers automatically. Register a new `migration_vN`
  marker in `pytest.ini` when introducing a version not already listed there.
  Add its filename suffix to `MIGRATION_CATEGORY_SUFFIXES` in `conftest.py`;
  until then it is visibly classified as `migration_other`.
- Add a domain mapping in root `conftest.py` when a new current file should be
  selectable through `core`, `alignment`, `cleanroom`, `vision`, or
  `integration`.
- Use `@pytest.mark.manual` or `@pytest.mark.machine` at the smallest applicable
  scope. Do not hide an ordinary slow deterministic test behind those markers.
