"""Read the effective function contract after each resolved history."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from hashlib import sha256
import gzip
import json
import runpy
import subprocess
import sys

BASE = Path(__file__).resolve().parent.parent/'serve-inherited-tool-projection-20261221'
prior = runpy.run_path(str(BASE/'cases.py'))


def plans():
    for original in prior['rows']():
        seed, group, mode = original['name'].split(':')
        if seed != 'optional' or group not in ('conversation', 'previous', 'search', 'namespace'):
            continue
        for kind, rule in (
            ('minimum', dict(minimum=0.25)), ('maximum', dict(maximum=0.25)),
            ('exclusiveMin', dict(exclusiveMinimum=0.125)), ('exclusiveMax', dict(exclusiveMaximum=0.5)),
            ('multiple', dict(multipleOf=0.25)), ('constant', dict(const=0.25)),
            ('choices', dict(enum=[0.25, 1])), ('exact', dict(minimum='precise')),
            ('required', dict(minimum=0.25)), ('advisory', dict(minimum=0.25)),
            ('fallback', dict(minimum=0.25)), ('omitted', dict(minimum=0.25)),
        ):
            if kind == 'omitted' and group != 'namespace':
                continue
            row = deepcopy(original)
            row['name'] = ':'.join((kind, group, mode))
            history = row['resolved'][:-1]
            if group == 'search':
                history[0].update(execution='client', status='completed', id='ts_a')
                history[1]['execution'] = 'client'
            history[-1]['id'] = 'tools_a'
            tool = prior['child'](history[-1]['tools'])
            if kind != 'omitted':
                tool['strict'] = {'required': True, 'advisory': False}.get(kind)
            params = tool['parameters']
            params['properties'] = dict(score=dict(type='number', **rule))
            if kind == 'required':
                params.update(required=['score'], additionalProperties=False)
            if kind == 'fallback':
                params['additionalProperties'] = True
            tool['output_schema'] = dict(type='number', minimum=0.25)
            yield row


def wire(value):
    return json.dumps(value, separators=(',', ':')).replace('"precise"', '0.25000000000000001')


def capture(binary, out):
    rows = list(plans())
    data = ''.join(wire(r)+'\n' for r in rows).encode()
    process = subprocess.run([binary], input=data, stdout=subprocess.PIPE, check=True, timeout=30)
    lines = process.stdout.splitlines()
    observations = {}
    for plan, result in zip(rows, lines, strict=True):
        assert json.loads(result)['name'] == plan['name']
        observations[plan['name']] = dict(sha256=sha256(wire(plan).encode()).hexdigest(), raw=result.decode())
    out.write_bytes(gzip.compress(json.dumps(observations, sort_keys=True).encode(), mtime=0))


def cases():
    source = Path(__file__).resolve().parent/'native.json.gz'
    captured = json.loads(gzip.decompress(source.read_bytes()))
    native = {name: dict(output=json.loads(line['raw'])) for name, line in captured.items()}
    for row in plans():
        name = row['name']
        kind, group, _ = name.split(':')
        snapshot = captured[name]
        assert snapshot['sha256'] == sha256(wire(row).encode()).hexdigest()
        active = prior['child'](json.loads(snapshot['raw'], parse_float=Decimal)['active'])
        strict = active['strict']
        assert strict is (kind not in ('advisory', 'fallback'))
        if strict:
            assert active['parameters']['required'] == ['score']
            assert active['parameters']['additionalProperties'] is False
        if kind == 'exact':
            assert active['parameters']['properties']['score']['minimum'] == Decimal('0.25000000000000001')
        base = prior['setup'](row, native)
        items = base['history']['inherited'].pop('items')
        page = dict(object='list', data=items, first_id=items[0]['id'], last_id=items[-1]['id'], has_more=False)
        origin = base['history']['inherited']
        valid = '{"score":0.25000000000000001}' if kind == 'exact' else '{"score":0.25}'
        for edit, direction in [('valid', 'get'), ('missing', 'get'), ('missing', 'stream'),
                                ('valid', 'lookup' if row['beta'] else 'numeric'), ('result', 'stream'),
                                ('boundary', 'numeric' if row['beta'] else 'lookup')]:
            if edit == 'boundary' and kind in ('advisory', 'fallback'):
                continue
            answer = deepcopy(base['answer'])
            args = valid
            if edit == 'missing':
                args = '{}'
            if edit == 'boundary':
                args = ('{"score":0.75}' if kind in ('maximum', 'exclusiveMax') else
                        '{"score":0.25}' if kind == 'exact' else '{"score":0.125}')
            answer['output'][-1]['arguments'] = args
            frames = prior['events'](answer)
            after = len(frames)-2 if direction == 'numeric' else None
            flow = frames[-1:] if direction == 'numeric' else frames[:-1] if direction == 'lookup' else frames
            events = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in flow)
            expected = ('output' if edit == 'result' else 'read' if edit == 'boundary'
                        or edit == 'missing' and strict else 'delivered')
            yield name+'/'+edit+'/'+direction, dict(
                body=dict(base['request'], store=True, stream=True), rid=answer['id'], origin=origin,
                mode=direction, after=after, page=wire(page), saved=json.dumps(answer), wire=events,
                result='0.125' if edit == 'result' else '0.25', beta=row['beta'], expected=expected)


if __name__ == '__main__':
    capture(sys.argv[1], Path(sys.argv[2]))
