# Retained cleanroom migrations

The working tree retains only these self-contained deployment packages:

```text
migration_v15\  frozen audited predecessor
migration_v16\  frozen Load/Resume package
migration_v17\  latest frozen complaint-fixed package
```

Migration V1 through V14 and the old `move back` snapshot were removed on
2026-08-12. Git history is the archive; do not restore an old bundle as a
current correctness baseline.

Each retained package contains its own README, byte manifest, Python runtime,
generated XSEQ directories, provenance, and package-local validator. Validate
the selected package before copying it. Deployment must replace both XSEQ
directories exactly rather than overlaying one version on another.

Migration packages are immutable snapshots. Active development continues in
`cleanroom code\` and is not copied back into V17; a future deployment package
requires an explicitly requested new migration.

For active development use `cleanroom code\`. For machine configuration and
recurring YASE/TMPython mistakes use repository-root
`MACHINE_CONFIGURATION.md` and `COMMON_MISTAKES.md`.
