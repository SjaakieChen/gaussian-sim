# Retained cleanroom migrations

The working tree retains only these self-contained deployment packages:

```text
migration_v15\  frozen audited predecessor
migration_v17\  frozen complaint-fixed predecessor
migration_v18\  latest frozen intended cleanroom package
```

The known-good V16 deployed source payload is retained separately at
`migration_v16_good_deployment_snapshot\`. It is an immutable 76-file recovery
snapshot from commit `39f4e78`, not a current package.

Migration V1 through V14 and the superseded V16 staging package were removed
from the working tree. Git history is the archive; do not restore an old bundle
as a current correctness baseline. The ignored `move back/` directory is
recovery/evidence material, not a retained deployment package.

Each retained package contains its own README, byte manifest, Python runtime,
generated XSEQ directories, provenance, and package-local validator. Validate
the selected package before copying it. Deployment must replace both XSEQ
directories exactly rather than overlaying one version on another.

Migration packages are immutable snapshots. Active development continues in
`cleanroom code\` and is not copied back into V18; a future deployment package
requires another explicitly requested migration.

For active development use `cleanroom code\`. For machine configuration and
recurring YASE/TMPython mistakes use repository-root
`MACHINE_CONFIGURATION.md` and `COMMON_MISTAKES.md`.
