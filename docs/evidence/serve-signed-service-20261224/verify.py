"""Offline checks of actual package identities, service lifetimes and recorded results."""
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE = ROOT / 'docs/evidence'
sys.path.insert(0, str(ROOT))
from tools.ci.release_conditions import file_handoff
from tools.evalscope.nvml_process_query import fresh_sample, verify_lease_samples

ROLES = ('primary', 'fallback')
TAGS = ('0-primary', '1-fallback', '2-primary')
PAIR = json.loads((EVIDENCE / 'serve-tool-summary-continuity-20261223/packages.json').read_bytes())
PREVIOUS = EVIDENCE / 'serve-combined-delivery-20261217/issued.json'
FAILURES = {'media-01', 'media-02', 'resources-01', 'beta-live-01'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unpack(name):
    with tarfile.open(HERE / (name + '.tar.gz'), 'r:gz') as t:
        files = {m.name: t.extractfile(m).read() for m in t if m.isfile()}
        assert len(files) == len(t.getmembers())
        return files


def read(files, key):
    raw = files[key]
    return json.loads(gzip.decompress(raw) if key.endswith('.gz') else raw)


def lease(name, files, observed):
    record = read(files, 'lease/exit.json')
    samples = [json.loads(x) for x in files['lease/nvml-queries.jsonl'].splitlines()]
    assert record['compute_backend'] == 'nvml' and record['lease_inherited_by_child']
    assert samples and not samples[0]['pids'] and not samples[-1]['pids']
    assert {pid for s in samples for pid in s['pids']} == observed
    if name in FAILURES:
        assert record['status'] == 'COMMAND_FAILED' and record['child_returncode'] == 1
        session = record['nvml_session']
        assert session['worker_reaped'] and session['worker_returncode'] == 0
        assert len(samples) == session['completed_queries'] == session['queries']
        assert session['status'] == 'OK' and record['nvml_worker_lifetime'] == 'lease'
        assert type(session['worker_pid']) is int and session['worker_pid'] > 0
        seen = set()
        for i, row in enumerate([*samples, session['shutdown']]):
            assert row['worker_pid'] == session['worker_pid'] and row['status'] == 'OK'
            assert row['worker_lifetime'] == 'lease'
            nonce = row['request_id']
            assert len(nonce) == 32 and all(c in '0123456789abcdef' for c in nonce)
            assert nonce not in seen
            seen.add(nonce)
            if i == len(samples):
                assert row['operation'] == 'shutdown' and row['api_calls'] == ['shutdown']
            else:
                assert row['operation'] == 'query'
                fresh_sample(row, row['api_calls'], i == 0)
    else:
        verify_lease_samples(record, samples)
    return len(samples)


def standby():
    files = unpack('managed')
    plan, result = (read(files, k + '.json') for k in ('plan', 'result'))
    assert digest(files['plan.json']) == result['plan_sha256']
    assert digest(files['lease/exit.json']) == result['lease_sha256']
    assert files['lease/exit.json'] == (HERE / 'lease.json').read_bytes()
    assert result['status'] == 'PASS' and result['physical_revision'] == plan['before_revision'] == 794
    assert result['protected_files'] == len(plan['protected']) == 20
    assert result['monitor_reaped'] and result['lease_held_for_both']
    assert result['model_starts'] == result['answer_matches'] == 2
    assert result['http_requests'] == 8 and result['model_requests'] == 4
    assert [p['role'] for p in result['packages']] == ['fallback', 'primary']
    pids = set()
    for row in result['packages']:
        role = row['role']
        assert row['package'] == PAIR[role]['manifest_sha256'] and row['binary'] == PAIR[role]['binary']
        start = read(files, role + '/observed.json')
        assert start == row['observed'] and start['business_ready'] and start['model_generation'] == 1
        assert start['engine_sha256'] == row['binary']
        pids.add(start['model_pid'])
        clear = read(files, role + '/cleanup.json')
        assert all(clear[k] for k in ('normal_stop', 'ports_free', 'owned_processes_gone'))
        assert clear['models'] == [[start['model_pid'], start['model_start_ticks']]]
        assert row['cleanup_sha256'] == digest(files[role + '/cleanup.json'])
        assert row['client_sha256'] == digest(files[role + '/client/result.json'])
        m = read(files, role + '/client/result.json')
        sdk = read(files, role + '/client/sdk.json')
        assert m == row['metrics'] and m['sdk_capture_sha256'] == digest(files[role + '/client/sdk.json'])
        assert m['official_python'] == ('2.8.1' if role == 'primary' else '2.33.0')
        assert m['answer_matched'] and m['answer'] == sdk['answer']
        assert m['model_requests'] == 2 and m['http_requests'] == 4
        assert m['stored_matches'] and m['reason'] == 'completed'
        assert m['citation'] == sdk['citation']
        assert sdk['stored_matches'] and sdk['foreign_status'] == 404
        assert sdk['citation'] == '[docs/MODEL.md:L1-L3]' and sdk['reason'] == 'completed'
        assert m['final_event'] == 'response.completed'
        for k, source in [('reader_sha256', 'program'), ('stream_reader_sha256', 'stream')]:
            assert sdk[k] == PAIR[role]['client_files']['tools/serve_responses/' + source + '_client.py']
    assert len(pids) == 2 and lease('managed', files, pids) == result['strict_samples']
    return plan['protected']


def closed(row, data):
    q = row['quota']
    assert row['model_exit'] == 0 and row['ports_free'] and row['registered_unchanged']
    assert data['inflight'] == 0 and data['quota'] == q
    assert q['event'] == 'server_destroyed' and q['enabled'] and not q['poisoned']
    assert 0 < q['peak_bytes'] <= q['limit_bytes']
    for k in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes', 'entries',
              'byte_rejections', 'entry_rejections', 'stream_rejections',
              'contract_failures', 'backend_failures'):
        assert q[k] == 0


def stage(name, protected):
    files = unpack(name)
    plan = read(files, 'plan.json')
    assert plan['registered'] == 794 and plan['protected'] == protected
    assert plan['packages'] == PAIR and plan['issued_sha256'] == digest(PREVIOUS.read_bytes())
    for k, v in plan['drivers'].items():
        assert digest(files['driver/' + k]) == v
    runs = {}
    for path in sorted(v for v in files if v.endswith('/execution.json')):
        tag = path.removesuffix('/execution.json')
        row = runs[tag] = read(files, path)
        role = row['role']
        pkg = PAIR[role]
        closed(row, read(files, tag + '/closed.json'))
        assert row['starts'] == 1
        if name == 'network-01':
            origin, when, endpoint = tag.split('/')
            assert origin in ROLES and when in ('before', 'after') and endpoint == 'http'
            assert (origin == role) == (when == 'before')
        else:
            assert tag.endswith(role)
        caps = read(files, tag + '/capabilities.wire')
        cfg = read(files, tag + '/settings.wire')
        assert caps['protocol_source_sha256'] == cfg['protocol_source_sha256'] == pkg['protocol']
        if name == 'media-01':
            assert tag == '0-primary' and row['status'] == 'INCOMPLETE'
            continue
        assert row['status'] == 'PASS'
        for field, key in [('manifest', 'manifest_sha256'), ('engine', 'binary'),
                           ('ingress', 'ingress_sha256'), ('protocol', 'protocol')]:
            assert row[field] == pkg[key]
        for field, base in [('configuration', 'settings.wire'), ('wire_sha256', 'wire.json.gz'),
                            ('capabilities', 'capabilities.wire')]:
            assert row[field] == digest(files[tag + '/' + base])
        admission = row['before_allocations']
        assert admission['state'] == 'admitted'
        assert admission['observed_available_bytes'] >= admission['required_bytes'] > 0
        failed = []
        if name == 'media-02':
            failed = ['scheduler-argmax']
        elif name == 'resources-01' and role == 'fallback':
            failed = ['browser-original']
        assert row['business'].get('failed', []) == failed
    pids = {x['pid'] for x in runs.values()}
    assert len(pids) == len(runs) and pids
    assert len(pids) == (1 if name == 'media-01' else plan['maximum_starts'])
    lease(name, files, pids)
    if 'executions.json' in files or 'result.json' in files:
        listed = (read(files, 'executions.json') if 'executions.json' in files
                  else read(files, 'result.json')['runs'])
        assert sorted(listed, key=lambda x: x['pid']) == sorted(runs.values(), key=lambda x: x['pid'])
    return files, runs


def beta():
    witness = runpy.run_path(str(EVIDENCE / 'serve-paired-readers-20261223/verify.py'))
    for name in ('beta-live-01', 'beta-live-02'):
        files = unpack(name)
        plan = read(files, 'plan.json')
        assert plan['roles'] == PAIR and plan['parent'] == digest(PREVIOUS.read_bytes())
        assert all(digest(files['driver/' + k]) == h for k, h in plan['inputs'].items())
        if name in FAILURES:
            row = read(files, 'primary/results.json')
            assert row['status'] == 'INCOMPLETE' and row['starts'] == 1 and row['exit'] == 1
            assert not row['gateways'] and row['unchanged'] and row['ports_free']
            assert all(x in files['denial.json'] for x in (b'120759746560', b'120783008684'))
            lease(name, files, set())
            continue
        pids = set()
        for role in ROLES:
            row = read(files, role + '/results.json')
            usage = read(files, role + '/usage.json')
            witness['check_role'](row, usage, PAIR[role])
            rejected = witness['counterexamples'](row, usage, PAIR[role])
            assert len(rejected) >= 27
            pids.add(row['pid'])
        assert len(pids) == 2
        lease(name, files, pids)


def reopens(files):
    checks = runpy.run_path(str(EVIDENCE / 'serve-paired-stores-20261223/verify.py'))
    plan = read(files, 'plan.json')
    assert [plan[k] for k in ('maximum_starts', 'maximum_public_requests',
                              'maximum_valid_generations')] == [3, 332, 2]
    originals = {
        'build/serve-upload-integers-20261220/original': checks['UPLOAD'] / 'original-link.json',
        '.q4t-work/serve-chat-media-fields-20261220/original': checks['MEDIA'] / 'original-link.json',
        'build/serve-compact-parent-20261220/q4t-ingress': EVIDENCE / 'serve-batch-files-20261220/ingress.json',
    }
    assert len(plan['pins']) == 10 and originals.keys() < plan['pins'].keys()
    for k, v in plan['pins'].items():
        assert v == (json.loads(originals[k].read_bytes())['binary'] if k in originals
                     else digest((ROOT / k).read_bytes()))
    assert read(files, 'original.json') == dict(public=9, uploads=4, containers=4, pages=29,
                                               backend=0, ingress=0, ports_free=True, admissions=18,
                                               media_exit=0)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        result = read(files, 'result.json')
        for k in ('writes.json.gz', 'pages.json.gz'):
            (folder / k).write_bytes(files[k])
        for tag, row in zip(TAGS, result['runs'], strict=True):
            row['ends'] = read(files, tag + '/closed.json')['ends']
            (folder / (tag + '.cap')).write_bytes(files[tag + '/capabilities.wire'])
            (folder / (tag + '.json.gz')).write_bytes(files[tag + '/wire.json.gz'])
        stages = [read(files, tag + '/wire.json.gz') for tag in TAGS]
        verify = checks['verify']
        verify.__globals__['HERE'] = folder
        verify(stages, result, plan)
        samples = runpy.run_path(str(checks['MEDIA'] / 'cases.py'))['examples']()
        shortened = checks['continuation'](read(files, 'pages.json.gz'), samples, drop_video=True)
        for index in range(9):
            changed = deepcopy(stages)
            c = changed[1]['checks']
            if index == 0:
                c['pages']['long-above'] = c['pages']['above']
            elif index == 1:
                c['sessions'][2][1]['status'] = 'active'
            elif index == 2:
                c['container-alpha-reopened'][0][-1]['id'] = 'another'
            elif index == 3:
                c['upload-alpha-reopened'][-1][-1] = 'abd'
            elif index == 4:
                next(x for x in changed[2]['events'] if x['group'] == 'ck-other')['status'] = 200
            elif index == 5:
                c['completion']['choices'][0]['message']['content'] = '43'
            elif index == 6:
                rows = c['container-beta-candidate'][-1][-1]['data']
                next(x for x in rows if x['name'] == 'legacy')['last_active_at'] += 1
            elif index == 7:
                c['container-beta-candidate'][0][-1]['last_active_at'] -= 1
            else:
                next(x for x in changed[1]['events'] if x['group'] == 'video-continue')['request'] = shortened
            try:
                verify(changed, result, plan)
            except AssertionError:
                continue
            raise AssertionError(index)


def signed_files(files):
    raw = files['file-handoff.json']
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / 'file-handoff.json').write_bytes(raw)
        report = file_handoff(path, PAIR, digest(raw))
    assert report['requests'] == [6, 21, 19] and report['status'] == 'verified'
    record = read(files, 'file-handoff.json')
    for tag, entry in zip(TAGS, record['executions'], strict=True):
        run = read(files, tag + '/execution.json')
        assert entry['business']['file_receipts'] == run['business']['file_receipts']


def released(ends):
    return sum('released=1 outcome=success' in x and
               not {'reason=complete', 'reason=completed'}.isdisjoint(x.split())
               for x in ends)


def media(stages):
    counts = {'audio-source-routing': (12, 7), 'file-history': (19, 4),
              'history-attachments': (31, 11), 'video-history': (20, 6),
              'tool-video': (23, 3), 'scheduler-argmax': (4, 3)}
    for key in ('0-primary/wire.json.gz', 'lease/exit.json', 'plan.json'):
        assert stages['media-01'][0][key] == stages['media-02'][0]['driver/media-01/' + key]
    passed = {role: set() for role in ROLES}
    for name in ('media-01', 'media-02', 'media-03'):
        files, runs = stages[name]
        for tag, row in runs.items():
            closed_ends = read(files, tag + '/closed.json')['ends']
            used = set()
            for case, item in read(files, tag + '/wire.json.gz').items():
                r = item['result']
                if case == 'scheduler-argmax' and name == 'media-02':
                    assert not r['requests'] and not item['ends']
                    continue
                assert r['status'] == 'PASS' and not r.get('errors')
                requests, answers = counts[case]
                assert (len(r['requests']), len(r['answers'])) == (requests, answers)
                assert r['model_pid'] == row['pid']
                for entry in item['ends']:
                    assert entry in closed_ends and entry not in used
                    used.add(entry)
                assert released(item['ends']) == answers
                if case == 'scheduler-argmax':
                    assert r['answers'] == {'original': ['Green', 276, 2], 'swap-user': ['Blue', 265, 2],
                                             'chat-user': ['Green', 256, 2]}
                role = row['role']
                assert case not in passed[role]
                passed[role].add(case)
    assert all(v == counts.keys() for v in passed.values())
    ends = read(stages['media-01'][0], '0-primary/closed.json')['ends']
    assert released(ends) == 28 and released(ends[-7:]) == 6


def applications(stages):
    suite = stages['applications-01'][0]
    for tag in TAGS[:2]:
        checks = read(suite, tag + '/wire.json.gz')
        assert {k: v['count'] for k, v in checks.items()} == {
            'agent-session-retry': 25, 'application-write-guard': 51, 'session-write-retry': 41,
            'chatkit-session-status': 16, 'chatkit-browser-retry': 53, 'response-media-sources': 21,
            'beta-delete-retry': 24, 'audio-refusal-citations': 9, 'chatkit-session-cache': 16}
        assert all(v['status'] == 'PASS' for v in checks.values())
    before, supplement = [stages[k][0] for k in ('resources-01', 'resources-fallback-02')]
    for tag in TAGS[:2]:
        checks = read(before, tag + '/wire.json.gz')
        assert len(checks) == 8
        for case, result in checks.items():
            if tag == '1-fallback' and case == 'browser-original':
                assert result['status'] == 'FAILED' and len(result['calls']) == 4
                assert 'output token limit' in result['terminal_error']['message']
            else:
                assert result['status'] == 'PASS'
                if case.startswith('browser-'):
                    assert result['answer'] == '794'
    retry = read(supplement, '0-fallback/wire.json.gz')
    assert list(retry) == ['browser-original']
    assert retry['browser-original']['status'] == 'PASS' and retry['browser-original']['answer'] == '794'
    x, y = [read(f, 'quality.json') for f in (before, supplement)]
    for key in ('agent.request', 'create.request'):
        assert x['requests'][key] == y['requests'][key]
    assert x['requests']['session.request'] != y['requests']['session.request']
    for record, output, reasoning in [(x, 256, 256), (y, 63, 58)]:
        assert record['temperature'] == 1 and record['max_output_tokens'] == 256
        assert record['usage']['input_tokens'] == 117 and record['usage']['output_tokens'] == output
        assert record['usage']['output_tokens_details']['reasoning_tokens'] == reasoning
    assert x['status'] == 'incomplete' and x['incomplete_details'] == {'reason': 'max_output_tokens'}
    assert y['status'] == 'completed' and y['incomplete_details'] is None
    for i, tag in enumerate(TAGS):
        record = read(stages['actions-01'][0], tag + '/wire.json.gz')
        assert not record['failures']
        cases = record['records']
        if i < 2:
            for case in ('computer', 'confirmation', 'search'):
                assert cases[case]['status'] == 'PASS'
        if i:
            assert len(cases['handoff-computer']) == 2
            assert all(x['body']['status'] == 'completed' for x in cases['handoff-computer'])
    pressure, runs = stages['pressure-01']
    cleanup = read(pressure, 'cleanup.json')
    assert cleanup['removed'] and cleanup['child'] == 0
    assert cleanup['domain'] == read(pressure, 'domain.json')['domain_id']
    for i, tag in enumerate(runs):
        cases = read(pressure, tag + '/wire.json.gz')['cases']
        assert set(cases) == ({'files', 'ingest', 'search'} if i < 2 else {'page'})
        for item in cases.values():
            assert item['status'] == 'PASS' and item['no_kernel_pressure']
            assert item['answers']['online'] == '42'


def programs(files, runs):
    expected = {'batch-policy': (3, 0), 'program-background': (1, 2),
                'program-batch': (3, 4), 'batch-files': (3, 4), 'program-sheets': (3, 4)}
    assert set(runs) == {case + '/' + role for role in ROLES for case in expected}
    assert sum(row['http_calls'] for row in runs.values()) == 138
    for tag, row in runs.items():
        case, role = tag.split('/')
        assert row['case'] == case and row['role'] == role
        data = read(files, tag + '/wire.json.gz')
        concrete = read(files, tag + '/business.json')
        assert data['result'] == concrete and concrete['status'] == 'PASS' and not data['error']
        assert len(concrete['requests']) + 1 == row['http_calls']
        assert all(r['actual'] == r['expected'] for r in concrete['requests'])
        events = read(files, tag + '/closed.json')['ends']
        complete, prepared = expected[case]
        active = [x for x in events if ' released=1 ' in x]
        assert len(active) == row['model_requests'] == complete + prepared
        assert sum(' outcome=success reason=completed ' in x for x in active) == complete
        assert sum(' outcome=success reason=input_prepared ' in x for x in active) == prepared
        updates = [(x['revision'], x['output'], x['rpm']) for x in data['published']]
        assert all(x['applied'] and x['owner'] == row['pid'] for x in data['published'])
        assert updates == {'batch-policy': [(1, 96, 2), (2, 24, 5)],
                           'batch-files': [(1, 512, 5)]}.get(case, [])
        answers = concrete['answers']
        if case == 'batch-policy':
            assert answers == {'anchor': '42', 'implicit': '42', 'small': '42'}
        else:
            assert answers and all(v == {'declared': 219} for k, v in answers.items() if k != 'anchor')
            if 'anchor' in answers:
                assert answers['anchor'] == 42
        if case == 'program-sheets':
            assert answers == {k: {'declared': 219} for k in ('stored', 'replay')}
            assert [(x['name'], x['actual']) for x in concrete['requests'][-2:]] == [
                ('changed', 400), ('preserved', 200)]


def network(files, runs):
    assert len(runs) == 4
    for writer, reader in (ROLES, ROLES[::-1]):
        start = read(files, writer + '/network-start.json')
        end = read(files, writer + '/network-finish.json')
        assert not start['requests'] and start['connections'] == 0
        assert start['cert_sha256'] == end['cert_sha256']
        assert end['connections'] == 2 and end['requests'] == [
            'GET /foreground.txt HTTP/1.1', 'GET /background.txt HTTP/1.1']
        assert read(files, writer + '/closed.json') == dict(end, role='closed')
        state = []
        for phase, role, settled in [('before', writer, 1), ('after', reader, 7)]:
            tag = writer + '/' + phase + '/http'
            assert runs[tag]['role'] == role and runs[tag]['model_requests'] == settled
            receipt = read(files, tag + '/wire.json.gz')
            assert not receipt['error'] and not receipt['published']
            result = read(files, tag + '/business.json')
            assert result == receipt['result'] and result['status'] == 'PASS'
            assert len(result['requests']) + 1 == runs[tag]['http_calls']
            assert all(r['actual'] == r['expected'] for r in result['requests'])
            state.append(result)
        original, resumed = state
        assert original['pending_id'] == resumed['pending_id']
        assert original['counts']['waiting1']['batch_settled_tokens_total'] == 90
        metrics = resumed['counts']['finish']
        assert metrics['batch_admitted_total'] == 5 and not metrics['batch_reserved_tokens']
        assert metrics['batch_settled_tokens_total'] == 4559
        assert not any(v for k, v in metrics.items() if not k.startswith('batch_'))
        assert resumed['answers'] == dict(anchor=42, foreground={'declared': 219}, background={'declared': 219})


def projection_case(records, reference):
    assert not records['failed'] and len(records['calls']) == 131
    ids = set()
    offset = 0
    for expected, case in zip(reference, records['cases'], strict=True):
        assert case['case'] == expected['case'] and not case['failure']
        assert case['start'] == offset
        rows = records['calls'][offset:case['end']]
        offset = case['end']
        create, append, *lookup = rows
        assert create['path'] == '/v1/conversations' and create['status'] == 200
        cid = create['body']['id']
        assert create['body']['object'] == 'conversation' and cid not in ids
        ids.add(cid)
        assert append['path'] == '/v1/conversations/' + cid + '/items' + expected['query']
        payload = expected['body']
        wire = lambda obj: digest(json.dumps(obj, separators=(',', ':')).encode())
        assert append['request'] == wire(payload)
        assert append['status'] == expected['status']
        if append['status'] == 200:
            replay, = lookup
            assert replay == dict(append, request=wire(dict(q4t_replay_only=True, **payload)))
            page = append['body']
            items = page['data']
            assert page['object'] == 'list' and page['has_more'] is False
            assert page['first_id'] == items[0]['id'] and page['last_id'] == items[-1]['id']
            assert len({item['id'] for item in items}) == len(items)
            for got, original in zip(items, expected['data']['data'], strict=True):
                assert got['id'].startswith('item_') and len(got['id']) == 37
                assert dict(got, id=original['id']) == original
        else:
            assert not lookup and append['status'] == 400
            error = append['body']['error']
            assert error['code'] == expected['code'] and error['param'] == expected['data']['param']
    assert offset == 131 and len(ids) == 51


def projections(files, runs):
    reference = EVIDENCE / 'serve-item-projection-20261218'
    original = EVIDENCE / 'serve-batch-policy-20261220/handoff'
    plan = read(files, 'plan.json')
    assert plan['fixture']['builder'] == json.loads((original / 'before-link.json').read_bytes())['binary']
    assert plan['fixture']['business'] == digest((original / 'business.py').read_bytes())
    for item, pin in plan['projection'].items():
        assert digest((reference / item).read_bytes()) == pin
    cases = json.loads(gzip.decompress((reference / 'native-results.json.gz').read_bytes()))['after']
    assert len(cases) == 51 and sum(r['status'] == 200 for r in cases) == 29
    for tag in TAGS[:2]:
        startup = read(files, tag + '/startup.json')
        assert startup['strict']
        before, private, awake = startup['history']
        assert len(before) == 9 and before == private
        assert before['tracing'] == ['ready', 1] and before.keys() == awake.keys()
        assert all(v == ['uninitialized', 0] for k, v in private.items() if k != 'tracing')
        assert all(v == (['uninitialized', 0] if k == 'webhook_dispatcher' else ['ready', 1])
                   for k, v in awake.items())
        test = read(files, tag + '/business.json')
        assert test['seed'] == read(files, tag + '/seed.json')
        assert test['status'] == 'PASS' and test['answers'] == {'legacy': '42'}
        assert test['seed']['batch_null'] and test['seed']['online_omitted'] and test['seed']['unmetered']
        assert test['seed']['batch_limit'] == 16 and test['seed']['online_limit'] == 96
        rates = test['counts']['finish']
        assert rates['batch_admitted_total'] == 1 and rates['batch_settled_tokens_total'] == 90
        assert not rates['batch_reserved_tokens'] and not any(v for k, v in rates.items() if not k.startswith('batch_'))
        assert runs[tag]['http_calls'] == 132 + len(test['requests']) and runs[tag]['model_requests'] == 2
        data = read(files, tag + '/wire.json.gz')
        projection_case(data, cases)
        for key in ('path', 'lookup'):
            changed = deepcopy(data)
            if key == 'path':
                next(x for x in changed['calls'] if x['status'] == 400)['body']['error']['param'] = 'items[0].type'
            else:
                changed['calls'][2]['response'] = '0' * 64
            try:
                projection_case(changed, cases)
            except AssertionError:
                continue
            raise AssertionError(key)


def headers():
    files = unpack('headers-01')
    lease('headers-01', files, set())
    plan = read(files, 'plan.json')
    report = read(files, 'result.json')
    assert report == dict(status='PASS', model_starts=0, checks=6, negative=32, forwarded=252)
    assert plan['packages'] == {k: x['manifest_sha256'] for k, x in PAIR.items()}
    assert len(plan['identical']) == 171
    assert plan['identical']['bin/q4t-ingress'] == PAIR['primary']['ingress_sha256'] == PAIR['fallback']['ingress_sha256']
    for field, pin in plan['inputs'].items():
        if field.endswith('gateway_headers_v2.py'):
            assert digest(files['driver/gateway_headers_v2.py']) == pin
        elif field.endswith('/nginx'):
            metadata = EVIDENCE / 'serve-gateway-write-headers-20261218/thor.json'
            assert json.loads(metadata.read_bytes())['optional'] == pin
        else:
            assert digest((ROOT / field.split('/qwen4-thor/')[-1]).read_bytes()) == pin
    for role in ROLES:
        log = files[role + '/tests.log']
        assert b'Ran 3 tests' in log and log.rstrip().endswith(b'OK') and b'skipped' not in log
        assert read(files, role + '/invalid.json') == {k: [400] * 8 for k in ('native', 'optional')}
        entries = read(files, role + '/rows.json')
        assert len(entries) == 126 and entries == read(files, 'primary/rows.json')
        native = [r for r in entries if r['mode'] == 'native']
        assert len(native) == 63 and len({(x['method'], x['path']) for x in native}) == 63
        assert [dict(x, mode='optional') for x in native] == [r for r in entries if r['mode'] == 'optional']
        for r in entries:
            assert r['received'] == [r['expected']] and r['status'] == 200
        for field, count in [('Idempotency-Key', 9), ('X-Stainless-Retry-Count', 50)]:
            assert sum(field in x['expected'] for x in native) == count
        assert sum(not x['expected'] for x in native) == 13


def sources():
    from tools.ci import release_conditions

    files = unpack('sources')
    prior = json.loads(PREVIOUS.read_bytes())
    groups = read(files, 'active-conditions.json')
    assert len(groups) == 37
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for k in ('distribution-plan.json', 'source-reuse.json', 'conditions.json'):
            (folder / k).write_bytes(files[k])
        (folder / 'packages.json').write_text(json.dumps(PAIR))
        handoff = unpack('file-01')['file-handoff.json']
        (folder / 'file-handoff.json').write_bytes(handoff)
        checked = release_conditions.match(groups, prior, folder, root=ROOT,
                                             file_handoff_sha256=digest(handoff))
    assert checked == read(files, 'source-with-files.json') and checked['issued_revision'] is None
    assert len(checked['source_receipts']) == 65 and checked['previous_revision'] == 794
    comparison = read(files, 'phase-source-comparison.json')
    phase = read(files, 'phase.json')
    assert phase['checked'] and phase['commit'] == comparison['phase'] == 'f6718ba14e80a2b9a98e3f833ddbeaf91d685b32'
    assert comparison['run'] == 51365498900 and phase['run'].endswith('/51365498900')
    assert comparison['distribution_sha256'] == digest(files['distribution-plan.json'])
    suite = read(files, 'observed-host-suite.json')
    assert suite['total'] == suite['passed'] == 4617 and suite['skipped'] == suite['failed'] == 0
    assert suite['url'].startswith(phase['run'] + '/job/')
    lines = (HERE / 'phase-job.log').read_text().splitlines()
    contracts, ctest, total = lines
    assert contracts.endswith('3: 4617 tests, 4617 passed, 0 failed, 0 skipped')
    assert '3/65 Test  #3: q4t_public_host_contracts' in ctest and 'Passed' in ctest
    assert total.endswith('100% tests passed, 0 tests failed out of 65')
    binding = read(files, 'proof.json')
    assert binding['previous_revision'] == 794 and binding['distinct_services_and_engines']
    assert binding['model_starts'] == 0
    day = read(files, 'operator-checked.json')
    assert not day['registered_during_checks'] and day['cold']['checked']
    assert not any(day['cold'][k] for k in ('host_filter_installed', 'host_units_modified', 'actually_executed'))
    assert day['day']['day_owned_by'] == 'user' and day['day']['hours_executed'] == 0
    disk = day['day']['disk_preflight']
    assert disk['ready'] and disk['observed_free_bytes'] >= disk['required_free_bytes'] == 12 * 2**30
    assert day['package']['manifest_sha256'] == PAIR['primary']['manifest_sha256']
    analyze = runpy.run_path(str(HERE / 'success_contract.py'))
    result = read(files, 'success-audit.json')
    for role in ROLES:
        pkg = PAIR[role]
        phase_role = comparison['roles'][role]
        assert phase_role['files'] == 208 and phase_role['binary'] == pkg['binary']
        assert phase_role['manifest'] == pkg['manifest_sha256'] == binding[role]
        assert result['openapi'] == pkg['openapi_sha256']
        native = read(files, role + '/build.json')
        cross = read(files, 'cross-build.json')[role]
        for field in ('program', 'protocol', 'inputs', 'source', 'library_files'):
            assert native[field] == cross[field]
        assert native['program'] == pkg['binary'] and native['protocol'] == pkg['protocol']
        for project in (native, cross):
            for path, pin in project['drivers'].items():
                assert digest((ROOT / path).read_bytes()) == pin
        log = files[role + '/suite.log']
        suite = read(files, role + '/suite.json')
        assert digest(log) == suite['log'] and suite['binary'] == native['binary']
        assert b'19 tests, 19 passed, 0 failed, 0 skipped' in log
        assert len(set(suite['tests'])) == 19
        assert all(('[PASS] ' + k + '\n').encode() in log for k in suite['tests'])
        rows = read(files, 'cross-' + role + '.json')['evals']
        assert not rows[0]['half_passed'] and rows[0]['effective'] == [0, 1]
        assert ('range' in rows[0]['stored'][0]) == (role == 'primary')
        args = result['rows'], result['ops'], result['defs'], rows
        assert analyze['check'](*args) == result['extra']
        assert analyze['negatives'](*args) == result['rejected'] == 20


def scratch():
    files = unpack('ledger-01')
    lease('ledger-01', files, set())
    proof = read(files, 'proof.json')
    assert proof['model_starts'] == 0
    builds = read(unpack('sources'), 'cross-build.json')
    driver = 'docs/evidence/serve-scheduler-argmax-20261220/ledger.cpp'
    for role in ROLES:
        stamp = proof['stamps'][role]
        assert stamp['program'] == PAIR[role]['binary']
        assert stamp['protocol'] == PAIR[role]['protocol']
        libs = stamp['library_files']
        assert len(libs) == 7 and libs.items() <= builds[role]['library_files'].items()
        assert stamp['drivers'] == {driver: digest((ROOT / driver).read_bytes())}
        for reject in range(3):
            assert proof['runs'][role + '-' + str(reject)] == [
                dict(step=i + 1, rows=n, success=True, attempts=0, frees=0, live=0)
                for i, n in enumerate((1, 1, 257, 1))
            ] + [{'graph_replays': 2}, {'probe_cleanup': True}]


def main():
    if not __debug__:
        raise RuntimeError('Assertions must be enabled')
    protected = standby()
    beta()
    # Only completed execution rows have totals. The interrupted media run
    # is verified separately against the preserved wire and cleanup journals.
    counts = {
        'file-01': (152, 20), 'applications-01': (514, 26), 'actions-01': (111, 22),
        'media-02': (150, 40), 'media-03': (10, 6), 'resources-01': (403, 8),
        'resources-fallback-02': (54, 1), 'pressure-01': (204, 30),
        'reopen-01': (263, 2), 'program-01': (138, 54), 'projection-01': (272, 4),
        'network-01': (46, 16),
    }
    groups = {'media-01': stage('media-01', protected)}
    for key, expected in counts.items():
        files, runs = groups[key] = stage(key, protected)
        assert {r['role'] for r in runs.values()} == (
            {'fallback'} if key == 'resources-fallback-02' else set(ROLES))
        assert tuple(sum(row[k] for row in runs.values())
                     for k in ('http_calls', 'model_requests')) == expected
    reopens(groups['reopen-01'][0])
    signed_files(groups['file-01'][0])
    media(groups)
    applications(groups)
    programs(*groups['program-01'])
    network(*groups['network-01'])
    projections(*groups['projection-01'])
    headers()
    sources()
    scratch()
    print('Verified both signed packages, 37 conditions, 65 receipts, managed rollback, '
          'recorded failures and scoped retries. No registration or soak claimed.')


if __name__ == '__main__':
    main()
