# Repository Test Guide

`pytest.ini` and `conftest.py` are the executable source of truth for test
selection. This file is the single narrative guide; the former
`TESTS_TO_DECOMMISSION.md` content has been merged here.

## Everyday default

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest-tmp-current
```

Plain pytest excludes retained migrations, deliberately deferred domains,
manual UI sessions, and machine-only checks. The current default collects the
active cleanroom workflow, autofocus, regression, capture/detection,
optical-alignment, ROI-anchor, and demo-launcher tests.

`RUN_TESTS_PARALLEL.ps1` is a narrower convenience command: without switches it
runs the tests carrying the `cleanroom` marker. It is not identical to the
plain-pytest default because current files without the `cleanroom` domain marker,
such as optical alignment and ROI-anchor tests, are still included by plain
pytest. Use `-ListOnly` to see the exact shard commands.

## Deferred development domains

Deferred means excluded from the everyday default, not deleted or obsolete.
The authoritative file set is `DEFERRED_TEST_FILES` in `conftest.py`, mirrored
by `--ignore` entries in `pytest.ini`.

| Files | Domain |
| --- | --- |
| `test_abcd.py`, `test_beam.py`, `test_layout.py`, `test_plotting.py` | Original Gaussian optics/simulator |
| `test_alignment_lab.py`, `test_interactive_setup.py` | Alignment algorithms and interactive development UI |
| `test_vision_recognition_lab.py`, `test_vision_scoring.py` | Standalone Vision Lab detector and legacy v4 scoring |
| `test_autofocus_lab.py`, `test_autofocus_prototype.py` | Development autofocus sandboxes |

Run one deferred domain by clearing the default `addopts` so ignored files can
be collected while still excluding manual and machine tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "core and not manual and not machine" --basetemp .pytest-tmp-core
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "alignment and not manual and not machine" --basetemp .pytest-tmp-alignment
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "vision and not manual and not machine" --basetemp .pytest-tmp-vision
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers tests\test_autofocus_lab.py tests\test_autofocus_prototype.py -m "not manual and not machine" --basetemp .pytest-tmp-autofocus-sandbox
```

`RUN_TESTS_PARALLEL.ps1 -IncludeDeferred` runs the marked core, alignment, and
cleanroom shards, followed by the deferred Vision Lab/autofocus UI files in one
hidden Tk process. It remains a convenience layout rather than a substitute
for the repository-wide audit below.

## Retained migration packages

V18 and V20 are retained historical snapshots; V21 is the current package.
They are excluded from the everyday suite. V18 and V20 retain their pytest
wrappers, while every package has a package-local validator:

```powershell
.\.venv\Scripts\python.exe -B migrations\migration_v18\tools\validate_migration_v18.py
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v18_package.py -m "migration_v18 and not manual and not machine" --basetemp .pytest-tmp-migration-v18

.\.venv\Scripts\python.exe -B migrations\migration_v20\tools\validate_migration_v20.py
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v20_package.py -m "migration_v20 and not manual and not machine" --basetemp .pytest-tmp-migration-v20

.\.venv\Scripts\python.exe -B migrations\migration_v21\tools\validate_migration_v21.py
```

The ignored `migrations/move back/` directory is a separate local recovery
archive, not a tracked migration package. Superseded migrations remain
available through Git history.

## Full local audit

Run every automated local test only for a deliberate repository-wide audit.
Manual and machine tests remain excluded:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "not manual and not machine" --basetemp .pytest-tmp-all
```

Do not run demos or leave review windows open as part of an automated test. An
interactive test must be marked `manual`; a test requiring the real
TestMaster/YASE/TMPython installation or hardware must be marked `machine`.

## What local tests prove

- Python tests prove only the calculations, persistence, UI helpers, and static
  XML contracts they exercise in this checkout.
- Package validators prove package layout, hashes, imports, and their documented
  static/preflight contracts.
- Neither proves editor state, TMPython registration, interlocks, collision
  clearance, autofocus response, or physical motion.

Use [MACHINE_CONFIGURATION.md](MACHINE_CONFIGURATION.md) and the selected
package README/preflight before a machine checkout. Never describe a green
local suite as physical commissioning.

## Adding or reclassifying tests

- Add current behavior under `tests/test_*.py`; map it in `conftest.py` when it
  should have a domain marker.
- To defer a current file, add it to `DEFERRED_TEST_FILES` and add the matching
  `--ignore` entry in `pytest.ini`. To restore it, remove both entries.
- Name retained package tests `test_migration_vN_*.py`, register the version
  marker in `pytest.ini`, and keep the package immutable.
- Use `@pytest.mark.manual` or `@pytest.mark.machine` at the smallest applicable
  scope.
