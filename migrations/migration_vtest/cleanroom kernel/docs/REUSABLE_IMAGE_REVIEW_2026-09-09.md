# Reusable image corner review

`python_env/plate_vision.py` proposes an outline and a visible corner from a
saved camera image. `python_env/image_review.py` shows that image in a real Tk
process and returns the operator's decision. Neither module imports the
emulator, moves a stage, captures an image or performs autofocus. The calling
program owns those actions and their durable sequence.

## Pixel contract

```python
proposal = detect_plate_corner(image_path, expected_corner="bottom_left")
answer = review_image(image_path, proposal, work_dir=review_revision_dir,
                      title="Review base corner 1", request_id="corner_1")
```

Coordinates are original image pixels, with x increasing right and y
increasing down. No image coordinate is interpreted as a machine coordinate.
The detector accepts `top_left`, `top_right`, `bottom_left` or `bottom_right`.
It does not assume plate size, camera orientation, magnification or a physical
coordinate transform.

The proposal contains `schema_version`, `status`, `image_size`,
`expected_corner`, `outline`, `corner`, `metrics`, `candidates` and `reason`.
`status` is `detected`, `ambiguous`, `not_found` or `manual`. An ambiguous or
unsupported image has no selected outline/corner. Passing `outline=` supplies
a manually drawn polygon in image pixels and bypasses detection.

The detector separates light/dark surfaces in both polarities, then checks
convex outline area, solidity, boundary contrast and robust noise. Its ranking
score is **not a probability**. Low contrast, unsupported shapes and similarly
supported competing outlines require manual review. A plate clipped by the
camera frame can still have one visible physical corner: vertices within
three pixels of the frame boundary are excluded from corner selection. This
prevents a cropped image boundary being mistaken for a plate corner. Manual
outlines must be simple polygons of 3–64 vertices with a visible interior
corner; self-crossing and degenerate outlines are rejected.

This is a general image-space proposal, not a trained plate identity detector.
The operator must confirm the intended surface and corner before a caller
uses the result. Real illumination, occlusion, reflections and plate texture
can require drawing or another capture. A fully clipped corner is not inferred.

## Native review and retries

The UI displays the original image with the proposed outline and selected
corner. It supports drawing a polygon, undoing points, clearing the outline
and selecting or adjusting its corner. It returns one of:

| Button | `action` | Meaning to the caller |
| --- | --- | --- |
| Accept | `accept` | Use the validated returned outline and corner |
| Retake | `retake` | Request another capture |
| Retake with autofocus | `autofocus` | Perform the caller's autofocus sequence, then capture |
| Cancel, Escape or window close | `cancel` | Stop this review without accepting geometry |

Every result also contains `outline`, `corner`, `expected_corner` and `source`
(`detected` or `manual`). Only acceptance returns geometry. The dialog never
implicitly accepts its initial proposal or a partially drawn outline.

`_image_review_subprocess_runner.py` uses Tk in its own main thread, matching
the machine configuration's native UI requirement. Deploy the runner alongside
the two modules and register it through the kernel's generic UI-runner
manifest when the caller uses supervision. Review completion has no built-in
operator time limit.

The caller supplies a writable `work_dir` for each distinct review revision.
`request_id` is a stable filename-safe token, not a fresh UUID on every retry.
The request binds the exact image bytes, proposal, title and image dimensions;
the response must match that request hash. Repeating a completed request
returns its saved answer without reopening the dialog. Reusing the same
directory/token for a changed image or proposal is rejected. A failed native
review remains an error on retry; it never becomes an accepted answer. Use a
new review revision for a deliberate new capture or recovery attempt. This
does not promise physical command idempotence or concurrent reviews with the
same request token.

## Validation

Focused tests exercise all four visible corners of partially clipped noisy
surfaces, blank and competing outlines, unstructured noise, smooth illumination,
manual geometry validation, operator intents and request/result recovery.
The native Tk button checks run hidden and verify action wiring; they do not
replace visual inspection in the actual operator flow. Synthetic pixel tests
do not establish camera calibration or physical machine commissioning.
