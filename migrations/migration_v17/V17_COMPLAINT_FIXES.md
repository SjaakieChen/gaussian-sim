# V17 Complaint-Fix Contract

This file records the requested behavior carried from the complaint-fixed
working tree into Migration V17. Complaint numbers not listed were either
explicitly ignored or had no requested implementation.

| Complaint | V17 meaning and implementation |
| --- | --- |
| 1, 2 | `1.0` and `5.0` finish at the trusted saved calibration Y plus 5000 um. The elevated routing point remains saved Y plus 20000 um. |
| 3 | Active workflow, autofocus, role-default, run-evidence, and manual-save contracts use schema 3. Schema-2 operational payloads are not accepted or rewritten. |
| 10 | Retake carries every explicitly confirmed role into the new review as an editable seed. |
| 11, 21, 26 | A Preview control is shown only when the next operation moves a tower or camera. The final fine-placement preview is attached to `4.1.4`/`8.1.4`, immediately before movement. No movement means no Preview control. |
| 12 | A zoom-only next step is described in the UI as the next zoom value rather than receiving a movement preview. |
| 15, 22 | Unique autofocus peaks continue automatically while the interval halves. At 50 um spacing a unique peak completes automatically. Multiple peaks pause and ask whether to stop or continue; Continue selects the tallest measured peak and resumes with the halved interval. |
| 17 | Coarse top, coarse side, and applicable measurement previews display the physical scale used by the calculation, including 500 um top rectangle/ball references and the 150 um side rectangle reference. |
| 19 | Autofocus selection is a simple rectangular box; the exact interior of that box is scored. |
| 20 | No separate change; complaint 19 supplies the accepted interaction. |
| 25 | Accepting the selected detection advances to and opens the next unconfirmed required role. |
| 27 | For both balls, coarse Machine Z aligns the ball center with the accepted top-view laser rectangle bottom line. The obsolete chip-edge role is not detected or used. |
| 29 | After both ball placements, the final inspection pose is Camera X -37467.750, Camera Y -44196.750, Camera Z -97566.750, and Zoom 1000.000 um, followed by a fresh image and inspection UI. |
| 30 | Manual Save Position uses schema 3, current names, final position `9.0`, and a `custom` choice whose operator-entered name becomes the archive label. |

The complaint pass adds no new motion-distance or maximum-step guard. Existing
YASE validation, readback, and operator-confirmation ownership remains intact.
