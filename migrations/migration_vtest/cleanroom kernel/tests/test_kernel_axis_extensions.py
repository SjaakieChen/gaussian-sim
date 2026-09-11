"""Prove native rotary commands, retained settings, and independent query modes."""
import copy
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'python_env'))
sys.path.insert(0, str(ROOT / 'tools'))
from standard_cleanroom_actions import move_axis, query_axis, check_axis_fiducialed
from standard_cleanroom_kernel_config import (
    CONFIG_PATH, ALL_10_STAGES, STAGE_ALLOWLIST, KERNEL_NUMERIC_VALUES, load_config,
)
from standard_cleanroom_protocol import ProtocolError, normalize_command, normalize_observation, render_command
from standard_cleanroom_virtual_machine import OfflineVirtualMachine
from offline_kernel_conformance import XseqKernelProbe


def envelope(command, attempt=1):
    wire = render_command(session_id='axis-check', entry_id='axis-check', turn=0,
                          action_id='axis-action', command=command, attempt=attempt)
    return {'schema_version': 1, 'entry_id': 'axis-check', 'session_id': 'axis-check',
            'turn': 0, 'action_id': 'axis-action', 'attempt': attempt, 'status': 'command',
            'ui': {'text': ''}, 'command': {'kind': wire['kind'], 'payload': wire['payload']}}


def test_axis_registry_matches_captured_vendor_enumeration_and_preserves_capture_profile():
    root = ET.parse(ROOT / 'reference_data/deployed_statement_prototypes_2026-09-07.xml').getroot()
    statement = next(s for s in root.iter('Statement') if s.get('Name') == 'MoveStage')
    parameter = next(p for p in statement.findall('Parameter') if p.get('Name') == 'Stage')
    assert set(STAGE_ALLOWLIST) == set(parameter.get('EnumStrings').split(','))
    assert len(STAGE_ALLOWLIST) == 18 and len(ALL_10_STAGES) == 10
    assert KERNEL_NUMERIC_VALUES['VelocityCameraMedium'] == 5000
    assert KERNEL_NUMERIC_VALUES['VelocityAlignMedium'] == 3000
    assert KERNEL_NUMERIC_VALUES['VelocityRotMedium'] == 1000


@pytest.mark.parametrize('tower', (1, 2))
@pytest.mark.parametrize('axis', ('Yaw', 'Pitch', 'Roll'))
def test_fractional_rotary_values_remain_native_and_lost_receipt_uses_absolute_endpoint(tower, axis):
    stage = f'Align_{axis}{tower}'
    command = move_axis(stage, -0.125, mode='relative', start=2.75, velocity=13.625)
    machine = OfflineVirtualMachine(positions_um={stage: 2.75})
    first = envelope(command)
    machine.execute(first)
    retry = envelope(command, attempt=2)
    assert first['command']['payload']['mode'] == 'Relative'
    assert retry['command']['payload']['mode'] == 'Absolute'
    machine.execute(retry)
    assert machine.positions_um[stage] == 2.625
    assert retry['command']['payload']['velocity_um_s'] == 13.625


@pytest.mark.parametrize('stage', STAGE_ALLOWLIST)
def test_actual_xseq_false_fiducial_and_user_offset_are_independent(stage):
    source = next((ROOT / 'SUB_cleanroom_manual').glob('*.xseq'))
    probe = XseqKernelProbe(source)
    probe.fiducialed = False
    for command, expected in ((check_axis_fiducialed(stage), {'fiducialed': False}),
                              (query_axis(stage, mode='user_offset'), {'position_um': 7.25}),
                              (query_axis(stage), {'position_um': 100.125})):
        receipt = probe.execute(envelope(command))['observation']
        normalize_observation(receipt, expected_attempt=1, expected_command=command)
        assert receipt['result'] == expected
    assert probe.effects == []


@pytest.mark.parametrize('change', ('negative_speed', 'numeric_string', 'bad_schema', 'duplicate_stage'))
def test_invalid_kernel_configuration_is_rejected(tmp_path, change):
    value = json.loads(CONFIG_PATH.read_text())
    if change == 'negative_speed': value['velocity_presets']['VelocityAlignMedium'] = -1
    if change == 'numeric_string': value['velocity_presets']['VelocityAlignMedium'] = '3000'
    if change == 'bad_schema': value['schema_version'] = True
    if change == 'duplicate_stage': value['axes'].append(copy.deepcopy(value['axes'][0]))
    path = tmp_path / 'config.json'; path.write_text(json.dumps(value))
    with pytest.raises(ValueError): load_config(path)


def test_axis_helpers_require_explicit_speed_and_known_identifiers():
    with pytest.raises(ProtocolError): move_axis('Align_Yaw1', 1.25)
    with pytest.raises(ProtocolError): move_axis('Align_Yaw1', 1.25, velocity=1, velocity_preset='VelocityRotSlow')
    with pytest.raises(ProtocolError): move_axis('Typo_Yaw1', 1.25, velocity=1)
    with pytest.raises(ProtocolError): query_axis('Align_Yaw1', mode='relative')
    with pytest.raises(ProtocolError): normalize_command({'kind': 'capture_frame', 'payload': {
        'bracket_pose': True, 'pose_stages': list(STAGE_ALLOWLIST),
        'setting_lines': ['cam_12_ExpTime', 'Illu_Coax', 'Illu_1', 'Illu_2']}})


def test_legacy_numeric_source_profile_emits_only_kernel_owned_wire():
    command = normalize_command({'kind': 'snapshot_pose', 'payload': {
        'profile': 'system_numeric', 'variable': 'VelocityAlignMedium'}})
    assert command.payload['profile'] == 'kernel_numeric'
    assert envelope(command)['command']['payload']['profile'] == 'kernel_numeric'
    source = next((ROOT / 'SUB_cleanroom_manual').glob('*.xseq'))
    assert XseqKernelProbe(source).execute(envelope(command))['observation']['result'] == {'value': 3000.0}
