# Template YASE statement and path audit

> Superseded program-format decision, 2026-09-09: the generated JSON programs
> described below have been removed. The current adapter reads retained XSEQ
> sources directly, and new programs use registered Python step handlers. JSON
> configuration and kernel-message contracts still apply. This dated audit is
> preserved as historical evidence; see [current architecture](README.md).

Date: 2026-09-04

Result: **passed as an offline checkout audit; not machine commissioned**.

The experimental folder was renamed to `template yase cleanroom`. The previous
folder no longer exists, and no occurrence of its old name remains in the
renamed tree. Internal Python module names such
as `standard_cleanroom_host` remain deliberate because they are the stable
TMPython import contract, not filesystem paths.

## Independent sources used

The generated wrappers were checked against sources that are independent of
their generator:

- `testmaster documentation/TestMaster Documentation 2020.1.10 (1).pdf`:
  page 186 for TMPython/JSON transfer, pages 656 for `IMAQWriteFile`, 882 and
  887 for analog read/write, 1019-1021 for movement/readback/fiducials, and
  1032/1035 for the two-button dialog and status display;
- `testmaster documentation/Yase_TM_HB_Sep_2018.pdf`: pages 6, 39, and 41 for
  the statement/prototype model and parameter correction behavior;
- current process-local `cleanroom code/prototypes.xml`, SHA-256
  `7b48f06fa4b2fe2476a4ca7542dd0acbe221d5d53d279c0c201f377e5c2d5eab`;
- root `MACHINE_CONFIGURATION.md` and `COMMON_MISTAKES.md`.

The permanent read-only checker is
`tools/audit_template_yase_contract.py`. It does not reuse the generator as
the authority for statement names or parameter signatures.

## What was checked

| Area | Result |
| --- | --- |
| Generated inventory | Exactly 15 wrappers; the four retired helper entries remain absent. |
| Universal body | One normalized executable body, SHA-256 `0899ab53cc583d59f8ce3a92c36659ed233415f69fea166107cc3575f5a451e8`. |
| Statement existence | All 28 distinct library/name pairs used by the wrappers exist in the deployed prototype snapshot. No generated statement is unknown. |
| Parameter shape | Every ordered parameter name, type, and direction exactly matches its prototype; every generated output is variable-bound. |
| Control flow | Every constant `Goto` target has an exact destination label. |
| TMPython | Exactly one call per wrapper: interpreter `Python_310_PYTHON_AUTOMATION_INTERPRETER`, bare module `standard_cleanroom_host`, class `StandardCleanroomHost`, variable `ParamIn`, and variable `ParamOut`. The module imports from the renamed folder's `python_env`. |
| Stages | Only the fixed ten stages are present; `MoveStage`, `QueryStage`, and the installed wait subsequence cover the same fixed set. |
| Analog I/O | Only `cam_12_ExpTime`, `Illu_Coax`, `Illu_1`, and `Illu_2`; `SetAnalogOut` uses Library `IO` and includes bound `LastChangeTime`. |
| Camera/file bridge | Only `CAM_12`; one `Grab`; verified relative `python_vision_input.bmp`; file type `BMP`. |
| JSON field readers | Their exact process-local prototypes are present. The machine still needs the global JSON statement path registered. |
| Stale names | No old folder name, obsolete interpreter, `#SM_PROCESS#\\Python`, `Input JSON`, or `Result JSON` appears in a generated wrapper. |
| Developer paths | No `C:/Users/...` or equivalent checkout-local path appears in executable runtime files. |
| Absolute machine roots | Runtime absolute paths are limited to the documented `D:/TestMasterData/Process/Python_Automation`, `D:/TestMasterData/data/Python_Automation`, and `D:/TestMasterData/config/Sequencer.ini` roots. |

## Compiled JSON decision

The `programs/*.json` files were retained deliberately. They are not the old
mutable run-memory format. They are immutable, hash-checked snapshots of the
15 source workflows and are required for exact compatibility, particularly
the 9,751-statement Combined flow.

Deleting them now would lose parity. Translating the same data into Python
literals, a binary blob, or another database table would only conceal the
compatibility layer. Runtime memory is already unified in SQLite. New programs
should use registered native Python step handlers; the compiled snapshots
should disappear only after all 15 entries have separately proven native
replacements.

## Paths that are intentional, not stale

- `D:/TestMasterData/Process/Python_Automation/python_env` is the commissioned
  TMPython working directory.
- `D:/TestMasterData/data/Python_Automation/python_vision_input.bmp` is the
  verified relative `IMAQWriteFile` resolution for this process.
- Historical replay fixtures retain their original evidence paths as captured
  provenance. Those recorded strings must not be treated as current deployment
  paths.
- References to operational `cleanroom code` occur only in the development
  compiler/baseline audit. Runtime code does not import or open that tree.

The outer `template yase cleanroom` directory is a repository source folder,
not a configured TestMaster path. A future deployment must map its contents
into the established `Python_Automation` process layout; it must not point
TMPython at an arbitrarily nested outer folder.

## What still requires the physical machine

This audit cannot prove the current live machine state. Before any motion,
verify in TestMaster/YASE:

- the installed TMPython interpreter and working directory;
- the global JSON statement registration;
- the live process prototype after opening/re-saving the wrappers;
- `SEQ::SUB_SYS_AxisWaitFinishList` and its timeout behavior;
- stage identities, velocities, signs, limits, fiducials, and interlocks;
- CAM_12 ownership and relative image-path resolution;
- analog-line mappings and timing;
- a supervised first execution.

The process-local wait subsequence and JSON statements are real entries in the
current prototype snapshot, not invented vendor-core functions. They remain
installation-specific dependencies and therefore must be checked on the live
machine before commissioning.
