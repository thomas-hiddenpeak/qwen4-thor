"""Check stored Thor receipts, HTTP bytes and SDK observations without model access."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import math
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent / 'serve-message-terminal-20261215'
sys.path[:0] = [str(HERE), str(ROOT / 'tools/serve_responses')]
from sdk import cases, events, unpack
from stream_client import ResponseStreamProtocolError, read_response_terminal


def read(name):
    return json.loads((HERE / name).read_bytes())


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def builds():
    thor, prior, native = read('thor.json'), read(PREVIOUS / 'thor.json'), read('native.json')
    assert 'Thor' in thor['model'] and thor['registered'] == prior['registered']
    assert thor['standalone'] == read(PREVIOUS / 'manifest.json')['archive_sha256']
    assert thor['candidate'] == native['engine'] != native['prior'] == prior['registered']['primary']['engine']
    assert native['protocol'] != native['prior_protocol'] and native['sources'] == 1152
    assert len(native['objects']) == 21 and len(native['retained']) == 18
    assert set(native['changed']) == set(thor['builds']['fixed']['changed'])
    for filename, (old, new) in native['changed'].items():
        assert digest(ROOT / filename) == new != old
        if filename.endswith('.cpp'):
            assert filename in native['objects']
    for build in thor['builds'].values():
        assert build['sources'] == prior['registered']['primary']['source_manifest_sha256']
        assert build['production'] == native['prior']
        assert build['libraries'] == prior['builds']['fixed']['libraries']
    for filename, expected in thor['builds']['fixed']['tests'].items():
        if filename == 'entry.cpp':
            p = HERE.parent / 'serve-response-replay-integrity-20261215/entry.cpp'
        else:
            p = ROOT / ('tests' if filename.endswith('_test.cpp') else 'src/server') / filename
        assert digest(p) == expected
    selected = (HERE / 'selected.list').read_text().splitlines()
    assert len(selected) == len(set(selected)) == 30
    assert (HERE / 'targeted.log').read_text().splitlines() == (
        ['[PASS] ' + name for name in selected] + ['30 tests, 30 passed, 0 failed, 0 skipped'])
    old = (HERE / 'base.log').read_text().splitlines()
    assert old[-1] == '3 tests, 0 passed, 3 failed, 0 skipped'
    assert [s[7:] for s in old if s.startswith('[FAIL] ')] == selected[11:14]
    assert read('inventory.json')['inventory_current'] and not read('inventory.json')['errors']
    assert thor['lease'] == digest(HERE / 'gpu-lease.json')
    assert thor['gpu_capture'] == digest(HERE / 'capture.json')


def validate_scores(part, key):
    assert part['text'] == '37' and part['type'] == 'output_text'
    rows = part['logprobs']
    if key == 'ordinary':
        assert not rows
        return []
    assert len(rows) == 2
    for row, token in zip(rows, '37'):
        assert row['token'] == token and row['bytes'] == [ord(token)]
        assert math.isfinite(row['logprob']) and row['logprob'] < 0
        top = row['top_logprobs']
        assert len(top) == (2 if key == 'top' else 0)
        if top:
            assert top[0] == {k: row[k] for k in ('token', 'bytes', 'logprob')}
            assert math.isfinite(top[1]['logprob']) and top[1]['logprob'] < top[0]['logprob']
            assert top[1]['bytes'] and top[1]['token'] != token
    return [r['logprob'] for r in rows]


def business():
    files = unpack('http')
    capture, lease, thor = read('capture.json'), read('gpu-lease.json'), read('thor.json')
    assert capture['registered'] == thor['registered']['primary']['manifest']
    assert capture['protected_before'] == 13 and capture['registered_unchanged']
    assert capture['engine'] == thor['candidate'] and capture['protocol'] == read('native.json')['protocol']
    assert capture['starts'] == 1 and capture['elapsed'] < 520 and capture['ready_after']
    assert capture['exit'] == 0 and not capture.get('forced')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and lease['nvml_session']['worker_reaped']
    assert lease['nvml_session']['completed_queries'] == lease['nvml_session']['queries'] > 0
    records = {r['name']: r for r in capture['requests']}
    assert len(capture['requests']) == len(records) == 18
    assert records.keys() == {name for name in files if name.endswith('.wire')}
    for name, record in records.items():
        raw = files[name].encode()
        assert record['bytes'] == len(raw) and record['sha256'] == sha256(raw).hexdigest()
        assert record['status'] == (404 if 'foreign' in name else 200)
    scores = {}
    for n, key in enumerate(('include', 'top', 'ordinary')):
        request = json.loads(files[key + '-request.json'])
        assert request.get('top_logprobs', 0) == (2 if key == 'top' else 0)
        assert request.get('include', []) == (['message.output_text.logprobs'] if key == 'include' else [])
        saved = json.loads(files[key + '-visible.wire'])
        hidden = json.loads(files[key + '-hidden.wire'])
        assert json.loads(files[key + '-foreign.wire'])['error']['code'] == 'object_not_found'
        assert saved['status'] == 'completed' and saved['usage']['output_tokens'] == 95
        assert saved['usage']['input_tokens'] == 3328
        spawn, queued, wait, child, result, parent = saved['output']
        assert [spawn['action'], wait['action']] == ['spawn_agent', 'wait_agent']
        assert spawn['call_id'] == queued['call_id'] != wait['call_id'] == result['call_id']
        assert json.loads(result['output'][0]['text'])['output'] == '37'
        assert child['agent']['agent_name'] == 'root/reader' and 'agent' not in parent
        assert child['id'] != parent['id'] and child['status'] == parent['status'] == 'completed'
        scores[key] = [validate_scores(t['content'][0], key) for t in (child, parent)]
        projected = deepcopy(saved)
        for i in (3, 5):
            projected['output'][i]['content'][0]['logprobs'] = []
        assert hidden == projected and '"logprob":' not in files[key + '-plain.wire']
        logs = thor['sampling'][4*n:4*n+4]
        assert len(logs) == 4
        for j, line in enumerate(logs):
            assert ('request=chatcmpl-auto-' if j == 2 else 'request=' + saved['id']) in line
            assert line.endswith('logprobs=0 path=greedy' if key == 'ordinary'
                                 else 'logprobs=1 path=target_logits')
        for suffix in ('create', 'stream', 'plain'):
            wire = files[key + '-' + suffix + '.wire']
            if suffix == 'create' and not request['stream']:
                assert json.loads(wire) == saved
                continue
            batch = events(wire)
            assert [e['sequence_number'] for e in batch] == list(range(24))
            options = dict(create=None, stream=['message.output_text.logprobs'], plain=[])
            got = read_response_terminal(batch, request=dict(request, stream=True),
                                         retrieval_include=options[suffix])
            assert got == (hidden if suffix == 'plain' else saved)
    assert scores['include'] == scores['top'] and scores['include'][0] != scores['include'][1]


def clients():
    for k, record in unpack('fixtures').items():
        try:
            read_response_terminal(record['events'], request=record['request'])
        except ResponseStreamProtocolError as error:
            assert k.startswith('before-') and 'Logprobs do not match visible content' in str(error)
        else:
            assert k.startswith('targeted-')
    suite = cases()
    runs, original = unpack('sdk'), unpack('initial-sdk')
    assert set(runs) == set(original) == {
        'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}
    passed = rejected = replaced = 0
    for sdk, result in runs.items():
        assert set(result) == set(original[sdk]) == set(suite)
        for name, row in result.items():
            assert set(row) == ({'node'} if sdk.startswith('node-') else {'sync', 'asynchronous'})
            for entry, value in row.items():
                old = original[sdk][name][entry]
                if name.startswith(('before-', 'targeted-')):
                    assert old[0] == 'rejected' and old[3] is None
                    replaced += 1
                else:
                    assert old == value
                assert value[1] == suite[name]['id']
                assert value[2] == (['POST', 'GET'] if name.endswith('-lookup') else ['POST'])
                if name.startswith(('before-', 'bad-')):
                    assert value[0] == 'rejected' and value[3] is not None
                    rejected += 1
                else:
                    assert value[0] == 'completed' and value[4] == []
                    passed += 1
    assert (passed, rejected, replaced) == (110, 80, 40)


if __name__ == '__main__':
    builds()
    business()
    clients()
    print('PASS 30 native cases, 3 delegated Responses, 15 GETs, 110 accepted and 80 rejected SDK reads')
