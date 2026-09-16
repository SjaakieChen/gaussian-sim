"""Kernel-owned identifiers and numeric settings; never reads machine INIs.

Edit the adjacent JSON and regenerate/check all universal wrappers together.
Rotary/cursor values retain TestMaster's native numeric ABI: the vendor labels
say [um], but that does not establish a degree/radian conversion for these axes.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from types import MappingProxyType

CONFIG_PATH = Path(__file__).with_suffix('.json')


def load_config(path: Path = CONFIG_PATH) -> dict:
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate kernel configuration key: {key}')
            result[key] = value
        return result

    config = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object)
    if type(config.get('schema_version')) is not int or config['schema_version'] != 1:
        raise ValueError('unsupported kernel configuration schema')
    axes = config.get('axes', [])
    names = [axis['name'] for axis in axes]
    fields = [axis['result_field'] for axis in axes]
    if not names or len(names) != len(set(names)) or len(fields) != len(set(fields)):
        raise ValueError('kernel axes and result fields must be nonempty and unique')
    for axis in axes:
        if not all(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', axis[key]) for key in ('name', 'result_field')):
            raise ValueError('invalid kernel axis identifier')
        if axis['kind'] not in ('linear', 'rotary', 'cursor') or axis['unit'] not in ('um', 'testmaster_native'):
            raise ValueError('invalid kernel axis kind or unit')
    presets = config.get('velocity_presets', {})
    if not presets:
        raise ValueError('kernel velocity presets are required')
    for name, value in presets.items():
        if not re.fullmatch(r'Velocity[A-Za-z0-9]+', name):
            raise ValueError('invalid kernel numeric identifier')
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f'kernel velocity {name} must be a positive finite number')
    for name, members in config['pose_profiles'].items():
        if not members or len(members) != len(set(members)) or set(members) - set(names):
            raise ValueError(f'invalid kernel pose profile {name}')
    if config['pose_profiles'].get('all_axes') != names:
        raise ValueError('all_axes must preserve the configured axis order')
    return config


_CONFIG = load_config()
STAGE_ALLOWLIST = tuple(axis['name'] for axis in _CONFIG['axes'])
STAGE_RESULT_FIELDS = MappingProxyType({axis['name']: axis['result_field'] for axis in _CONFIG['axes']})
STAGE_UNITS = MappingProxyType({axis['name']: axis['unit'] for axis in _CONFIG['axes']})
STAGE_LIST_PROFILES = MappingProxyType({key: tuple(value) for key, value in _CONFIG['pose_profiles'].items()})
KERNEL_NUMERIC_VALUES = MappingProxyType(dict(_CONFIG['velocity_presets']))
KERNEL_NUMERIC_NAMES = tuple(KERNEL_NUMERIC_VALUES)
ALL_10_STAGES = STAGE_LIST_PROFILES['all_10']
OPTICAL_STAGES = STAGE_LIST_PROFILES['optical_4']
