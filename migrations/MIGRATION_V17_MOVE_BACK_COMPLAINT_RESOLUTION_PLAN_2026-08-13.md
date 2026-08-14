# Migration V17 move-back complaint resolution plan - 2026-08-13

> **Planning document only.** The move-back snapshot has been deployed into the
> repository working folder, but no complaint fix described below has been
> implemented in this planning pass.

## 1. Deployed baseline

Source package:

```text
migrations/move back/deployed_snapshot
```

Working folder:

```text
cleanroom code
```

Rollback copy of the previous working files:

```text
cleanroom code/migration back/before_move_back_v17_copy_2026-08-13_152532
```

Deployment evidence:

- All `786` rows in `migrations/move back/SHA256SUMS.csv` were recomputed and
  matched before deployment.
- The two XSEQ folders were replaced as complete directories. The working tree
  now contains exactly `11` manual XSEQs and `6` workflow XSEQs.
- The remaining deployment files were copied to matching relative paths.
- Five compiled `__pycache__`/`.pyc` files were deliberately not deployed.
- All `117` active, non-cache snapshot files were compared after the copy; all
  `117` match the move-back source by size and SHA-256.
- The previous versions of overwritten files and both previous SUB directories
  are preserved with a `71`-row `rollback_inventory.csv`.
- `saved_runs_2026-08-13/`, `machine_context/`, `machine_dependencies/`, and
  `retired_user_subs/` remain recovery/evidence material. They were not copied
  into live operational memory. The manual-save archive that is itself inside
  `deployed_snapshot/python_env/log/` was copied with the deployed snapshot.
- No TestMaster/YASE process or physical hardware was accessed, and no motion
  or illumination command was executed from this repository deployment.

## 2. What the deployed code says now

The move-back snapshot is newer than the current canonical
`migrations/migration_v17` package. Comparing deployment-relevant paths found
`17` differing files and `51` snapshot-only files. The differences include the
post-package complaint work for final run evidence, replay, Ball 2 entry bias,
role-selector behavior, scale cleanup, the `500 ms` settle delay, the replay
XSEQ, and machine-saved XSEQ bytes.

This means the next implementation must start by making a new immutable
migration package from the deployed move-back baseline. It must not silently
edit the older canonical V17 package and pretend the two were already aligned.

Current local validation:

- The deployed active-tree preflight passed exact entry-point, XML, label,
  statement-prototype, guarded-stage, JSON-path, TMPython class, image-bridge,
  data, and role-contract checks.
- The canonical V17 self-validator passed for its own older package, including
  isolated regeneration. That result does not prove equality with the newer
  deployed move-back snapshot.
- Strict machine gates could not pass on this laptop: the repository `.venv`
  does not contain the vendor `testmaster-pyexec` package, and the archived
  process-local `Sequencer.ini` is not proof that the global machine
  `Sequencer.ini` registers the JSON statement folder.
- The focused current-root run produced `95 passed, 7 failed, 3 deselected`.
  The seven failures expose stale tests or test-scope problems: two still
  expect the complaint-1/11 behavior that was intentionally removed, one
  omits the complaint-5 Ball 2 bias, one omits the complaint-9 final-evidence
  contract, one lets pytest arguments leak into the generator, one assumes all
  live-saved XSEQs are UTF-8 although preflight correctly accepts the sealed
  Windows-1252 files, and one scans historical diagnostic tools as active
  runtime behavior.
- The explicit V17 package test produced `2 passed, 1 failed`; its equality
  test correctly reports that the older canonical V17 package does not contain
  all later move-back changes.

## 3. Complaint status and intended outcome

| Complaint | Current status in deployed snapshot | Planned closure |
| --- | --- | --- |
| 1. Role dropdown remains open | Software change deployed | Keep the next role selected without opening the dropdown; confirm the real UI once under TMPython. |
| 2. Ball 1 second side zoom is far away | Midpoint and fixed-150-um scale change deployed | Replay the recorded regression, then confirm Camera-X/Z sign and magnitude in a supervised capture before declaring physically closed. |
| 3. `100 ms` settle is too short | `500 ms` deployed | Measure real post-move frame stability and replace the provisional value only with recorded timing evidence. |
| 4. Missing Autofocus buttons | Software change deployed for all 18 role-selection captures | Open representative Ball 1 and Ball 2 review steps under TMPython and confirm Autofocus + Retake is visible and functional. |
| 5. Ball 2 entry Y needs `+400 um` | Software change deployed | Use a new run and supervise the fresh `5.2.0` route; verify biased entry and clearance readbacks without changing Ball 1. |
| 6. `Illu_1`/`Illu_2` turn on | Open | Make both channels zero by construction, enforce the zero invariant at every live capture/autofocus boundary, and test every generated analog command. |
| 7. Zoomed-side trench-left role is irrelevant | Dependency checked; role retained only for optional overhang inspection | Remove it from the required `3.1.2`/`7.1.2` workflow and remove the user-overhang ruler from the active UI; retain legacy evidence parsing only. |
| 8. `Illu_Coax=0.2`, exposure `2e5` is too bright | Open | Use the fully specified allowed alternative `Illu_Coax=0.05`, exposure `200000`; do not guess the unspecified coax value for the `100000` alternative. |
| 9. Final placement absent from saved run | Deployed and represented in completed-run evidence | Preserve the atomic final image/record/checkpoint contract and add it to the new package validator and regression suite. |
| 10. Long bright-line recognition is fragile | Open | Build a reviewed benchmark, add a continuity-oriented line candidate/scorer, and keep it shadow-only until real positives and negatives pass. |
| 11. Ball diameter used as side scale | Deployed | Preserve the fixed `150 um` side-short-edge rule and remove stale tests that demand a `500 um` ball-diameter ruler. |
| 12. Replay omits settings and safe two-ball entry initialization | Deployed | Preserve authoritative actual-setting replay and the two-tower elevated initialization route; commission motion separately. |
| 13. Replay needs a saved-run folder picker | Open | Add a main-thread subprocess folder picker, validate the selected run, and make cancel exit before replay preparation or motion. |
| 14. Ball 2 top-view zoom is too low | Open; accepted replacement coordinate is unknown | Measure and record the accepted absolute Zoom value on the machine; do not invent it offline. |
| 15. Dedicated clear-to-safe-position utility | Open; safe pose and route are undefined | Define the physical safe pose and route under supervision, then implement a Python-proposed/YASE-guarded manual utility. |

## 4. Phase 0 - establish a trustworthy next migration baseline

Before changing any complaint behavior:

1. Create the next immutable migration package from the deployed move-back
   files. `migration_v18` is the recommended name so V17 remains historical.
2. Include the active `cleanroom_run_replay.py`, the replay XSEQ in
   `SUB_cleanroom_manual`, final-placement evidence code, complaint 1-5/9/11/12
   changes, and the exact active XSEQ inventory.
3. Separate runtime/deployment tools from historical benchmark overlays and
   retired capture-ID experiments. Historical artifacts belong in provenance,
   not in the copy-ready active tool scan.
4. Update the package manifest, SHA-256 manifest, expected file counts,
   preflight inventory, generator preservation rules, and isolated-regeneration
   check.
5. Reconcile the seven stale current-root tests with the deployed contract.
   Fix the generator test so pytest arguments cannot be interpreted as
   generator CLI arguments, and make encoding checks follow preflight's
   sealed-byte/declared-encoding behavior.
6. Require a clean baseline result before complaint implementation:

   - active preflight passes locally, with only explicitly machine-only checks
     reported as unavailable;
   - next-migration validator passes, including isolated regeneration;
   - current-root complaint/workflow/autofocus tests pass;
   - next-migration package tests pass and prove byte/semantic equality with
     the intended active deployment files.

## 5. Complaint 6 and 8 - deterministic lighting and exposure

### Current cause

`cleanroom_workflow._camera_settings()` defaults `Illu_1` and `Illu_2` to
`0.9`, so every capture override that omits those channels silently turns both
on. The manual calibration approach table also hardcodes both channels to
`0.9`. Several `200000`-exposure captures explicitly use `Illu_Coax=0.2`.

Retakes currently do not reapply settings, and autofocus moves only Camera-Y.
That behavior is useful, but it is safe only if the entry state is first
commanded or verified correctly.

### Planned change

1. Change the canonical setting constructor defaults to
   `Illu_1=0.0` and `Illu_2=0.0`.
2. Change the `1.0`/`5.0` manual calibration approach settings to zero for both
   auxiliary illumination channels.
3. Change every currently invalid `exposure=200000`, `Illu_Coax=0.2` capture
   to the specified permitted pair `exposure=200000`, `Illu_Coax=0.05`.
4. Regenerate `cleanroom_data.json`, `measurement_plan.json`, and the generated
   XSEQs from the single Python source of truth.
5. At each live capture and autofocus entry, query the actual auxiliary light
   values. If either is nonzero, command it to zero, wait the verified setting
   settle interval, and re-query before any image grab. A retake must never
   command a nonzero value.
6. Record requested and actual settings in capture evidence as today.
7. Keep standalone historical replay evidence-faithful as required by
   Complaint 12. If the operator wants Complaint 6 to prohibit nonzero
   auxiliary lights during replay too, reject old incompatible runs explicitly;
   never silently rewrite their recorded settings and call that a faithful
   replay.

### Acceptance tests

- Every active capture contract has `Illu_1=0.0` and `Illu_2=0.0`.
- No normal workflow, retake, autofocus, transition, manual approach, or
  generated capture block contains a nonzero `SetAnalogOut` for either channel.
- No active capture contains the forbidden pair
  `Illu_Coax=0.2` plus `exposure=200000`.
- Live-pose-only side captures cannot grab a frame while either auxiliary
  channel is nonzero.
- Actual readbacks are stored with the accepted frame.
- A supervised light-panel observation confirms both channels remain off
  through a Ball 1 and a Ball 2 capture/retake/autofocus path.

## 6. Complaint 7 - remove the optional overhang role from the active workflow

### Current dependency

`trench_left_edge_sideview` is required only by `3.1.2` and `7.1.2`. It creates
the optional `P_lasing_trench` to `P_lasing_short` overhang ruler and consumes a
user-entered overhang value. The stored provenance explicitly says
`used_for_tower_motion: false`.

Tower Y geometry, camera recentering, scale, rise/clear motion, and final
placement use the three laser side lines and the fixed `150 um` short edge;
they do not use this role or the user overhang scale.

### Planned change

1. Remove `trench_left_edge_sideview` from active `ROLE_SPECS` for `3.1.2` and
   `7.1.2`.
2. Remove the active side-overhang input widget and its required preview ruler
   from those capture steps.
3. Keep the optional parsing branch in `side_geometry()` for backward
   compatibility with old saved evidence, but never require or auto-detect the
   role in a new run.
4. Prove that `3.1.2` and `7.1.2` still create the same refined Y anchor from
   `laser_lasing_edge_sideview`, `laser_air_edge_sideview`, and
   `laser_short_edge_sideview`.
5. Add a regression asserting that adding or removing legacy overhang metadata
   cannot change a tower or camera motion target.

## 7. Complaint 10 - artifact-tolerant long bright-line recognition

### Current weakness

The current recognizer builds a Canny-derived binary mask, creates projection,
component, and probabilistic-Hough segments, then mostly scores them by segment
length. It can merge near-horizontal/vertical OpenCV segments, but it does not
directly score bright-ridge continuity, supported-length fraction, gap ratio,
transverse contrast, or resistance to isolated specks. Raising sensitivity can
therefore admit more artifacts at the same time as it admits blurred lines.

### Planned development path

1. Build a versioned benchmark from the move-back evidence. It contains `130`
   accepted raw images across `16` run folders and `23` capture IDs; filter the
   production benchmark to the `18` active capture IDs and retain legacy IDs as
   provenance only.
2. Use the reviewed line roles as positive ground truth. Add manually reviewed
   negative ROIs and marginal real frames; accepted images alone are not a
   sufficient false-positive test set.
3. Add deterministic stress variants for blur, short gaps, bright/dark specks,
   and small outliers, but keep a holdout set of untouched real images.
4. Implement a new candidate path rather than weakening the existing global
   sensitivity knob:

   - normalize local contrast without saturating the line;
   - calculate a multi-scale bright-ridge or oriented-gradient response;
   - remove small isolated components and close only bounded gaps;
   - estimate the dominant long-line direction inside each reviewed ROI;
   - robustly fit and merge collinear supported segments;
   - score supported length, continuity, maximum gap, transverse bright/dark
     contrast, orientation agreement, and ROI coverage;
   - reject broad bright regions or short speck clusters even when their raw
     threshold count is high.

5. Keep the existing recognizer as a selectable fallback during comparison.
6. Tune thresholds only on the training portion, then freeze them before the
   holdout run.
7. Run in read-only shadow mode on the machine: show/log the proposed line and
   score beside the operator-reviewed line, but do not feed the new result into
   camera or tower motion.
8. Promote the new recognizer only after role-level error tolerances and
   false-accept limits are agreed from representative real images.

### Required evidence

- Per-image overlays for old recognizer, new recognizer, and reviewed role.
- Endpoint, angle, perpendicular-offset, supported-length, and gap metrics.
- Explicit false-positive results on unrelated bright regions.
- No regression in rectangle construction or downstream fixed-scale geometry.
- A fail-closed result when confidence or geometry is ambiguous.

## 8. Complaint 13 - replay folder picker

The replay XSEQ currently exposes a string parameter whose default is
`LATEST_COMPLETED`. The Python replay module already accepts an explicit run
directory, but there is no operator folder picker.

### Planned change

1. Add a small replay-selection subprocess runner. TMPython executes statements
   on a worker thread, so Tk must run in a fresh `sys.executable` subprocess on
   its own true main thread.
2. Open `tkinter.filedialog.askdirectory` with the initial directory set to:

   ```text
   python_env/log/cleanroom_run_evidence
   ```

3. Resolve the returned path and accept only an immediate valid run-evidence
   directory under that root. Require a valid manifest/run ID and call the
   existing replay-plan loader before returning success.
4. Return the explicit selected folder to YASE/TMPython. Do not convert an
   empty selection into `LATEST_COMPLETED`.
5. On cancel, return `replay_selection_cancelled`, do not create or replace
   `cleanroom_run_replay_state.json`, and route YASE directly to a no-motion
   success/cancel exit.
6. Only after a valid selection should YASE perform fiducial/velocity checks,
   prepare the replay plan, display the complete plan, and ask for the existing
   deliberate Replay confirmation.
7. Preserve programmatic explicit-folder support for local tests, but remove
   silent latest-run selection from the normal standalone operator path.

### Tests

- valid folder, invalid folder, folder outside the evidence root, corrupt
  manifest, cancel, and subprocess failure;
- cancel leaves replay state absent/unchanged and reaches no `MoveStage` or
  `SetAnalogOut` statement;
- the selected folder/run ID is the one shown in the confirmation and stored in
  replay state;
- the picker subprocess uses the configured interpreter, not a bare `python`.

## 9. Complaint 14 - Ball 2 top-view Zoom commissioning

Current absolute Zoom targets are:

| Capture | Current Zoom |
| --- | ---: |
| `6.1.1` coarse top | `0 um` |
| `8.1.1` top confirm | `0 um` |
| `8.1.2` half zoom | `2000 um` |
| `8.1.3` fine laser | `4000 um` |
| `8.1.4` fine ball | inherits/preserves `4000 um` |

No replacement value will be guessed offline.

Supervised procedure:

1. Reach the relevant Ball 2 top-view step using the already-reviewed guarded
   workflow and record the current camera/tower/Zoom readbacks and image.
2. Keep camera X/Y/Z and both towers fixed. The operator changes only Zoom in
   small approved increments; after each turn, only `Zoom` moves.
3. Record each absolute Zoom readback and captured framing. Select the smallest
   accepted increase that fixes the complaint.
4. Identify whether the complaint applies to `8.1.2`, `8.1.3`/`8.1.4`, or an
   earlier coarse top step. Do not change every Ball 2 Zoom value by assumption.
5. Update the canonical capture override. If `8.1.3` changes, keep `8.1.4`
   inheriting the same live lateral pose and Zoom rather than issuing a second
   independent target.
6. Regenerate, statically validate, and repeat the supervised capture with the
   accepted absolute target.

## 10. Complaint 15 - dedicated clear-to-safe-position utility

This complaint is blocked on physical definition, not software mechanics. A
safe pose cannot be inferred from the latest run, a manual laser save, or old
migration code.

### Supervised definition first

Record and approve:

- absolute safe coordinates for Camera X/Y/Z, Zoom, Align X/Y/Z for both
  towers, and the required illumination state;
- whether balls are present/held and what vacuum/manual prerequisites apply;
- the exact collision-safe axis order from arbitrary allowed starting poses;
- clearance coordinates for both tower Y axes;
- stage limits, approved velocities, maximum predicted durations, wait
  behavior, and abort/stop behavior;
- any starting regions from which automatic clearing must be refused.

### Planned implementation after those facts exist

1. Add `SUB_CleanroomClearSetupToSafePose_Guarded.xseq` under
   `SUB_cleanroom_manual`.
2. Keep planning in Python and motion ownership in YASE:

   ```text
   Query all axes -> Python proposes immutable route -> YASE validates every
   stage/target -> display complete route -> operator confirms once -> YASE
   executes one move -> waits -> queries -> records -> continues
   ```

3. Store the reviewed safe pose as explicit versioned configuration with
   provenance. Do not derive it at runtime.
4. Fail closed on missing fiducials, unknown vacuum/ball state, disallowed
   starting region, unapproved stage, non-finite/out-of-limit target,
   nonpositive velocity, excessive predicted duration, readback outside
   tolerance, controller fault, or operator cancel.
5. Ensure both towers reach their reviewed clearance before any lateral tower
   motion if that is the machine-approved route. The actual order remains
   unset until supervised review.
6. Never change vacuum automatically unless a separate, explicitly reviewed
   requirement and interlock contract is supplied.

### Commissioning sequence

1. Static/XML/prototype validation with no hardware connection.
2. Read-only on-machine plan generation from representative starting poses.
3. Operator review of the complete route and predicted durations.
4. Supervised one-axis-at-a-time checkout with the normal stop controls ready.
5. Readback verification after every move.
6. Only after all route branches pass, enable the complete guarded utility.

## 11. Packaging and final validation order

Implementation should be split so low-risk/no-motion work lands before
coordinate-dependent motion work:

1. Phase 0 baseline/package/test reconciliation.
2. Complaints 6 and 8 lighting/exposure invariant.
3. Complaint 7 role/UI removal.
4. Complaint 13 replay picker and cancel semantics.
5. Complaint 10 detector benchmark and shadow-mode recognizer.
6. Complaint 14 supervised Zoom measurement and targeted data update.
7. Complaint 15 supervised safe-pose definition and guarded utility.
8. Re-run package hashes, exact inventories, imports, JSON/XML parsing,
   statement prototypes, generator idempotence, isolated regeneration,
   current-root tests, next-migration tests, and preflight.
9. On the cleanroom machine, separately verify TMPython installation/stdout
   patch, global JSON statement registration, no XSEQ locks, live saved bytes,
   axis limits/signs/velocities, interlocks, fiducials, and supervised first
   motion.

Repository validation may establish a copy-ready staged package. It cannot by
itself establish physical commissioning or authorize unattended motion.
