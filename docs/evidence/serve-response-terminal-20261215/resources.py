"""Full and projected GETs from recorded terminal resources."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
SOURCE = runpy.run_path(str(HERE / 'citations.py'))
REPLAY = SOURCE['REPLAY']


def cases():
    refs = SOURCE['cases']()
    raw = REPLAY['cases']()
    rows = {}
    for name in ('file', 'web', 'container', 'tool', 'compact', 'moderation'):
        sample = (refs if name in refs else raw)[name]
        row = dict(sample, mode='direct', stream='')
        rows[name] = row
        response = json.loads(row['raw'])
        if name in refs:
            part = response['output'][-1]['content'][0]
            ref, = part['annotations']
            ref['index' if name == 'file' else 'end_index'] = len(part['text']) + 1
            rows[name + '/range'] = dict(row, raw=json.dumps(response), valid=False)
        else:
            items = [item for item in response['output'] if item['type'] == 'reasoning']
            assert len(items) == 2
            def change(key, value):
                copy = deepcopy(response)
                item = next(it for it in copy['output'] if it['id'] == items[1]['id'])
                item[key] = value
                rows[name + '/' + key] = dict(row, raw=json.dumps(copy), valid=False)
            change('summary', [dict(type='reasoning_text', text='incorrect')])
            change('status', 'in_progress')
            change('id', items[0]['id'])
            change('encrypted_content', None if name == 'compact' else 'unexpected')
            if name == 'compact':
                assert row['include'] == ['reasoning.encrypted_content']
                for item in items:
                    del item['encrypted_content']
                rows['hidden'] = dict(row, include=[], raw=json.dumps(response))
                rows['hidden/leak'] = dict(row, include=[], valid=False)
                rows['visible/absent'] = dict(row, raw=json.dumps(response), valid=False)
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    inputs = cases()
    data = runpy.run_path(str(REPLAY['DRIVER']))['capture'](json.loads(plan.read_bytes()), source, inputs)
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, results in data['results'].items():
        print(sdk, 'accepted', sum(v[0] for v in results.values()), 'of', len(inputs),
              'valid rejected', [k for k, v in results.items() if inputs[k]['valid'] and not v[0]])
