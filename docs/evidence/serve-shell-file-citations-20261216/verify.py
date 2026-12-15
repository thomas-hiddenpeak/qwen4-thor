"""Reconcile the two live shell executions, citations and downloads offline."""
import gzip
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
PREVIOUS = HERE.parent / 'serve-chat-page-memory-20261216'
STAMPS = HERE.parent / 'serve-eval-sampling-memory-20261216'
CLIENT = HERE.parent / 'serve-stored-chat-replay-20261216'
def read(file, directory=HERE):
    data = (directory / file).read_bytes()
    return json.loads(gzip.decompress(data) if file.endswith('.gz') else data)


def sha(data):
    return sha256(data).hexdigest()


def builds(thor, live):
    publication = read('issued.json', BASE)['publication']
    packages = read('registration/packages.json', BASE)
    registered = read('sources.json.gz', STAMPS)
    assert publication['publication_revision'] == thor['revision'] == live['registered_revision'] == 790
    assert publication['desired'] == thor['registered_state'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        host = thor['roles'][role]
        inc = read(role + '-incremental.json', BASE)
        assert host['manifest'] == publication[role] == packages[role]['manifest_sha256']
        assert host['engine'] == packages[role]['binary'] == inc['engine']
        assert host['protocol'] == packages[role]['protocol'] == inc['after']
        assert host['sources'] == inc['source_manifest'] == sha(registered[role].encode())
    assert live['registered_engine'] == publication['engine']
    assert live['ingress'] == packages['primary']['ingress_sha256']
    assert live['manifest'] == publication['primary']
    previous = read('native.json', PREVIOUS)
    native = read('native.json')
    changed = set(read('unit.json.gz')['code']['sources.list'].splitlines())
    assert len(changed) == 9 and 'src/server/responses_shell_execution.cpp' in changed
    assert 'src/server/container_execution.cpp' in changed
    assert set(native['changed']) == changed | previous['changed'].keys()
    base = json.loads(registered['primary'])
    for k, (old, new) in native['changed'].items():
        assert old == base[k] and sha((ROOT / k).read_bytes()) == new != old
    assert all(native['changed'][k] == value for k, value in previous['changed'].items() if k not in changed)
    assert native['sources'] == len(base) == 1152
    assert native['source_manifest'] == sha(gzip.decompress((HERE / 'sources.json.gz').read_bytes()))
    assert read('sources.json.gz') == base | {k: v[1] for k, v in native['changed'].items()}
    assert native['prior'] == live['registered_engine'] != live['engine'] == native['engine'] != previous['engine']
    assert native['protocol'] == live['protocol'] != previous['protocol']
    assert native['prior_protocol'] == packages['primary']['protocol']
    unit = read('unit.json.gz')
    deps = unit['deps']
    assert deps['checked'] == 631 and set(deps['source']) == native['objects'].keys()
    assert set(deps['source']) - set(deps['depfiles']) == {
        'CMakeFiles/q4t_server.dir/src/server/' + name + '.cpp.o'
        for name in ('chat_contract', 'chat_storage_options', 'program_shell')}
    assert len(native['objects']) == 123 and not native['reused']
    for k in changed:
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + k + '.o' in native['objects'].keys() - native['reused'].keys()
    for tag, stamp in [('before', previous), ('after', native)]:
        build = unit['builds'][tag]
        assert build['linked']['libq4t_server.a'] == stamp['server']
        assert build['test_sources']['probe.cpp'] == sha((HERE / 'probe.cpp').read_bytes())
        assert build['test_sources']['entry.cpp'] == sha(unit['code']['entry.cpp'].encode())
        assert build['changed'] == {k: pair[1] for k, pair in stamp['changed'].items()}
    logs = unit['logs']
    assert 'annotation=0' in logs['before.log'] and '[FAIL] shell_file_link_regression' in logs['before.log']
    assert 'annotation=1' in logs['after.log'] and '[PASS] shell_file_link_regression' in logs['after.log']
    assert '26 tests, 26 passed, 0 failed, 0 skipped' in logs['unit.log']
    cases = [t for t in logs['list'].splitlines() if any(s in t for s in
             ('shell', 'python', 'interpreter', 'file_citation', 'file_links'))]
    assert len(cases) == 27
    for test in cases:
        assert '[PASS] ' + test in logs['unit.log'] + logs['after.log']
    for test in ['server_responses_api_test.cpp', 'server_responses_output_test.cpp']:
        assert sha((ROOT / 'tests' / test).read_bytes()) == unit['builds']['after']['test_sources'][test]
    assert len([ln for ln in logs['native.log'].splitlines() if ln.startswith('built ')]) == 123
    assert json.loads(logs['inventory.log'])['errors'] == []
    assert json.loads(logs['inventory.log'])['mutation_checks'] == 41


def lease(thor, data):
    row = read('lease.json')
    nvml = row['nvml_session']
    events, queries, plan, live = (data[k] for k in ('events', 'queries', 'plan', 'result'))
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert row['status'] == 'COMPLETED' and row['child_returncode'] == 0
    assert row['lease_inherited_by_child'] and row['compute_backend'] == 'nvml'
    assert nvml['status'] == 'OK' and nvml['worker_reaped'] and not row['performance_acceptance']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['monotonic'] - events[0]['monotonic'] == thor['seconds'] < plan['seconds_limit'] == 600
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in events)
    assert len(queries) == nvml['completed_queries'] == nvml['queries'] > 0
    assert {q['status'] for q in queries} == {'OK'}
    assert {tuple(q['pids']) for q in queries} == {(), (live['pid'],)}
    assert plan['engine'] == live['engine'] and plan['model_starts'] == live['starts'] == 1
    assert plan['requests'] == 12 and plan['generations'] == 2
    assert plan['drivers'] == {k: sha((HERE / k).read_bytes()) for k in ['business.py', 'device.py']}
    assert live['model_exit'] == 0 and live['ports_free'] and live['status'] == 'PASS'
    assert live['protected_unchanged'] and len(live['protected']) == 13
    assert thor['lease_released'] and thor['checks'] == dict(inherited_lease=True, registration_checked=True)
    assert not thor['active_processes_remaining'] and thor['credentials_removed'] and thor['policy_removed']

    bad = read('gateway-rejection.json.gz')
    before, obs = bad['lease'], bad['result']
    assert before['status'] == 'COMMAND_FAILED' and before['child_returncode'] == 1
    assert before['nvml_session']['worker_reaped'] and before['nvml_session']['status'] == 'OK'
    assert bad['events'][-1]['event'] == 'lease_released'
    assert bad['events'][-1]['monotonic'] - bad['events'][0]['monotonic'] == bad['elapsed']
    assert all(q['status'] == 'OK' and set(q['pids']) <= {obs['pid']} for q in bad['queries'])
    assert not any(ev.get('conflicts') or ev.get('unreadable_processes') for ev in bad['events'])
    assert 'invalid HTTP limit: request_timeout_seconds' in bad['error']
    assert sha(bad['driver'].encode()) == bad['plan']['drivers']['device.py']
    assert obs['engine'] == live['engine'] and obs['protected'] == live['protected']
    assert obs['ports_free'] and obs['protected_unchanged'] and obs['model_exit'] == 0
    assert obs['status'] == 'INCOMPLETE' and 'business' not in obs
    assert obs['starts'] + live['starts'] == plan['cumulative_starts'] == 2
    assert bad['elapsed'] + thor['seconds'] == thor['total_seconds'] < plan['seconds_limit']


def sse(raw):
    return [json.loads(line[5:]) for line in raw.splitlines()
            if line.startswith('data:') and line[5:].strip() != '[DONE]']


def business(live, snapshot):
    log, trace, wire = live['business'], snapshot['trace'], snapshot['wire']
    assert log['model_pid'] == live['pid'] and len(trace) == 3
    assert trace[-1].endswith('shutdown complete (0 in-flight remaining)')
    quota = snapshot['quota']
    assert quota['event'] == 'server_destroyed' and not quota['poisoned']
    assert not any(quota[k] for k in ('unknown_bytes', 'pending_bytes', 'contract_failures', 'backend_failures'))
    obs = log['observations']
    assert [r['label'] for r in obs] == ['ready', 'direct', 'program']
    for row in obs:
        assert row['ready'] == 200 and not row['body'] and not row['active']
        assert row['started'] == row['reaped'] and row['optional'] == obs[0]['optional']
        assert row['objects']['workers_started'] == 1 and row['objects']['state'] == 'ready'
        assert not any(row['jobs'][k] for k in ('owned', 'input_bytes', 'input_reserved_bytes', 'uncertain'))
    assert len(log['answers']) == 2 and len(log['requests']) == 12
    assert len({a['owner'] for a in log['answers']}) == 2
    assert len({a['ref']['file_id'] for a in log['answers']}) == 2
    pub = read('issued.json', BASE)['publication']
    token = 'rev' + str(pub['publication_revision']) + '-' + pub['primary'][:12]
    for i, (key, name) in enumerate([('direct', 'release.txt'), ('program', 'program.txt')]):
        answer = log['answers'][i]
        url = 'sandbox:/mnt/data/' + name
        assert answer['label'] == key and answer['url'] == url
        request = json.loads(wire[key + '.json'])
        assert request['tool_choice'] == {'type': 'programmatic_tool_calling' if i else 'shell'}
        assert request['stream'] and request['store'] and request['temperature'] == 0
        events = sse(wire[key + '.wire'])
        assert events == sse(wire[key + '-replay.wire'])
        assert len(events) == answer['events'] and events[-1]['type'] == 'response.completed'
        assert [e['sequence_number'] for e in events] == list(range(len(events)))
        assert not any(k in json.dumps(events) for k in ('generated_files', 'blob_sha256'))
        saved = json.loads(wire[key + '-stored.wire'])
        final = events[-1]['response']
        assert saved['id'] == final['id'] == answer['id'] and saved['status'] == final['status'] == 'completed'
        assert saved['usage'] == final['usage'] == answer['usage'] and saved['usage']['output_tokens'] > 0
        assert 'id=' + final['id'] + ' event=end ' in trace[i] and 'released=1 outcome=success' in trace[i]
        items = saved['output']
        assert items == final['output']
        types = ['shell_call', 'shell_call_output', 'message']
        if i:
            types = ['program', *types[:2], 'program_output', 'message']
        assert [x['type'] for x in items] == types and all(x['status'] == 'completed' for x in items[i:])
        call, out = items[i:i + 2]
        if i:
            assert set(items[0]) == {'type', 'id', 'call_id', 'code', 'fingerprint'} and items[0]['fingerprint']
            assert items[0]['call_id'] == items[3]['call_id'] == call['caller']['caller_id']
            assert items[3]['result'] == url and call['caller']['type'] == 'program'
        else:
            assert call['caller']['type'] == 'direct'
        assert out['caller'] == call['caller'] and call['call_id'] == out['call_id']
        assert call['action']['commands'] == [f'printf {token} > {name}; printf {url}']
        assert out['output'] == [dict(stdout=url, stderr='', outcome=dict(type='exit', exit_code=0))]
        owner = call['environment']['container_id']
        assert owner == answer['owner'] and call['environment']['type'] == 'container_reference'
        text = items[-1]['content'][0]
        assert text['text'] == url and text['type'] == 'output_text'
        ref = answer['ref']
        assert text['annotations'] == [ref]
        assert ref == dict(type='container_file_citation', container_id=owner, file_id=ref['file_id'],
                           filename=name, start_index=0, end_index=len(url))
        updates = [e for e in events if e['type'] == 'response.output_text.annotation.added']
        assert len(updates) == 1 and updates[0]['annotation'] == ref
        note = updates[0]
        assert note['output_index'] == len(items) - 1 and note['item_id'] == items[-1]['id']
        assert note['annotation_index'] == note['content_index'] == 0
        meta = json.loads(wire[key + '-file.wire'])
        assert meta['id'] == ref['file_id'] and meta['container_id'] == owner
        assert meta['path'] == '/mnt/data/' + name and meta['source'] == 'assistant'
        body = wire[key + '-download.wire']
        assert body == token and meta['bytes'] == len(body.encode()) and sha(body.encode()) == answer['sha256']
        error = json.loads(wire[key + '-foreign.wire'])['error']
        assert error['code'] == 'object_not_found' and token not in str(error)
        target = '/v1/responses/' + final['id']
        path = '/v1/containers/' + owner + '/files/' + meta['id']
        paths = ['/v1/responses', target, target + '?stream=true&include_obfuscation=false',
                 path, path + '/content', path + '/content']
        for j, suffix in enumerate(('', '-stored', '-replay', '-file', '-download', '-foreign')):
            row = log['requests'][6 * i + j]
            assert row['name'] == key + suffix and row['path'] == paths[j]
            assert row['size'] == len(wire[row['name'] + '.wire'].encode())
            assert row['method'] == ('POST' if j == 0 else 'GET')
            assert row['tenant'] == ('beta' if j == 5 else 'alpha') and row['status'] == (404 if j == 5 else 200)


def clients(live):
    readers = read('readers.json')
    assert set(readers) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                            'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    count = 0
    for name, report in readers.items():
        assert name.endswith('-' + report['version'])
        for prefix in ([''] if name.startswith('node') else ['sync-', 'async-']):
            for answer in live['business']['answers']:
                for mode in ('sse', 'replay', 'json', 'legacy'):
                    streaming = mode in ('sse', 'replay')
                    row = report['cases'][prefix + answer['label'] + '-' + mode]
                    assert row['ok'] and row['calls'] == (['POST'] if streaming else ['GET'])
                    assert row['position'] == (answer['events'] - 1 if streaming else None)
                    count += 1
    assert count == 80
    for path, digest in read('readback.json', CLIENT)['files'].items():
        assert sha((ROOT / path).read_bytes()) == digest


def negatives(live, http):
    for name in ('foreign', 'owner', 'moved', 'bytes', 'replay', 'duplicate', 'worker'):
        clone, snapshot = deepcopy(live), deepcopy(http)
        run, wire = clone['business'], snapshot['wire']
        if name == 'foreign':
            run['requests'][5]['status'] = 200
        elif name == 'owner':
            run['answers'][1]['owner'] = run['answers'][0]['owner']
        elif name == 'moved':
            run['answers'][0]['ref']['start_index'] += 1
        elif name == 'bytes':
            wire['direct-download.wire'] = 'X' + wire['direct-download.wire'][1:]
        elif name == 'replay':
            wire['program-replay.wire'] = wire['direct-replay.wire']
        elif name == 'duplicate':
            wire['program.wire'] += wire['program.wire']
        else:
            run['observations'][1]['objects']['workers_started'] += 1
        try:
            business(clone, snapshot)
        except AssertionError:
            continue
        raise AssertionError('Missed negative control ' + name)


if __name__ == '__main__':
    data, thor = read('observation.json.gz'), read('thor.json')
    live, http = data['result'], read('http.json.gz')
    builds(thor, live)
    lease(thor, data)
    business(live, http)
    clients(live)
    negatives(live, http)
    print('L2 hosted shell files. 27 CPU checks, 12 TLS calls, two answers, 80 SDK reads, seven controls.')
