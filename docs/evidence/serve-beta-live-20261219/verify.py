"""Replay only saved observations, including counterexamples. No SDK or service."""
import copy
import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples

SDK = HERE.parent / 'serve-sdk-beta-recovery-20261219'
ISSUE = HERE.parent / 'serve-combined-delivery-20261217'


def load(path):
    return json.loads(path.read_bytes())


def verify(data):
    r = data['result']
    pub = load(ISSUE / 'issued.json')['publication']
    package = load(ISSUE / 'registration/packages.json')['primary']
    reader = load(SDK / 'readback.json')
    assert data['client']['files'] == len(reader['files']) == 8
    assert data['client']['sha256'] == reader['final_archive_sha256']
    assert r['reader'] == reader['files']['tools/serve_responses/stream_client.py']
    helper = HERE.parents[2] / 'tools/serve_responses/write_client.py'
    assert hashlib.sha256(helper.read_bytes()).hexdigest() == load(SDK / 'helpers.json')['current'][helper.name]
    assert r['sdk'] == '3.55.1' and r['revision'] == pub['publication_revision'] == 794
    assert r['engine'] == pub['engine'] == package['binary']
    assert r['manifest'] == pub['primary'] == package['manifest_sha256']
    assert r['ingress'] == package['ingress_sha256']
    assert r['status'] == 'OBSERVED' and r['starts'] == 1 and r['exit'] == 0
    assert r['protected'] == pub['protected_files'] == 13 and r['unchanged'] and r['ports_free']
    lease = load(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    verify_lease_samples(lease, data['queries'])
    assert {tuple(q['pids']) for q in data['queries']} == {(), (r['pid'],)}
    events = data['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 410
    assert all(not e['conflicts'] and not e['unreadable_processes']
               for e in events if e['event'] in ('monitor', 'preflight'))
    assert sum(e['event'] == 'monitor' for e in events) > 0

    results = [r['recovered'], r['resumed'], r['cancel']]
    ids = [row['id'] for row in results]
    assert len(set(ids)) == 3
    assert r['unread'] and r['recovered'] == r['retrieved'] == r['late_cancel']
    assert r['resumed'] == r['full'] and r['cancel'] == r['confirmed']
    assert [row['status'] for row in results] == ['completed', 'completed', 'cancelled']
    assert all(row['output'][0]['content'][0]['text'] == '42' for row in results[:2])
    assert len(data['ends']) == 3
    for row, expected in zip(results, (88, 88, 95)):
        usage = row['usage']
        assert usage['input_tokens'] > 0 and usage['output_tokens'] > 0
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'] == expected
    for line, rid, reason in zip(data['ends'], ids, ('completed', 'completed', 'explicit_cancel')):
        assert f' id={rid} event=end ' in line and ' released=1 ' in line and f' reason={reason} ' in line
    for frames, rid in [(r['zero'], ids[1]), (r['partial'], ids[2])]:
        assert frames[0]['type'] == 'response.created' and frames[0]['response']['id'] == rid
        assert [f['sequence_number'] for f in frames] == list(range(len(frames)))
    assert len(r['zero']) == 1 and r['terminal'] and r['sequence'] == 10
    delta = r['partial'][-1]
    assert delta['type'] == 'response.output_text.delta' and delta['delta']
    assert delta['item_id'] == r['confirmed']['output'][0]['id']
    assert delta['output_index'] == delta['content_index'] == 0
    assert r['confirmed']['output'][0]['content'][0]['text'].startswith(delta['delta'])
    assert r['receipt']['lookup_field'] == 'q4t_replay_only' and r['receipt']['requires_store']

    calls = r['requests']
    assert len(calls) == 12 and len(set(r['gateways'])) == len(r['gateways']) == 2
    with (SDK / 'sdk.csv').open() as f:
        targets = {(a['method'], a['target']) for a in csv.DictReader(f)
                   if a['sdk'] == 'python-' + r['sdk'] and a['publication_revision'] == '794'}
    for i, call in enumerate(calls):
        assert call['gateway'] == r['gateways'][int(i >= 7)] and call['retry'] == '0'
        assert call['tenant'] == ('beta' if i in (4, 5) else 'alpha')
        assert call['status'] == {4: 404, 5: 409}.get(i, 200)
        method = 'GET' if i in (2, 4, 7, 8, 11) else 'POST'
        path = '/v1/responses'
        template = path
        if i not in (0, 1, 5, 6, 9):
            suffix = '/cancel' if i in (3, 10) else ''
            path += '/' + ids[0 if i < 6 else 1 if i < 9 else 2] + suffix
            template += '/{response_id}' + suffix
            assert call['body'] is None and call['key'] is None
        assert (method, template + '?beta=true') in targets
        path += '?beta=true' + ('&starting_after=0&stream=true' if i == 7 else '')
        assert (call['method'], call['path']) == (method, path)
    assert [calls[i]['key'] for i in (0, 6, 9)] == ['beta-unread', 'beta-zero', 'beta-cancel']
    for i in (0, 6, 9):
        body = calls[i]['body']
        assert body['store'] and body['background'] and body['stream'] is (i != 0)
        assert 'q4t_replay_only' not in body
    for i in (1, 5):
        assert calls[i]['key'] == calls[0]['key']
        assert calls[i]['body'] == dict(calls[0]['body'], q4t_replay_only=True)
    assert calls[5]['retry_hint'] == 'false' and r['foreign_key'] == 'stored_write_outcome_unknown'

    stats = r['observations']
    assert [a['label'] for a in stats] == ['baseline', 'created', 'read_back', 'disconnected',
                                            'reconnected', 'active', 'cancelled', 'confirmed']
    for a, count in zip(stats, (0, 1, 1, 2, 2, 2, 3, 3)):
        active = a['label'] == 'active'
        assert a['running'] == a['owned'] == int(active)
        assert a['alpha']['admitted'] == count + int(active)
        assert a['alpha']['reserved'] > 0 if active else a['alpha']['reserved'] == 0
        assert a['beta'] == dict(admitted=0, tokens=0, reserved=0)
        assert a['alpha']['tokens'] == sum(t['usage']['total_tokens'] for t in results[:count])
        if not active:
            assert a['prompt'] == sum(t['usage']['input_tokens'] for t in results[:count])
            assert a['generated'] == sum(t['usage']['output_tokens'] for t in results[:count])


def main():
    if not __debug__:
        raise RuntimeError('Run without -O')
    data = json.loads(gzip.decompress((HERE / 'observation.json.gz').read_bytes()))
    verify(data)
    changes = [
        (('requests', 1, 'key'), 'changed'), (('requests', 5, 'status'), 200),
        (('requests', 7, 'path'), '/v1/responses?beta=true'), (('gateways', 1), data['result']['gateways'][0]),
        (('cancel', 'status'), 'completed'), (('observations', 5, 'running'), 0),
        (('observations', 7, 'alpha', 'tokens'), 1000), (('unchanged',), False),
        (('sequence',), 10000), (('observations', 7, 'alpha', 'reserved'), -1),
        (('partial', -1, 'item_id'), 'msg_foreign')
    ]
    for path, value in changes:
        mutated = copy.deepcopy(data)
        node = mutated['result']
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        try:
            verify(mutated)
        except AssertionError:
            continue
        raise AssertionError(f'Accepted invalid evidence at {path}')
    for key, value in [('request_id', data['queries'][0]['request_id']), ('api_calls', [])]:
        mutated = copy.deepcopy(data)
        mutated['queries'][1][key] = value
        try:
            verify(mutated)
        except ValueError:
            continue
        raise AssertionError(f'Accepted invalid query {key}')
    missing = copy.deepcopy(data)
    for name in ('cancel', 'confirmed'):
        missing['result'][name]['usage']['total_tokens'] = 0
    for row in missing['result']['observations'][-2:]:
        row['alpha']['tokens'] = 176
    try:
        verify(missing)
    except AssertionError:
        pass
    else:
        raise AssertionError('Accepted missing cancellation charge')
    print('Beta recovery L2: 3 creations, 12 SDK requests, 14 rejected mutations')


if __name__ == '__main__':
    main()
