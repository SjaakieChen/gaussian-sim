# Slower optical optimizers for more thorough search

Implemented on 15 September 2026 in the current `cleanroom kernel` package.
These are offline-validated algorithms for the next cleanroom trial. No
physical-machine deployment or new optical accuracy claim is included.

## What to select

| Setup choice | Search around each accepted centre | Search sample ceiling |
| --- | --- | ---: |
| **Robust full-neighborhood search** — default/recommended | All 80 nonzero combinations of −1, 0, +1 on Z1/Y1/Z2/Y2, at one and two step radii | 2,400 |
| **Robust wide search with recovery** | Same directions; one, two, three and four radii at the 2 um scale, one and two radii at finer scales. A coarse recovery cycle follows unsuccessful fine scans. | 3,600 |

At the initial 2 um step, the first option probes up to **±4 um per axis**
from the block centre; the wide option probes up to **±8 um per axis**.
These are local extents around the current accepted centre, not absolute
travel limits. Accepted moves can move that centre over successive blocks.
Choose the wide option when the additional coverage and time are appropriate.

The four existing compass algorithms remain selectable with their unchanged
version-6 decisions and 176-sample ceiling. The new algorithms identify
themselves as version 7. Saved version-6 sessions and valid best-position
records remain compatible. The setup budget changes with the selected option.

## Why the earlier searches can settle in the wrong region

The current-source audit reproduced these decision paths:

- Adaptive polling can decline to look at the second radius when nearby
  probes look flat or worse, even when a better outer peak exists.
- Adaptive/balanced composition can combine individually useful directions
  into a worse candidate. A failed candidate leads directly to a smaller step
  without checking another already measured direction.
- The existing wide compass can halve its step immediately after accepting
  a point inside the scanned boundary, before repolling its new centre.
- The fixed compass directions do not sample every mixed four-axis direction.
  A separate narrow peak can sit between those lines.

These are demonstrated algorithm limitations; they do not establish which
one occurred on the physical machine without the actual run evidence.

## Exact decision sequence

1. Measure the block centre. Poll the complete neighborhood in opposite pairs,
   returning to the centre after every eight probes. Order changes across blocks.
2. Rank the directly measured, detectable positions using drift-corrected
   log-score comparisons. Select up to three distinct candidates.
3. Revisit each candidate in forward order and then reverse order. Every
   candidate visit is followed by a new centre measurement.
4. Compare both independent revisits against their surrounding centre
   measurements. Use the existing three-sigma criterion, with frequent-centre
   drift residuals and repeat noise for that particular candidate. A bad
   candidate does not inflate the uncertainty of unrelated candidates.
5. Screen the leading confirmed candidate again, return to centre, confirm the
   candidate, and return to centre again. If it fails, repeat this final check
   for the other confirmed candidates before rejecting the block.
6. Accept only a directly measured candidate that passes both final checks.
   Use its actual readback pose as the new centre and **keep the same step**.
7. Require **two consecutive unsuccessful complete blocks at the same scale**
   before halving: 2 → 1 → 0.5 → 0.25 um. Any accepted improvement resets that
   failure count. The ordinary robust option stops after two failures at 0.25 um.
8. The wide option then returns to the 2 um search scale at the same accepted
   centre for one recovery cycle. A confirmed gain resumes coarse searching
   and later refinement; two unsuccessful recovery blocks finish the search.
   That recovery cycle is offered only once per invocation.

```mermaid
flowchart TD
    A[Complete four-axis neighborhood scan] --> B[Revisit up to three candidates in both orders]
    B --> C{Candidate passes final independent checks?}
    C -->|Yes| D[Move to its actual measured pose; keep step]
    D --> A
    C -->|No| E[Try another confirmed candidate]
    E --> C
    E -->|All candidates exhausted| F{Two failed complete scans at this step?}
    F -->|No| A
    F -->|Yes| G[Halve step, or finish/recover at minimum]
```

The terminal finalist comparison and endpoint measurement still run through
the existing workflow. Abort retains its three-second popup and restoration
path. Exposure normalization/halving, stage dispatch and diagnostic readbacks
retain their existing policies. No motion guards, pauses, or confirmations
were added. Integer focal length is separate from the optimizer's fractional
0.25 um movements.

## Cost and display

A full-neighborhood block uses 160 distinct off-centre probes. With centre
returns, all three candidates and final fallbacks, its maximum is **205
samples / 410 valid frames**. A wide block at 2 um uses 320 probes and at most
**385 samples / 770 valid frames**. Successful first-candidate blocks use at
most 197 or 377 samples. Rejected/retaken frames add captures.

The ceilings above count search samples; the final comparison and endpoint can
add up to seven samples. Hardware timing has not been measured for these new
algorithms. They are intentionally much slower than the existing compass.
The existing image-retention policy still keeps the initial and latest camera
snapshots plus metadata for every frame, rather than retaining every full image.

Current-scan panels now expand to fit 5×5 and 9×9 inner grids without overlapping
adjacent Ball-2 panels. Axes and inspection retain their coordinate meanings;
history retains the responsive Fit/pan/zoom controls.

## Synthetic comparisons

The deterministic benchmark includes 0.2% sample-scale perturbations and a
gradual multiplicative brightness drift. Scores below are the underlying
synthetic objective, excluding the injected drift. Each of six algorithms was
run on each of three cases: **18 complete comparisons**.

| Case | Existing adaptive | Robust neighborhood | Robust wide |
| --- | ---: | ---: | ---: |
| Narrow better peak at (+4,+4,+4,+4), initial smaller peak | 1.05, 70 samples | **3.05**, 1,741 samples | **3.05**, 3,027 samples |
| Unequal serial-coupler sensitivity | 1.005, 112 samples | **1.005**, 1,938 samples | **1.005**, 3,224 samples |
| Rotated four-axis peak | 1.005, 118 samples | **1.005**, 1,938 samples | **1.005**, 3,224 samples |

All four earlier algorithms stayed at the smaller peak in the diagonal case.
The new algorithms reached the known peak in all three cases. These finite
synthetic cases test the intended failure modes; a finite grid can still miss
a peak between samples or outside its scanned area and does not guarantee a
global optimum on a real coupling surface.

The new core tests additionally cover a false 100× poll spike, a winner that
drops during final confirmation, successful runner-up fallback, repeated
failed scans, successful/unsuccessful coarse recovery, censored probes,
unchanged actual readbacks and JSON resume at every pending request.
Integration checks cover version/budget compatibility, setup selection,
schema-12 records and nonoverlapping current-scan panels.

Verification totals: **165 distinct targeted tests passed**, including 12 new
core tests and 24 new integration/schema/layout tests, plus the existing
optimizer, saved-start/fractional-motion and popup/history checks. One setup
test hit a transient Tk library-load error in the combined run; the referenced
file was present and both the isolated rerun and a grouped setup rerun passed.
Six schema checks used the
already installed MiniConda interpreter because the repository environment
does not contain `jsonschema`; no environment packages were changed.

Final release review: shortlist ranking now considers candidates that clear
their existing improvement threshold before filling unused slots with other
probes. Previously, three nearby probes with large uncertainty could displace
a stable measured improvement, causing unnecessary repeat/refinement instead
of searching around that winner. Both robust engines now follow the stable
winner in this regression. **24 robust and strategy-parity tests passed**;
budgets, thresholds, motion transport and tie-breaking within each group remain
unchanged.

Run the synthetic comparison from the repository root:

```powershell
.\.venv\Scripts\python.exe 'cleanroom kernel/tools/benchmark_robust_optimizer.py' --noise
```

Implementation: [registry and unchanged compass engines](../python_env/cleanroom/domain/optical_strategies.py),
[robust engines](../python_env/cleanroom/domain/optical_robust.py),
[workflow](../python_env/cleanroom/programs/optical_alignment.py).

Design reference: the distinction between finishing a trial-point list and
stopping at its first improvement is also described in the official
[NOMAD opportunistic-evaluation documentation](https://nomad-4-user-guide.readthedocs.io/en/latest/AdvancedFunctionalities.html#eval-opportunistic).
The implementation here is a custom measured-grid strategy, not NOMAD/MADS.
