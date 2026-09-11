# Collapsible YASE sections

The 14 active kernel wrappers open with 22 named, collapsed sections, covering
startup, the Python loop, action dispatch, readbacks, motion, optics, capture,
operator interaction, replies and completion. Double-click the **+ / -** symbol
beside a section in YASE to show or hide its statements.

This uses YASE's native **Shrink** feature, documented in
`testmaster documentation/Yase_TM_HB_Sep_2018.pdf`, section 10.1.1, pages 43-45.
It only changes the editor display; collapsed statements still execute.

The exact saved format was recovered from Git history:

- `3f3102e:yase_process/MAIN_PROCESS.xseq`, starting at XML line 6, uses empty
  `Shrink` elements with `Comment`, `Size` and `Collapsed="false"` attributes.
- `c86cadc:migration/migration_v2/SUB_alignment_solving/SUB_ApplyFixedZStagedBallMove.xseq`,
  starting at XML line 6, also supplies the saved `Collapsed="true"` form.

A Shrink is a sibling before the rows it covers, not an XML container. Its
`Size` is the number of following editor rows, including any comments. The
active generator places no comments or nested Shrinks within these ranges,
so each size is the section's statement count. All 1,970 executable statements
remain direct children of `Sequence`, in their original order.

`tools/generate_standard_cleanroom_yase.py` owns the headings and derives their
sizes from existing label boundaries. It does not insert executable grouping
commands or alter the statements. Native YASE rendering has not been verified
on this laptop.

Validation on 2026-09-09:

- Removing the 22 added Shrink rows reproduces every original byte in all 14
  wrappers, including editor help text, numeric formatting and history.
- Five conformance tests passed, including native section coverage, canonical
  generated statement preservation, machine identifiers and protocol fields.
- Two existing exact-generator comparison tests fail on both the pre-change
  files/generator and the updated files/generator. Five wrappers already had
  YASE-saved help descriptions, editor metadata, number formatting and CRLF
  differences. Those existing bytes are preserved here.
- The independent contract audit encounters an existing UTF-8 decoding issue
  in the retained ISO-8859-1 source. This display change does not rewrite its
  encoding or the audit tool.

The local comparison report is
`.pytest/reports/yase-sections-validation-20260909.json` at the repository root.

These are active-source presentation changes. Migration packages, retained
compiler inputs and existing emulator session snapshots are separate artifacts.
