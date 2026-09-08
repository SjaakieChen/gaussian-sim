# V24 scope and review notes

- One current cleanroom kernel replaces V23's two alternative deployments.
- Includes the selected September 7 move-back fixes and current decimal-number
  serialization, receipt handling, SQL callback-thread handling and resume tests.
- All 14 production entries use the same kernel body. The 18-axis allowlist
  includes yaw, pitch and roll. The 19 captured velocity presets are owned by
  `standard_cleanroom_kernel_config.json`, with generated wrappers checked
  against it. Hardware drivers, identifiers, limits, global JSON registration,
  TMPython and the system axis-wait subsequence remain installation dependencies.
- A separate standalone axis diagnostic defaults to read-only queries. Its
  motion and return modes have explicit operator inputs and confirmations.
- Per-run working JSON, diagnostics and camera scratch are stored below that
  run's `runtime/<session_id>` folder. Manual archives and SQLite stay shared.
  Debug logs rotate; autofocus and optimization retain their bounded
  initial/final camera snapshots. No global retention policy is introduced.
- The 3D emulator remains in the working repository. Neither its source nor
  its generated sessions are included in this machine deployment package.

No illumination or autofocus algorithm changes were made while packaging V24.
The working source remains authoritative for subsequent development; this is
a frozen snapshot. Existing dated audits are retained as history and do not
advance the last physical verification date.

The new axes, real device geometry, camera-buffer lifetime, TMPython log-handler
redirection, and machine-wide storage usage remain machine-side checks. Starting
fresh SQL is supported, but SQL contains persistent resume and shared state;
see MACHINE_SETUP.md before discarding it.

The separate Optical Optimization Evaluation feature is removed from the working
code and this package at the operator's request. Optical Alignment is retained,
with exact pre/post-removal hashes under
`provenance/optical_alignment_preserved.json`.

Only machine runtime files and the standalone YASE diagnostic are in the
deployment folder. Development tests, tools, compiler sources and historical
fixtures stay in the working checkout and are brought into disposable
validation directories only.
