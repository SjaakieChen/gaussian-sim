# Building programs from reusable Python operations

Design proposal, 2026-09-09. **This document adds no runtime or editor.**

Recommend one path: make the existing operations reusable across programs, give developers a small authoring builder that generates ordinary Python, then put a visual editor over that same generator. The deployed result remains a registered `step(context)` Python function, called by the current host and universal YASE command loop. An ordinary handwritten Python program continues to need only that existing interface.

## What exists today

The source was inspected against [MACHINE_CONFIGURATION.md](../../MACHINE_CONFIGURATION.md). The current wrapper, interpreter, camera transfer path and native Tk subprocess boundary stay under their existing owners.

| Implemented building block | Current owner | Reuse boundary |
| --- | --- | --- |
| Commands, serial moves, durable phases, run files and named memory | `program_api.Program`, `command`, `move`, `capture`, `choice` | Optional helpers over the existing `EntryDecision` contract. `shared` reads a record; `publish` uses its observed revision to reject conflicting replacement. |
| Captured image plus measured pose | `camera_operations.advance_capture` | Archives actual bytes with a hash and brackets the capture with camera-axis reads. Settings are read separately by callers. |
| Bounded autofocus | `autofocus_operation.start_autofocus` / `advance_autofocus` | Stateful coarse/fine Camera_Y search driven by receipts and image scores. The operation state is serializable; no suspended Python stack is required. |
| Outline proposal and native review | `plate_vision.detect_plate_corner`, `image_review.review_image` | Pixel geometry and operator action; the dialog itself performs no camera movement or autofocus. It is a corner-review interface, not yet an arbitrary feature/ROI editor. |
| Image response, tracking and plate fit | `camera_operations.image_jacobian`, `track_reviewed_corner`, `center_correction`, `fit_plate` | Image processing uses pixels and measured motion. Plate fitting has a specific four-corner contract. |
| Camera-derived light measurement | `cleanroom_optical_alignment.analyze_optical_frame` / `summarize_sample` | Existing optical-alignment functions, not a standalone `measure_light` operation. They retain exposure, saturation, signal and uncertainty evidence; aggregation requires three fresh frames. |
| Five-point search and step reduction | `peak_scan.centered_targets` / `analyze_batch`, used by `cleanroom_autofocus` | An existing autofocus policy. It halves spacing around a defensible peak and handles outside/ambiguous peaks. Its autofocus thresholds are not general light-search limits. |
| Complete plate workflow | `plate_calibration.step` and `program_blocks` | Working composition, but several blocks share plate-specific keys such as `corner_index`, `config` and `focus_runs`. They are not yet freely interchangeable blocks for other applications. |

The light score is signed background-subtracted ROI signal divided by exposure. It is a camera signal proxy, not calibrated optical power. Extracting it must preserve invalid/saturated samples, weak-signal flags, uncertainty and image evidence rather than returning only a number.

## Three authoring options

| Option | Concrete author experience | Output and tradeoff |
| --- | --- | --- |
| **1. Reusable Python operations** | A developer composes `capture`, `focus`, `review`, `measure_light`, `scan` and `publish` operations. A non-coder configures an existing program using named fields and units. | Lowest additional machinery. New flow structure still needs a developer. Generic review, light measurement and scan wrappers are proposals; current capture/focus primitives provide their starting point. |
| **2. Fluent Python authoring** | A developer writes a short sequence such as `capture.then(review).on("retake", capture)` and a bounded repeat. Parameters and data connections are checked before generation. | Proposed authoring-time builder generates readable `step(context)` code with explicit phases/branches. Useful for review and templates; it is not itself a non-coder interface. No builder or generic graph interpreter is needed on the machine. |
| **3. Visual authoring that generates Python** | A non-coder adds cards, chooses axes and measured results from dropdowns, connects named outcomes and sets bounded repeats. Clicking a card reveals only its inputs, output and failure behavior. | Proposed editor uses option 2's generator and operation catalog. Saving produces ordinary Python as the authoritative program source. No executable JSON program, separate workflow database or emulator-specific execution route is introduced. |

For options 2 and 3, the editable source is a restricted, readable subset of generated Python. The editor can reopen that subset; arbitrary handwritten logic remains editable in a code editor, with a clear read-only presentation in the visual tool. Avoid silently rewriting Python the editor cannot understand. Register the resulting module/function through the existing registry and generate its usual YASE wrapper.

## The shared operation contract to extract first

These are **proposed Python-level conventions**, carried in existing domain state and command receipts; they add no required host fields for unrelated programs.

- Each operation owns a small named state record, consumes only its own pending receipt, and returns a machine command, a completed result/outcome, or cancellation/error. A generated successor starts with no previous operation receipt. Persist the step and operation state, not a generator, callback closure, Tk object or open file handle.
- Give connections meaningful types: `Captured image`, `Reviewed feature`, `Focus result`, `Light sample`, `Scan result`, `Verified pose`. Image pixels, controller positions, speed and zoom are distinct fields with units. An outline cannot connect directly to a stage target without a measured image-to-axis conversion.
- Keep application geometry in application operations. Extract `capture`, `focus` and review orchestration from plate-specific state; keep `fit_plate` and plate corner order as plate operations. A separate detector may later reuse the review shell without inheriting plate geometry.
- A shared review operation owns the whole cycle: **capture → propose → native UI → fresh axes and settings → interpret answer**. Retake captures at the current pose; autofocus-retake starts from freshly read Camera_Y. Camera or zoom changes invalidate dependent image response/focus. Light-setting changes invalidate measurements that require comparable lighting. Every actual UI completion, including Cancel, passes the readback boundary; repeated delivery of the same completed request does not invent a new answer.
- Let a measurement operation declare what must stay fixed and what may vary. A light scan holds ROI, exposure/illumination and unrelated axes consistent; a Camera_Y focus scan deliberately varies Y. Retain requested and measured positions and setting-change evidence. Do not silently restore stale coordinates after manual positioning.
- Keep unfinished samples, review state and progress in run-owned durable state. Publish a named record only after the program's explicit verification step; cancellation retains the preceding result. Artifacts use `Program.files`, avoiding user-built absolute paths and long filenames. Memory revisions remain storage mechanics hidden from routine authoring.

## Plate example

The current **implemented** path is:

```text
Confirm base plate → repeat four corners:
  approach → capture → autofocus → capture → review
  → measure pixel response → correct → capture and track
  → verify final focus and centering → remember this corner
Fit plate → move to fitted center → capture → verify readback → publish
```

The proposed visual editor would present this as a **Repeat four plate corners** card containing Capture, Focus, Review and Center cards. Review has visible `Accepted`, `Retake`, `Autofocus` and `Cancel` branches. Center includes its existing correction budget and the tracking-failure route back to Review. A separate **Verify and save calibration** card exposes the final center proof and the name `calibration.plate.base`.

This is a smaller presentation of existing behavior, not permission to remove its readbacks, repeat/zoom checks or retained evidence. The current `program_blocks.review_corner` is the reference for the manual-movement boundary. The developer remains responsible for making those plate-specific blocks explicit about their inputs before exposing them as a general catalog.

## Scan and step-size example

The following is a **proposed** light-scan template. It uses symbolic values supplied by the selected experiment; it invents no stage, travel range, velocity, settling time or minimum useful step.

```text
Review ROI → fresh axes/settings → save measured starting pose
Choose axis, half-range, initial step, minimum step, speed and sample budget
Repeat within the range and budget:
  select bounded candidate positions around the current measured center
  move → wait/read actual position → measure three fresh light frames
  compare complete measurements, including uncertainty and validity
  supported improvement: move to and verify that measured candidate
  no supported improvement: reduce step using the selected policy
  uncertain evidence or changed conditions: stop/review without publishing
Fresh endpoint measurement and readback → publish verified scan result
```

The author selects **Light signal** as the measurement rather than writing image-analysis code. For focus, the author selects the existing bounded **Autofocus** operation instead. A general scan wrapper would reuse acquisition and measurement operations; it must not assume the existing autofocus peak rules are suitable for noisy optical alignment. The existing optical optimizer also has comparison/finalist policies that should be reused deliberately rather than replaced by “take the largest number”.

Make step reduction visible as an outcome: for example, “No supported improvement → halve step, no smaller than minimum”. Its factor is a chosen search policy, not a machine fact. Retain current step, measured center, pending target, samples and remaining budget in state so reopening the host resumes the same experiment. The editor should preview the worst-case placements and frame count before saving; repeating reference samples and endpoint checks must count toward that budget.

If an operator moves while a scan review is open, first read the new pose/settings. The review must explicitly continue from that new measured center or end the scan; do not compare new samples against old ones without checking the required conditions. A setting or ROI change starts a new comparable sample group. Previous evidence stays inspectable.

## Recommended stages and acceptance checks

1. **Extract operations and document their inputs/outcomes.** Start with the plate's capture/focus/review pattern and the optical measurement functions. Add a second, small scan composition to expose hidden plate assumptions. Keep current program results and receipt semantics unchanged.
2. **Generate ordinary Python from a small authoring builder.** Support sequence, named outcomes, bounded repeats and typed connections. Generated code is reviewable and uses the same `Program`/`EntryDecision` contract. There is no new deployed execution engine.
3. **Add the desktop visual editor.** Use the same catalog and generator, initially offering Plate calibration and Bounded scan templates. Show brief card labels, units and a flow preview; expose detailed evidence on demand. The editor configures authored procedures, not the emulator's physical geometry.

Before calling an operation reusable, check it in two programs and through receipt retry/host reopening. Before calling a generated program equivalent, compare its actions, fresh-read ordering and committed memory with the handwritten version. Include Retake, autofocus-retake, manual movement/settings changes during review, invalid/noisy samples, cancellation and exhausted budgets. Finally exercise the actual production Tk windows in the independent emulator. These checks establish software behavior; they do not change the physical verification recorded in MACHINE_CONFIGURATION.md.
