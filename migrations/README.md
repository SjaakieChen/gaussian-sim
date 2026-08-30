# Retained cleanroom migrations

The working tree retains these self-contained deployment packages:

```text
migration_v18\  frozen audited predecessor
migration_v20\  frozen historical contract-2 package
migration_v21\  current self-contained staged-deployment package
```

All other migration packages and the previous root-level V19 assessment were
removed at the user's request. Git history remains the archive. The ignored
`move back/` directory is a separately ignored local recovery archive; it is
not a tracked migration package and must be checked by its own manifest before
use.

Each retained package contains its own README, byte manifest, Python runtime,
generated XSEQ directories, provenance, and package-local validator. Validate
the selected package before copying it. Deployment must replace both XSEQ
directories exactly rather than overlaying one version on another.

V18 and V20 are retained historical predecessors. V21 is the current
staged-deployment package: synchronize requested active artifacts, update its
package contracts and documentation, run its validator when validation is in
scope, and reseal its SHA-256 manifest. Active development otherwise continues
in `cleanroom code\`.

For active development use [cleanroom code](../cleanroom%20code/README.md). For
machine configuration and recurring YASE/TMPython mistakes use repository-root
[MACHINE_CONFIGURATION.md](../MACHINE_CONFIGURATION.md) and
[COMMON_MISTAKES.md](../COMMON_MISTAKES.md).
