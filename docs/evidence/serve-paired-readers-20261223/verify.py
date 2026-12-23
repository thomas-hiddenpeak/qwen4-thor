"""Replay only saved observations, including counterexamples. No SDK or service."""
import copy
import csv
import gzip
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples
SDK = HERE.parent / 'serve-sdk-beta-recovery-20261219'


def load(path):
    return json.loads(path.read_bytes())


def check_client(r, lang, ends, start):
    results = [r['recovered'], r['resumed'], r['cancel']]
    ids = [row['id'] for row in results]
    assert len(set(ids)) == 3
    assert r['unread'] and r['recovered'] == r['retrieved'] == r['late_cancel']
    assert r['resumed'] == r['full'] and r['cancel'] == r['confirmed']
    assert [row['status'] for row in results] == ['completed', 'completed', 'cancelled']
    assert all(row['output'][0]['content'][0]['text'] == '42' for row in results[:2])
    assert len(ends) == 3
    # Compare the stable stored prefix, readback and charged work in this run.
    # The older Python captures stopped at 3, before a further group of 8 tokens.
    saved = r['cancel']['output'][0]['content'][0]['text']
    assert saved == chr(10).join(str(v) for v in range(1,8))
    assert len(saved) == results[-1]['usage']['output_tokens'] == 13
    assert results[-1]['usage']['input_tokens'] == 90
    for row, expected in zip(results, (88, 88, 103)):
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
                   if a['sdk'] == ('python-' if lang != 'node' else 'node-') + r['sdk'] and a['publication_revision'] == '794'}
    # Match each live recovery operation to its previously observed SDK
    # variant. Preserve the offline record and the live outcome separately.
    sdk = ('python-' if lang != 'node' else 'node-') + r['sdk']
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
            if lang == "sync": op = op.replace("_async","_sync")
            match, = [a for a in rows if (a['method'], a['path'], a['operation'], a['format'],
                                          a['case']) == (method, template + '?beta=true', op, fmt, case)]
            assert match['source'] == 'offline_variant' and match['sdk_access'] == 'resource'
            assert match['http_attempts'] == '1' and match['retry_counts'] == '0'
            assert match['outcome'].split('/')[0] == str(call['status'])
        path += '?beta=true'
        if i == 7:
            path += ('&starting_after=0&stream=true' if lang != 'node'
                     else '&stream=true&starting_after=0')
        assert (call['method'], call['path']) == (method, path)
    assert [calls[i]['key'] for i in (0, 6, 9)] == [('beta' if lang=='sync' else lang) + '-' + suffix for suffix in ('unread', 'zero', 'cancel')]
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


def check_role(r, usage, package):
    for k, field in [('engine', 'binary'), ('manifest', 'manifest_sha256'), ('ingress', 'ingress_sha256'),
                     ('protocol', 'protocol'), ('parent', 'parent'), ('role', 'role')]:
        assert r[k] == package[field]
    for k, name in [('writer','write_client.py'),('node_writer','write_client.mjs'),
                    ('reader','stream_client.py'),('node_reader','stream_client.mjs')]:
        assert r[k] == package['client_files']['tools/serve_responses/' + name]
    assert r['revision'] == 794 and r['sdk'] == '3.55.1'
    assert r['status'] == 'OBSERVED' and r['starts'] == 1 and r['exit'] == 0
    assert r['protected'] == 13 and r['unchanged'] and r['ports_free']
    assert len(set(r['gateways'])) == len(r['gateways']) == 4
    assert r['async']['sdk'] == r['sync']['sdk'] == r['sdk'] and r['async']['transport'] == '2.16.2'
    assert r['node']['sdk'] == '7.47.0' and r['node']['node'] == 'v24.18.0'
    ledger = usage['quota']
    assert ledger['enabled'] and 0 < ledger['peak_bytes'] <= ledger['limit_bytes']
    assert not any(ledger[k] for k in ('poisoned', 'entries', 'charged_bytes', 'live_bytes',
        'pending_bytes', 'unknown_bytes', 'backend_failures', 'contract_failures'))
    assert len(usage['ends']) == 9
    start = dict(prompt=0, generated=0, alpha=dict(admitted=0, tokens=0, reserved=0))
    ids = set()
    for index, lang in enumerate(['sync', 'async', 'node']):
        child = r[lang]
        assert child['gateways'] == r['gateways'][index:index+2]
        for key in ('prompt', 'generated', 'alpha'):
            assert child['observations'][0][key] == start[key]
        ids.update(check_client(child, lang, usage['ends'][3*index:3*index+3], start))
        start = child['observations'][-1]
    assert len(ids) == 9 and start['prompt'] == 780 and start['generated'] == 57
    assert start['alpha'] == dict(admitted=9, tokens=837, reserved=0)
    for i in (0,6,9):
        assert r['sync']['requests'][i]['body'] == r['async']['requests'][i]['body'] == r['node']['requests'][i]['body']
    return ids


def counterexamples(r, usage, package):
    refused = []
    for index, lang in enumerate(('sync', 'async', 'node')):
        for case in ('over', 'under', 'foreign', 'beta', 'retry', 'tokens', 'partial', 'duplicate_end', 'zero'):
            altered = copy.deepcopy(r)
            active = copy.deepcopy(usage)
            child = altered[lang]
            calls = child['requests']
            if case in ('over','under'):
                child['observations'][-1]['alpha']['tokens'] += 1 if case=='over' else -1
            if case == 'foreign':
                calls[5]['status'] = 200
            if case == 'beta':
                calls[1]['path'] = '/v1/responses'
            if case == 'retry':
                calls[5]['retry'] = '1'
            if case == 'tokens':
                for key in ('confirmed', 'cancel'):
                    child[key]['usage'].update(total_tokens=95, output_tokens=5)
            if case == 'partial':
                child['partial'][-1]['delta'] += '?'
            if case == 'duplicate_end':
                event = active['ends'][3 * index + 2]
                rid = child['confirmed']['id']
                assert f' id={rid} event=end ' in event
                assert ' reason=explicit_cancel ' in event
                active['ends'].append(event)
            if case == 'zero':
                calls[7]['path'] = calls[7]['path'].replace('starting_after=0','starting_after=1')
            try:
                check_role(altered, active, package)
            except AssertionError:
                refused.append([lang, case, rid] if case == 'duplicate_end' else [lang, case])
            else:
                raise AssertionError((lang, case))
    return refused


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def verify_previous_counts():
    sync = frozen(HERE.parent / 'serve-beta-live-20261219/observation.json.gz')['result']
    clients = frozen(HERE.parent / 'serve-beta-async-20261220/observation.json.gz')['result']
    for client, stop in ((sync, 3), (clients['async'], 3), (clients['node'], 7)):
        response = client['cancel']
        assert response == client['confirmed'] and response['status'] == 'cancelled'
        assert response['output'][0]['content'][0]['text'] == chr(10).join(str(i) for i in range(1, stop+1))
        assert response['usage']['total_tokens'] == (95 if stop == 3 else 103)


def verify_readers(packages):
    report = load(HERE/'readers.json')
    assert report['driver'] == digest(HERE/'paired_readers.py.txt') and report['starts'] == 0
    assert set(report['roles']) == set(packages) == {'primary', 'fallback'}
    assert report['sdk'] == ['python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                             'node-6.34.0', 'node-7.47.0']
    samples = frozen(HERE/'readers-samples.json.gz')
    lease = load(HERE/'readers-lease.json')
    verify_lease_samples(lease, samples)
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['nvml_session']['worker_reaped']
    assert all(not row['pids'] for row in samples)
    reference = {
        'compact': ('compute', 2520, frozen(HERE.parent/'serve-compute-selectors-20261221/observed.json.gz')),
        'lookup': ('single-write', 40, frozen(HERE.parent/'serve-stream-write-package-20261222/new.json.gz')['first']['results']),
        'phase': ('phase', 1270, frozen(HERE.parent/'serve-structured-phase-20261219/observation.json.gz')['new']),
    }
    for role, item in report['roles'].items():
        pkg = packages[role]
        assert item['manifest'] == pkg['manifest_sha256'] and item['engine'] == pkg['engine_manifest_sha256']
        assert item['files'] == pkg['client_files'] and len(item['files']) == 18
        assert item['types'] == {'node-6.34.0': 'pass', 'node-7.47.0': 'pass'}
        for key, (label, count, expected) in reference.items():
            source = HERE/f'{role}-{label}.json.gz'
            assert item[key] == dict(cases=count, wire=digest(source))
            assert frozen(source) == expected
def main():
    if not __debug__:
        raise SystemExit('Run with assertions')
    lease = load(HERE/'lease.json')
    samples = frozen(HERE/'samples.json.gz')
    verify_lease_samples(lease, samples)
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['nvml_session']['worker_reaped']
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    events = frozen(HERE/'events.json.gz')
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 830
    assert all(not e['conflicts'] and not e['unreadable_processes']
               for e in events if e['event'] in ('monitor', 'preflight'))
    plan = load(HERE/'plan.json')
    verify_previous_counts()
    verify_readers(plan['roles'])
    assert plan['parent'] == digest(HERE.parent/'serve-combined-delivery-20261217/issued.json')
    assert set(plan['inputs']) == {'driver.py','sync.py','exercise.py','node.mjs','run.py'}
    assert [plan[k] for k in ('starts','maximum_sdk','maximum_generations','maximum_tls')] == [2,72,18,8]
    assert plan['roles']==load(HERE.parent/'serve-registered-continuity-20261223/packages.json')
    assert all(digest(HERE/(k+'.txt')) == v for k,v in plan['inputs'].items())
    ids, pids, gateways, report = set(), set(), set(), {}
    for role, pkg in plan['roles'].items():
        observation = frozen(HERE/(role+'.json.gz'))
        r = observation['results']
        usage = observation['usage']
        ids.update(check_role(r, usage, pkg))
        pids.add(r['pid'])
        gateways.update(r['gateways'])
        report[role] = counterexamples(r, usage, pkg)
        print(role,'rejected',len(report[role]),'counterexamples')
    assert len(pids) == 2 and len(gateways) == 8 and len(ids) == 18
    assert {tuple(q['pids']) for q in samples} == {(), *((pid,) for pid in pids)}
    result = dict(refused=report, samples=len(samples), requests=72, generations=len(ids), gateways=len(gateways))
    assert load(HERE/'review.json') == result
    print('Verified 7660 reader cases, 72 SDK requests, 18 responses and 6 explicit cancellations.')


if __name__ == '__main__':
    main()
