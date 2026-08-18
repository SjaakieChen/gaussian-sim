# Tests to decommission during machine bring-up

Working context, 2026-08-17: implement current cleanroom code and YASE so it
runs on the machine. That path uses the cleanroom review / role-setter UI and
the deployed vision module. Alignment algorithms, the Gaussian simulator, the
standalone vision-lab detectors, and autofocus sandboxes are not being changed.

Decommission means **exclude from the everyday default suite**. The files stay
in the tree. `pytest.ini` and `conftest.py` apply the `deferred` marker.

## Everyday command

Plain `pytest` now runs only the keep-list:

```powershell
.\.venv\Scripts\python.exe -m pytest -q --basetemp .pytest\tmp\current
```

## Keep (current machine path)

These tests load `cleanroom code/` and the generated YASE contracts.

| File | Why keep |
|---|---|
| `tests/test_cleanroom_workflow.py` | Capture IDs, clearance, review/preview/submit, load-run, role-setter, generated `.xseq` contracts |
| `tests/test_cleanroom_capture_settings_and_detection.py` | Lighting, role-default ROIs, run-log image load, dropdown dispatch, generated workflow XML. Loads `cleanroom code/python_env/vision_recognition_lab.py`, the machine copy |
| `tests/test_cleanroom_autofocus.py` | Live 7-sample Camera_Y peak-scan and TMPython fail-closed path |
| `tests/test_autofocus_logic.py` | Peak-scan / review-seed policy used by the review UI |
| `tests/test_cleanroom_regressions.py` | Current schema-3 / retake / unique-peak contracts |
| `tests/test_cleanroom_demo_launcher.py` | Offline review-UI launch against a saved run |

Two detector checks live in `test_cleanroom_capture_settings_and_detection.py`
(`large_transition_hough` extreme blur, `first_edge_rake_spoke`). Keep them:
they are the live recognizers the machine UI can run, and they are two tests,
not the standalone Hough catalogue.

## Deferred from the everyday default

Parked files are listed in `DEFERRED_TEST_FILES` in `conftest.py`.

| File | What it covers | Why it can wait |
|---|---|---|
| `tests/test_alignment_lab.py` | Alignment-lab Tk UI and full optical solves, including 7-algorithm and 8/10-seed sweeps | Alignment sandbox is not being changed. This is the slowest current file. |
| `tests/test_interactive_setup.py` | Older optics-editor Tk + scramble/simulate | Superseded by the alignment lab for UI work; not on the machine path. |
| `tests/test_vision_recognition_lab.py` | Standalone lab in `vision recognition lab/vision_recognition_lab.py`: detector catalogue, skimage/OpenCV Hough, Tk widget sessions | Explicitly does **not** load the machine copy in `cleanroom code/python_env/`. Algorithm work has not started. This is the slowest vision file. |
| `tests/test_vision_scoring.py` | v4 standard-position JSON scoring | Parallel to current role-defaults + run-log evidence. |
| `tests/test_autofocus_lab.py` | Real 2592×1944 BMP scoring + Tk circle drawing in `autofocus lab/` | Development sandbox. Machine autofocus is `test_cleanroom_autofocus.py`. |
| `tests/test_autofocus_prototype.py` | Hill-climb prototype under `cleanroom code/autofocus_prototype/` | File docstring says the live implementation is `cleanroom_autofocus.py`. |
| `tests/test_abcd.py` | ABCD matrix math | Original Gaussian simulator. |
| `tests/test_beam.py` | Waist / Rayleigh beam math | Same. |
| `tests/test_layout.py` | Fiber coupling / layout analysis | Same. |
| `tests/test_plotting.py` | matplotlib smoke plots | Same. |

### Already excluded (leave excluded)

| File | Marker | Notes |
|---|---|---|
| `tests/test_yase_integration.py` | `integration` | Optional `yase_sim`. Not physical YASE. |
| `tests/test_migration_v15_package.py` | `migration_v15` | Frozen package validator. |
| `tests/test_migration_v16_snapshot.py` | `migration_v16` | Snapshot hashes only. |
| `tests/test_migration_v17_package.py` | `migration_v17` | Frozen package validator. |
| `tests/test_migration_v18_package.py` | `migration_v18` | Frozen package validator. |

Local green on the keep-list still does not prove TestMaster/YASE/TMPython
registration or physical motion. See `TESTING.md` and `MACHINE_CONFIGURATION.md`.

## Restore when that work starts

Clear default `addopts` so the ignored deferred files are collected, and keep
`manual` / `machine` excluded:

```powershell
# Alignment algorithms / alignment-lab UI
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "alignment and not integration and not manual and not machine" --basetemp .pytest\tmp\alignment

# Standalone vision-lab detectors and v4 scoring
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "vision and not manual and not machine" --basetemp .pytest\tmp\vision

# Autofocus sandboxes (no domain marker)
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers tests\test_autofocus_lab.py tests\test_autofocus_prototype.py -m "not manual and not machine" --basetemp .pytest\tmp\autofocus-sandbox

# Original Gaussian simulator
.\.venv\Scripts\python.exe -m pytest -q -o addopts="" --strict-markers -m "core and not manual and not machine" --basetemp .pytest\tmp\core
```

To put a file back in the everyday suite, remove it from `DEFERRED_TEST_FILES`
in `conftest.py` and remove its `--ignore=` line from `pytest.ini`. The first
vision-algorithm session should restore `tests/test_vision_recognition_lab.py`
and keep the two live-detector tests in the cleanroom file.

`.\RUN_TESTS_PARALLEL.ps1 -IncludeDeferred` restores the parked core,
alignment, vision, and autofocus shards in the old parallel layout.
