"""Use the original Thor tool search resources and events in six SDKs, without dispatch."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in HERE.parents if (p / 'docs/evidence').is_dir())
ORIGIN = ROOT/'docs/evidence/serve-tool-discovery-business-20261113/business.tar.gz'


def samples():
    rows = {}
    with tarfile.open(ORIGIN) as archive:
        def load(kind):
            key = 'business-02/server-' + kind
            request = json.load(archive.extractfile(key + '.request.json'))['request']
            raw = archive.extractfile(key + '.wire').read().decode()
            events = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: {')]
            answer = events[-1]['response'] if events else json.loads(raw)
            assert answer['status'] == 'completed' and answer['output'][1]['type'] == 'tool_search_output'
            assert answer['output'][1]['tools'] == [request['tools'][1]]
            return request, answer, events
        function, result, _ = load('function')
        custom, final, frames = load('custom')
    def child(item):
        return item['tools'][0]['tools'][0]

    def save(key, request, resource, valid, events=None, start=None):
        wire = None if events is None else ''.join(
            'event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in events)
        rows[key] = dict(id=resource['id'], request=request, resource=resource, start=start, wire=wire, valid=valid)
    save('json', function, result, True)
    for key, field, value in [
            ('parameters', 'parameters', {}), ('output', 'output_schema', {}),
            ('no-output', 'output_schema', None), ('strict', 'strict', False),
            ('no-strict', 'strict', None), ('no-parameters', 'parameters', None),
            ('changed-result-limit', 'output_schema', {'type':'object', 'additionalProperties':True}),
            ('reordered', 'parameters', dict(reversed(list(child(result['output'][1])['parameters'].items()))))]:
        copy = deepcopy(result)
        tool = child(copy['output'][1])
        if value is None:
            del tool[field]
        else:
            tool[field] = value
        save('json-' + key, function, copy, key == 'reordered')

    assert [frames[i]['item']['type'] for i in (4,5)] == ['tool_search_output'] * 2
    assert len(frames) == 16 and all(e['sequence_number'] == i for i,e in enumerate(frames))
    for variant, indices in [('original', []), ('added', [4]), ('done', [5]), ('terminal', [15]),
                             ('all', [4,5,15]), ('missing', [4,5,15]), ('reordered', [4,5,15])]:
        events = deepcopy(frames)
        for i in indices:
            tool = child(events[i]['item'] if i != 15 else events[i]['response']['output'][1])
            if variant == 'missing':
                del tool['format']
            elif variant == 'reordered':
                tool['format'] = dict(reversed(list(tool['format'].items())))
            else:
                tool['format'] = dict(type='text')
        ok = variant in ('original', 'reordered')
        save('sse-' + variant, custom, events[-1]['response'], ok, events)
        save('resume-' + variant, custom, events[-1]['response'], ok, events[2:], 1)
        if variant not in ('added','done'):
            save('suffix-' + variant, custom, events[-1]['response'], ok, events[6:], 5)
            save('json-custom-' + variant, custom, events[-1]['response'], ok)
        if variant != 'done':
            save('stored-' + variant, custom, events[-1]['response'], ok, events[:5])
    automatic = deepcopy(function)
    definition = automatic['tools'][1]['tools'][0]
    assert definition.pop('strict') is True
    schema = definition['parameters']
    assert schema.pop('additionalProperties') is False
    assert schema.pop('required') == list(schema['properties'])
    for case in ('valid', 'missing', 'extra'):
        copy = deepcopy(result)
        args = json.loads(copy['output'][2]['arguments'])
        if case == 'missing':
            del args['path']
        elif case == 'extra':
            args['other'] = 42
        copy['output'][2]['arguments'] = json.dumps(args)
        save('inferred-' + case, automatic, copy, case == 'valid')
    return rows


def run(config, directory, output, previous=None):
    cfg = json.loads(config.read_bytes())
    matrix = samples()
    older = None
    if previous:
        older = json.loads(gzip.decompress(previous.read_bytes()))
        matrix = {k:v for k,v in matrix.items() if k.startswith('inferred-')}

    def run_sdk(label):
        lang, version = label.split('-')
        install = cfg['sdks'][label]
        cmd = ([install, '-IB', HERE/'worker.py', directory] if lang == 'python' else
               [cfg['node'], HERE/'worker.mjs', directory, install, version])
        result = json.loads(subprocess.check_output(cmd, input=json.dumps(matrix).encode(), timeout=90))
        assert result['sdk'] == label and result['result'].keys() == matrix.keys()
        decisions = result['result']
        print(label, 'GETs', sum(v[2] for v in decisions.values()),
              'accepted', sum(v[0] == 'accept' for v in decisions.values()),
              'false accepts', sum(v[0] == 'accept' and not matrix[k]['valid'] for k,v in decisions.items()),
              'false refusals', [k for k,v in decisions.items() if v[0] == 'reject' and matrix[k]['valid']])
        return label, decisions
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(pool.map(run_sdk, sorted(cfg['sdks'])))
    readers = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
               for p in [directory/'stream_client.py', directory/'stream_client.mjs']}
    if older:
        assert readers == older['readers'] and results.keys() == older['results'].keys()
        for label, prior in older['results'].items():
            assert set(prior).isdisjoint(matrix) and (prior.keys() | matrix.keys()) == samples().keys()
            results[label].update(prior)
    payload = dict(readers=readers, results=results)
    with output.open('xb') as stream:
        stream.write(gzip.compress((json.dumps(payload,sort_keys=True)+'\n').encode(),mtime=0))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
