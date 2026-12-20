"""Compare typed approval proposals and receipts with the same request on both handoff archives."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DRIVER = HERE.parent/'serve-mcp-approval-correlation-20261216'
PREVIOUS = HERE.parent/'serve-response-operation-20261220'
SOURCE = runpy.run_path(str(DRIVER/'scenarios.py'))
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
POSITIVE = {'clean', 'redacted', 'nulls', 'filter', 'connector', 'tunnel'}


def fixtures():
    rows = {}
    samples = SOURCE['rows']()
    for phase in ('proposal', 'approved', 'denied'):
        source = samples[('approved' if phase == 'proposal' else phase) + '/json/ok']
        prior = json.loads(source['prior'])
        prior['tools'][0]['server_url'] = 'https://q4t.invalid/mcp'
        if phase == 'proposal':
            original, resource = deepcopy(source['initial']), prior
            original.pop('text')  # A pending proposal has no final structured text.
        else:
            original, resource = source['request'], json.loads(source['saved'])
        name = prior['output'][-1]['name']
        assert name == resource['output'][-1 if phase == 'proposal' else 0]['name']
        rule = dict(tool_names=[name], read_only=True)
        policy = dict(always=rule, never=dict(tool_names=['other']))
        changes = {
            'clean': {}, 'redacted': {}, 'nulls': {}, 'filter': {}, 'connector': {}, 'tunnel': {},
            'approval': dict(require_approval='never'), 'server': dict(server_label='other'),
            'description': dict(server_description='other'), 'callers': dict(allowed_callers=['programmatic']),
            'deferred': dict(defer_loading=True), 'allowed': dict(allowed_tools=['other']),
            'nested': dict(require_approval=dict(never=rule)), 'target': dict(server_url='https://other.invalid/'),
            'read-only': dict(allowed_tools=dict(rule, read_only=False)),
            'approval-read': dict(require_approval=dict(policy, always=dict(rule, read_only=False))),
            'extra': dict(tunnel_id='extra'), 'missing': {}, 'duplicate': {}, 'drop': {},
            'credentials': dict(headers={'x-test': 'fixture'}), 'invalid-call': {},
        }
        for label, patch in changes.items():
            body, reply = deepcopy(original), deepcopy(resource)
            submitted, = body['tools']
            actual, = reply['tools']
            actual.pop('server_url', None)
            assert submitted == actual
            if label == 'nulls':
                submitted.update(allowed_callers=None, require_approval=None)
                actual.update(allowed_callers=None, require_approval=None)
            if label in ('filter', 'nested', 'read-only', 'approval-read'):
                submitted.update(allowed_tools=rule, require_approval=policy)
                actual.update(allowed_tools=rule, require_approval=policy)
            target = {'connector':dict(connector_id='connector_googledrive'),
                      'tunnel':dict(tunnel_id='fixture')}.get(label, dict(server_url='https://q4t.invalid/mcp'))
            if label != 'redacted':
                submitted.update(target)
            if label != 'missing':
                actual.update(target)
            public = deepcopy(actual)
            actual.update(patch)
            if label == 'duplicate':
                reply['tools'].append(actual)
            if label == 'drop':
                del reply['tools']
            if label == 'invalid-call':
                reply['output'][-1 if phase == 'proposal' else 0]['server_label'] = 'other'
            modes = ['json'] if phase == 'proposal' else ['json', 'sse', 'suffix', 'lookup', 'progress']
            for mode in modes:
                if mode == 'progress' and label == 'invalid-call':
                    continue
                case = dict(id=reply['id'], prior=json.dumps(prior), initial=source['initial'],
                            request=dict(body), saved=json.dumps(reply), inline=phase == 'proposal', mode=mode)
                if mode != 'json':
                    case['request']['stream'] = True
                    events = SOURCE['stream'](deepcopy(reply))
                    if mode == 'progress':
                        # Only the first lifecycle event carries the change.
                        events = SOURCE['stream'](dict(reply, tools=[public]))
                        events[0]['response'] = dict(reply, output=[], status='in_progress',
                                                     completed_at=None, usage=None)
                    if mode == 'suffix':
                        events = events[6:]
                    if mode == 'lookup':
                        events = events[:1]
                    case['stream'] = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                                             for e in events)
                rows['/'.join((phase, mode, label))] = case
    return rows


def collect(work, sdk, rows, pins):
    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == digest
    payload = json.dumps(rows).encode()

    def run(pair):
        side, tag = pair
        root = work/side/'tools/serve_responses'
        cmd = ([sdk[tag], '-IBWignore', DRIVER/'python.py', root/'stream_client.py', 'after']
               if tag.startswith('python-') else
               ['node', DRIVER/'node.mjs', sdk[tag], root/'stream_client.mjs', 'after'])
        result = json.loads(subprocess.run(cmd, input=payload, stdout=subprocess.PIPE,
                                           check=True, timeout=90).stdout)
        assert result['version'] == tag.split('-')[1]
        return side, tag, result['cases']

    values = dict(old={}, new={})
    with ThreadPoolExecutor(3) as pool:
        for side, tag, clients in pool.map(run, [(s, t) for s in pins for t in TAGS]):
            values[side][tag] = clients
    path = work/'observations.json.gz'
    path.write_bytes(gzip.compress(json.dumps(values, separators=(',', ':')).encode(), mtime=0))
    return path


def check(records, rows):
    assert set(records) == {'old', 'new'}
    counts = dict(positive=0, stopped=0, preserved=0)
    for side, versions in records.items():
        assert set(versions) == set(TAGS)
        for tag, results in versions.items():
            assert results.keys() == rows.keys()
            for name, clients in results.items():
                assert set(clients) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
                phase, mode, label = name.split('/')
                accept = label in POSITIVE or side == 'old' and label != 'invalid-call'
                path = ['prior', 'GET' if mode == 'json' else 'POST']
                if mode == 'lookup':
                    path.append('GET')
                cursor = {'json': None, 'lookup': 0, 'progress': 12 if accept else None, 'suffix': 12 if accept else 5,
                          'sse': 12 if accept else 0}[mode]
                expected = ['completed' if accept else 'rejected', rows[name]['id'], path, cursor]
                for client, result in clients.items():
                    assert result == expected, (side, tag, name, client, result, expected)
                    if side == 'new':
                        counts['positive' if accept else 'preserved' if label == 'invalid-call' else 'stopped'] += 1
    assert counts == dict(positive=660, stopped=1650, preserved=90)
    return counts


def main():
    def load(path):
        return json.loads(path.read_bytes())

    pins = dict(old=load(PREVIOUS/'readback.json'), new=load(HERE/'readback.json'))
    assert pins['new']['previous_archive_sha256'] == pins['old']['final_archive_sha256']
    old, new = (p['files'] for p in pins.values())
    assert len(old) == 8 and old.keys() == new.keys()
    assert sorted(k for k in old if old[k] != new[k]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    for path, digest in new.items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == digest
    rows = fixtures()
    path = HERE/'observations.json.gz'
    if len(sys.argv) == 3:
        work, sdk = map(Path, sys.argv[1:])
        path = collect(work, load(sdk), rows, pins)
    print(len(rows), check(json.loads(gzip.decompress(path.read_bytes())), rows))


if __name__ == '__main__':
    main()
