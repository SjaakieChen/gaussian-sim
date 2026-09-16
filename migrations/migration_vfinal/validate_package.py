"""Validate the sealed source package without contacting TestMaster or hardware."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    raw = path.read_bytes()
    return {'size_bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def validate(runtime=False, source=None, working=None):
    root = Path(__file__).resolve().parent
    expected = read_json(root / 'file_manifest_sha256.json')['files']
    actual = {p.relative_to(root).as_posix(): p for p in root.rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.name != 'file_manifest_sha256.json'}
    assert set(actual) == set(expected), 'Package inventory differs'
    counts = {'python': 0, 'json': 0, 'xseq': 0}
    for name, path in actual.items():
        assert digest(path) == expected[name], f'Package bytes differ: {name}'
        raw = path.read_bytes()
        if path.suffix == '.py':
            ast.parse(raw.decode('utf-8-sig'), filename=name)
            counts['python'] += 1
        elif path.suffix == '.json':
            json.loads(raw.decode('utf-8-sig'))
            counts['json'] += 1
        elif path.suffix == '.xseq':
            tree = ET.fromstring(raw)
            counts['xseq'] += 1
            for statement in tree.iter('Statement'):
                if statement.get('Name') == 'TMPython_ExecuteScript':
                    parameters = {p.get('Name'): p for p in statement.findall('Parameter')}
                    assert 'ParamIn' in parameters and 'ParamOut' in parameters, name
                    assert parameters['Interpreter'].get('StringValue') == 'Python_310_PYTHON_AUTOMATION_INTERPRETER', name
            xml = ET.tostring(tree, encoding='unicode')
            for forbidden in ('Python_310_ALIGNMENT_TEST', 'Python_37_PYTHON_AUTOMATION_INTERPRETER', '#SM_PROCESS#\\Python', 'Name="Input JSON"', 'Name="Result JSON"'):
                assert forbidden not in xml, f'Unsupported machine field: {name}: {forbidden}'
    provenance = read_json(root / 'source_manifest.json')
    payload_names = {name for name in actual if name.startswith('Python_Automation/')}
    assert payload_names == set(provenance['files']), 'Payload provenance inventory differs'
    for name, row in provenance['files'].items():
        recorded = {key: row[key] for key in ('size_bytes', 'sha256')}
        assert expected[name] == recorded, name
        for location in (source, working):
            if location:
                assert digest(Path(location) / row['source_path']) == recorded, f'Source/destination differs: {name}'
    process = root / 'Python_Automation'
    python_env = process / 'python_env'
    entries = read_json(python_env / 'program_entries.json')['entries']
    wrappers = list((process / 'SUB_cleanroom_manual').glob('*.xseq')) + list((process / 'SUB_cleanroom_vision_workflow').glob('*.xseq'))
    assert len(entries) == len(wrappers) == 15
    assert {entry['entry_id'] for entry in entries} == {path.stem for path in wrappers}
    for entry in entries:
        module_path = python_env / (entry['module'].replace('.', '/') + '.py')
        tree = ast.parse(module_path.read_text(encoding='utf-8-sig'))
        assert any(isinstance(node, ast.FunctionDef) and node.name == entry['function'] for node in tree.body), entry['entry_id']
    result = {'status': 'passed', 'sealed_files': len(actual), 'payload_files': len(payload_names), 'registrations': len(entries), **counts}
    if runtime:
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(python_env))
        from program_registry import populate_registry
        from standard_cleanroom_host import EntryRegistry
        registry = populate_registry(EntryRegistry(), python_env)
        for entry in entries:
            module = importlib.import_module(entry['module'])
            assert Path(module.__file__).resolve().is_relative_to(python_env), entry['module']
            assert callable(registry.get(entry['entry_id'])), entry['entry_id']
        result['runtime_imports'] = 'passed'
    if source:
        result['source_bytes'] = 'matched'
    if working:
        result['working_bytes'] = 'matched'
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', action='store_true')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--working', type=Path)
    args = parser.parse_args()
    validate(args.runtime, args.source, args.working)
