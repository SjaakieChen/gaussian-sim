"""Offline branch/effect checks of the standalone diagnostic's serialized XSEQ.

These in-memory vendor statement effects do not commission real axes.
"""
from __future__ import annotations

import operator
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from generate_axis_diagnostic_yase import DESTINATION, build_sequence, validate
from standard_cleanroom_kernel_config import STAGE_ALLOWLIST


def run_xml(*, axis='Align_Yaw1', motion=False, inputs=None, choices=(), fiducialed=True,
            timeout_move=0, bad_readback='', shift_during_confirm=False, start=2.75):
    statements = ET.parse(DESTINATION).getroot().findall('Statement')
    labels = {s.get('Label'): i for i, s in enumerate(statements) if s.get('Label')}
    parameters = {'s_TestAxis': axis, 'd_Mode': int(motion)}
    if motion:
        parameters.update(d_Delta=-0.125, d_Velocity=13.625, d_MaxExcursion=0.5, d_Tolerance=0.001)
    parameters.update(inputs or {})
    variables, returns, effects, queries = {}, {}, [], []
    positions = {s: start for s in STAGE_ALLOWLIST}
    selections = iter(choices)
    pc, pending, dialog_count = 0, None, 0
    comparisons = {'=': operator.eq, '<>': operator.ne, '>': operator.gt, '<': operator.lt,
                   '>=': operator.ge, '<=': operator.le}
    for _ in range(15000):
        if pc == len(statements):
            assert pending is None
            return returns, effects, queries, positions
        s = statements[pc]
        name = s.get('Name')
        p = {p.get('Name'): p for p in s.findall('Parameter')}

        def value(key):
            item = p[key]
            if item.get('ValueType') == 'Variable':
                return variables[item.get('VariableName')]
            return item.get('StringValue', '') if item.get('Type') in ('String', 'Enum Word') else float(item.get('NumericValue', '0'))

        def output(key, result):
            assert p[key].get('ValueType') == 'Variable'
            variables[p[key].get('VariableName')] = result

        next_pc = pc + 1
        if name == '****':
            pass
        elif name in ('DeclareNumParam', 'DeclareStrParam'):
            variable = p['Value'].get('VariableName')
            output('Value', parameters.get(variable, value('Default value')))
        elif name == 'set':
            output('Number out', value('Value'))
        elif name == 'SetString':
            output('String out', value('String 1') + value('String 2'))
        elif name == 'SetStrNum':
            output('String out', value('String') + format(value('Number'), f'.{int(value("Precision"))}f'))
        elif name == 'calc':
            output('Number out', {'+': operator.add, '--': operator.sub}[value('Operation')](value('Number 1 in'), value('Number 2 in')))
        elif name in ('ifnum', 'ifstring'):
            a, b = ('Num1', 'Num2') if name == 'ifnum' else ('String1', 'String2')
            if not comparisons[value('Comp')](value(a), value(b)):
                next_pc += 1
        elif name == 'Goto':
            next_pc = labels[value('Label')]
        elif name == 'StageCheckFiducialed':
            assert value('Stage name') == axis
            output('Fiducialed?', fiducialed)
        elif name == 'QueryStage':
            assert pending is None
            stage, mode = value('Stage'), value('Query')
            queries.append((stage, mode))
            observed = positions[stage] if mode == 'Absolute' else 7.25
            if p['Position [um]'].get('VariableName') == bad_readback:
                observed += 0.1
            output('Position [um]', observed)
            output('Message', 'vendor status retained')
        elif name == 'MoveStage':
            assert pending is None and value('Sync') == 'No sync'
            assert p['Stage'].get('ValueType') == 'Constant'
            assert value('Velocity [um/s]') > 0
            stage, mode, target = value('Stage'), value('rel/abs'), value('Distance [um]')
            effects.append((stage, mode, target, value('Velocity [um/s]')))
            positions[stage] = positions[stage] + target if mode == 'Relative' else target
            pending = stage
        elif name == 'SEQ::SUB_SYS_AxisWaitFinishList':
            assert pending == value('AxisList [CSV Format]')
            pending = None
            variables['Timeout'] = int(len(effects) == timeout_move)
        elif name == 'DisplayExtdSelectionDialog':
            answer = next(selections, 2)
            assert answer in (1, 2)
            next_pc += answer - 1
            dialog_count += 1
            if shift_during_confirm and dialog_count == 1:
                positions[axis] += 1
        elif name == 'DisplayStatus':
            value('Status text')
        elif name == 'DisplayExtdDialog':
            value('Dialog text')
        elif name in ('ReturnNumParam', 'ReturnStrParam'):
            returns[value('Name')] = value('Value')
        else:
            raise AssertionError(f'unmodeled diagnostic statement {name}')
        pc = next_pc
    raise AssertionError('diagnostic did not terminate')


def test_diagnostic_is_regenerated_matches_installed_prototypes_and_has_no_bridge():
    source = DESTINATION.read_bytes().decode('iso-8859-1')
    assert source == build_sequence()
    assert validate(source)['axes'] == 18
    root = ET.fromstring(source)
    assert not any(s.get('Library') in {'VariableIO', 'JSON', 'IO'} or s.get('Name') == 'TMPython_ExecuteScript'
                   for s in root.findall('Statement'))


@pytest.mark.parametrize('axis', STAGE_ALLOWLIST)
def test_read_only_default_queries_selected_axis_even_when_not_fiducialized(axis):
    result, effects, queries, _ = run_xml(axis=axis, fiducialed=False)
    assert result['TestResultCode'] == 0 and effects == []
    assert queries == [(axis, 'Absolute'), (axis, 'User offset')]
    assert 'vendor status retained' in result['TestReport']
    assert '\n' in result['TestReport'] and '1.125000000' in result['TestReport']


@pytest.mark.parametrize('axis', STAGE_ALLOWLIST)
@pytest.mark.parametrize('delta', (-0.125, 0.125))
def test_one_relative_outbound_and_one_absolute_return_restore_start(axis, delta):
    result, effects, _, positions = run_xml(axis=axis, motion=True, inputs={'d_Delta': delta}, choices=(1, 1))
    assert result['TestResultCode'] == 1
    assert effects == [(axis, 'Relative', delta, 13.625), (axis, 'Absolute', 2.75, 13.625)]
    assert positions[axis] == 2.75


@pytest.mark.parametrize('inputs', [
    {'s_TestAxis': 'Typo_Yaw1'}, {'d_Mode': 0.5}, {'d_Delta': 0}, {'d_Delta': 1},
    {'d_Delta': -1}, {'d_Velocity': 0}, {'d_Velocity': -1}, {'d_Velocity': float('inf')},
    {'d_Delta': float('nan')}, {'d_MaxExcursion': 0}, {'d_Tolerance': -1},
    {'d_Tolerance': float('nan')}, {'d_Tolerance': 0.125}, {'d_Tolerance': 10},
])
def test_bad_inputs_cannot_reach_motion(inputs):
    result, effects, _, _ = run_xml(motion=True, inputs=inputs, choices=(1, 1))
    assert result['TestResultCode'] == 10 and effects == []


@pytest.mark.parametrize('choices,count', [((2,), 0), ((1, 2), 1)])
def test_cancelling_never_automatically_returns(choices, count):
    result, effects, _, _ = run_xml(motion=True, choices=choices)
    assert result['TestResultCode'] == 2 and len(effects) == count


@pytest.mark.parametrize('fault,code,moves', [
    ({'fiducialed': False}, 11, 0), ({'timeout_move': 1}, 12, 1),
    ({'bad_readback': 'd_Outbound'}, 13, 1), ({'timeout_move': 2}, 14, 2),
    ({'bad_readback': 'd_Return'}, 15, 2), ({'shift_during_confirm': True}, 16, 0),
    ({'start': 1e300}, 10, 0),
])
def test_faults_stop_at_their_boundary_without_extra_moves(fault, code, moves):
    result, effects, _, _ = run_xml(motion=True, choices=(1, 1), **fault)
    assert result['TestResultCode'] == code and len(effects) == moves
