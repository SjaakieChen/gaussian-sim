# Test suites

`pytest.ini` is the source of truth for repository test selection. Plain
`pytest` runs the current cleanroom machine-path tests and excludes deferred,
retained migration, integration, manual, and machine tests. See
`TESTS_TO_DECOMMISSION.md` for the parked-file list.

## Everyday default

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest\tmp\current
```

That is the same set as:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "cleanroom and not manual and not machine" --basetemp .pytest\tmp\cleanroom
```

`.\RUN_TESTS_PARALLEL.ps1` currently runs that cleanroom shard. Use
`-ListOnly` to inspect the command, `-IncludeDeferred` to restore the parked
core/alignment/vision/autofocus shards, or `-IncludeIntegration` to add the
optional integration shard.

Run a parked domain only when you are editing that area. Clear default
`addopts` so ignored deferred files are collected again:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "core and not manual and not machine" --basetemp .pytest\tmp\core
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "alignment and not integration and not manual and not machine" --basetemp .pytest\tmp\alignment
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "vision and not manual and not machine" --basetemp .pytest\tmp\vision
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers tests\test_autofocus_lab.py tests\test_autofocus_prototype.py -m "not manual and not machine" --basetemp .pytest\tmp\autofocus-sandbox
```

`tests/test_yase_integration.py` is optional and skips collection when
`yase_sim` is unavailable. Run it separately with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -m "integration and not manual and not machine" --basetemp .pytest\tmp\integration
```

## Retained migration packages

V15, V17, and V18 are retained as self-contained packages. V15 is the frozen
audited predecessor, V17 is the complaint-fixed predecessor, and V18 is the
latest intended cleanroom package. Each package has a self-contained validator:

```powershell
.\.venv\Scripts\python.exe -B migrations\migration_v15\tools\validate_migration_v15.py
.\.venv\Scripts\python.exe -B migrations\migration_v17\tools\validate_migration_v17.py
.\.venv\Scripts\python.exe -B migrations\migration_v18\tools\validate_migration_v18.py
```

Their pytest wrappers are excluded from the everyday suite and can be run
explicitly:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v15_package.py -m "migration_v15 and not manual and not machine" --basetemp .pytest\tmp\migration-v15
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v16_snapshot.py -m "migration_v16 and not manual and not machine" --basetemp .pytest\tmp\migration-v16-snapshot
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v17_package.py -m "migration_v17 and not manual and not machine" --basetemp .pytest\tmp\migration-v17
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v18_package.py -m "migration_v18 and not manual and not machine" --basetemp .pytest\tmp\migration-v18
```

V16 is retained only as `migrations/migration_v16_good_deployment_snapshot`,
the 76-file deployed source snapshot from commit `39f4e78`. It is recovery
material rather than a current deployment package; its integrity test checks
the retained source hashes and the separately preserved original machine-byte
hash evidence.

All `tests/test_migration_vN_*.py` files are marked automatically as
`migration`, `migration_vN`, and one migration-purpose category. Historical
V1-V14 bundles and the superseded V16 staging package were removed from the
working tree; Git history remains the archive.

## Full local audit

Run every automated local test only for a deliberate repository-wide audit.
Manual and machine tests remain excluded:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "not manual and not machine" --basetemp .pytest\tmp\all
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

- Put current machine-path behavior in `tests/test_*.py` and map it to
  `cleanroom` in `conftest.py` when it should run in the everyday suite.
- Park a current file by adding it to `DEFERRED_TEST_FILES` in `conftest.py`
  and a matching `--ignore=` line in `pytest.ini`. Do not delete parked
  modules. See `TESTS_TO_DECOMMISSION.md`.
- Name a retained package regression `test_migration_vN_*.py`, register its
  `migration_vN` marker in `pytest.ini`, and add a category suffix in
  `conftest.py` when needed.
- Add a domain mapping in `conftest.py` when a current test file should be
  selectable through `core`, `alignment`, `cleanroom`, `vision`, or
  `integration`.
- Use `@pytest.mark.manual` or `@pytest.mark.machine` at the smallest applicable
  scope.
