# Experimental parity and readiness report

> Superseded program-format decision, 2026-09-09: generated JSON compatibility
> programs and their manifest are no longer runtime inputs. Retained XSEQ
> sources are loaded directly, and new programs use Python step handlers. This
> report records the dated experiment below, not the current file inventory or
> workflow representation. See [current architecture](README.md).

Date: 2026-09-04

Overall status: **the approved offline functional-parity target is met; this
folder is still not commissioned, deployed, or ready for machine cutover**.

This report audits the parallel `template yase cleanroom` folder against the
approved 15-entry experiment. It is deliberately stricter than a file-presence
check. "Implemented" means code exists; "demonstrated" means a checkout-level
offline check exercises the claimed behavior; neither means physically
commissioned.

## Scope and decision

The experimental folder has the intended architectural core:

- a read-only active-source baseline and compiled behavior snapshot;
- 15 generated wrappers with one normalized executable body;
- one bare TMPython host and eight closed semantic command kinds;
- transactional SQLite session/action/observation state, with direct passed
  state for the growing optical optimizer record;
- relative-move endpoint recovery and duplicate-receipt handling;
- a one-frame composite optical capture that bundles legacy settings-before,
  grab/write, and pose-after operations;
- schema-11 `pattern_bracketed_fast`, exposure 500, score v2 diagnostics, and
  same-run anchor binding.

The final checkout-level evidence covers all 15 entry adapters, all eight
semantic commands, the required restart boundaries, the fast optimizer,
same-run anchors, historical frames, rich-flow cancellation/restoration, and a
complete saved-run replay. For the image- and operator-dependent Combined
happy path, parity is established by the exact baseline-bound statement
program, hash-identical copied workflow/UI/autofocus modules, invariant audits,
active-domain regression tests, and an experimental trace through the first
real review boundary. A synthetic 30-review success trajectory was
deliberately not fabricated from invented detections or coordinates.

The readiness decision is therefore:

| Decision | Status |
| --- | --- |
| Continue offline architecture and test work | Yes |
| Claim the approved offline functional-parity target | Yes |
| Replace `cleanroom code` | No |
| Build a cutover or migration package | No |
| Load or execute these XSEQs on TestMaster | No |
| Perform machine motion or an optical trial | No |

## Protected-source baseline

`baseline_manifest.json` was captured before the experimental copy was built.
It records the working tree as it actually existed, including uncommitted
active changes; it is not a claim that the active tree was clean.

| Protected scope | Baseline files | Baseline SHA-256 | Baseline limitation |
| --- | ---: | --- | --- |
| `cleanroom code` | 597 | `15907654da41589f3cf2e74df8d1e851951fdccc309803d47e31c8fa5048c22b` | Complete for readable baseline scope. |
| `migrations` | 712 | `01a343d76be7cf18aa1cda7e6603fb502fa0bf8b2b2e492011dc644150f65b27` | 24 OneDrive-backed paths were unreadable at capture time and are not proven by the aggregate. |
| `universal_yase_vm` | 102 | `dd74ae19260df82c881ed6226f309067a918ea62119e737297d275ab2bb17fe7` | Complete for readable baseline scope. |
| `MACHINE_CONFIGURATION.md` | 1 | `861acce0d132c45749416ae3ddb7a26aacb547239624bfa564148ba898970934` | Single-file baseline. |

The compiled program manifest binds all 15 active source XSEQs to matching
per-file hashes in the baseline. At final verification, every one of the 62
individually baselined active source files and `MACHINE_CONFIGURATION.md`
remained byte-identical, and the protected Git-status snapshot remained the
same 79 entries with no additions or removals. Because the migration baseline
had 24 unreadable files, their byte identity still cannot be inferred from the
aggregate; the unchanged Git snapshot and the absence of protected-tree edits
are the available evidence for those OneDrive-backed paths.

## Fifteen-entry inventory audit

The `source statements` column describes the active behavior snapshot in
`programs/*.json`, not the much smaller universal wrapper body. Only optical
alignment has declared compiled substitutions.

| # | Experimental wrapper | Program ID | Source statements | Intentional program override | Current offline evidence | Parity status |
| ---: | --- | --- | ---: | --- | --- | --- |
| 1 | `SUB_CleanroomCalibrateBall1_At_1.1_ReadOnly.xseq` | `calibrate_ball_1` | 65 | None | Baseline/hash bound; host plus offline VM reaches terminal happy path and seeds the Combined trace. | Offline parity checked. |
| 2 | `SUB_CleanroomCalibrateBall2_At_5.1_ReadOnly.xseq` | `calibrate_ball_2` | 65 | None | Baseline/hash bound; host plus offline VM reaches terminal happy path and seeds the Combined trace. | Offline parity checked. |
| 3 | `SUB_CleanroomCombinedWorkflow_Guarded.xseq` | `combined_workflow` | 9751 | None | Exact compiled-order audit retains 30 reviews, eight autofocus starts, all main/retake grabs, Ball 1 `+1500 um Y` then `+1500 um Z`, and final Zoom 6000. Dynamic traces cover start cancellation and the first real review/cancel boundary after exact calibration; active retake/autofocus/evidence regressions pass against hash-identical copied modules. | Offline parity checked without fabricating operator detections. |
| 4 | `SUB_CleanroomOpticalAlignment_Guarded.xseq` | `optical_alignment` | 419 | Schema 10 to 11 and exposure 1000 to 500 substitutions are explicitly listed in the manifest. | Full four-block constant-surface host/VM path: 41 images, 40 composite visits, 232 semantic commands, anchor copy, fixed settings, and terminal evidence. | Offline experimental behavior checked. |
| 5 | `SUB_CleanroomAutofocus_Guarded.xseq` | `autofocus` | 229 | None | Hash-identical module; experimental setup cancellation proves one frame and zero motion. Active regressions cover tied-window failure and cancel-after-move retake behavior. | Offline parity checked. |
| 6 | `SUB_CleanroomCameraOnly_To_1.1.xseq` | `camera_only_1_1` | 107 | None | Host plus offline VM reaches terminal happy path. | Offline parity checked. |
| 7 | `SUB_CleanroomCameraOnly_To_2.1.xseq` | `camera_only_2_1` | 107 | None | Host plus offline VM reaches terminal happy path. | Offline parity checked. |
| 8 | `SUB_CleanroomCameraOnly_To_5.1.xseq` | `camera_only_5_1` | 107 | None | Host plus offline VM reaches terminal happy path. | Offline parity checked. |
| 9 | `SUB_CleanroomCameraOnly_To_6.1.xseq` | `camera_only_6_1` | 107 | None | Host plus offline VM reaches terminal happy path. | Offline parity checked. |
| 10 | `SUB_CleanroomManualSavePosition_ReadOnly.xseq` | `manual_save` | 119 | None | Hash-identical module; experimental cancellation preserves the before/after capture bracket, performs no motion, and creates no archive. | Offline parity checked. |
| 11 | `SUB_CleanroomMoveBothBallsToSafePosition_Guarded.xseq` | `safe_position` | 165 | None | Host plus offline VM reaches terminal happy path with fixed compiled moves. | Offline parity checked. |
| 12 | `SUB_CleanroomMoveToPosition_1.0.xseq` | `move_to_1_0` | 209 | None | Host plus offline VM reaches terminal happy path with fixed compiled moves. | Offline parity checked. |
| 13 | `SUB_CleanroomMoveToPosition_5.0.xseq` | `move_to_5_0` | 209 | None | Host plus offline VM reaches terminal happy path with fixed compiled moves. | Offline parity checked. |
| 14 | `SUB_CleanroomOpticalOptimizationEvaluation_Guarded.xseq` | `optical_evaluation` | 340 | None | Experimental trace completes the first 11-placement profile, records 33 measurement frames plus setup, cancels at review, and restores/verifies the exact origin. Active accept/extend/cancel and normal-restoration tests also pass. | Offline parity checked. |
| 15 | `SUB_CleanroomReplaySavedRun_Guarded.xseq` | `replay_saved_run` | 227 | None | Full replay of a self-contained, validated historical run; stage/settings counts equal `build_replay_plan`, with final-placement choice and recoverable first-move timeout covered. | Offline parity checked. |

All 15 wrapper files are generated from the same template and map to exactly
one registered program. The four retired V22 helper entries are not present.

## Intentional differences from the active system

These differences are deliberate and must remain visible in any later review.

| Area | Active behavior snapshot | Experimental behavior |
| --- | --- | --- |
| Location | Operational `cleanroom code`. | Parallel, self-contained `template yase cleanroom`; no runtime import from active. |
| Entry XSEQ structure | Entry-specific executable control logic. | One universal executable body; files differ only in sequence metadata and literal `entry_id`. |
| TMPython boundary | Multiple entry-specific Python classes and calls. | One repeated call site to `standard_cleanroom_host.StandardCleanroomHost` using commissioned `ParamIn`/`ParamOut`. |
| Callable input surface | Entry-specific declarations. | All wrappers declare the replay-entry input union; irrelevant values are ignored. |
| Workflow representation | Control logic in active XSEQ files. | Baseline-bound JSON compatibility programs interpreted by a closed adapter; they are immutable executable reference data, not runtime memory, and the development compiler is not used at runtime. |
| Persistence authority | Existing module JSON files and evidence trees. | SQLite sessions/actions/observations/revisions/events are canonical. Optical state is passed directly and JSON-checkpointed at start/frame/terminal; other copied interfaces use restored/captured compatibility projections. |
| Restart handling | Entry-specific behavior. | Persist-before-dispatch protocol, idempotent identical receipts, cached terminal results, and absolute-endpoint recovery for redispatched relative moves. |
| Query/capture round trips | Active statement-by-statement TMPython structure. | Contiguous fixed query bundles plus one composite optical capture for four settings-before, one frame, and pose-after. |
| Optimizer contract | Captured active optical program uses schema 10 and exposure 1000. | Schema 11, strategy implementation 4, default `pattern_bracketed_fast`, exposure 500. |
| Strategy inventory | Seven existing algorithms. | All seven retained, with the fast bracketed strategy added and recommended. |
| Fast acquisition | Not present. | 10 or 11 one-frame visits per block; no five-frame burst and no quadratic-corner escalation. |
| Score/ROI handling | Score v2 behavior and prior ROI variability. | Score v2 still drives motion; every frame/sample carries its session ROI digest, and the experimental analysis API rejects unlike-digest raw-score deltas without blocking execution. |
| Saturation and secondary metrics | Existing optimizer evidence. | Intensity, clipping, centroid, blob/bounding-box/fill, residual-weighted axis widths/ratio/orientation, and peak-residual diagnostics are recorded but explicitly nonblocking. |
| Anchor coordinates | Combined evidence exists outside optimizer sessions. | Same-run hash-bound per-ball anchor copy plus complete absolute X/Y/Z and `Y_down`/`Z_relative` outputs; missing source provenance fields remain missing and registration remains `unknown` when not explicit. No shared rigid-transform claim is made. |
| Exposure/illumination | Active captured optimizer exposure 1000; illumination outputs 0. | Experimental optimizer exposure 500; illumination outputs remain 0; 50 ms post-setting delay retained. |
| Deployment | Operational source/package processes exist. | No cutover package, deployment metadata, machine configuration change, or commissioning action. |

## Requirement-by-requirement readiness

| Requirement | Status | Evidence or gap |
| --- | --- | --- |
| Pre-copy active SHA-256 baseline | Implemented | `baseline_manifest.json`; migration scope has 24 unreadable-path caveats. |
| Protected folders remain unchanged | Checked to the available baseline | All 62 individually baselined source files plus machine configuration are byte-identical; the 79-line protected Git snapshot is unchanged. The 24 initially unreadable migration files retain the stated OneDrive caveat. |
| Exactly 15 current entries; no four retired helpers | Implemented and statically checked | Generator inventory, wrapper discovery, entry registry, and program manifest agree. |
| One normalized executable XSEQ body | Implemented and statically checked | Generator conformance normalizes only metadata and literal `entry_id`. |
| Correct interpreter/module/class and callable fields | Implemented and statically checked | Exact interpreter, bare module/class, `ParamIn`/`ParamOut`, `ErrorType`/`ErrorMessage`. |
| Closed machine identifiers and filenames | Implemented and statically checked | Python allowlists plus independent literal YASE branches for ten stages, four analog lines, CAM_12, and one BMP name. |
| Move/wait/timeout/fresh-readback shape | Implemented and statically checked | Literal stage and mode branches; installed wait; timeout receipt; same-stage query. |
| Bundled query/readback round trips | Implemented and exercised | Fixed pose/settings bundles and 40 optical composite captures complete the optical trace in 232 semantic commands. |
| SQLite canonical sessions, revisions, actions, observations, events | Implemented and unit checked | WAL plus `synchronous=FULL`, transactional schema, compressed/hash-verified revisions, unique pending/unhandled actions, and event-chain verifier. |
| Transactional artifact tracking | Implemented | Explicit immutable artifact descriptors and every accepted capture receipt are registered transactionally and idempotently. Existing saved-image bytes remain in the compatibility evidence tree; copied modules do not yet publish every image as a second SQLite descriptor. |
| Domain state and compatibility JSON | Implemented with direct and compatibility adapters | The growing optical state is passed directly through SQLite and survives host restart even when its JSON checkpoint is deleted. Other unchanged copied modules receive experimental-log JSON projections that are captured into the next revision. No module-owned JSON is canonical. |
| Duplicate and conflicting receipt behavior | Implemented and unit checked | Identical duplicate is idempotent; conflicting receipt returns protocol error and no next machine command. |
| Relative move lost-receipt recovery | Implemented and specifically checked | Start pose is captured; initial move is relative; redispatch is the stored absolute endpoint. |
| Settings recovery through fresh reconciliation | Implemented and fault checked | Recovery reapplies the persisted absolute values and validates fresh post-apply readbacks, including an injected external-drift case. No extra pre-read round trip was added. |
| Unacknowledged capture recovery | Implemented and fault checked | Recovery repeats only the unacknowledged grab; two physical attempts produce one accepted observation and deduplicated receipt artifacts. |
| Rich UI launch through `sys.executable` | Retained and checked | Copied UI launchers are hash-identical; cancellation and reopen-after-uncommitted-result behavior have focused coverage. |
| All 15 entry behaviors | Implemented and offline checked | See the inventory audit and final test record. |
| Combined 30-review/eight-autofocus/park/inspection contract | Retained and checked | Exact compiled invariants plus dynamic calibration/start/review boundaries and active retake/autofocus/evidence regressions; no invented full-run detection trace. |
| Fast optimizer visit and acceptance policy | Implemented and unit checked | Synthetic flat, drift, spike, order reversal, and winner/refinement cases exist. |
| One frame per visit and maximum one confirmation | Implemented and checked | The full optical trace records one grab per visit, zero confirmations on the flat surface, and tests the separate promising-candidate path with exactly one confirmation. |
| Historical two-frame/image validation | Implemented and checked | Two exact self-contained BMP fixtures are hash-verified and replay score v2 at the retained ROI. |
| Noiseless, drifting, spiky, and reversed-order surfaces | Implemented and checked | Fast-strategy tests cover all four; every retained legacy strategy and the new strategy also complete the same noiseless hill and refine to 0.25 um. |
| ROI digest and secondary measurements | Implemented and unit checked | Every integrated frame/sample carries the bound digest; the analysis helper rejects a cross-digest delta. Saturation and expanded shape metrics remain nonblocking. |
| Same-run anchor copy and formulas | Implemented and unit checked | Hash tamper and different-run unavailability are covered. A byte-exact finalized Combined anchor and same-run start-preset fixture reproduce the four historical numbers. |
| Active-versus-experimental semantic parity | Checked with layered evidence | All active statements are baseline/hash bound; unchanged domain modules pass 12 selected active regressions, while experimental traces cover happy, cancel, review, restoration, replay, timeout, settings, capture, and evidence boundaries. |
| Restart injection around every command and receipt | Implemented and checked | All eight commands cover restart-before-effect, effect-with-lost-receipt, and receipt-committed boundaries, plus relative endpoint, composite capture, UI, evidence, terminal, malformed, and conflict cases. |
| XML, schemas, regeneration, full offline tests | Passed | Exact results are recorded below. |
| Machine commissioning | Not performed by design | Offline evidence cannot satisfy this item. |

## Boundaries after offline completion

1. The full 30-review Combined happy path was not faked with synthetic role
   detections. Its executable statements and copied domain modules are exact,
   its invariants and first real review boundary are exercised, and the
   remaining end-to-end proof belongs to a separately authorized supervised
   machine trial with genuine operator reviews.

2. Capture receipts and explicit artifacts are in SQLite. Actual saved image
   bytes remain in the existing-style evidence tree unless a copied domain
   module publishes an immutable descriptor; adding those descriptors can
   improve database indexing later without changing motion behavior.

3. The 24 migration files unreadable at baseline remain a OneDrive evidence
   limitation. The exact protected Git snapshot did not change, but an
   all-bytes claim for those files requires successful hydration and a new
   read-only comparison.

4. A dedicated complete offline optical trace took 14.48 seconds in pytest
   (15.08 seconds shell wall time), down from roughly 130 seconds before the
   direct passed-state path; the final full-suite run measured the same test at
   14.75 seconds. It makes 40 one-frame optimizer visits, 41 images including
   setup, and 232 semantic command turns. This is repository timing, not a
   physical-cycle prediction; TestMaster/Python/SQLite timing still must be
   measured during commissioning.

5. Score v2 can still depend on ROI size and spot shape; saturation, clipping,
   illumination state, and laser-power drift remain nonblocking diagnostics in
   this speed experiment. Bounding-box and residual-covariance metrics help
   inspect shape later, but they are not a Gaussian fit, beam-angle measurement,
   spectral analysis, or spectral-graph model. The copied complaints document
   remains the data-quality record, and this refactor is not evidence that the
   physical cause of inconsistent optima has been solved.

## Validation results

| Validation | Final result |
| --- | --- |
| Generator `--check` for all 15 wrappers | Passed; all 15 generated bytes matched the canonical template output. |
| Independent YASE statement/prototype/path audit | Passed: 28 used statement contracts in all 15 wrappers match process-local `prototypes.xml` SHA-256 `7b48f06f...5eab`; exact Goto targets, one bare TMPython target, fixed machine identifiers, expected machine roots, and absence of the old folder name were checked. See `YASE_CONTRACT_AND_PATH_AUDIT_2026-09-04.md`. |
| Normalized wrapper-body equality and fixed-branch assertions | Passed; one normalized body, one bare host target, fixed ten stages/four analog lines/CAM_12/BMP branches. |
| Ruff check/format status for architecture source | Passed for all `standard_cleanroom_*.py`, experimental tools, and tests; copied compatibility modules retain their active formatting. |
| Full `template yase cleanroom/tests` run | Post-rename final pass: 108 tests in 52.75 seconds. The only warning is the repository's pre-existing unknown `cache_dir` pytest option. |
| JSON Schema checks | Passed schema parsing plus schema/version/constant assertions for protocol 1, optimizer 11, strategy 4, anchors, ROI, settings, and visits. |
| XML parse/regeneration checks | Passed for all 15 wrappers. |
| Compiled manifest versus baseline source hashes | Passed for all 15 active source XSEQs and exact `--check` regeneration. |
| Post-build `cleanroom code` comparison | All 62 individually baselined source files matched; protected Git status unchanged. Runtime/log/cache files were excluded by the baseline policy. |
| Post-build `migrations` comparison | Protected Git status unchanged; 24 baseline-unreadable OneDrive files remain outside byte-level proof. |
| Post-build `universal_yase_vm` comparison | Protected Git status unchanged; no file in this tree was edited. |
| Post-build `MACHINE_CONFIGURATION.md` comparison | Byte-identical SHA-256 `861acce0d132c45749416ae3ddb7a26aacb547239624bfa564148ba898970934`. |
| Composite optical E2E capture/command-count result | Passed: 232 commands; 41 grabs total; 40 composite one-frame visits; 48 moves; one initial `set_optics`, one initial `snapshot_settings`, 40 fixed pre-grab setting-readback bundles, and zero standalone 50 ms delays. The host/store was restarted mid-run and the non-canonical state checkpoint deleted. |
| Historical frame and anchor reconstruction | Passed: two self-contained frames replay exactly. Exact anchor SHA `fe3b623c...bb0c9` plus same-run light-in preset SHA `46e9287b...6b88` reconstruct Ball 1 `Y_down +0.0255 um`, `Z -0.1343 um`; Ball 2 `Y_down -0.0009 um`, `Z +0.0151 um`. These are start-preset, not old final-optimizer, coordinates. |
| Selected active-domain parity regressions | 12 passed: retake, autofocus cancel/failure, restoration, review actions, replay final inspection, hashed evidence, and move/wait/query contract. |

## Machine-readiness boundary

Even after every offline item passes, this report must still say
"not commissioned" until a separately authorized machine procedure verifies
the deployed interpreter and module path, JSON statement registration,
TestMaster import behavior, interlocks and limits, axis waits, signs and
velocities, camera/lighting timing, autofocus direction, persistence location,
and supervised first motion.

No such procedure was authorized or performed during this experimental
refactor. No deployment or cutover artifact should be inferred from the files
in this folder.
