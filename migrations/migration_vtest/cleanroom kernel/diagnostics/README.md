# Standalone YASE axis test

Open [SUB_TestAxisActions_Standalone.xseq](SUB_TestAxisActions_Standalone.xseq)
in YASE for the existing Python_Automation process. This is a direct TestMaster
diagnostic, separate from the 15 production kernel wrappers. It needs no
TMPython module, JSON bridge, camera, lighting, or machine velocity variables.
Motion uses the existing `SUB_SYS_AxisWaitFinishList` helper.

The new axes have **not been physically verified here**. This file is intended
to collect that evidence one axis at a time. It shares the kernel's axis names
and installed statement signatures but does not claim to test the entire
Python/kernel round trip.

## First run: read only

At the top of the sequence, edit the **Default value** fields of the six
`DeclareStrParam` / `DeclareNumParam` statements, then save and reopen the
on-disk file. In a standalone run, TestMaster uses these defaults. If called as
a subsequence, the caller supplies these six parameters instead.

| Input | Shipped default | Meaning |
| --- | --- | --- |
| Axis to test | `Align_Yaw1` | Exact axis name from the list below |
| Mode [0=read only, 1=relative out and absolute return] | `0` | Default never reaches MoveStage |
| Signed relative delta [native units] | `0` | Enter the intended small signed excursion for this axis |
| Explicit speed [native units per second] | `0` | Enter a reviewed speed for this axis; no preset is read |
| Maximum permitted excursion [native units] | `0` | Operator's excursion bound; absolute delta must not exceed it |
| Readback tolerance [native units] | `0` | Nonnegative tolerance, smaller than the delta magnitude; zero requires exact readback |

With mode 0, the sequence queries the selected axis's fiducial flag, absolute
position and `User offset`, retaining the vendor's QueryStage messages. It also
shows the fractional formatting probe `1.125000000`. The final dialog and
`s_TestReport` variable contain the result. A false fiducial flag is reportable
in this mode; it never initiates homing.

Test the added channels individually: `Align_Yaw1`, `Align_Pitch1`,
`Align_Roll1`, `Align_Yaw2`, `Align_Pitch2`, `Align_Roll2`, then `CursorX` and
`CursorY` if those virtual devices are usable on this installation. Existing
channels are `Camera_X`, `Camera_Y`, `Camera_Z`, `Align_X1`, `Align_Y1`,
`Align_Z1`, `Align_X2`, `Align_Y2`, `Align_Z2`, and `Zoom`.

`User offset` is the vendor query mode. Its value is displayed separately and
is never used as the absolute origin for a move. Rotary and cursor numbers
are native TestMaster values: **do not interpret them as degrees or radians**
until the machine's actual scaling is established.

## Motion test

After inspecting that axis in read-only mode, set mode 1 and enter the delta,
speed, maximum excursion, and tolerance. Zero distance/speed/excursion defaults
cannot start a motion test. Choose values from the actual axis setup and
available clearance; this file supplies no guessed physical test distance.

The test performs this fixed sequence:

1. Read and record the original absolute position and per-axis fiducial state.
2. Display the proposed relative delta, speed, expected endpoint and tolerance.
   **Cancel - do not move** ends the test. **Execute relative move** continues.
3. Recheck the current position and fiducial flag, move the selected literal
   axis relatively, wait for that same axis, and read its absolute endpoint.
4. Compare signed endpoint error against the entered tolerance. If it passes,
   show a separate **Return to recorded start** confirmation.
5. Recheck position/fiducial state, perform one absolute return to the original
   recorded position, wait, and compare the final absolute readback.

Use the labeled Cancel button to cancel. The test uses the documented native
OK/Skip dialog branches; window-manager dismissal behavior still needs to be
checked on the installed TestMaster version.

A changed position while a confirmation is open, failed fiducial check,
timeout or readback mismatch stops further commands. Cancelling the return
leaves the axis at the outbound position and retains the original start in
the report. There is no blind automatic return or retry. A wait timeout does
not prove that the motor stopped; the installed machine controls/interlocks
remain responsible for motion and stopping.

## Results to retain

The final dialog and `s_TestReport` include each reached phase, numeric
readbacks, signed errors and vendor messages. When called as a subsequence,
the outputs are `TestResultCode` and `TestReport`. Copy the report and any
TestMaster error/statement label into [MACHINE_TEST_RECORD.md](MACHINE_TEST_RECORD.md).
If TestMaster aborts before the final dialog, the last status phase and the
partially built `s_TestReport` identify how far execution reached.

| Code | Meaning |
| ---: | --- |
| 0 | Read-only statements completed; inspect the actual flags/messages |
| 1 | Both move/readback checks passed the entered tolerance |
| 2 | Operator cancelled; no next move commanded |
| 10 | Invalid axis, mode, numeric input, excursion/tolerance, or unrepresentable endpoint |
| 11 | Axis not fiducialized |
| 12 / 14 | Outbound / return wait timeout |
| 13 / 15 | Outbound / return readback mismatch |
| 16 | Position changed while waiting for confirmation |

## Repository verification

The generated XSEQ matches the captured installed prototypes, including the
literal axis enumerations, Boolean outputs, `calc` subtraction spelling `--`,
and the native two-button skip semantics. It contains 18 literal axis branches.
The focused serialized-XSEQ tests cover both delta signs, all 18 axes,
read-only defaults, input rejection, cancellation, stale-position checks,
fiducial failure, timeout and readback mismatch. These are offline checks;
physical rows in the record remain **not run**.

```powershell
& '.venv/Scripts/python.exe' 'cleanroom kernel/tools/generate_axis_diagnostic_yase.py' --check
& '.venv/Scripts/python.exe' -m pytest 'cleanroom kernel/tests/test_axis_diagnostic_yase.py' -q
```

Edit the generator to change the diagnostic logic and regenerate with the
first command without `--check`. Regeneration restores the shipped input
defaults, so keep commissioned values and reports in the machine test record.
Production wrappers, program bytecode and migration packages are unaffected.
