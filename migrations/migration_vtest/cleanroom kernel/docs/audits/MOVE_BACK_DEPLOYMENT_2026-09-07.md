# September 7 move-back deployment into the working kernel

The working source is now `cleanroom kernel`. The latest recovery source is
`migrations/move back`, labelled **V23 working state after controlled optimizer
restoration**, dated 2026-09-07. The preceding renamed working copy at
`migrations/cr_v23_20260907T184944` already matches all **165 deployment files**
byte-for-byte. The active kernel was the earlier template implementation and
still lacked several fixes made during the September 7 cleanroom session.

The kernel retains its universal YASE wrapper architecture. Relevant newer
runtime changes and compiled workflows were deployed into it. The obsolete
`cleanroom code` directory was not recreated. No hardware was operated.

## Recovery and per-file evidence

Before replacing any file, the 12 affected runtime/program/metadata files were
copied into `migrations/kb_20260907T204854`. Every backup was checked against the
original, and every deployed source was checked against `SHA256SUMS.csv`.
The prior compiler is backed up there as well.

[`MOVE_BACK_DEPLOYMENT_2026-09-07.json`](MOVE_BACK_DEPLOYMENT_2026-09-07.json)
records the backup location, before/source/deployed hashes, source package
inventory, exclusions, source reconstruction, and validation outcomes.
The archive itself was left unchanged. Operational JSON, old SQLite sessions,
and restricted machine configuration were not injected into runtime memory.

## Recovered behavior

- SQLite operations open and close their own connections, fixing the recorded
  cross-thread TMPython callback failure while retaining transaction boundaries.
- Manually drawn autofocus lines can supply the autofocus rectangle seed, so
  the button no longer depends solely on an automatic yellow proposal.
- The optimizer starts with exposure 10000, records fresh exposure-normalized
  scores, and handles saturation alone by bounded exposure reduction and retry.
  The committed endpoint check uses the recorded September 7 0.2 um tolerance.
  These are recovered machine-session changes, not newly guessed settings.
- The matching optical alignment/evaluation programs, optimizer schema, lighting
  documentation, and offline VM exposure default were deployed together.
- The separate generator/conformance work repairs integer `milliseconds`,
  `wait_timeout_ms`, and choice `selected_index` serialization in all 15
  universal YASE wrappers. The move-back
  contains the corrected wrappers but omits their template generator; simply
  copying archived XML would therefore have allowed later regeneration to
  reintroduce the bug.
- The current adapter also rejects undefined variables, unsupported move/sync
  modes, missing or mismatched axis waits, nonintegral/out-of-range U32 timing,
  and relative-endpoint overflow. Its four-axis optical query now retains the
  intended stage list. These subsequent validation fixes are recorded
  separately from initial source-copy identity.

## Self-contained compilation

The old compiler depended on the now-absent `cleanroom code` folder. All 15
direct workflow inputs now live in
[`reference_data/compiled_program_sources`](../../reference_data/compiled_program_sources/README.md).
They are development inputs, deliberately outside the callable wrapper folders.

Thirteen were recovered from the retained V23 direct package with the exact
hashes already in the compiled manifest. The two missing optical inputs were
rendered in memory from the captured September 7 direct generator. Using its
original CRLF newlines reproduced the exact recorded source SHA-256 values and
all 377/350 statement records. Their source provenance is retained alongside
them. No generated universal wrapper was compiled as a compatibility workflow.

`tools/compile_active_xseq_programs.py --check` now validates exact regeneration
using those local inputs. All executable program JSON remains identical to its
selected source; the program manifest's descriptive source-root label now names
the durable local input directory.

## Corrected archive inconsistency

Both archived `measurement_plan.json` files said the optimizer post-setup settle
time was **0 ms**. The captured Python source, direct generated sequence, and
lighting document agree on **50 ms**. The two active metadata files were
regenerated from the recovered Python source and now agree on 50 ms. Their
intentional difference from archived metadata is recorded in the JSON audit.
The original source bytes remain recoverable in the package and backup.

## Evidence gaps to review tomorrow

1. The checksum manifest contains 246 files / 161,148,295 bytes. **235 files
   could be read and passed their size/hash checks; there were no readable-file
   mismatches.** Eleven selected optimizer-evidence JSON files remain unreadable
   with Windows error 380, “The cloud operation is invalid.” Extended-path reads
   and a retry failed while OneDrive was running. All 165 deployment files were
   readable and hash-verified. The JSON audit lists the 11 unavailable paths.
   Consequently this report does not claim full-package integrity verification.
2. The newest package's manual-save library contains only
   `layout_placeholder.json`. Its manifest contains no fiducialized, safe, or
   `simcal_*` manual-save records. All three operational JSON documents were
   searched recursively for those names and contained none. The user's stated
   geometry can guide the emulator, but this archive does not supply the
   requested numerical fiducial/safe calibration pair.
3. The package labels `20260907T113031_rewrite_2` as selected commissioning
   evidence with three procedures and zero archived captures. One stored
   procedure still has a `running` status, while the operational vision memory
   describes a completed workflow and points to final-placement files that are
   not in this package. Treat these as incomplete archive evidence, not a
   reconstructed complete run or live process state.
4. Restricted INI/I/O/process files, binary panels/VI files, legacy initialization
   and process examples, four retired direct workflow entry points, and old
   migration/diagnostic tools remain archived. They are not required inputs to
   the kernel's universal host and are not copied into the callable runtime.
5. The archived V23 validation record itself reports an inventory failure and
   an active capture-delay assertion failure. Archive hashes do not erase those
   recorded failures. The kernel is checked against its current source and
   tests separately; the sealed historical migration package was not resealed.

## Local checks completed for this deployment

- 165/165 source deployment-file hashes verified.
- 12/12 original-file backups and initial source-copy hashes verified.
- 15/15 direct workflow sources match their recorded compiled-source hashes.
- Exact compiler regeneration passed for all 15 entries.
- Protocol/store/host recovery tests: **42 passed**.
- Dedicated cross-thread callback regression and exact regeneration test:
  **2 passed**.
- Measurement-plan policy checked against the recovered 50 ms Python constant.
- Full working-kernel suite: **118 passed in 335.75 seconds**, including the
  complete 44-placement evaluation, 133 captures and restored origin, optimizer
  orderly-abort restoration, retained replay, and real-wrapper conformance.
  Run with `-o faulthandler_timeout=600`: the repository's usual 120-second
  hard timeout is too short for this complete evidence-writing evaluation.
- Independent 3D bridge checks: **60 passed**, covering signed motion/scale,
  pinned reference purity, token/origin/host checks, invalid inputs, traversal,
  queued commands, camera PNGs, real wire-choice labels, and paused-effect Step.

The full kernel run began before a subsequent narrow correction to the
test VM's fault simulation. The final supplement passed **69 focused tests**,
including **24 new fault cases**: `failed_before_effect` leaves simulated
effects untouched, `failed_after_effect` applies them, and `indeterminate`
requires an explicit `apply_effect` Boolean. Existing protocol/store/host and
composite-capture tests also passed, as did syntax compilation. The JSON audit
retains the original deployed source hash and separately records the final VM
source hash tested by this supplement. The full run must not be represented as
having loaded an edit made after it started.

The broader emulator and actual-wrapper receipt tests are documented by the
conformance work. These local checks establish repository behavior. They do not
establish physical clearances or commission TestMaster motion.
