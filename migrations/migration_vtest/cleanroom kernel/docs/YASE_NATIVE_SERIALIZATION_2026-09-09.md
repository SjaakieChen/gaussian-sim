# Native YASE serialization

The operator identified `SUB_cleanroom_manual/SUB_CleanroomCameraOnly_To_2.1.xseq`
as a file they saved in YASE. Its retained bytes, plus four other native saves,
provide the serialization reference for the generator update on 2026-09-09.

The native file declares `ISO-8859-1`, contains Latin-1 `0xB5` for the micro sign
in parameter help, uses CRLF line endings and has no byte-order mark. The old
generator already declared and wrote ISO-8859-1; it used LF and empty help.
The actual reproduced failure was a Python audit reading native XML as UTF-8.
That failure does not demonstrate that YASE requires a manual Save before Run.

Each of the five native saves retained the same 1,970 executable statements as
the generator. The editor filled 4,938 parameter descriptions, changed 42 JSON
statement `Editable` flags, and spelled 266 integer `NumericValue` attributes
as decimal values (`6` became `6.0`). All 28 used statement types and their
native descriptions/flags exactly match the retained
`reference_data/deployed_statement_prototypes_2026-09-07.xml`.

The generator now emits that captured help and those flags, CRLF and the
observed decimal spelling, with the same ISO-8859-1 declaration and bytes.
It does not fabricate an editor version or a machine-save history entry.
Regeneration preserves existing nonempty parameter help, section expansion
states, sequence properties/tags and history. In particular, Camera 2.1's
expanded sections 01, 03 and 07 and its real save history remain intact.

`--check` parses XML and ignores insignificant whitespace and equivalent
numeric spelling. Statement names, order, labels, types, directions, bindings
and literal values remain checked. The independent contract auditor now parses
XML bytes using their declared encoding. Atomic replacement avoids partially
rewriting existing sequences when a OneDrive write fails.

Before/after evidence is under
`.pytest/reports/yase_native_format_20260909/` in the repository root. All 14
wrappers retain exactly the same executable signatures, existing help, section
states and history. This is repository validation; no physical machine run was
performed by this serialization change.

The later general-program interface change retires Replay and reduces the active
inventory to 13. It changes callable inputs, while reusing this native serializer;
the earlier 14-wrapper statement-signature result above is a historical record.
