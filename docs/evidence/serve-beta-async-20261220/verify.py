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
    reader = load(HERE.parent / 'serve-structured-phase-20261219/readback.json')
    assert data['client']['files'] == len(reader['files']) == 8
    assert data['client']['sha256'] == reader['final_archive_sha256']
    assert r['reader'] == reader['files']['tools/serve_responses/stream_client.py']
    assert r['node_reader'] == reader['files']['tools/serve_responses/stream_client.mjs']
    for name, expected in reader['files'].items():
        assert hashlib.sha256((HERE.parents[2] / name).read_bytes()).hexdigest() == expected
    for name in ('write_client.py', 'write_client.mjs'):
        helper = HERE.parents[2] / 'tools/serve_responses' / name
        assert hashlib.sha256(helper.read_bytes()).hexdigest() == load(SDK / 'helpers.json')['current'][name]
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

    assert len(set(r['gateways'])) == len(r['gateways']) == 3
    assert r['async']['gateways'] == r['gateways'][:2]
    assert r['node']['gateways'] == r['gateways'][1:]
    assert r['async']['sdk'] == r['sdk'] and r['async']['transport'] == '2.16.2'
    assert r['node']['sdk'] == '7.47.0' and r['node']['node'] == 'v24.18.0'
    ledger = data['ledger']
    assert ledger['enabled'] and not any(ledger[k] for k in (
        'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
        'backend_failures', 'contract_failures'))
    assert len(data['ends']) == 6
    initial = dict(admitted=0, tokens=0, reserved=0)
    start = dict(prompt=0, generated=0, alpha=initial)
    ids = set()
    for index, lang in enumerate(['async', 'node']):
        child = r[lang]
        for key in ('prompt', 'generated', 'alpha'):
            assert child['observations'][0][key] == start[key]
        ends = data['ends'][3*index:3*index+3]
        ids.update(check_client(child, lang, ends, start))
        start = child['observations'][-1]
    assert len(ids) == 6
    assert start['alpha'] == dict(admitted=6, tokens=550, reserved=0)
    assert start['prompt'] == 520 and start['generated'] == 30
    for i in (0, 6, 9):
        assert r['async']['requests'][i]['body'] == r['node']['requests'][i]['body']


def check_client(r, lang, ends, start):
    results = [r['recovered'], r['resumed'], r['cancel']]
    ids = [row['id'] for row in results]
    assert len(set(ids)) == 3
    assert r['unread'] and r['recovered'] == r['retrieved'] == r['late_cancel']
    assert r['resumed'] == r['full'] and r['cancel'] == r['confirmed']
    assert [row['status'] for row in results] == ['completed', 'completed', 'cancelled']
    assert all(row['output'][0]['content'][0]['text'] == '42' for row in results[:2])
    assert len(ends) == 3
    for row, expected in zip(results, (88, 88, 95 if lang == 'async' else 103)):
        usage = row['usage']
        assert usage['input_tokens'] > 0 and usage['output_tokens'] > 0
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'] == expected
    for line, rid, reason in zip(ends, ids, ('completed', 'completed', 'explicit_cancel')):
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
                   if a['sdk'] == ('python-' if lang == 'async' else 'node-') + r['sdk'] and a['publication_revision'] == '794'}
    # Match each live recovery operation to its previously observed SDK
    # variant. Preserve the offline record and the live outcome separately.
    sdk = ('python-' if lang == 'async' else 'node-') + r['sdk']
    with (SDK / 'matrix.csv').open() as f:
        rows = [a for a in csv.DictReader(f) if a['sdk'] == sdk]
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
        if i not in (0, 6, 9):
            op, fmt, case = (('lookup_async', 'json', 'unconfirmed') if i == 5 else
                             ('retrieve_async', 'json', 'not-found') if i == 4 else
                             ('lookup_async', 'json', 'recover') if i == 1 else
                             ('cancel_async', 'json', 'cancel') if i in (3, 10) else
                             ('resume_async', 'sse', 'resume-zero') if i == 7 else
                             ('retrieve_async', 'json', 'retrieve'))
            match, = [a for a in rows if (a['method'], a['path'], a['operation'], a['format'],
                                          a['case']) == (method, template + '?beta=true', op, fmt, case)]
            assert match['source'] == 'offline_variant' and match['sdk_access'] == 'resource'
            assert match['http_attempts'] == '1' and match['retry_counts'] == '0'
            assert match['outcome'].split('/')[0] == str(call['status'])
        path += '?beta=true'
        if i == 7:
            path += ('&starting_after=0&stream=true' if lang == 'async'
                     else '&stream=true&starting_after=0')
        assert (call['method'], call['path']) == (method, path)
    assert [calls[i]['key'] for i in (0, 6, 9)] == [lang + '-' + suffix for suffix in ('unread', 'zero', 'cancel')]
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
        assert a['alpha']['admitted'] == start['alpha']['admitted'] + count + int(active)
        assert a['alpha']['reserved'] > 0 if active else a['alpha']['reserved'] == 0
        assert a['beta'] == dict(admitted=0, tokens=0, reserved=0)
        assert a['alpha']['tokens'] == start['alpha']['tokens'] + sum(t['usage']['total_tokens'] for t in results[:count])
        if not active:
            assert a['prompt'] == start['prompt'] + sum(t['usage']['input_tokens'] for t in results[:count])
            assert a['generated'] == start['generated'] + sum(t['usage']['output_tokens'] for t in results[:count])
    return ids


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
    samples = set()

    def distinct(data):
        digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        assert digest not in samples
        samples.add(digest)

    for lang in ('async', 'node'):
        for path, value in changes:
            mutated = copy.deepcopy(data)
            node = mutated['result'][lang]
            if path == ('unchanged',):
                node = mutated['result']
                if lang == 'node':
                    path = ('ports_free',)
            if path == ('gateways', 1):
                value = node['gateways'][0]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            distinct(mutated)
            try:
                verify(mutated)
            except AssertionError:
                continue
            raise AssertionError(f'Accepted invalid evidence at {lang} {path}')
    for key, value in [('request_id', data['queries'][0]['request_id']), ('api_calls', [])]:
        mutated = copy.deepcopy(data)
        mutated['queries'][1][key] = value
        distinct(mutated)
        try:
            verify(mutated)
        except ValueError:
            continue
        raise AssertionError(f'Accepted invalid query {key}')
    missing = copy.deepcopy(data)
    for name in ('cancel', 'confirmed'):
        missing['result']['async'][name]['usage']['total_tokens'] = 0
    for row in missing['result']['async']['observations'][-2:]:
        row['alpha']['tokens'] = 176
    distinct(missing)
    assert len(samples) == 25
    try:
        verify(missing)
    except AssertionError:
        pass
    else:
        raise AssertionError('Accepted missing cancellation charge')
    print('Beta recovery L2: 6 creations, 24 SDK requests, 25 rejected mutations')


if __name__ == '__main__':
    main()
