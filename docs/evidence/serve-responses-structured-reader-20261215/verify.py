"""Verify retained transport decisions and replay responses without network or model."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

d = Path(__file__).resolve().parent
root = d.parents[2]
sys.path.insert(0, str(d))
from matrix import matrix


def load(name):
    return json.loads((d / name).read_bytes())


def check():
    registered = load('../serve-inference-contract-release-20261214/registration/packages.json')
    prior = load('../serve-chat-structured-receipt-20261215/plan.json')
    plan = load('plan.json')
    assert plan['publication_revision'] == prior['publication_revision'] == 782
    assert plan['format'] == prior['format'] == 'q4t-incremental-distribution-v2'
    assert plan['roles'].keys() == prior['roles'].keys() == {'primary', 'fallback'}
    readers = {key: load(key + '.json') for key in ('registered', 'before', 'current')}
    for role in plan['roles']:
        first, last = prior['roles'][role], plan['roles'][role]
        assert first['manifest'] == last['manifest'] == registered[role]['manifest_sha256']
        assert first['release'] == last['release']
        assert first['files'].keys() == last['files'].keys()
        delta = {k for k in last['files'] if last['files'][k] != first['files'][k]}
        assert delta == {'engine/clients/tools/serve_responses/stream_client.' + ext
                         for ext in ('py', 'mjs', 'd.mts')}
        for path in delta:
            rel = path.removeprefix('engine/clients/')
            name = Path(rel).name
            assert registered[role]['client_files'][rel] == readers['registered']['readers'][name]
            assert last['changes'][path] == registered[role]['client_files'][rel]
            assert first['files'][path] == readers['before']['readers'][name]
            assert last['files'][path] == readers['current']['readers'][name]
            assert hashlib.sha256((root / rel).read_bytes()).hexdigest() == last['files'][path]
    python = (d / 'python.log').read_text().splitlines()
    node = (d / 'node.log').read_text().splitlines()
    assert sum(line.endswith(' ... ok') for line in python) == 67 and python[-1] == 'OK'
    assert '# pass 63' in node and '# skipped 0' in node and '# fail 0' in node
    rows = matrix()
    assert len(rows) == 51 and sum(r['valid'] for r in rows.values()) == 23
    assert {r['start'] for r in rows.values() if r['valid']} == set(range(20)) | {None}
    for name, record in readers.items():
        assert set(record['results']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                                          'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
        for verdicts in record['results'].values():
            assert verdicts.keys() == rows.keys()
            for label, case in rows.items():
                expected = name != 'current' or case['valid']
                seq = 19 if expected and case['mode'] == 'stream' else case['checkpoint']
                assert verdicts[label] == [expected, seq], (name, label)
    spec = importlib.util.spec_from_file_location('reader', root / 'tools/serve_responses/stream_client.py')
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    for name, row in rows.items():
        events = [json.loads(line[6:]) for line in row['stream'].splitlines() if line.startswith('data: {')]
        if name.endswith('-stream'):
            assert ''.join(e['delta'] for e in events if 'delta' in e) == events[16]['text'] == (
                events[17]['part']['text']) == events[18]['item']['content'][0]['text'] == (
                events[19]['response']['output'][0]['content'][0]['text'])
        cursor = client.ResponseStreamCursor(row['id'], row['start'])
        try:
            if row['mode'] == 'direct':
                item = client.read_response_resource(json.loads(row['raw']), request=row['request'])
            else:
                item = client.read_response_terminal(events, cursor=cursor, request=row['request'],
                                                     retrieve_stored=lambda rid: json.loads(row['raw']))
            assert row['valid'] and item['id'] == row['id']
            assert item['output'][0]['content'][0]['text'] == row['text']
        except client.ResponseStreamProtocolError as exc:
            assert exc.response_id == row['id'] and not row['valid'], (name, exc)
        assert cursor.sequence_number == row['checkpoint']
    print('Responses: 130 unit tests, 23 controls and 28 rejections per SDK, both distribution roles OK')


if __name__ == '__main__':
    check()
