# Square push authoring example

This is an explicitly synthetic experiment, not a physical machine recipe.
The sample is excluded from the default production registry.

Copy both files from `python_env` into a project's Python folder and append
`entry.json` to that project's `python_env/program_entries.json` entries list.
Copy `SUB_cleanroom_manual/SUB_DemoVisionPushSquare.xseq` into its YASE folder.
The host and emulator load the same manifest; no changes to their code are
needed for further programs. The example uses the existing Pillow, NumPy and
OpenCV dependencies, alongside the optional `program_api.py` helpers.

The example uses a rough camera/tower setup, measures camera X/Z pixel response
with two 1 mm dithers, detects the square and visible tower from pixels, then
moves in 0.2 mm increments while measuring each frame. Each tower must produce
approximately 1 mm of visible square displacement before withdrawing.
Retake choices capture a new frame without clearing saved measurements.

SQLite stores the program phase, command queue, measurements, calibration,
retake count and push results in the invocation's `domain_state`. Python does
not need to remain running between turns. This sample does not yet provide
named memory shared between separate invocations.

The camera response measurement applies to the square surface at the current
camera pose and zoom. It is not a focal-height or head-contact calibration.
Changing the camera pose or zoom manually after calibration can invalidate the
measured image Jacobian; Retake captures another image without automatically
remeasuring it. Only exposure was manually changed in the live test so far.
That can affect detection quality, but does not establish support for changing
camera geometry during the run.
Stage directions and the approximate head regions are fixture configuration.
All finer displacement and completion decisions use images. The experiment
stops on missing/ambiguous square detection, unobserved tower, unexpected
displacement, substantial occlusion, or exceeding 40 increments per tower.

In the emulator, enable `scenes/square_demo.json` in the pinned scene. It adds a
2 mm red cube once; subsequent runs and restarts retain its actual position.
The synthetic model is limited to axis-aligned horizontal contact. It has no
friction, inertia, rotation, grasping, falling, object/object collision or force
feedback. Its successful run establishes software integration only.

## Verified results — 9 September 2026

The isolated real-host integration test passed twice. Each execution completed
102 turns, 39 captures, one Retake and 15 increments per arm. The
image-measured pushes were 997.639 um for Tower 1 and 1001.432 um for Tower 2;
the saved synthetic square ended at approximately X = -0.003653 mm.
The test uses the real host, SDK and vision code with a virtual machine, checks
both tower contacts and persisted measurements, and writes
`square_demo_evidence.json` in its test output directory.

The broader kernel verification passed 112 checks using offline TestMaster
doubles and 22 experimental/readiness checks. The standalone compatibility
target is Python 3.11.11, not an exact Python 3.11.0 environment. These are
offline results and do not commission hardware or prove physical force,
friction, occlusion, collision or camera-calibration behavior.

Live standalone Run 51 also completed with status `done`, session
`sim-25320af40f124934a5e991b4ef0e0787`. Browser interaction exercised Start,
choice dismissal, exposure 1000 to 1200 through Apply, Show choice, Retake,
Measure, both tower Push choices and Finish. A browser refresh mid-run did not
stop execution. The final saved square X was -0.003653338306980558 mm, with
world revision 22. The Program JSON popup correctly showed **Not used** and
the actual `square_push.py` source. All 94 frontend `*.test.js` tests passed.

The installed emulator was subsequently stopped and restarted in a new Python
3.11.11 process. Before/after evidence exactly matched positions, analog
settings, world state, active run ID, phase/status, SQLite program memory and
summary, and all 39 captures. Timeline browser navigation from run 51 to 50,
turn 101 to 100 and step 1 to 2 of 7 kept the selected step stable and changed
no live positions, outputs or world state. The retained report is
`evidence/square_ui_run51_20260909/report.json` in the standalone installation.

Seven negative-vision checks also passed: blank frames, two similar red squares,
edge clipping and malformed transfer are rejected. Real-host bad captures
produce a durable error, no further command, no pending action and no move in
SQL; stages, settings and world state remain unchanged. Reopening the host
and repeating the receipt retain the error without motion.

Restarting a completed run is distinct from interruption during a push or
losing its contact receipt. Those scenarios, and changes to camera pose/zoom
after image calibration, remain outside this demonstration's verified scope.
