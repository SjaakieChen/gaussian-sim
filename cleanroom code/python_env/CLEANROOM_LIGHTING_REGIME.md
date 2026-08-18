# Active Cleanroom Lighting Regime

This document describes the active capture commands in `cleanroom code`. It is
repository configuration, not evidence that the settings have been physically
commissioned on the cleanroom machine.

## Capture presets

Every capture boundary commands exposure and all three illumination channels,
including live-pose captures, Retake, and the fresh capture path before
Autofocus.

| Capture IDs | Exposure | Coax | Illu 1 | Illu 2 |
| --- | ---: | ---: | ---: | ---: |
| `2.1.1`, `2.1.2`, `6.1.1`, `6.1.2` | 200000 | 0.05 | 0 | 0 |
| `2.2.1`, `6.2.1` | 10990 | 0.9 | 0.9 | 0.9 |
| `3.1.1`, `3.1.2`, `7.1.1`, `7.1.2` | 200000 | 0.2 | 0 | 0 |
| `4.1.1`, `4.1.2`, `8.1.1`, `8.1.2` | 100000 | 0.2 | 0 | 0 |
| `4.1.3` | 200000 | 0.2 | 0 | 0 |
| `8.1.3` | 200000 | 0.2 | 0.9 | 0.9 |
| `4.1.4`, `8.1.4` | 75005 | 0.9 | 0.9 | 0.9 |

The setting-settle interval is 200 ms. The same interval is used by active
workflow, Retake, Autofocus, Resume, Load Run, guarded manual-entry, and saved
run replay setting paths.

## Readback policy

Requested values and fresh actual readbacks are both recorded for provenance.
Actual values are authoritative evidence of what the machine reported.

An exposure or illumination difference is non-blocking. The active workflow
does not compare lighting differences to a tolerance, retry a capture because
of a difference, ask the operator to acknowledge a difference, or reject a
capture/Retake/Autofocus/Resume/replay path because requested and actual
lighting differ. Missing or non-finite readback data can still be rejected as
malformed evidence; that is separate from accepting a finite mismatch.

Saved-run replay uses the settings recorded by the selected historical run. It
does not replace historical settings with the active table above.
