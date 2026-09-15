# Optimizer popup and history UI checks

Checked on 15 September 2026 against the working `cleanroom kernel` source.
All desktop interactions used a synthetic offline preview: 128 measurements,
eight blocks, 40 history panels, and 2/1/0.5/0.25 um steps.

## Problem and changes

The previous history renderer used a fixed 1400 x 1050 drawing area. Its Fit
action reused that area, and its translation clamp prevented meaningful
panning. In the desktop check, Fit left history offscreen and a 250-pixel
drag moved the drawing only about two pixels.

- History now fits all physical cells into the actual available canvas.
  The plot boundary expands with the window.
- Wheel zoom keeps the point under the pointer stationary. Dragging pans
  freely, including from blank space. Fit restores all history; Home also
  fits when the plot has keyboard focus.
- Point inspection follows the transformed geometry. Repeated clicks cycle
  overlapping measurements. The conflicting double-click Fit shortcut was
  removed.
- The three-second popup reserves space for its header and Abort button.
  Current scan and history appear side by side in wide windows and stack in
  narrow windows. Both renderers resize to their available space.
- Current-cell hover text stays short. Clicking opens the complete measurement
  stack in a scrollable, read-only details window. This window is nonmodal and
  does not pause the countdown.
- Final-history headers wrap. Current scan, history, measured Z/Y slices, and
  score/stage plots resize with the window. Auxiliary plots have numeric ticks
  and axis labels, with their complete curves and legends visible.

Coordinates, score normalization, cell grouping, repeated samples, accepted
traces, and fractional optimizer motion retain their existing meaning. This
change adds no motion guards, confirmations, or production pauses.

## Actual desktop interaction evidence

| Check | Observed result |
| --- | --- |
| Open final history and press Fit | Entire 128-sample history visible. |
| Inspect final fine cell, wheel-zoom to 173%, drag, inspect again | Same normalized score 0.165 and same four offsets; zoom preserved the pointed-at position and dragging moved the view freely. |
| Press Fit after navigation | Whole history restored. |
| Restore maximized window | Plots resized and remained complete. |
| Open all four final-history tabs | Current cells, history, both Z/Y slices, and score/four-stage curves visible with labels and bottom action. |
| Click current cell | Both repeated measurements displayed with their coordinates; Close details returned to the plot. |
| Inspect held offline countdown | Both complete plots and Abort button visible. |
| Click Abort in held offline countdown | Returned `{"action":"abort","resolution":"operator"}`. |
| Run ordinary three-second preview | Returned `{"action":"continue","resolution":"timeout","timeout_ms":3000}` with no stderr output. |
| Close final history | Returned `{"action":"close"}`. |

The held preview is a tool-only way to inspect a short-lived window. The
production countdown remains exactly 3000 ms. Automated real Tk checks also
cover smaller clients, including 800 x 720 stacked countdown and 780 x 620
review windows, navigation after resize, and a 100-measurement details stack.

## Tests

Verification: **36 passed** across the heatmap, real Tk viewport, responsive
popup/current-cell, auxiliary plot, and serial Abort regression checks.

```powershell
.\.venv\Scripts\python.exe -m pytest `
  tests/test_cleanroom_optical_heatmaps.py `
  'cleanroom kernel/tests/test_optimizer_history_viewport.py' `
  'cleanroom kernel/tests/test_optimizer_responsive_review_ui.py' `
  'cleanroom kernel/tests/test_optimizer_history_aux_plots.py' `
  tests/test_cleanroom_optical_alignment.py::test_three_second_abort_restores_committed_pre_through_serial_moves -q
```

Offline preview commands, run from the repository root:

```powershell
.\.venv\Scripts\python.exe 'cleanroom kernel/tools/preview_optical_history.py' --mode history
.\.venv\Scripts\python.exe 'cleanroom kernel/tools/preview_optical_history.py' --mode countdown
.\.venv\Scripts\python.exe 'cleanroom kernel/tools/preview_optical_history.py' --mode countdown --hold-countdown
```

Implementation: [optical_dialogs.py](../python_env/cleanroom/services/ui/optical_dialogs.py).
The obsolete history-translation helper and fixed-size constants were removed
along with their optimizer imports. No machine deployment or physical motion
was performed.
