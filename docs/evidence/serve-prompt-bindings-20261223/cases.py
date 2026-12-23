"""Registered templates, live replacements and literal history during retrieval."""
from copy import deepcopy
from pathlib import Path
import runpy

BASE = Path(__file__).resolve().parents[1]/'serve-verified-project-title-20261223'


def change(sample, slot, case):
    definition = sample[slot]['definition']
    settings = definition['request']
    if case == 'extra':
        definition['tool_choice'] = 'none'
    elif case in ('store', 'stream', 'previous_response_id'):
        settings[case] = dict(store=False, stream=True, previous_response_id='resp_other')[case]
    elif case == 'missing':
        settings['instructions'] = '{{missing}}'
    elif case == 'unknown':
        settings['input'].insert(0, dict(role='system', content='{{missing}}'))
    elif case == 'unused':
        settings['input'][0]['content'] = 'literal'
    elif case == 'null':
        settings['input'][0]['content'] = None
    elif case == 'phase':
        settings['input'][0]['phase'] = 'final_answer'
    elif case == 'part':
        settings['input'][0]['content'] = [dict(type='input_text', text='{{ topic }}', extra=None)]
    elif case == 'role':
        settings['input'][0]['role'] = 'tool'
    elif case == 'cache':
        settings['input'][0]['content'] = [dict(type='input_text', text='{{topic}}', prompt_cache_breakpoint=None)]
    elif case == 'type':
        settings['input'][0]['type'] = None
    elif case == 'override':
        settings['instructions'] = None
    elif case == 'literal':
        # Request content contains literal braces introduced by the variable.
        settings['input'][0]['content'] = [dict(type='input_text', text='Use {{ topic }}.')]
    elif case == 'escaped':
        # The parent result is checked against the rendered instructions.
        settings['instructions'] = '{{topic}}'
        sample['source']['resource']['instructions'] = 'Docs {{literal}}'
    else:
        raise AssertionError(case)


def cases():
    seed = runpy.run_path(str(BASE/'cases.py'))['cases']()
    samples = {}
    for mode in ('get', 'key', 'ok'):
        for slot in ('pv', 'fv'):
            names = ['extra', 'store', 'stream', 'previous_response_id', 'missing', 'unknown', 'override']
            if slot == 'pv':
                names += ['unused', 'null', 'phase', 'part', 'role', 'cache', 'type', 'literal', 'escaped']
            for name in names:
                ok = name in ('override', 'literal', 'escaped')
                if slot == 'fv' and mode == 'ok' and not ok:
                    # A damaged second turn cannot issue the original checkpoint.
                    continue
                sample = deepcopy(seed[mode+'/title/history'])
                if mode == 'ok' and not ok:
                    sample['issued'] = deepcopy(sample['pv'])
                change(sample, slot, name)
                sample['outcome'] = 'ok' if ok else 'invalid'
                samples[f'{mode}/{slot}/{name}'] = sample
    return samples
