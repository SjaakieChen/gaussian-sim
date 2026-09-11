"""Generate a standalone TestMaster axis diagnostic, separate from the kernel.

Uses the captured installed statement signatures and the shared axis registry.
Generating/checking this file never opens TestMaster or operates hardware.
"""
from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import generate_standard_cleanroom_yase as yase
from audit_template_yase_contract import DEFAULT_PROTOTYPE, _prototype_contract, _signature
from standard_cleanroom_kernel_config import STAGE_ALLOWLIST

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / 'diagnostics' / 'SUB_TestAxisActions_Standalone.xseq'
MAX_DBL = '1.7976931348623157e308'
ERRORS = {
    'Input': (10, 'INVALID INPUT: choose an allowed axis and mode 0 or 1; motion needs finite nonzero delta, positive speed/maximum excursion, and a nonnegative tolerance smaller than the delta magnitude.'),
    'Fiducial': (11, 'STOP: selected axis is not fiducialized. No homing is initiated by this test.'),
    'OutboundTimeout': (12, 'STOP: outbound wait timed out. Motion may still be active; no return was commanded.'),
    'OutboundMismatch': (13, 'STOP: outbound readback is outside the entered tolerance. No return was commanded.'),
    'ReturnTimeout': (14, 'STOP: return wait timed out. Motion may still be active; no further command was sent.'),
    'ReturnMismatch': (15, 'STOP: return readback is outside the entered tolerance.'),
    'PoseChanged': (16, 'STOP: axis position changed while the confirmation was open. No next move was commanded.'),
    'Cancelled': (2, 'CANCELLED: no next move was commanded. If outbound completed, the axis remains there; original start is recorded above.'),
}


def declaration(name: str, variable: str, default: str, *, text: bool = False) -> str:
    kind = 'String' if text else 'DBL'
    return yase.statement('DeclareStrParam' if text else 'DeclareNumParam', 'XSEQDefinition', params=[
        yase.param('Name', 'String', 'Input', string=name),
        yase.param('Default value', kind, 'Input', string=default, numeric=None if text else default),
        yase.param('Value', kind, 'Output', variable=variable),
    ])


def append(text: str) -> str:
    return yase.concat('s_TestReport', 's_TestReport', second_text=text)


def number(text: str, variable: str) -> list[str]:
    return [append(text), yase.concat_number('s_TestReport', variable, 's_TestReport')]


def phase(text: str) -> list[str]:
    return [yase.set_string_const(text, 's_TestPhase'), yase.display('s_TestPhase'), append('\n' + text)]


def compare(left: str, op: str, right: str) -> str:
    return yase.statement('ifnum', 'Standard', params=[
        yase.param('Num1', 'DBL', 'Input', variable=left),
        yase.param('Comp', 'Enum Word', 'Input', string=op),
        yase.param('Num2', 'DBL', 'Input', variable=right),
    ])


def calculate(left: str, op: str, right: str, output: str) -> str:
    return yase.statement('calc', 'Standard', params=[
        yase.param('Number 1 in', 'DBL', 'Input', variable=left),
        yase.param('Operation', 'Enum Word', 'Input', string=op),
        yase.param('Number 2 in', 'DBL', 'Input', variable=right),
        yase.param('Number out', 'DBL', 'Output', variable=output),
    ])


def require(condition: str, label: str, error: str = 'Input') -> list[str]:
    # TestMaster ifnum/ifstring execute the next statement only when true.
    return [condition, yase.goto(label), yase.goto('L_Error_' + error), yase.label(label)]


def finite(variable: str, label: str) -> list[str]:
    return [*require(yase.if_number(variable, '<=', MAX_DBL), label + '_Upper'),
            *require(yase.if_number(variable, '>=', '-' + MAX_DBL), label + '_Lower')]


def fiducial(stage: str, *, guard: bool = False) -> list[str]:
    statements = [yase.statement('StageCheckFiducialed', 'Stage', params=[
        yase.param('Stage name', 'String', 'Input', string=stage),
        yase.param('Fiducialed?', 'Boolean', 'Output', variable='b_AxisFiducialed'),
    ])]
    if guard:
        statements += [yase.if_number('b_AxisFiducialed', '<>', '1'), yase.goto('L_Error_Fiducial')]
    return statements


def query(stage: str, output: str, mode: str, text: str) -> list[str]:
    return [*phase(text), yase.query_stage(stage, output, mode), *number(' value=', output),
            append('; vendor message='), yase.concat('s_TestReport', 's_TestReport', second_variable='s_QueryStageMessage')]


def within_tolerance(actual: str, expected: str, label: str, error: str) -> list[str]:
    return [calculate(actual, '--', expected, 'd_Error'), *number('; signed error=', 'd_Error'),
            *require(compare('d_Error', '<=', 'd_Tolerance'), label + '_Upper', error),
            *require(compare('d_Error', '>=', 'd_NegTolerance'), label + '_Lower', error)]


def confirm(label: str, button: str) -> list[str]:
    # Vendor OK executes the next Goto; Skip/cancel falls through to cancellation.
    accepted = 'L_Confirm_' + yase.safe_label(label)
    return [yase.statement('DisplayExtdSelectionDialog', 'Standard', params=[
        yase.param('Dialog text', 'String', 'Input', variable='s_TestReport'),
        yase.param('LeftPos', 'DBL', 'Input', numeric='150'),
        yase.param('TopPos', 'DBL', 'Input', numeric='100'),
        yase.param('Window Title', 'String', 'Input', string=label),
        yase.param('Button 1 (OK) text', 'String', 'Input', string=button),
        yase.param('Button 2 (Skip) text', 'String', 'Input', string='Cancel - do not move'),
    ]), yase.goto(accepted), yase.goto('L_Error_Cancelled'), yase.label(accepted)]


def move(stage: str, mode: str, target: str, error: str) -> list[str]:
    return [yase.statement('MoveStage', 'Stage', params=[
        yase.param('Stage', 'String', 'Input', string=stage),
        yase.param('Velocity [um/s]', 'DBL', 'Input', variable='d_Velocity'),
        yase.param('Distance [um]', 'DBL', 'Input', variable=target),
        yase.param('Sync', 'Enum Word', 'Input', string='No sync'),
        yase.param('rel/abs', 'Enum Word', 'Input', string=mode),
    ]), yase.statement('SEQ::SUB_SYS_AxisWaitFinishList', 'system..', params=[
        yase.param('AxisList [CSV Format]', 'String', 'Input', string=stage),
    ]), yase.if_number('Timeout', '<>', '0'), yase.goto('L_Error_' + error)]


def axis_branch(stage: str) -> list[str]:
    tag = 'L_' + stage
    return [
        yase.label(tag), *phase(stage + ': fiducial status (read only)'), *fiducial(stage),
        *number(' fiducialed (1=true, 0=false)=', 'b_AxisFiducialed'),
        *query(stage, 'd_Start', 'Absolute', stage + ': initial absolute position'),
        *query(stage, 'd_UserOffset', 'User offset', stage + ': User offset query'),
        yase.if_number('d_Mode', '=', '0'), yase.goto('L_ReadOnlyDone'),
        *finite('d_Start', tag + '_StartFinite'),
        calculate('d_Start', '+', 'd_Delta', 'd_Expected'),
        *finite('d_Expected', tag + '_TargetFinite'),
        *require(compare('d_Expected', '<>', 'd_Start'), tag + '_DistinctTarget'),
        *phase(stage + ': proposed relative move; native units, not assumed degrees'),
        *number('; delta=', 'd_Delta'), *number('; speed=', 'd_Velocity'),
        *number('; maximum excursion=', 'd_MaxExcursion'), *number('; tolerance=', 'd_Tolerance'),
        *number('; expected endpoint=', 'd_Expected'),
        *fiducial(stage, guard=True), *confirm('Confirm outbound test: ' + stage, 'Execute relative move'),
        *query(stage, 'd_Fresh', 'Absolute', stage + ': fresh position before outbound'),
        *within_tolerance('d_Fresh', 'd_Start', tag + '_OutboundFresh', 'PoseChanged'),
        *fiducial(stage, guard=True), *phase(stage + ': Relative MoveStage -> wait'),
        *move(stage, 'Relative', 'd_Delta', 'OutboundTimeout'),
        *query(stage, 'd_Outbound', 'Absolute', stage + ': outbound absolute readback'),
        *within_tolerance('d_Outbound', 'd_Expected', tag + '_OutboundCheck', 'OutboundMismatch'),
        *phase(stage + ': proposed absolute return to original start'), *number('; original start=', 'd_Start'),
        *confirm('Confirm return test: ' + stage, 'Return to recorded start'),
        *query(stage, 'd_Fresh', 'Absolute', stage + ': fresh position before return'),
        *within_tolerance('d_Fresh', 'd_Outbound', tag + '_ReturnFresh', 'PoseChanged'),
        *fiducial(stage, guard=True), *phase(stage + ': Absolute MoveStage -> wait'),
        *move(stage, 'Absolute', 'd_Start', 'ReturnTimeout'),
        *query(stage, 'd_Return', 'Absolute', stage + ': return absolute readback'),
        *within_tolerance('d_Return', 'd_Start', tag + '_ReturnCheck', 'ReturnMismatch'),
        yase.goto('L_MotionDone'),
    ]


def build_sequence() -> str:
    statements = [yase.label('L_Start'),
        declaration('Axis to test', 's_TestAxis', 'Align_Yaw1', text=True),
        declaration('Mode [0=read only, 1=relative out and absolute return]', 'd_Mode', '0'),
        declaration('Signed relative delta [native units]', 'd_Delta', '0'),
        declaration('Explicit speed [native units per second]', 'd_Velocity', '0'),
        declaration('Maximum permitted excursion [native units]', 'd_MaxExcursion', '0'),
        declaration('Readback tolerance [native units]', 'd_Tolerance', '0'),
        yase.set_string_const('Standalone axis test. No Python, JSON bridge, homing, or machine preset reads.\nAxis=', 's_TestReport'),
        yase.concat('s_TestReport', 's_TestReport', second_variable='s_TestAxis'),
        yase.set_number('d_ResultCode', '10'), yase.set_number('d_Zero', '0'),
        yase.set_number('d_FractionProbe', '1.125'),
        *number('\nNumeric formatter probe (expect 1.125000000)=', 'd_FractionProbe'),
        yase.if_number('d_Mode', '=', '0'), yase.goto('L_SelectAxis'),
        *require(yase.if_number('d_Mode', '=', '1'), 'L_ModeValid'),
    ]
    for name in ('d_Delta', 'd_Velocity', 'd_MaxExcursion', 'd_Tolerance'):
        statements += finite(name, 'L_Finite_' + name)
    statements += [
        *require(yase.if_number('d_Delta', '<>', '0'), 'L_DeltaNonzero'),
        *require(yase.if_number('d_Velocity', '>', '0'), 'L_VelocityPositive'),
        *require(yase.if_number('d_MaxExcursion', '>', '0'), 'L_ExcursionPositive'),
        *require(yase.if_number('d_Tolerance', '>=', '0'), 'L_ToleranceNonnegative'),
        calculate('d_Zero', '--', 'd_MaxExcursion', 'd_NegExcursion'),
        calculate('d_Zero', '--', 'd_Tolerance', 'd_NegTolerance'),
        *require(compare('d_Delta', '<=', 'd_MaxExcursion'), 'L_DeltaUpper'),
        *require(compare('d_Delta', '>=', 'd_NegExcursion'), 'L_DeltaLower'),
        calculate('d_Zero', '--', 'd_Delta', 'd_NegDelta'),
        yase.if_number('d_Delta', '>', '0'), yase.goto('L_PositiveDeltaTolerance'),
        *require(compare('d_Tolerance', '<', 'd_NegDelta'), 'L_NegativeDeltaTolerance'),
        yase.goto('L_SelectAxis'),
        yase.label('L_PositiveDeltaTolerance'),
        *require(compare('d_Tolerance', '<', 'd_Delta'), 'L_PositiveToleranceValid'),
        yase.label('L_SelectAxis'),
    ]
    for stage in STAGE_ALLOWLIST:
        statements += [yase.if_string('s_TestAxis', '=', stage), yase.goto('L_' + stage)]
    statements += [yase.goto('L_Error_Input')]
    for stage in STAGE_ALLOWLIST:
        statements += axis_branch(stage)
    for label, code, text in [
        ('ReadOnlyDone', 0, 'READ-ONLY CHECK COMPLETE: no motion was commanded; inspect fiducial flag and vendor messages.'),
        ('MotionDone', 1, 'MOTION CHECK COMPLETE: relative outbound and absolute return readbacks are within the entered tolerance.'),
        *[('Error_' + name, code, text) for name, (code, text) in ERRORS.items()],
    ]:
        statements += [yase.label('L_' + label), yase.set_number('d_ResultCode', str(code)),
                       *phase(text), yase.goto('L_End')]
    statements += [yase.label('L_End'), yase.display('s_TestReport'),
        yase.statement('DisplayExtdDialog', 'Standard', params=[
            yase.param('Dialog text', 'String', 'Input', variable='s_TestReport'),
            yase.param('TopPos', 'DBL', 'Input', numeric='100'),
            yase.param('LeftPos', 'DBL', 'Input', numeric='150'),
            yase.param('Title', 'String', 'Input', string='Standalone axis test result'),
            yase.param('Button text', 'String', 'Input', string='Close'),
        ]),
        yase.statement('ReturnNumParam', 'XSEQDefinition', params=[
            yase.param('Name', 'String', 'Input', string='TestResultCode'),
            yase.param('Value', 'DBL', 'Input', variable='d_ResultCode'),
        ]),
        yase.statement('ReturnStrParam', 'XSEQDefinition', params=[
            yase.param('Name', 'String', 'Input', string='TestReport'),
            yase.param('Value', 'String', 'Input', variable='s_TestReport'),
        ]),
    ]
    source = ('<?xml version="1.0" encoding="ISO-8859-1"?>\n<Sequence>\n'
            '   <Comment>SUB_TestAxisActions_Standalone</Comment>\n'
            '   <Comment>Dedicated supervised diagnostic. Default mode is read only. Set the six Declare parameters; motion values are not supplied or inferred.</Comment>\n'
            + '\n'.join(statements) + '\n<SequenceProperties />\n'
            '<SequenceTags><Tag>standalone_axis_diagnostic</Tag></SequenceTags>\n'
            '<History><Sequence-Description>Supervised axis diagnostic; not a production kernel.</Sequence-Description>'
            '<Entry>Generated by cleanroom kernel/tools/generate_axis_diagnostic_yase.py</Entry></History>\n</Sequence>\n')
    # Literal newlines inside XML attributes otherwise normalize to spaces.
    return re.sub(r'StringValue="([^"]*)"', lambda m: 'StringValue="' + m[1].replace('\n', '&#10;').replace('\r', '&#13;') + '"', source)


def validate(text: str) -> dict:
    root = ET.fromstring(text)
    contract = _prototype_contract(DEFAULT_PROTOTYPE)
    prototype = ET.parse(DEFAULT_PROTOTYPE).getroot()
    enums = {(s.get('Library', ''), s.get('Name'), p.get('Name')): p.get('EnumStrings').split(',')
             for s in prototype.findall('Statement') for p in s.findall('Parameter') if p.get('EnumStrings')}
    labels = [s.get('Label') for s in root.findall('Statement') if s.get('Label')]
    if len(labels) != len(set(labels)):
        raise ValueError('duplicate diagnostic label')
    stages = set()
    for s in root.findall('Statement'):
        key = (s.get('Library', ''), s.get('Name'))
        if _signature(s) != contract[key]:
            raise ValueError(f'diagnostic signature differs from installed prototype: {key}')
        params = {p.get('Name'): p for p in s.findall('Parameter')}
        if s.get('Name') == 'Goto' and params['Label'].get('StringValue') not in labels:
            raise ValueError('missing diagnostic goto label')
        for name, p in params.items():
            if p.get('Direction') == 'Output' and not (p.get('ValueType') == 'Variable' and p.get('VariableName')):
                raise ValueError('unbound diagnostic output')
            if (*key, name) in enums and p.get('ValueType') == 'Constant' and p.get('StringValue') not in enums[(*key, name)]:
                raise ValueError(f'unknown literal enumeration: {key} {name}')
        if s.get('Name') == 'MoveStage':
            if params['Stage'].get('ValueType') != 'Constant':
                raise ValueError('diagnostic motion axis must be literal')
            stages.add(params['Stage'].get('StringValue'))
    if stages != set(STAGE_ALLOWLIST):
        raise ValueError('diagnostic must cover the shared axis registry')
    return {'axes': len(stages), 'statements': len(root.findall('Statement')), 'prototype_signatures': 'passed'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    text = build_sequence()
    result = validate(text)
    data = text.encode('iso-8859-1')
    if args.check:
        if not DESTINATION.is_file() or DESTINATION.read_bytes() != data:
            raise SystemExit('standalone diagnostic must be regenerated')
    else:
        DESTINATION.parent.mkdir(parents=True, exist_ok=True)
        DESTINATION.write_bytes(data)
    print(result)
    print(DESTINATION)
