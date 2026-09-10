"""Read-only integrity and syntax checks for this emulator-program snapshot."""
import ast
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET


def validate():
    root = Path(__file__).resolve().parent
    manifest = json.loads((root / 'file_manifest_sha256.json').read_text())
    actual = {p.relative_to(root).as_posix(): p for p in root.rglob('*')
              if p.is_file() and '__pycache__' not in p.parts
              and p.name != 'file_manifest_sha256.json'}
    assert set(actual) == set(manifest['files']), 'Package file inventory changed'
    for name, record in manifest['files'].items():
        raw = actual[name].read_bytes()
        assert hashlib.sha256(raw).hexdigest() == record['sha256'], name
        assert len(raw) == record['size_bytes'], name
        if name.endswith('.py'):
            ast.parse(raw.decode('utf-8-sig'), filename=name)
        elif name.endswith('.xseq'):
            ET.fromstring(raw)
        elif name.endswith('.json'):
            json.loads(raw.decode('utf-8-sig'))
    print(f"PASS: {len(actual)} sealed files; Python, YASE XML and JSON syntax valid")


if __name__ == '__main__':
    validate()
