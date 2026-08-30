# Universal YASE API Design

Status: offsite architecture prototype. The XSEQ has not been imported into
TestMaster or commissioned on physical hardware.

## Boundary

`SUB_UniversalPythonHost.xseq` is a fixed machine kernel. It does not know any
capture ID, ball workflow, transition, geometry formula, or Python program
name. Its only jobs are:

1. call `UniversalYaseHost` with the current transaction result;
2. parse one versioned command;
3. dispatch exactly one known primitive;
4. wait for synchronous completion and collect the readback;
5. call Python again; and
6. stop on `done`, `abort`, protocol failure, or TestMaster failure.

The current primitive set is:

| Primitive | XSEQ owner | Python result |
|---|---|---|
| `read_stage` | `QueryStage` | absolute position |
| `move_stage` | `MoveStage`, axis wait, `QueryStage` | observed position |
| `read_analog` | `GetAnalogOut` | observed value |
| `write_analog` | `SetAnalogOut`, `GetAnalogOut` | observed value |
| `wait` | `Delay` | virtual/real wait acknowledged |
| `grab` | `Grab`, `IMAQWriteFile` as BMP | requested file written |
| `display` | `DisplayStatus` | acknowledgement |
| `review` | Python-only subprocess UI | operator result |
| `done` | terminal acknowledgement | workflow summary |
| `abort` | terminal acknowledgement | reason |

This is universal within a declared capability surface, not an arbitrary
TestMaster statement escape hatch. A genuinely new hardware primitive requires
a protocol-versioned kernel extension. New workflows and new calculations do
not require an XSEQ edit.

## Why authors can write normal Python

TMPython starts a fresh interpreter for every call, so a normal suspended
coroutine cannot stay alive. The host instead uses deterministic replay:

```python
def run(machine, inputs):
    x = machine.read_stage("Camera_X", key="x-before")
    machine.move_stage(
        "Camera_X",
        x + 50,
        velocity_um_s=1000,
        mode="absolute",
        key="move-x",
    )
    machine.done({"final_x_um": x + 50})
```

The first call journals `read_stage` and returns it to YASE. The next call
re-runs from the top, returns the recorded read without executing it again, and
suspends at `move_stage`. This continues until `done`. Loops and branches can
use recorded results naturally.

Rules for deterministic workflow code:

- Route every external effect through `Machine`.
- Give stable semantic keys to operations.
- Do not read clocks, unjournalled randomness, mutable network state, or files
  in a way that changes control flow during replay.
- Publish durable operator state with `remember()` and current UI intent with
  `publish()`.
- Treat a replay-divergence error as a program-version/session mismatch; start
  a new session rather than mutating an in-progress journal.

## Transactions and restart semantics

Each command has a content-derived operation ID. A completion is accepted only
for the one pending ID and is applied once to the workflow journal.

There is an unavoidable physical ambiguity if TestMaster or the PC dies after a
move happened but before its completion reaches Python. Therefore a fresh real
YASE start never blindly replays a pending command, especially a relative move;
it returns `recovery_required`. An operator must reconcile physical state and
explicitly complete or abandon that session. The pure-Python VM can recover its
own completion from its executor event log because both are durable local
artifacts.

This gives workflow-level exactly-once replay of acknowledged results. It does
not make an unacknowledged physical side effect magically exactly once.

## Program selection

The XSEQ always imports the bare module `universal_yase_host` with the verified
interpreter `Python_310_PYTHON_AUTOMATION_INTERPRETER`. It reads only the fixed
job path:

```text
D:/TestMasterData/Process/Python_Automation/python_env/universal_job.json
```

That job selects `module:function`, session ID, session root, and program input.
Changing the job or Python module does not edit the XSEQ. A session binds to one
program reference and refuses a mid-session switch.

## Real and virtual backends

The real backend is the fixed XSEQ primitive dispatcher. The virtual backend
implements the same command schemas in `virtual_machine.py`. It adds seeded,
evidence-labelled motion/readback variation and synthetic camera frames, but it
does not expose extra workflow APIs.

The current `review` example is complete for the VM and provides a generic
accept/cancel window for YASE. A production cleanroom deployment still needs a
review adapter that returns the current detector geometry, not only operator
acceptance. That adapter remains Python code and does not change the XSEQ.

## API evolution

- Compatible additions use optional fields under the same protocol version.
- Changed meaning, removed fields, or a new machine primitive requires a new
  protocol version and conformance tests.
- Programs declare required capabilities before their first effect.
- Unknown commands fail in the kernel; no command can name an arbitrary YASE
  statement or pass raw XML.
- Journals record program reference, operation arguments, results, UI state,
  and durable memory so a test failure is inspectable rather than ephemeral.
