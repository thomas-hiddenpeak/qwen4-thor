"""Registered prompt byte limits, before live overrides and input page lookup."""
from copy import deepcopy
import json
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'
LIMIT = 256 * 1024


def size(definition):
    return len(json.dumps(definition, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode())


def fill(sample, slot, variant, over):
    definition = sample[slot]['definition']
    settings = definition['request']
    if variant == 'empty':
        settings['tools'] = []
    elif variant == 'function':
        settings['tools'] = [dict(type='function', name='unused')]
    settings['temperature'] = 0.25
    settings['instructions'] = '核对原件\n"引用"\\\t\b\f\r\u001f'
    settings['instructions'] += 'x' * (LIMIT + over - size(definition))
    assert size(definition) == LIMIT + over
    if slot == 'pv':
        sample['source']['request']['instructions'] = 'project'
        sample['source']['resource']['instructions'] = 'project'
    else:
        assert sample['body']['instructions']


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for slot in ('pv', 'fv'):
            for variant in ('omitted', 'empty', 'function'):
                for over in (False, True):
                    if mode == 'ok' and over and slot == 'fv':
                        # Issuance of an oversized follow-up cannot be simulated by this driver.
                        continue
                    sample = deepcopy(seed[mode+'/title/history'])
                    fill(sample, slot, variant, over)
                    if mode == 'ok' and over:
                        sample['issued'] = deepcopy(sample['pv'])
                        sample['issued']['definition']['request']['instructions'] = 'valid at issuance'
                    sample['outcome'] = 'invalid' if over else 'ok'
                    label = 'over' if over else 'limit'
                    samples[f'{mode}/{slot}/{variant}/{label}'] = sample
        sample = deepcopy(seed[mode+'/title/history'])
        for slot in ('pv', 'fv'):
            fill(sample, slot, 'omitted', False)
        sample['outcome'] = 'ok'
        samples[f'{mode}/both/omitted/limit'] = sample
    return samples
