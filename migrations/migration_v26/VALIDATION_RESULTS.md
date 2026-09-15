# Migration V26 validation — 15 September 2026

**920 distinct automated checks passed** across the release suites below.
Repeated tests in the fresh storage run are counted once in this total.

| Check | Result |
| --- | --- |
| Broad kernel + optical alignment/heatmap/strategy suite | 912 passed; 6 skipped |
| Fresh final storage/host/recovery/concurrency suite | 121 passed; 0 skipped |
| All six optimizer schema/version/budget cases | 6 passed; 0 skipped |
| Native registration validation | 15 callable Python programs; no production XML interpreter |
| Current wrapper generator check | All 15 wrappers current |
| Independent YASE contract audit | 15 wrappers; 27 statement signatures; 159 serialized round trips; 18 axes; 19 velocity presets |
| Repository runtime dependency check | `python -m pip check`: no broken requirements |
| Copied package runtime and hash check | Passed in isolated Python: 168 sealed files plus the manifest; 15 program imports; 159 offline serialized round trips |

The six schema tests are skipped in the repository virtual environment because
it does not contain `jsonschema`. All six passed separately in the existing
MiniConda interpreter. That interpreter emitted an unknown pytest configuration
option warning; no dependencies or environments were changed.

The final storage suite was run fresh after the last JSON type-comparison
adjustment. It includes 13 new cases covering stale passive/cancelled/failed
sessions, legitimate updates, atomic conflicting saves, restart and legacy
compatibility, and preservation of boolean/integer/floating-point JSON values.

## Bugs fixed during the final review

1. Robust optimizers could shortlist noisy nearby non-improvements ahead of a
   stable measured winner. Candidates clearing their existing improvement
   threshold now get priority. Both robust engines confirm and follow the
   stable winner in the added complete-block regression tests.
2. Cancelling or completing an older session could overwrite newer shared run
   and calibration references. Unchanged documents are no longer republished;
   deliberate stale writes use the existing atomic memory-conflict error path.
   Failed handlers cannot publish in-place uncommitted changes.

No motion guards, thresholds, pauses or confirmations were added by these fixes.

## Test discrepancies resolved

The first broad attempt could not collect three tests importing a retired
migration-only analysis helper. Those tests now verify production ROI binding
and rejection of a mismatched saved ROI on resume.

The next broad run found eight outdated expectations: two read compacted SQL
state instead of its verified archive, five assumed immediate plate moves
before the current pose readback, and one omitted the new robust module from
software-provenance hashes. Tests now exercise those current contracts, keep
explicit fractional current exposure, and verify retained/changed Zoom behavior.
The subsequent broad run and final focused suites pass.

## Commands and evidence

From the repository root, the broad command was:

```powershell
.\.venv\Scripts\python.exe -m pytest 'cleanroom kernel/tests' 'tests/test_cleanroom_optical_alignment.py' 'tests/test_cleanroom_optical_heatmaps.py' 'tests/test_cleanroom_optical_strategies.py' -q --durations=8
```

Temporary directories, pytest caches and JUnit reports were redirected outside
OneDrive. Local report names are `release-final-20260915c.xml`,
`release-storage-final-20260915.xml` and `release-schema-20260915.xml`, under
the release operator's `.local/gs-tests` directory. Reports are not machine inputs.

Fresh storage coverage comprises `test_compatibility_memory_concurrency.py`,
`test_protocol_store_host.py`, `test_terminal_state_retention.py`,
`test_run_storage.py`, `test_archived_host_recovery.py`,
`test_prestart_workflow_memory.py` and `test_program_memory.py`.
Schema coverage uses `test_robust_optimizer_integration.py -k schema`.

## Package verification

The source manifest identifies exact copied working-tree bytes. The package
manifest verifies inventory, sizes and SHA-256 hashes, including validator and
documentation. Run `python -I -B validate_package.py --runtime` in this folder
to also import the copied programs and execute the offline serialized YASE
contract checks. No repository checkout imports are needed.

Publication uses an isolated clone of the personal GitHub repository. Only
`migrations/migration_v26` is staged, and every staged Git blob is compared with
the local package before commit. The final release response reports the pushed
commit after remote `master` and local HEAD have been compared.

## Scope of proof

These are repository, hidden Tk control, synthetic workflow and package checks.
No new physical-machine or live cleanroom trial was performed. Earlier visible
popup interaction and optimizer synthetic benchmark evidence are retained in
the accompanying source documentation, not rerun or represented as new physical
proof here. The colleague's reported missing-motion issue remains unconfirmed
until the installed version and actual run/readback evidence are identified.
