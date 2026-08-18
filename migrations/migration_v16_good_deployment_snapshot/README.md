# Known-good V16 deployed source snapshot

This directory preserves the 76 deployment files from
`migrations/move back/deployed_snapshot` at Git commit
`39f4e78684ffaf65eddcb1365d4fd39d3eaec1a6` (`v16 back fixed version works
very well!`). It is an immutable recovery snapshot, not the current cleanroom
implementation and not authorization for machine motion.

The snapshot deliberately excludes the old V16 complaint reports, saved-run
archives, machine-context copies, and other move-back packaging material. Its
payload contains only the deployed cleanroom runtime, generated data and XSEQ
files, images, panel settings, and deployment tools.

`SOURCE_TREE_SHA256SUMS.csv` validates the exact bytes retained here from the
Git source tree. `ORIGINAL_DEPLOYED_SHA256SUMS.csv` preserves the 76 hashes
recorded when the live snapshot was sealed. Git normalized line endings in 22
text files before commit, so those original machine-byte hashes cannot all be
reconstructed from Git; the source content and the original hash evidence are
both retained explicitly instead of claiming false byte identity.

Validate the retained snapshot with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_migration_v16_snapshot.py -m "migration_v16 and not manual and not machine" --basetemp .pytest\tmp\migration-v16-snapshot
```

Do not edit files in this directory in place. Active development belongs in
`cleanroom code/`; a new deployable package requires a new migration.
