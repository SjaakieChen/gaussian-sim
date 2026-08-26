# Retained cleanroom migrations

The working tree retains only these self-contained deployment packages:

```text
migration_v18\  frozen audited predecessor
migration_v20\  current self-contained staged-deployment package
```

All other migration packages and the previous root-level V19 assessment were
removed at the user's request. Git history remains the archive. The ignored
`move back/` directory was deliberately cleared when V20 was sealed; do not
mistake its local presence for a validated recovery snapshot.

Each retained package contains its own README, byte manifest, Python runtime,
generated XSEQ directories, provenance, and package-local validator. Validate
the selected package before copying it. Deployment must replace both XSEQ
directories exactly rather than overlaying one version on another.

Migration packages are immutable snapshots. V18 remains unchanged. Active
development continues in `cleanroom code\`; a future deployment package
requires another explicitly requested migration rather than editing V20.

For active development use `cleanroom code\`. For machine configuration and
recurring YASE/TMPython mistakes use repository-root
`MACHINE_CONFIGURATION.md` and `COMMON_MISTAKES.md`.
