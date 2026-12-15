"""Offline checks for frozen client, SDK transport and native planner observations."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy
from urllib.parse import parse_qs

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
PREVIOUS = HERE.parent / 'serve-response-terminal-diagnostics-20261216'
TRACE = HERE.parent / 'serve-chat-mixed-history-20261212'
PLANNER = HERE.parent / 'serve-chat-history-presence-20261216'
CLIENTS = {'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def identities():
    now = read(HERE / 'readback.json')
    old = read(PREVIOUS / 'readback.json')
    assert now['registered_revision'] == 790 and not now['installed']
    assert now['model_starts'] == now['live_tool_requests'] == 0
    assert now['previous_archive_sha256'] == old['final_archive_sha256'] != now['final_archive_sha256']
    assert len(now['files']) == 8 and old['files'].keys() == now['files'].keys()
    assert now['files'] == {path: sha(ROOT / path) for path in old['files']}
    assert {p for p, h in now['files'].items() if old['files'][p] != h} == CLIENTS
    packages = read(BASE / 'registration/packages.json')
    assert set(now['packages']) == {'primary', 'fallback'}
    for role, installed in now['packages'].items():
        assert installed['manifest_sha256'] == packages[role]['manifest_sha256']
        for path in CLIENTS:
            assert installed['client_files'][path] == packages[role]['client_files'][path] != now['files'][path]
    native = read(PLANNER / 'build.json')
    assert now['planner'] == native['program'] and now['native_sources'] == native['sources']
    trace = TRACE / 'http.json.gz'
    proof = read(TRACE / 'change-validation.json')
    assert sha(trace) == proof['artifacts'][str(trace.relative_to(ROOT))]
    assert sha(ROOT / 'src/server/chat_storage.cpp') == proof['inputs']['src/server/chat_storage.cpp']


def check_queries(actual, scenario):
    assert len(actual) == scenario['requests']
    for index, query in enumerate(actual):
        match = dict(order=['asc'], limit=['100'])
        if index:
            match['after'] = [scenario['pages'][index-1]['last_id']]
        assert parse_qs(query, strict_parsing=True) == match


def transport():
    samples = runpy.run_path(str(HERE / 'scenarios.py'))['samples'](HERE.parent)
    expected = {k: v['expected'] for k, v in samples.items() if v['expected'] is not None}
    assert len(samples) == 55 and len(expected) == 17
    assert expected['real'] == expected['split-4'] == expected['one-at-a-time']
    assert expected['visual'][2]['content'][2]['video_timestamps'] == [0, 1]
    clients = read(HERE / 'clients.json.gz')
    assert set(clients) == {'standard', 'node-6.34.0', 'node-7.47.0'}
    for results in clients.values():
        assert results.keys() == samples.keys()
        assert sum(len(row['queries']) for row in results.values()) == 106
        for name, result in results.items():
            check_queries(result['queries'], samples[name])
            assert result['online'] == result['offline'] == samples[name]['expected'], name
    sdk = read(HERE / 'official.json.gz')
    assert set(sdk) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                        'node-6.34.0', 'node-7.47.0'}
    for version, batch in sdk.items():
        assert batch['version'] == version and batch['rows'].keys() == expected.keys()
        assert sum(len(row['gets']) for row in batch['rows'].values()) == 46
        for name, result in batch['rows'].items():
            check_queries(result['gets'], samples[name])
            assert result['sent'] == dict(model='qwen3.8-flash-next', messages=expected[name]), name


def projection():
    evidence = read(HERE / 'planner.json.gz')
    original, raw, stripped = evidence['before']
    assert raw['error']['param'] == 'messages[0].id'
    assert stripped['prompt'] != original['prompt']
    assert 'Reviewed. No Read access granted.writes.' in original['prompt']
    current = evidence['native']
    assert len(current) == 9 and all(len(row) == 14 and row['prompt'] for row in current.values())
    assert original == current['real'] != current['refusal-explicit']
    assert current['original-next'] == current['restored-next'] != original
    first, restored = evidence['native-request']
    assert first == restored and first['store'] is True and first['prompt']
    assert {k for k, ok in evidence['initial-quality'].items() if not ok} == {
        'name', 'reason', 'frame-order', 'time-order', 'time-count', 'frame-label'}
    assert read(HERE / 'initial.json.gz')['first_check'] == evidence['initial-quality']
    logs = read(HERE / 'tests.json.gz')
    for tag, count in [('bridge', 16), ('receipts', 23), ('py', 4)]:
        assert f'Ran {count} tests' in logs[tag] and logs[tag].rstrip().endswith('OK')
    assert 'pass 3' in logs['js'] and 'fail 0' in logs['js']
    assert 'generated contract drift' in logs['old-pins']


if __name__ == '__main__':
    identities()
    transport()
    projection()
    print('L1 stored Chat: 55 cases per reader, 276 SDK GET and 102 SDK POST in memory.')
