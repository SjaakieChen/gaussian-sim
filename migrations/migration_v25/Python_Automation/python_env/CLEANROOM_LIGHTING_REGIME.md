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

The standalone optical maximizer first takes fresh readbacks of exposure and
all three illumination channels, then opens its algorithm/ROI/start setup UI
using the current live preview. Choosing the current manual light-in position
saves no position immediately. On the first operation-loop readback—after any
selected restore has completed—the actual ten-stage start and editable ROI are
committed as that run's pre-optimization position. Choosing the saved
pre-position on a later invocation restores its complete ten-stage pose in the
fixed serial order; recorded live lighting values remain evidence and are not
replayed. Only after the operator accepts the UI,
YASE commands
initial exposure 10000 and Coax, Illu 1, and Illu 2 all to 0, then waits 50 ms
before entering the optimizer loop. Cancel leaves the lighting unchanged. The separate
common/differential profile evaluation does not apply this optimizer preset.

Every optimizer and evaluator frame records the fresh exposure readback used to
normalize the background-subtracted integrated ROI signal. That normalization
does not turn the camera into a calibrated optical-power meter. In the optimizer,
a frame rejected solely because the selected ROI contains saturated pixels
causes exposure to be halved, followed by a 50 ms settle and a retry of the same
pending frame. Valid frames already collected for that three-frame sample are
preserved. Repeated saturation can halve exposure again, down to a 1.0 floor and
no more than 16 reductions.

The comparison score remains `background-subtracted integrated counts / fresh
measured exposure`. This is equivalent to scaling raw signal back to the initial
exposure: a half-exposure frame receives an approximately `x2` raw-signal
normalization. History/review plots, final evidence, and table exports therefore
continue to compare one score definition while recording the actual exposure and
normalization factor used for each sample.

The optimizer additionally requires finite fresh exposure/illumination values.
Requested-versus-actual values and setting-change timestamps are retained as
diagnostic evidence, but their normal hardware quantization or timestamp refresh
does not reject an otherwise valid frame. Any invalid camera score is retained as
rejected evidence. Saturation alone follows the bounded exposure-retry policy;
other invalid reasons, mixed invalid reasons, and saturation that cannot be
reduced further cause an automatic restore to the committed pre-position followed
by cancellation. A rejected frame cannot publish a new best.

Purpose-specific setting-settle intervals are 100 ms for ordinary captures and
the first guarded manual-position image, and 50 ms for final inspection,
optimizer post-setup, and each saturation exposure reduction.
Stage waits, safety timeouts, exposure durations, and autofocus timing remain
separate and were not shortened by this change.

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
