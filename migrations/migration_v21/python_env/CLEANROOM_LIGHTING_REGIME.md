# Active Cleanroom Lighting Regime

This document describes the active capture commands in `cleanroom code`. It is
repository configuration, not evidence that the settings have been physically
commissioned on the cleanroom machine.

## Capture presets

Each capture commands exposure and all three illumination channels **once**, on
the way into its first image. The preset is a starting point, not a capture
invariant: once the first image is on screen the panel is operator-owned, so
Retake, the post-autofocus recapture, and the autofocus-failure retake re-enter
after the preset block and command no lighting at all. Autofocus itself issues
no lighting command either.

| Capture IDs | Exposure | Coax | Illu 1 | Illu 2 |
| --- | ---: | ---: | ---: | ---: |
| `2.1.1R/B`, `2.1.2R/B`, `6.1.1R/B`, `6.1.2R/B` | 200000 | 0.05 | 0 | 0 |
| `2.2.1`, `6.2.1` | 10990 | 0.9 | 0.9 | 0.9 |
| `3.1.1R/B`, `7.1.1R/B` | 100000 | 0.2 | 0 | 0 |
| `3.1.2R/B`, `7.1.2R/B` | 200000 | 0.2 | 0 | 0 |
| `4.1.1R/B`, `4.1.2R/B`, `8.1.1R/B`, `8.1.2R/B` | 100000 | 0.2 | 0 | 0 |
| `4.1.3R` | 200000 | 0.2 | 0 | 0 |
| `8.1.3R` | 200000 | 0.2 | 0.9 | 0.9 |
| `4.1.4B`, `8.1.4B` | 75005 | 0.9 | 0 | 0 |

The final inspection image after final placement uses its own preset, taken
from the operator's 2026-08-18 manual save at that pose: exposure 24955, coax
0.3, Illu 1 0.9, Illu 2 0.9. It is a single grab with no Retake or Autofocus
loop, so that preset is applied exactly once.

The setting-settle interval is 200 ms. The same interval is used by the active
workflow, guarded manual-entry, and saved run replay setting paths.

## Readback policy

Requested values and fresh actual readbacks are both recorded for provenance.
Actual values are authoritative evidence of what the machine reported. Every
grab records `initial_requested_preset`, `actual_settings_at_grab`, and
`settings_commanded_this_acquisition`, so evidence never claims the workflow
commanded values the operator actually chose.

An exposure or illumination difference is non-blocking. The active workflow
does not compare lighting differences to a tolerance, retry a capture because
of a difference, ask the operator to acknowledge a difference, or reject a
capture/Retake/Autofocus/replay path because requested and actual
lighting differ. Missing or non-finite readback data can still be rejected as
malformed evidence; that is separate from accepting a finite mismatch.

Saved-run replay uses the settings recorded by the selected historical run. It
does not replace historical settings with the active table above.
