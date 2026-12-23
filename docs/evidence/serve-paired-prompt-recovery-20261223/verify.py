"""Review paired manifests, failed trials and bidirectional TLS continuity."""
from pathlib import Path
import gzip
import hashlib
import json
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from tools.evalscope.nvml_process_query import fresh_sample, verify_lease_samples

PREVIOUS = HERE.parent / 'serve-registered-continuity-20261223'
PROFILE = HERE.parent / 'serve-paired-ingress-20261223'
ISSUED = HERE.parent / 'serve-combined-delivery-20261217/issued.json'
MANAGER = 'e762acb52250612dfc5ee60ee3d937d05f4488bf'
ENGINE = '24ea9c8730b377148b335648ff0955c7d75b58e9'
ORDER = ('primary', 'fallback', 'primary')
BETA = 'responses_multi_agent=v1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def unpack(name):
    with tarfile.open(HERE / name, 'r:gz') as tf:
        files = {p.name: tf.extractfile(p).read() for p in tf if p.isfile()}
        assert len(files) == len(tf.getmembers())
        return files


def binding(files, pair):
    before = read(PREVIOUS / 'packages.json')
    prior = read(PREVIOUS / 'distribution-plan.json')
    plan = json.loads(files['full-distribution.json'])
    refresh = json.loads(files['freeze-distribution.json'])
    assert plan['source_commit'] == refresh['manager'] == MANAGER
    assert refresh['sha256'] == sha(files['full-distribution.json'])
    assert plan['client_commit'] == prior['client_commit'] == ENGINE
    assert len(pair) == 2
    profiles = read(PROFILE / 'binding.json')
    assert len(profiles) == 4
    history = json.loads(files['historical.json'])
    assert history['bound'] == 275 and history['commit'] == before['primary']['manager']
    for role, other in (ORDER[:2], ORDER[1:]):
        pkg, base = pair[role], before[role]
        assert pkg['role'] == role and pkg['manager'] == MANAGER
        assert pkg['parent'] == read(ISSUED)['publication'][role]
        assert pkg['source_http'] == sha(files['capacity-01/executions.json'])
        for key in ('client_source', 'client_files', 'binary', 'protocol', 'shell',
                    'reader_count', 'model_assets', 'profile_sha256', 'native_source',
                    'parent', 'openapi_sha256', 'capacity_qualification'):
            assert pkg[key] == base[key], key
        assert len(pkg['client_files']) == pkg['reader_count'] == 18
        assert pkg['model_assets'] == 223 and pkg['ingress_sha256'] != base['ingress_sha256']
        root = role + '/bundle/'
        for key, path in (('manifest_sha256', 'manifest.json'),
                          ('engine_manifest_sha256', 'engine/manifest.json'),
                          ('native_build_sha256', 'native-build.json')):
            assert pkg[key] == sha(files[root + path])
        manifest = json.loads(files[root + 'manifest.json'])
        engine = json.loads(files[root + 'engine/manifest.json'])
        assert manifest['engine_manifest_sha256'] == pkg['engine_manifest_sha256']
        members = manifest['files'].copy()
        assert members['bin/q4t-ingress'] == pkg['ingress_sha256']
        assert members['native-build.json'] == pkg['native_build_sha256']
        assert engine['files']['q4t'] == pkg['binary']
        members.update({'engine/' + k: v for k, v in engine['files'].items()})
        members.update({'engine/clients/' + k: v for k, v in pkg['client_files'].items()})
        frozen = plan['roles'][role]['files']
        old = prior['roles'][role]['files']
        assert len(frozen) == 208 and set(frozen) == set(old)
        assert all(members[k] == v for k, v in frozen.items())
        assert {k for k in old if old[k] != frozen[k]} == {
            'source/tools/serve_gateway/gateway.py',
            'source/tools/serve_recovery/profile_live_reuse.py'}
        change = refresh['changes'][role]
        assert change['native'] == ['src/service/ingress_main.cpp']
        assert change['original'] == base['manifest_sha256']
        report = json.loads(files[f'distribution-{role}.json'])
        assert report['manifest'] == pkg['manifest_sha256']
        assert len(report['schemas']) == 11
        assert report['schemas'] == read(PREVIOUS / f'distribution-{role}.json')['schemas']
        for cap, pin in pkg['profile_sha256'].items():
            assert pin == members['profile-' + cap + '.json']
            match, = [r for r in profiles if (r['role'], r['profile']) == (role, cap)]
            assert match['sha256'] == pin and match['observed'] == pkg['ingress_sha256']
            assert match['previous'] == base['ingress_sha256']
        move = json.loads(files[f'migration-{role}.json'])
        assert move['previous'] == pkg['parent'] and move['target'] == pkg['manifest_sha256']
        assert move['peer'] == pair[other]['manifest_sha256']
        assert move['malformed_refused'] and move['preseal_matches'] and not move['model_starts']
        assert move['permit_format'] == 'q4t-profile-migration-permit-v7'
        for action in ('explicit_downgrade', 'automatic_upgrade', 'automatic_downgrade'):
            assert move['verified'][action]['refused'] is True


def monitor(files, name, passed):
    receipt = json.loads(files[name + '/lease/exit.json'])
    samples = [json.loads(row) for row in files[name + '/lease/nvml-queries.jsonl'].splitlines()]
    assert receipt['compute_backend'] == 'nvml' and receipt['lease_inherited_by_child']
    if passed:
        verify_lease_samples(receipt, samples)
    else:
        # Preserve COMMAND_FAILED. Verify only monitor integrity here.
        assert receipt['status'] == 'COMMAND_FAILED' and receipt['child_returncode'] == 1
        worker = receipt['nvml_session']
        assert worker['status'] == 'OK' and worker['worker_reaped']
        assert worker['queries'] == worker['completed_queries'] == len(samples) > 0
        assert worker['worker_returncode'] == 0
        seen = set()
        for i, row in enumerate(samples + [worker['shutdown']]):
            assert row['worker_pid'] == worker['worker_pid'] and row['status'] == 'OK'
            assert row['worker_lifetime'] == 'lease' and row['request_id'] not in seen
            seen.add(row['request_id'])
            if i < len(samples):
                assert row['operation'] == 'query'
                fresh_sample(row, row['api_calls'], i == 0)
            else:
                assert row['operation'] == 'shutdown' and row['api_calls'] == ['shutdown']
    assert not samples[0]['pids'] and not samples[-1]['pids']
    return {pid for sample in samples for pid in sample['pids']}, len(samples)


def replay(files, pair, name, counts, starts=(0, 1, 2)):
    plan = json.loads(files[name + '/plan.json'])
    report = json.loads(files[name + '/result.json'])
    passed = name in ('browser-02', 'compact-03')
    assert report['status'] == ('PASS' if passed else 'INCOMPLETE')
    assert len(plan['protected']) == 20 and report['protected'] == plan['protected']
    assert plan['registered'] == 794 and plan['issued_sha256'] == sha(ISSUED.read_bytes())
    assert plan['packages'] == pair
    for file, pin in plan['drivers'].items():
        assert pin == sha(files[file])
    pids, samples = monitor(files, name, passed)
    assert pids == {r['pid'] for r in report['runs']}
    output = []
    for i, count, row in zip(starts, counts, report['runs'], strict=True):
        role = ORDER[i]
        pkg = pair[role]
        prefix = f'{name}/{i}-{role}/'
        assert row == json.loads(files[prefix + 'execution.json'])
        assert row['role'] == role and row['profile'] == 'light' and row['starts'] == 1
        assert row['registered_unchanged'] and row['ports_free'] and row['model_exit'] == 0
        assert row['before_allocations']['state'] == 'admitted'
        assert row['engine'] == pkg['binary'] and row['protocol'] == pkg['protocol']
        assert row['manifest'] == pkg['manifest_sha256'] and row['ingress'] == pkg['ingress_sha256']
        assert row['http_calls'] == 1 + row['business']['requests'] == count
        q = row['quota']
        assert q['event'] == 'server_destroyed' and 0 < q['peak_bytes'] <= q['limit_bytes']
        assert not any(q[k] for k in ('charged_bytes', 'live_bytes', 'pending_bytes',
                       'unknown_bytes', 'entries', 'poisoned', 'byte_rejections',
                       'entry_rejections', 'stream_rejections', 'contract_failures',
                       'backend_failures'))
        for key, path in (('capabilities', 'capabilities.wire'),
                          ('configuration', 'settings.wire'), ('wire_sha256', 'wire.json.gz')):
            assert row[key] == sha(files[prefix + path])
        for path in ('capabilities.wire', 'settings.wire'):
            assert json.loads(files[prefix + path])['protocol_source_sha256'] == pkg['protocol']
        raw = gzip.decompress(files[prefix + 'wire.json.gz'])
        assert b'cksec_' not in raw and b'Bearer ' not in raw
        output.append(json.loads(raw))
    print(name, report['status'], sum(counts), 'TLS,', samples, 'NVML')
    return output


def answer(response):
    assert response['status'] == 'completed'
    assert ''.join(p['text'] for m in response['output'] if m['type'] == 'message'
                   for p in m['content'] if p['type'] == 'output_text').strip() == '794'


def http(tls):
    rows = {q['name']: q for q in tls['tls']}
    assert len(rows) == len(tls['tls']) and not tls['direct']
    return rows, {k: json.loads(v['wire']) for k, v in rows.items()}


def prompts(trace):
    for i in range(2):
        sent, a = http(trace[i])
        received, b = http(trace[i+1])
        pid = a['new']['id']
        assert sent['new']['selector'] == BETA and sent['new']['path'] == '/v1/prompts'
        assert sent['append']['path'] == '/v1/prompts/' + pid + '/versions'
        assert sent['append']['selector'] == 'other, ' + BETA
        assert a['append']['default_version'] == '2' and a['append']['revision'] == 2
        for version, key in (('1', 'new'), ('2', 'append')):
            template = a['version-' + version]
            assert template == b['cross-' + version]
            assert template['definition'] == sent[key]['request']['definition']
            assert template['version'] == version
            assert a['v' + version + '-count']['input_tokens'] == 187
        assert a['version-1-again'] == a['version-1']
        for k in ('unselected-new', 'suffix', 'unrelated', 'no-authority', 'no-realtime',
                  'unselected-append', 'unselected-default', 'query-only', 'duplicate', 'prompt-count'):
            assert sent[k]['status'] == 400
        assert sent['stale']['status'] == 409 and sent['foreign-before']['status'] == 404
        assert a['duplicate']['error']['param'] == 'input[4].call_id'
        assert a['prompt-count']['error']['param'] == 'prompt'
        assert received['cross-unselected']['status'] == 400
        assert b['delete-template']['deleted'] is True
        for k in ('cross-foreign', 'gone', 'other-tenant'):
            assert received[k]['status'] == 404
        for reply, version in ((a['pinned'], '1'), (a['stored'], '2'), (b['cross-pinned'], '1')):
            answer(reply)
            assert reply['prompt']['id'] == pid and reply['prompt']['version'] == version
            assert reply['usage']['input_tokens'] == 187 and not reply.get('multi_agent')
        for k in ('cross-answer', 'stored-after-delete'):
            for field in ('prompt', 'id', 'output', 'usage'):
                assert b[k][field] == a['stored'][field]
        page = b['cross-page']
        assert page == b['input-after-delete'] and not page['has_more']
        rows = page['data']
        assert len(rows) == len({r['id'] for r in rows if r['id']}) == 5
        assert rows[1]['call_id'] == rows[3]['call_id'] == 'read_revision'
        assert rows[2]['agent'] == {'agent_name': 'root/reader'}
        assert rows[2]['id'] == 'msg_reader_revision'


def browser(trace, attempt):
    for i in range(2):
        issued, a = http(trace[i])
        next_run, b = http(trace[i+1])
        key = issued['browser-grant']['issued_sha256']
        session = a['browser-grant']['id']
        assert len(key) == 64 and a['browser-grant']['client_secret'] == 'redacted'
        assert next_run['cross-list']['credential_sha256'] == issued['new-list']['credential_sha256'] == key
        assert a['new-status']['id'] == b['cross-status']['id'] == session
        assert a['new-status']['status'] == b['cross-status']['status'] == 'active'
        assert issued['new-list']['status'] == 200 and a['new-list']['data'] == []
        if attempt == 0:
            assert next_run['cross-list']['status'] == 401
            assert b['cross-list']['error']['code'] == 'gateway_unauthorized'
            continue
        assert next_run['cross-list']['status'] == 200 and b['cross-list']['data'] == []
        if attempt == 1:
            assert 'cross-cancel' not in next_run and 'cross-denied' not in next_run
            continue
        assert next_run['cross-cancel']['issued_sha256'] == key
        assert b['cross-cancel']['client_secret'] == 'redacted'
        assert b['cross-cancel']['id'] == b['cross-cancelled']['id'] == session
        assert b['cross-cancelled']['status'] == 'cancelled'
        assert next_run['cross-denied']['credential_sha256'] == key
        assert next_run['cross-denied']['status'] == 401
        assert b['cross-denied']['error']['code'] == 'invalid_client_secret'
        assert b['browser-archive']['deleted'] is True


def tools(files, pair, trace):
    records = [item['records'] for item in trace]
    assert list(trace[0]['failures']) == ['compact']
    assert not trace[1]['failures'] and not trace[2]['failures']
    for i, role in enumerate(ORDER[:2]):
        current = records[i]
        custom = current['custom']
        mcp = current['mcp']
        closed = json.loads(files[f'tools-02/peer-{i}/closed.json'])
        assert closed['closed'] and closed['calls'] == closed['reads'] == 1
        assert len(trace[i]['peer']['calls']) == 1
        assert mcp['status'] == custom['status'] == 'PASS'
        assert mcp['reader'] == custom['reader'] == pair[role]['client_files'][
            'tools/serve_responses/stream_client.py']
        assert len(mcp['requests']) == 13 and len(custom['requests']) == 11
        assert mcp['checks']['missing'] == 'previous_response_id'
        assert mcp['checks']['mismatch'] == 'input[1].call_id'
        assert all(mcp['checks'].values()) and all(custom['checks'].values())
        msgs = {r['name']: r['body'] for r in custom['requests']}
        events = msgs['direct']
        safe, observed = custom['safe'], custom['observed']
        assert safe == 1 < observed and events[safe]['type'] == 'response.in_progress'
        assert events[observed]['type'] == 'response.custom_tool_call_input.delta'
        assert events[-1]['type'] == 'response.completed'
        assert msgs['resume'] == events[observed+1:] and msgs['safe-resume'] == events[safe+1:]
        assert msgs['stored']['output'] == events[-1]['response']['output']
        opened = records[i+1]['handoff-custom']
        assert len(opened) == 5 and all(msgs[r['name']] == r['body'] for r in opened)
    first, second = [r['compact'] for r in records[:2]]
    original = {q['name']: q for q in first['requests']}
    assert first['status'] == 'INCOMPLETE' and original['compact']['status'] == 502
    assert original['compact']['body']['error']['code'] == 'compaction_refused'
    assert original['source-count']['body']['input_tokens'] == 720
    for k in ('automatic', 'stored-reply'):
        answer(original[k]['body'])
    assert second['status'] == 'PASS' and all(second['checks'].values())
    assert len(records[2]['handoff-compact']) == 2
    for row in records[2]['handoff-compact']:
        answer(row['body'])
    return original


def compact(files, pair, original):
    for name in ('compact-01', 'compact-02'):
        pids, samples = monitor(files, name, False)
        plan = json.loads(files[name + '/plan.json'])
        assert plan['packages'] == pair and plan['registered'] == 794
        assert plan['issued_sha256'] == sha(ISSUED.read_bytes())
        assert plan['protected'] == json.loads(files['compact-03/plan.json'])['protected']
        for key, pin in plan['drivers'].items():
            assert pin == sha(files[key])
        if name == 'compact-01':
            # The process exited before allocation. No compute PID was sampled.
            assert not pids
        else:
            assert pids == {json.loads(files[f'{name}/{i}-{role}/execution.json'])['pid']
                            for i, role in enumerate(ORDER[:2])}
        print(name, 'COMMAND_FAILED,', samples, 'NVML')
    early = 'compact-01/0-primary/'
    stopped = json.loads(files[early + 'execution.json'])
    assert stopped['registered_unchanged'] and stopped['ports_free'] and stopped['model_exit'] == 1
    assert b'startup_memory_insufficient' in files[early + 'model.log']
    prefix = 'compact-02/0-primary/'
    record = json.loads(files[prefix + 'execution.json'])
    assert record['manifest'] == pair['primary']['manifest_sha256']
    assert record['wire_sha256'] == sha(files[prefix + 'wire.json.gz'])
    first = json.loads(gzip.decompress(files[prefix + 'wire.json.gz']))
    assert list(first['failed']) == ['regular-auto']
    by_name = {r['name']: r for r in first['wire']}
    for key in ('compact', 'automatic'):
        assert by_name[key]['request'] == original[key]['request']
        assert by_name[key]['path'] == original[key]['path']
    assert b'status=502 error=compaction_refused' in files[prefix + 'model.log']
    assert first['events'][4]['status'] == 502 and first['events'][3]['status'] == 400
    assert 0 < by_name['window-count']['body']['input_tokens'] < 720
    answer(by_name['window-reply']['body'])
    assert b'AssertionError: 7' in files['compact-02/run.log']
    for step in ('0-primary', '1-fallback'):
        run = json.loads(files['compact-02/' + step + '/execution.json'])
        assert run['registered_unchanged'] and run['ports_free'] and run['model_exit'] == 0
        assert run['quota']['charged_bytes'] == run['quota']['entries'] == 0
    assert json.loads(files['compact-03/plan.json'])['inputs']['previous'] == record['wire_sha256']
    fallback, primary = replay(files, pair, 'compact-03', (13, 3), (1, 2))
    for previous, current in ((first, fallback), (fallback, primary)):
        sent = {r['name']: r for r in previous['wire']}
        received = {r['name']: r for r in current['wire']}
        for tag in ('standard', 'beta'):
            output = sent[tag]['body']['output']
            assert output[-1]['type'] == 'compaction'
            assert [item for item in output if item.get('type', '').startswith('custom_tool_call')] == [
                item for item in sent[tag]['request']['input']
                if item.get('type', '').startswith('custom_tool_call')]
            req = sent[tag + '_resume']
            cross = received['cross-' + tag + '_resume']
            assert req['request'] == cross['request']
            answer(req['body'])
            answer(cross['body'])
        assert sent['cross_owner']['body']['error']['code'] == 'invalid_encrypted_content'
        for label in ('orphan', 'duplicate'):
            assert sent[label]['body']['error']['param'].endswith('.call_id')
    opened = {r['name']: r for r in fallback['wire']}
    for key, source in (('cross-window-reply', by_name['window-reply']),
                        ('cross-previous-auto', original['stored-reply'])):
        answer(opened[key]['body'])
        assert opened[key]['request'] == source['request']


def main():
    files = {'packages.json': (HERE / 'packages.json').read_bytes()}
    for name in ('signed', 'prompts', 'tools'):
        batch = unpack(name + '.tar.gz')
        assert not files.keys() & batch.keys()
        files.update(batch)
    pair = json.loads(files['packages.json'])
    binding(files, pair)
    assert (HERE / 'lease.json').read_bytes() == files['browser-02/lease/exit.json']
    for i, (trial, counts) in enumerate((('prompts-01', (26, 40, 15)),
                                          ('browser-01', (5, 7, 3)),
                                          ('browser-02', (5, 11, 7)))):
        trace = replay(files, pair, trial, counts)
        if not i:
            prompts(trace)
        else:
            result = json.loads(files[trial + '/result.json'])
            assert result['stable_signer'] and result['signer_removed']
        browser(trace, i)
    trace = replay(files, pair, 'tools-02', (37, 45, 8))
    compact(files, pair, tools(files, pair, trace))
    print('Two candidate packages, prompt recovery, ChatKit, tools and compaction receipts verified.')


if __name__ == '__main__':
    main()
