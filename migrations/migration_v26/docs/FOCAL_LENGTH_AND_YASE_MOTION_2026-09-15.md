# Integer focal length and YASE motion fixes

Implemented in the working kernel on 15 September 2026. These changes have
repository and offline command/receipt evidence; they have not been deployed
to or exercised on the physical machine.

## Ball lens input and result

Start Run takes ball diameter (default **500 um**) and refractive index
(default **1.760**). The calculated focal length is read-only and updates
as either input changes. These lens parameters apply to both balls.

The paraxial ball-lens equation in air gives the focus distance from the
ball surface, not the ball centre:

```text
raw back focal length = n*D / (4*(n-1)) - D/2
                      = D*(2-n) / (4*(n-1))
focal_length_ball_lens_um = nearest whole um, with half values rounded upward
```

The equation follows [Edmund Optics' ball-lens reference](https://www.edmundoptics.com/knowledge-center/application-notes/optics/understanding-ball-lenses/).
The index is the material index at the wavelength in use. It remains editable;
there is no additional material-index range limit. The existing finite,
positive distance validation remains, including for the calculated focal
distance; index 1 is undefined in this equation.

| Diameter (um) | Index | Raw focal length (um), illustrative | Stored/displayed/used focal length (um) |
| ---: | ---: | ---: | ---: |
| 400 | 1.760 | 31.578947... | 32 |
| 500 | 1.760 | 39.473684... | 39 |
| 600 | 1.760 | 47.368421... | 47 |
| 154 | 1.500 | 38.5 | 39 |
| 650 | 1.500 | 162.5 | 163 |

The shared `ball_lens_focal_length_um` helper uses decimal arithmetic and
half-up rounding, returns an integer, and is used by the actual Tk controls
and the authoritative run snapshot calculation. Submission recalculates the
result; it does not trust a display string. This rounding affects focal length
only, not refractive index, camera scales, measurements or optimizer moves.

With the usual D=500, n=1.760, raw trench span L=1328 and laser overhead o=50:

```text
Ball 1 centre = D/2 + f       = 289 um
Ball 2 centre = L-o-D/2-f     = 989 um
Inter-ball surface gap       = L-o-2D-2f = 200 um
```

## Program arguments and stored runs

Combined forwards `ball_refractive_index` along with diameter, laser overhead
and the two measurement-scale inputs. Direct Start Run uses the same snapshot.
The general [Program arguments interface](GENERAL_PROGRAM_INTERFACE_2026-09-09.md)
includes an example.

`focal_length_ball_lens_um` is now a calculated output. A deprecated focal
input is accepted and ignored, and retained in `ignored_placement_inputs` in
the Start Run result, active-run record and `run_start.json`.

New placement snapshots use schema **4**. Their digest binds diameter,
refractive index, integer focal length, the existing coarse policy and:

- `ball_focal_length_formula`: `ball_lens_back_focal_length_in_air_v1`
- `ball_focal_length_rounding`: `nearest_whole_um_half_up`

The active-run record is stored through the existing SQLite-backed memory
at `python_env/log/standard_cleanroom_state.sqlite3`. The run-start evidence
is at `python_env/log/cleanroom_run_evidence/<run_id>/run_start.json`.
Capture reviews, transitions, previews and final placement use that frozen
snapshot. No SQL migration is required.

Valid historical schema-2/3 records retain their original values and hashes,
including independently entered fractional focal lengths. Schema 2 retains
its original fixed-diameter/right-wall coarse behavior. Schemas 3 and 4 both
use the adaptive Ball 2 coarse target and matching camera prediction.

## Saved-start motion fix and decimals

The optimizer backend could request the saved ten-axis start, while the native
Python dispatcher allowed only Z1/Y1/Z2/Y2. A changed camera/X/Zoom position
therefore caused rejection before that restoration move.

The dispatcher now accepts the saved-start sequence only for
`restore_saved_optimization_start`, in its existing order:

```text
Camera_X, Camera_Z, Align_X1, Align_Z1, Align_X2, Align_Z2,
Zoom, Camera_Y, Align_Y1, Align_Y2
```

Camera moves use `VelocityCameraMedium`, tower moves `VelocityAlignMedium`,
and Zoom `VelocityZoom`. Extra velocity reads occur only when required, and
the pending move survives a runtime restart. Native axis units are unchanged.
Ordinary optimization uses only Z1/Y1/Z2/Y2. Best-position startup also restores
the saved tower X coordinates, as described below.

### Startup order follow-up

The user requested Ball 1 X/Z, then Ball 2 X/Z, then descent. The saved
ten-axis starting-position sequence above already follows that tower order.
Best-position startup and **Move to best position only** now move
**X1, Z1, X2, Z2, Y1, Y2**, using the tower subset of the full startup order.
Both X coordinates come from the saved successful endpoint's verified
`machine_positions_um` snapshot. A difference only in X triggers restoration;
the four search axes need not have changed. Camera and zoom remain current.
Setup displays the saved X coordinates and this movement order.

Current-position startup needs no repositioning. Existing target-tolerance
skipping and move/wait/readback sequencing remain; this change adds no lift,
clearance waypoint, guard, pause or confirmation. Ordinary optimizer probes,
abort restoration, axis-vector encoding and fractional targets are unchanged.
The move-only path retains its existing target-readback checks.

New best-start session records set `optimization_start.restore_tower_x=true`.
Historical records without that field retain their original four-axis hybrid
target when reloaded. New move-only records freeze six `target_pose_um` values;
existing four-axis records finish with their selected four-axis target. Saved
best records and their endpoint hashes remain unchanged; the schema-12 search
pose and axis-vector definitions still contain four axes.

Validation of the final six-axis startup implementation: **146 distinct checks
passed** across these eight suites:

- `tests/test_cleanroom_optical_alignment.py`
- `cleanroom kernel/tests/test_robust_optimizer_integration.py`
- `cleanroom kernel/tests/test_optimizer_best_start.py`
- `cleanroom kernel/tests/test_optimizer_best_move_only.py`
- `cleanroom kernel/tests/test_optimizer_saved_start_motion.py`
- `cleanroom kernel/tests/test_optimizer_start_availability.py`
- `cleanroom kernel/tests/test_optimizer_start_availability_ui.py`
- `cleanroom kernel/tests/test_optimizer_best_xyz_preview_ui.py`

The three start/move suites plus robust integration passed together (82 tests).
They cover actual offline kernel commands, literal six-axis order, X-only
displacement, skipped axes, fractional X/Y/Z targets and velocities, X1/X2
serialization through the current XSEQ, unchanged/partial saved-start readbacks,
and durable restart/duplicate receipts. Historical four-axis startup selections
and interrupted move-only records also reload and finish without adding X moves
to an already selected operation.

The six optional schema cases passed using the existing MiniConda base
interpreter because the repository environment has no `jsonschema`. Core and
start-availability checks passed together (52 tests). Real Tk setup routing,
unavailable options and saved XYZ preview passed (6 tests). No dependency was
changed. An independent review found no additional defect. These are offline
checks, not physical-machine commissioning. Already persisted startup queues
retain their stored order; new invocations use the updated six-axis targets.

The existing YASE wrapper already provides absolute MoveStage, matching
axis wait and QueryStage operations. Its structure and decimal handling were
not changed. Fractional targets, including 0.25 um probes, stay numeric DBL
values. Integer-only JSON receipt fields remain integers; position/velocity
receipts keep their existing decimal precision. Display rounding is not used
as a machine command.

**No new motion guard, tolerance, threshold, pause or confirmation was added.**
Requested/observed displacement and target error remain diagnostic in
`machine_readbacks.json`; unchanged and partial readbacks still continue under
the existing actual-position scoring policy. Existing best-position checks
and other previously implemented behavior are preserved.

## Verification and physical-machine limit

Focused validation covers the real hidden Tk controls, direct/Combined input
paths, SQL restart before Start Run, integer JSON persistence, half-up ties,
historical hashes, final geometry, adaptive camera predictions, ten-axis
restoration, pending-velocity restart and diagnostic-only readbacks.

The two optical parity failures came from a retained fixture that forced
exposure to 10000 while current code preserves live exposure. The parity test
now explicitly adjusts those two old fixture behaviors in a temporary copy;
the archived source remains unchanged. Dedicated current-exposure tests
continue to cover startup and saturation halving.

| Validation | Result |
| --- | --- |
| Diameter/focal formula, snapshot compatibility and geometry | 83 passed |
| Hidden Tk controls, run arguments, reviewed geometry and pre-start persistence | 68 passed |
| Optical saved-start, best-position, exposure and standalone parity subset | 62 passed, 9 unrelated cases deselected |
| Combined orchestration, rich entry parity, memory, package boundaries and readiness | 48 passed |
| Native program registration | All 15 entries resolve |
| Generated wrapper check | All 15 current; no wrapper changed |
| Independent wrapper/prototype audit | Passed; 159 serialized command/receipt round trips |
| Whitespace/diff check for task files | Passed |

The 68 run/UI tests comprise the initial 67-test group plus the added direct
Start Run persistence case, verified with all 17 parameter-effect tests after
its addition. Counts above are distinct test cases across those groups.

Reproduce the geometry/run/UI checks from the repository root:

```powershell
.venv\Scripts\python.exe -m pytest 'cleanroom kernel/tests/test_ball_diameter_geometry.py' 'cleanroom kernel/tests/test_ball_focal_length_geometry.py' 'cleanroom kernel/tests/test_run_diameter_ui.py' 'cleanroom kernel/tests/test_run_parameter_effects.py' 'cleanroom kernel/tests/test_ball_diameter_workflow.py' 'cleanroom kernel/tests/test_prestart_workflow_memory.py' -q
```

Optical motion, best-position and exposure checks:

```powershell
.venv\Scripts\python.exe -m pytest -q 'cleanroom kernel/tests/test_optimizer_saved_start_motion.py' 'cleanroom kernel/tests/test_optimizer_best_start.py' 'cleanroom kernel/tests/test_optimizer_best_move_only.py' 'cleanroom kernel/tests/test_optical_current_exposure.py' 'cleanroom kernel/tests/test_native_standalone.py' -k 'optical or saved or best or exposure or non_saved or rotary'
```

Combined integration and wrapper checks:

```powershell
.venv\Scripts\python.exe -m pytest 'cleanroom kernel/tests/test_native_combined.py' 'cleanroom kernel/tests/test_rich_entry_parity.py' 'cleanroom kernel/tests/test_program_memory.py' 'cleanroom kernel/tests/test_python_package_boundaries.py' 'cleanroom kernel/tests/test_readiness_static.py' -q
.venv\Scripts\python.exe 'cleanroom kernel/tools/validate_python_programs.py'
.venv\Scripts\python.exe 'cleanroom kernel/tools/generate_standard_cleanroom_yase.py' --check
.venv\Scripts\python.exe 'cleanroom kernel/tools/audit_template_yase_contract.py'
```

The colleague's report involves an unidentified installed package. Current
source contains movement commands; this fix does not establish the cause of
that physical report. The pending check is to identify that package and inspect
its command/readback evidence. Installed TestMaster library/locale behavior
also remains outside the offline interpreter's proof. No hardware was moved.

An attempted run of the old root `tests/test_cleanroom_workflow.py` could not
collect because it still imports the removed `cleanroom code` layout and its
old generator. The active kernel suites are used for this implementation;
the retired suite was not rewritten as part of this change.
