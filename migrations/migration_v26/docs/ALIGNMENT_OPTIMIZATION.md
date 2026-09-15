# How the alignment optimization works

Presentation notes, checked against the working `cleanroom kernel` Python source through **15 September 2026** (version-7 robust searches and unchanged version-6 compass searches). This describes the repository implementation; it is not a new machine-run validation. Diagrams are schematic.

## 1. Start, remembered positions, and saved results

The optimizer starts after coarse placement/manual light-in. It tries to increase the camera signal by adjusting **Z1, Y1, Z2, and Y2** on the two ball towers. Camera position, zoom, and tower X are not search variables.

In setup, **last run** means a previous optimizer invocation under the current named placement run. **Last successful run** supplies the saved best position; an aborted invocation does not replace it. The upcoming optimizer invocation has not started yet.

| Starting option | Current implementation |
| --- | --- |
| **Current position** | Start where the machine is now, with no startup repositioning. Fresh readbacks become this attempt's saved start. |
| **Use last run's starting position** | Request the latest saved optimizer starting pose, including the existing ten-axis restoration, then record the fresh actual start. |
| **Use last successful run's best position** | Restore the last successful endpoint's saved tower X/Y/Z coordinates, then record a fresh actual start. Camera and zoom keep their current positions. |

Choose an algorithm and draw or reuse the light-spot **ROI** (region of interest). Starting from current or best replaces the run's saved-start pointer after a fresh readback; individual attempts retain their own start evidence. Selecting an option alone does not move a stage; submitting the setup starts the requested operation.

An unavailable saved position is disabled with its reason visible in setup. An invalid saved starting position or ROI blocks only that saved-start option: Current position and a valid saved Best remain usable with a newly drawn ROI. Saved-start movement readbacks remain diagnostic; the fresh actual readback supplies the new start. These setup changes were checked on 15 September 2026.

The separate **Move to best position only** button restores the verified best
X/Y/Z tower coordinates and finishes after fresh position checks. It requires no
ROI or algorithm selection, leaves exposure and lights at their current values,
and preserves the saved start and best records. The setup preview is still
captured before the dialog opens; move-only performs no subsequent optimizer
captures, scoring or search. Its movement and final readbacks remain in the
normal kernel command/receipt audit.

### Startup movement order

Both balls complete their lateral moves before either ball changes height:

- **Last run's starting position:** Camera X/Z, Ball 1 X/Z, Ball 2 X/Z,
  Zoom, Camera Y, Ball 1 Y, Ball 2 Y.
- **Last successful run's best position**, including **Move to best position
  only:** Ball 1 X/Z, Ball 2 X/Z, Ball 1 Y, Ball 2 Y. Saved X targets come from
  the successful endpoint's full machine snapshot, so starting elsewhere in X
  does not leave either ball at the wrong X coordinate.
- **Current position:** no startup move.

Each requested stage move uses the existing serial YASE move/wait/readback
sequence. Axes already at their target are skipped under the existing position
tolerance. Y moves go to their saved targets; this adds no preliminary lift,
clearance waypoint, pause or new guard. Ordinary search and abort movement keep
their existing order.

Storage has two parts, relative to `cleanroom kernel/python_env/`:

```text
log/standard_cleanroom_state.sqlite3        Active working/recovery state and small indexes
log/cleanroom_run_evidence/<run_id>/
  kernel_sessions/<session>.json.gz        Archived final state and command/receipt audit
  optical_optimization_pre_position.json   Saved start for this named run
  optical_optimization_best_position.json  Published successful endpoint
  procedures/optical_optimization/<attempt>/
    actual_start_position.json            This attempt's actual start
    final_endpoint_score.json             Fresh final score and position evidence
    ...                                   Measurements, decisions, retained images
```

## 2. What is one block?

A **sample** is one measured placement with **two fresh images**. A **block** is one local search round around a fixed centre, at one step scale. Repeated measurements at the same coordinates still count as samples.

The new default, **Robust full-neighborhood search**, scans all 80 neighboring
four-axis directions at two radii, revisits the centre after every eight probes,
and compares up to three candidates twice in opposite orders. It independently
checks the selected winner again and tries a confirmed runner-up if needed.
Successful moves keep the current step; two failed full scans are required
before halving it. See the [full robust-search sequence and costs](cleanroom%20kernel/docs/ROBUST_OPTIMIZERS_2026-09-15.md).

The following smaller block describes the four existing compass algorithms:

```mermaid
flowchart TD
    A[Measure centre: 2 images] --> B[Probe plus and minus one step in four directions]
    B --> C[Measure centre again]
    C --> D[Probe selected or all outer radii]
    D --> E[Measure centre again]
    E --> F[Choose candidate; measure it twice independently]
    F --> G[Measure original centre once more]
    G --> H{Candidate gain exceeds noise threshold in both checks?}
    H -->|Yes| I[Accept candidate as next centre]
    H -->|No| J[Keep centre; halve step or stop at minimum]
```

Each measurement box means a two-image sample; the two candidate checks therefore use **four images**. Centre revisits reveal brightness drift during the block. A three-second abort countdown precedes applying a block decision; otherwise it continues automatically.

For example, an adaptive block uses **14–18 samples / 28–36 valid images**, depending on whether it adds outer probes. Balanced and individual-ball blocks use **22 samples / 44 images**. Exposure retries add captures.

## 3. How are the next positions chosen?

The paired algorithms probe four directions. For a positive one-step probe of size `s`:

| Direction | Z1 | Y1 | Z2 | Y2 | Meaning |
| --- | ---: | ---: | ---: | ---: | --- |
| Z common | +s | 0 | +s | 0 | Both balls move together in Z |
| Z differential | +s | 0 | −s | 0 | Balls move oppositely in Z |
| Y common | 0 | +s | 0 | +s | Both balls move together in Y |
| Y differential | 0 | +s | 0 | −s | Balls move oppositely in Y |

The negative probe reverses every sign. These are four ways to explore the same four-dimensional position space. The software executes the required stage moves serially, then measures.

| Algorithm | Rough behavior |
| --- | --- |
| **Robust full-neighborhood search** — default | Test all 80 nonzero combinations of −1/0/+1 on the physical axes at radii s and 2s. Compare up to three repeatedly measured candidates; require two failed full scans before refinement. |
| **Robust wide search with recovery** | At 2 um steps, test the same 80 directions at radii s, 2s, 3s and 4s. Use two radii at finer scales, then one coarse recovery cycle before finishing. |
| **Adaptive paired compass** | Test ±s in all four modes. Add ±2s in at most two modes where measurements show a promising gain or directional contrast. |
| **Balanced two-radius compass** | Always test ±s and ±2s in all four modes. More coverage per block, with more measurements. |
| **Wide multiscale compass** — experimental | At the initial 2 µm scale, test ±s, ±2s, ±3s, and ±4s: up to ±8 µm per participating axis from the centre. Later scales use two radii. |
| **Individual-ball compass** — experimental | Test ±s and ±2s on Z1, Y1, Z2, and Y2 separately, moving one ball axis at a time. |

Adaptive/balanced can combine supported directions into a candidate; a combination of multiple modes is scaled to stay within one step per physical axis. Otherwise they test the best measured candidate. Wide/individual use a directly measured candidate. **Every candidate must pass fresh screening and confirmation**—a predicted or once-bright position is insufficient. There is no fitted Gaussian surface or analytical gradient driving these searches.

Both robust options use directly measured candidates. Their polling includes
single-axis and mixed two-, three-, and four-axis positions. The wide robust
option extends to ±8 um per axis from its current centre at the coarse scale.

## 4. Grayscale, border background, and the score

The camera image is read in grayscale. The selected ROI should contain the whole light spot plus a dark margin:

```text
             Selected rectangular ROI
    +-----------------------------------+
    | BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB |  B = outer border band
    | BBB                           BBB |      used as background
    | BBB          light            BBB |
    | BBB          spot             BBB |  Keep the spot out of B
    | BBB                           BBB |
    | BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB |
    +-----------------------------------+
```

The border width is **10% of the shorter ROI dimension**, at least one pixel. For each image:

```text
background = median grayscale value in the border
signal     = sum of ALL ROI pixels − (background × number of ROI pixels)
score      = signal / freshly measured camera exposure
```

Higher is better. Background subtraction stays signed; negative pixels are not individually clipped away. The sample score is the **median of its two frame scores** (for two values, their average). This is camera brightness per exposure, not calibrated optical power. Bright-blob detection is diagnostic, not the motion objective.

### Exposure halving is separate from step halving

The optimizer starts from the **current camera exposure readback**. After setup it turns all three illumination outputs off and waits **50 ms**, without writing an initial exposure value. The exposure measured before setup becomes this attempt's normalization reference; each captured frame still uses its own fresh exposure readback for scoring. These exposure numbers are camera-setting values; no time unit is assumed here.

Any ROI pixel at **255** makes that frame saturated and unusable. The controller reduces exposure to half the smaller of the measured and current commanded values, waits **50 ms**, and retries the pending frame. Already-valid frames can be kept because each score uses its own measured exposure.

The exposure floor is **50**, with at most **16 reductions**. If recovery reaches that floor during searching, it ends probing and starts final-position selection. Unrecoverable saturation during final measurements causes controlled cancellation. Exposure normalization cannot recover information from a saturated image.

## 5. Noise, step halving, and the final step

There are three sources of uncertainty:

1. **Border variation:** pixel spread in the border estimates sensor/background uncertainty, including uncertainty in the background subtraction.
2. **Two-frame fluctuation:** disagreement between frame scores estimates short-term variation. The code uses `1.4826 × MAD`, where MAD is the median absolute deviation from the median. With two frames, raw MAD is half their absolute difference.
3. **Repeated-position variation:** centre revisits and repeat candidate measurements reveal drift and poor repeatability across the block.

The optimizer compares **log(candidate score / drift-adjusted centre score)** against approximately **three times the combined uncertainty**. Centre brightness is interpolated between reference measurements in acquisition order. Both candidate checks must clear their thresholds.

The robust engines estimate drift variation from their frequent centre
revisits and repeat noise separately for each candidate. An unstable rejected
candidate therefore does not hide the evidence for another candidate.

```mermaid
flowchart LR
    A[2.0 µm] -->|No confirmed gain| B[1.0 µm]
    B -->|No confirmed gain| C[0.5 µm]
    C -->|No confirmed gain| D[0.25 µm]
    D -->|Two consecutive failed blocks| E[Finish search]
```

A confirmed gain normally moves the centre and keeps the same scale. In the
existing compass algorithms, a failed block halves the step; at **0.25 µm**,
two consecutive failed blocks stop the search. The existing wide compass can
also halve after a successful move when its selected radius is inside the
scanned boundary. The robust engines always retain scale after a gain and
require two failures at every scale. Wide robust search adds its one coarse
recovery cycle after unsuccessful fine scans. Success resets the failure count.

Thus, frame fluctuation affects step reduction **through the confidence test**; it is not a direct “images differ → halve step” rule. The 0.25 µm value is the minimum search scale, not a guarantee of final positioning accuracy. Composed candidates can have smaller individual-axis components.

## 6. Finishing and things that can go wrong

Search is capped at **176 measured placements** for the existing compass,
**2,400** for robust full-neighborhood search, or **3,600** for robust wide
search. A block is not started unless its full worst-case size fits. Normal
completion then freshly compares up to three distinct finalists: the saved
start, the strategy-confirmed position, and the highest observed position.
Each gets two samples in counterbalanced order. Statistically tied results
favor less movement from the saved start.

The winner is moved to and measured once more before publishing the best-position record: **at most seven additional samples** beyond the search. Endpoint/restore checks use **0.2 µm per-axis tolerance**. Finishing can select the start if no improvement is convincingly better; it does not prove a global optimum.

| Condition | Effect |
| --- | --- |
| No detectable light | A nonpositive two-frame score at an off-centre probe cannot qualify as an improvement. At a block centre, or an unusable final endpoint, it triggers controlled cancellation. |
| Saturation / invalid exposure | Retry with reduced exposure where possible; otherwise stop/finalize or cancel as described above. Nonpositive exposure is invalid. |
| Operator abort | Orderly cancellation requests restoration of the committed start. The countdown is not an emergency stop. |
| Missing run, invalid ROI/state, missing image/readbacks, unreferenced stages, or invalid velocity | Setup/protocol rejection or runtime error; an interrupted or failed hardware operation does not guarantee restoration completed. |
| Spot touches border, leaves ROI, or background changes | Can bias the score without triggering an error. Keep the ROI and background meaningful throughout the scan. |

Controlled cancellation restores the saved start and does not publish a new successful best. Camera-setting readback differences and changing setting timestamps are currently **recorded as diagnostics**, rather than rejected merely for differing from commanded/earlier values.

The [15 September saved-start dispatch fix](cleanroom%20kernel/docs/FOCAL_LENGTH_AND_YASE_MOTION_2026-09-15.md)
allows the existing ten-axis saved-start sequence through the native dispatcher,
using camera, alignment and Zoom velocity presets. Ordinary search/best moves
remain on Z1/Y1/Z2/Y2. Requested-versus-observed motion remains diagnostic,
including unchanged or partial readbacks; no new motion threshold or stop was added.

## 7. Viewing scans and final history

The three-second popup shows the current scan and accumulated history, with
Abort below them. The plots fit the window and stack vertically on narrow
windows. Final history has separate tabs for the current block, physical
history, measured Z/Y slices, and score/four-stage traces.

In physical history, **wheel** zooms around the pointer, **drag** pans freely,
and **Fit** restores the complete scan. Clicking inspects a measurement;
repeat clicks cycle overlapping measurements. In the current scan, clicking
a cell opens all its measured values in a scrollable details window. These
controls do not pause the production countdown.

See [15 September UI fixes and desktop checks](cleanroom%20kernel/docs/OPTIMIZER_HISTORY_UI_2026-09-15.md).

## Source pointers

- [Search algorithms, block order, confidence test, and step schedule](cleanroom%20kernel/python_env/cleanroom/domain/optical_strategies.py)
- [Image score and background uncertainty](cleanroom%20kernel/python_env/cleanroom/domain/optical_scoring.py), [shared scoring/settings constants](cleanroom%20kernel/python_env/cleanroom/domain/optical_contracts.py)
- [Sample aggregation, exposure recovery, saved positions, and finalist selection](cleanroom%20kernel/python_env/cleanroom/programs/optical_alignment.py)
- [Executable optical workflow and initial settings](cleanroom%20kernel/python_env/cleanroom/programs/optical.py), [setup choices](cleanroom%20kernel/python_env/cleanroom/services/ui/optical_dialogs.py)
- [SQLite host](cleanroom%20kernel/python_env/standard_cleanroom_host.py), [working-state cleanup and durable evidence](cleanroom%20kernel/docs/SQL_STATE_AND_RETENTION_2026-09-14.md), [implementation checklist](TODO.md)

Older notes mentioning seven optimizers, three frames, a 1,600-sample limit, or forced initial exposure 1,000/10,000 do not describe the current executable settings above. Combined's per-view capture recipes are separate and retain their configured exposure and illumination values.
