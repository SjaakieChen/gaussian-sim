# Test suites

`pytest.ini` is the source of truth for repository test selection. Plain
`pytest` runs the current root implementation and excludes retained migration,
integration, manual, and machine tests.

## Everyday default

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp\current
```

Run one current domain while developing:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "core and not manual and not machine" --basetemp .pytest-tmp\core
.\.venv\Scripts\python.exe -m pytest -q -m "alignment and not integration and not manual and not machine" --basetemp .pytest-tmp\alignment
.\.venv\Scripts\python.exe -m pytest -q -m "cleanroom and not manual and not machine" --basetemp .pytest-tmp\cleanroom
.\.venv\Scripts\python.exe -m pytest -q -m "vision and not manual and not machine" --basetemp .pytest-tmp\vision
```

`tests/test_yase_integration.py` is optional and skips collection when
`yase_sim` is unavailable. Run it separately with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "integration and not manual and not machine" --basetemp .pytest-tmp\integration
```

## Retained migration packages

Only V15, V16, and V17 are retained. V15 and V16 are frozen deployment
snapshots. V17 is the current complaint-fixed package. Each package has a
self-contained validator:

```powershell
.\.venv\Scripts\python.exe -B migrations\migration_v15\tools\validate_migration_v15.py
.\.venv\Scripts\python.exe -B migrations\migration_v16\tools\validate_migration_v16.py
.\.venv\Scripts\python.exe -B migrations\migration_v17\tools\validate_migration_v17.py
```

Their pytest wrappers are excluded from the everyday suite and can be run
explicitly:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v15_package.py -m "migration_v15 and not manual and not machine" --basetemp .pytest-tmp\migration-v15
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v16_package.py -m "migration_v16 and not manual and not machine" --basetemp .pytest-tmp\migration-v16
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v17_package.py -m "migration_v17 and not manual and not machine" --basetemp .pytest-tmp\migration-v17
```

All `tests/test_migration_vN_*.py` files are marked automatically as
`migration`, `migration_vN`, and one migration-purpose category. Historical
V1-V14 bundles and their bundle-specific regression tests were removed from
the working tree; Git history remains the archive.

## Full local audit

Run every automated local test only for a deliberate repository-wide audit.
Manual and machine tests remain excluded:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "not manual and not machine" --basetemp .pytest-tmp\all
```

Do not run demos or leave review windows open as part of an automated test. An
interactive test must be marked `manual`; a test requiring the real
TestMaster/YASE/TMPython installation or hardware must be marked `machine`.

## What local tests prove

- Python tests prove only the calculation, persistence, UI-helper, and static
  XML contracts they exercise in this checkout.
- Package validators prove file layout, hashes, imports, and their documented
  static/preflight contracts.
- Neither proves copied YASE editor state, TMPython registration, interlocks,
  collision clearance, or physical motion.

Use `MACHINE_CONFIGURATION.md` and the retained package README/preflight before
a machine checkout. Never describe a green local suite as physical
commissioning.

## Adding tests

- Put current behavior in `tests/test_*.py`. Unknown non-migration files remain
  in the `current` default suite automatically.
- Name a retained package regression `test_migration_vN_*.py`, register its
  `migration_vN` marker in `pytest.ini`, and add a category suffix in
  `conftest.py` when needed.
- Add a domain mapping in `conftest.py` when a current test file should be
  selectable through `core`, `alignment`, `cleanroom`, `vision`, or
  `integration`.
- Use `@pytest.mark.manual` or `@pytest.mark.machine` at the smallest applicable
  scope.
