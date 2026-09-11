# Experimental parity rebase report

Date: 2026-09-06

Scope: repository-only rebase of `template yase cleanroom` onto the current
active optical contracts. No physical machine command, TestMaster import, or
migration/deployment action was performed.

## Outcome

The universal-wrapper architecture is retained, but its optical compatibility
payload is no longer the September 4 schema-11 speed experiment:

| Layer | Current template result |
| --- | --- |
| Compiled XSEQ programs | All 15 regenerated from current active XSEQs; every override list is empty. |
| Optical optimizer | Active schema 12, score definition 3, implementation 5. |
| Strategy inventory | Only adaptive paired compass and balanced two-radius compass. |
| Optical evaluation | Active schema 4 two-radius, four-mode, 44-placement protocol. |
| Optimizer persistence | Active behavior plus the template-only SQLite passed-state bridge. |
| Recognition/review/workflow | Final active files copied byte-for-byte after the detector redesign. |
| Offline review resources | Standard/reference images, role setter, demo launcher, placeholder map, and requirements copied exactly; authority/run corpora deliberately remain external evidence. |
| Universal wrappers | Existing 15 schema-1 wrappers retained and regeneration-checked. |
| Historical baseline | `baseline_manifest.json` kept byte-for-byte unchanged and treated as dated evidence, not current parity. |

The unused `standard_cleanroom_optimizer.py`, its schema-11 contract, the
template-only anchor helper/contract/fixture, and tests that advertised the
retired algorithms were removed. The dated September 4 reports were not
rewritten; this report supersedes them for current behavior.

## Evidence completed during the rebase

- Compiler generation and immediate `--check`: 15 entries verified.
- Universal XSEQ generator `--check`: all 15 wrappers verified.
- Full template suite with the separately owned detector-copy assertion
  deselected: 92 passed, 1 deselected. The dedicated assertion then failed
  only on `cleanroom_rb_vision.py` while the root task was still editing that
  detector.
- Schema-4 evaluator universal-wrapper replay: passed with all 44 placements,
  132 measurement frames plus the setup frame, and exact origin restoration.
- Schema-12 optimizer universal-wrapper replay: passed through an adaptive
  compass block, a SQLite host restart after deleting the JSON projection, and
  an orderly abort restoring the committed pre-position.
- Compatibility projection writes now use the same bounded 20-attempt, 50 ms
  `PermissionError` retry pattern as the active atomic writers. A deterministic
  test covers a transient two-attempt Windows/OneDrive lock.

After the optical rebase, the finalized active recognition detector, review UI,
and workflow were copied byte-for-byte into the template. Their exact-copy and
replay checks are part of the final V23 validation rather than the intermediate
92-test result above.

## Current intentional divergence

- `python_env/cleanroom_optical_alignment.py` differs only for the private
  universal-host passed-state constants and load/persist hook. Optical scoring,
  strategies, saved-position semantics, tournament, endpoint selection, and
  evidence behavior come from active schema 12.
- The universal host, protocol, store, adapter, and virtual machine remain
  template-only architecture components by design.

## Commissioning boundary

All results above are offline repository evidence. They do not establish safe
machine limits, correct physical signs, real camera/illumination timing, valid
flux on unsaturated hardware frames, or a commissioned coupling-mode model.
