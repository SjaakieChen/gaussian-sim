"""Audit callable kernel identity and retained source variable dependencies.

Only reads the working tree and the separate repository demonstration entry.
The historical direct sources are compiler input, never callable deployment files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
import xml.etree.ElementTree as ET

from audit_template_yase_contract import audit, DEFAULT_PROTOTYPE, TEMPLATE_ROOT, KERNEL_NUMERIC_VALUES


def dependency_audit() -> dict:
    contract = audit(DEFAULT_PROTOTYPE)
    inventory = []
    direct_reads = Counter()
    external_calls = Counter()
    for path in sorted(TEMPLATE_ROOT.rglob('*.xseq')):
        relative = path.relative_to(TEMPLATE_ROOT).as_posix()
        if relative.startswith(('SUB_cleanroom_manual/', 'SUB_cleanroom_vision_workflow/')):
            role = 'callable_shared_kernel'
        elif relative.startswith('reference_data/compiled_program_sources/'):
            role = 'retained_direct_compiler_input'
        elif relative.startswith('diagnostics/'):
            role = 'standalone_diagnostic'
        else:
            role = 'historical_reference'
        statements = ET.parse(path).getroot().findall('Statement')
        numeric_reads = []
        for statement in statements:
            parameters = {p.get('Name'): p.attrib for p in statement.findall('Parameter')}
            if statement.get('Library') == 'VariableIO':
                numeric_reads.append({
                    'statement': statement.get('Name'),
                    'scope': parameters.get('from', {}).get('StringValue'),
                    'source_path': parameters.get('Path', {}).get('StringValue'),
                    'section': parameters.get('Section', {}).get('StringValue'),
                    'name': parameters.get('Name', {}).get('StringValue'),
                })
                if role == 'callable_shared_kernel':
                    raise ValueError(f'callable wrapper has external variable IO: {relative}')
                if role == 'retained_direct_compiler_input':
                    row = numeric_reads[-1]
                    if (row['statement'], row['scope'], row['source_path'], row['section']) != ('GetNumVar', 'System', '', 'MainVelocity'):
                        raise ValueError(f'unhandled source variable dependency: {row}')
                    if row['name'] not in KERNEL_NUMERIC_VALUES:
                        raise ValueError(f'source numeric has no kernel-owned value: {row}')
                    direct_reads[row['name']] += 1
            if role == 'callable_shared_kernel' and statement.get('Name', '').startswith('SEQ::'):
                external_calls[statement.get('Name')] += 1
        inventory.append({'path': relative, 'role': role,
                          'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                          'variable_io': numeric_reads})
    other = TEMPLATE_ROOT.parent / 'universal_yase_vm/SUB_UniversalPythonHost.xseq'
    return {
        'schema_version': 1,
        'scope': 'working cleanroom kernel; migrations not modified or synchronized',
        'kernel_contract': contract,
        'inventory_counts': dict(Counter(row['role'] for row in inventory)),
        'all_callable_cleanroom_entries_share_kernel': True,
        'all_repository_xseq_files_share_kernel': False,
        'separate_demonstration': {
            'path': other.relative_to(TEMPLATE_ROOT.parent).as_posix(),
            'exists': other.is_file(),
            'role': 'separate older demonstration, not imported by current kernel or emulator',
        },
        'source_getnumvar_references_lowered_to_kernel_numeric': dict(direct_reads),
        'remaining_external_subsequences': dict(external_calls),
        'remaining_machine_owned_requirements': [
            'TestMaster device identifiers, drivers, coordinate scaling, limits and interlocks',
            'TMPython interpreter and JSON statement registration',
            'SUB_SYS_AxisWaitFinishList implementation and its Timeout result; preserved unchanged',
            'CAM_12 image acquisition and verified process data path',
        ],
        'xseq_files': inventory,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = dependency_audit()
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding='utf-8')
        print(json.dumps({key: result[key] for key in ('inventory_counts', 'all_callable_cleanroom_entries_share_kernel', 'source_getnumvar_references_lowered_to_kernel_numeric')}, indent=2))
    else:
        print(text)
