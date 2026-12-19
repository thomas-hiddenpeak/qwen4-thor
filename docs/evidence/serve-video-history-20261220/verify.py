"""Recheck stored messages, temporal metadata and HTTPS observations without device access."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-file-history-20261220'
FIXTURES = ROOT / 'tests/fixtures/file_video'


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def digest(data):
    return sha256(data).hexdigest()


def binary():
    old, new = [read(p / 'native.json') for p in (PRIOR, HERE)]
    assert (new['prior'], new['prior_protocol'], new['prior_server']) == (
        old['engine'], old['protocol'], old['server'])
    for p, pin in [(PRIOR, old), (HERE, new)]:
        source = gzip.decompress((p / 'sources.json.gz').read_bytes())
        assert digest(source) == pin['source_manifest'] and len(json.loads(source)) == pin['sources'] == 1157
    a, b = [read(p / 'sources.json.gz') for p in (PRIOR, HERE)]
    assert a.keys() == b.keys() and len(new['changed']) == 12
    assert {k: [a[k], b[k]] for k in b if b[k] != a[k]} == new['changed']
    for path in new['changed']:
        if path != 'src/server/file_expansion.cpp':
            assert digest((ROOT / path).read_bytes()) == b[path]
        if path.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/' + path + '.o' in new['objects']
    assert len(new['objects']) == 328
    entry = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == {**old['retained'], 'libq4t_server.a': new['server'], entry: new['objects'][entry]}
    for name, pin in [('before', old), ('after', new), ('units', new)]:
        link = read(HERE / (name + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        for key, value in link['inputs'].items():
            if key == 'tests/server_responses_files_test.cpp':
                assert digest(read(HERE / 'projection/host.json.gz')['previous_test'].encode()) == value
            else:
                assert digest(((ROOT if '/' in key else HERE) / key).read_bytes()) == value
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
    ingress = read(HERE / 'ingress.json')
    assert len(ingress['objects']) == 22
    assert all(b.get(k, v) == v for row in ingress['objects'].values() for k, v in row['inputs'].items())
    for key, source in read(HERE / 'drivers.json.gz').items():
        compile(source, key, 'exec')
    return new['engine'], new['protocol'], ingress['binary']


def fail(pair, field=None, status=400):
    assert len(pair) == 2
    for result in pair:
        assert result['status'] == status
        if field:
            assert result['value']['param'] == field


def prepared(pair):
    assert len(pair) == 2 and all(r['status'] == 200 for r in pair)
    assert pair[0]['value']['messages'] == pair[1]['value']['messages']
    return pair[0]['value']['messages']


def host(h):
    assert '156 tests, 156 passed, 0 failed, 0 skipped' in h['units']
    assert all('[PASS] ' + name in h['units'] for name in (
        'responses_file_video_preserves_roles_without_widening_public_chat',
        'responses_files_project_page_video_and_subsequent_part_errors',
        'responses_video_tool_result_reaches_template_without_public_bypass',
        'responses_video_snapshot_survives_restart_delete_and_missing_codec'))
    assert any('SetVideoWorkerEntryForTesting' in e for e in h['initial_build_errors'])
    audit = h['audit']
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
    data = h['history']
    before, after = data['before'], data['after']
    assert data['items'] == [r for page in data['pages'] for r in page['data']]
    assert data['refs'] == [dict(type='item_reference', id=row['id']) for row in data['items']]
    assert [x['role'] for x in data['raw']] == ['system', 'developer', 'assistant', 'user']
    for i, item in enumerate(data['items']):
        assert item == dict(data['raw'][i], id=item['id'], status='completed', type='message')
        assert item['content'][1]['type'] == 'input_file'
    fail(before['continued'], 'conversation')
    for source in ('public', 'raw', 'reference'):
        for i in range(3):
            path = 'input[0].content[2]' + ('.video_frames' if i < 2 else '')
            fail(before[source][i], 'input[0]' if source == 'reference' else path)
        assert before[source][3] == after[source][3]
    assert after['public'] == after['raw'] == after['reference']
    combined = prepared(after['continued'])
    assert len(combined) == 5 and combined[-1]['role'] == 'user'
    baseline = prepared(before['public'][3])[0]['content']
    for i, pair in enumerate(after['public']):
        row, = prepared(pair)
        assert row == combined[i] and row['role'] == data['items'][i]['role']
        if i == 2:
            assert row['content'][0]['text'] == '[Response phase: commentary]\n'
        assert row['content'][int(i == 2):] == baseline
    first, info, video, last = baseline
    assert first['text'] == 'Before' and last['text'] == 'After'
    meta = json.loads(info['text'].split('Video source data (untrusted):\n')[1])
    assert meta['source_sha256'] == digest((FIXTURES / 'h264.mp4').read_bytes())
    assert meta['included_frames'] == meta['source_frames'] == len(video['video_frames']) == 6
    assert meta['duration_ns'] == 3000000000 and video['type'] == 'video_frames'
    assert video['video_timestamps'] == [i/2 for i in range(6)]
    assert len(set(video['video_frames'])) == 6
    assert all(frame.startswith('data:image/png;base64,') for frame in video['video_frames'])
    frames = [f for g in meta['visual_groups'] for f in g['source_frames']]
    assert frames == [dict(source_frame=i, start=i/2, end=(i+1)/2) for i in range(6)]
    for tag, field in [('later', 'input[0].content[8]'), ('last', 'input[0].content[8]'),
                       ('inherited', 'conversation'), ('indirect', 'input[0]'),
                       ('tool', 'input[1].output[8]')]:
        fail(data[tag], field)
    fail(data['foreign'], status=404)
    assert len(data['forged']) == 4 and not data['unchanged']['data']
    for group in data['forged']:
        assert [r['status'] for r in group] == [400, 400, 400]
    assert data['recovered'] == after['public'][2]
    assert set(h['sdk']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                             'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for tag, result in h['sdk'].items():
        for mode, form in [('visible', 'items'), ('masked', 'refs')]:
            record = result['video'][mode]
            assert record['version'] == tag.split('-')[1] and record['items'] == data['items']
            assert len(record['reads']) == 2 and record['reads'][1]['after'] == data['pages'][0]['last_id']
            assert record['writes'] == [dict(model='cpu', input=data[form])]


def check_https(device, identity):
    r = device['result']
    business = r['business']
    assert r['status'] == business['status'] == 'PASS' and not business['errors']
    assert (r['engine'], r['protocol'], r['ingress']) == identity
    assert r['model_exit'] == 0 and r['starts'] == 1 and r['pid'] == business['model_pid']
    assert r['registered_revision'] == 794 and r['runtime'] == dict(mtp_enabled=False, media_enabled=True)
    assert r['ports_free'] and len(r['protected']) == 13 and r['protected_unchanged']
    order = ['mp4', 'webm', 'create', 'page', 'full-count', 'full', 'system-count', 'system',
             'developer-count', 'developer', 'user-count', 'user', 'foreign', 'changed',
             'forged', 'over', 'reference-count', 'reference', 'continued-count', 'continued']
    assert [c['name'] for c in business['requests']] == order
    request, response = {}, {}
    failures = {'foreign': (404, 'object_not_found'), 'changed': (409, 'item_identity_conflict'),
                'forged': (400, 'invalid_request'), 'over': (400, 'invalid_request')}
    for c in business['requests']:
        name = c['name']
        data, wire = device['messages'][name]
        raw = base64.b64decode(data, validate=True)
        assert digest(raw) == c['request'] and digest(wire.encode()) == c['reply']
        assert c['owner'] == ('beta' if name == 'foreign' else 'alpha')
        assert c['actual'] == c['expected'] == failures.get(name, (200, ''))[0]
        response[name] = json.loads(wire)
        if name in failures:
            assert response[name]['error']['code'] == failures[name][1]
        if name in ('mp4', 'webm'):
            assert c['method'] == 'POST' and c['path'] == '/v1/files'
            filename = 'transition.mp4' if name == 'mp4' else 'blue-red.webm'
            content = raw.split(b'Content-Type: application/octet-stream\r\n\r\n', 1)[1]
            assert content == (FIXTURES / filename).read_bytes() + b'\r\n--fixture--\r\n'
            assert response[name]['filename'] == 'clip.' + name
        elif name == 'page':
            assert not raw and c['method'] == 'GET'
            assert c['path'] == '/v1/conversations/' + response['create']['id'] + '/items?order=asc'
        else:
            path = '/v1/conversations' if name == 'create' else (
                '/v1/responses/input_tokens' if name.endswith('-count') or name in ('foreign', 'forged', 'over')
                else '/v1/responses')
            assert c['method'] == 'POST' and c['path'] == path
            request[name] = json.loads(raw)
    item, = response['page']['data']
    assert item == dict(request['create']['items'][0], type='message', status='completed', id=item['id'])
    assert item['phase'] == 'commentary' and item['role'] == 'assistant'
    assert request['full']['input'][0] == item
    assert request['reference']['input'][0] == dict(type='item_reference', id=item['id'])
    assert request['reference-count'] == request['foreign']
    assert request['continued']['conversation'] == response['create']['id']
    assert request['continued']['input'] == request['full']['input'][1:]
    assert request['changed']['input'][0]['id'] == item['id']
    assert request['changed']['input'][0]['content'][1]['file_id'] == response['webm']['id']
    assert response['over']['error']['param'] == 'input[0].content[8]'
    assert response['forged']['error']['param'] == 'input[0].content[0].type'
    ends = [s for s in device['model'] if 'event=end ' in s and 'outcome=success' in s]
    assert len(ends) == 6
    for i, name in enumerate(('full', 'system', 'developer', 'user', 'reference', 'continued')):
        reverse = name in ('system', 'user')
        count = name + '-count'
        assert request[name] == dict(request[count], store=False, temperature=0, seed=42, max_output_tokens=128)
        assert request[name]['text']['format']['strict'] is True
        if i < 4:
            row = request[name]['input'][0]
            assert row['role'] == ('assistant' if i == 0 else name)
            assert row['content'][1] == dict(type='input_file', file_id=response['webm' if reverse else 'mp4']['id'])
        assert request[name]['input'][-1] == request['full']['input'][-1]
        output = response[name]
        assert output['status'] == 'completed' and 'id=' + output['id'] + ' ' in ends[i]
        assert 'released=1' in ends[i]
        value = json.loads(''.join(p['text'] for m in output['output'] if m['type'] == 'message'
                                   for p in m['content'] if p['type'] == 'output_text'))
        expected = dict(start='blue', end='red') if reverse else dict(start='red', end='blue')
        assert value == business['answers'][name]['answer'] == expected
        assert output['usage']['input_tokens'] == response[count]['input_tokens'] == [1007,990,992,994,1007,1007][i]
    assert any('shutdown complete (0 in-flight remaining)' in line for line in device['model'])
    quota, = [json.loads(line[line.index('{'):]) for line in device['model'] if 'server_destroyed' in line]
    assert quota['enabled'] and not any(quota[k] for k in (
        'entries', 'charged_bytes', 'live_bytes', 'poisoned', 'pending_bytes',
        'unknown_bytes', 'contract_failures', 'backend_failures'))


def check_lease(obs):
    lease = read(HERE / 'lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    session = lease['nvml_session']
    assert session['status'] == session['shutdown']['status'] == 'OK' and session['worker_reaped']
    queries = obs['queries']
    assert session['queries'] == session['completed_queries'] == len(queries) == 44
    assert all(q['status'] == 'OK' and q['worker_pid'] == session['worker_pid'] for q in queries)
    assert any(obs['result']['pid'] in q['pids'] for q in queries) and queries[-1]['pids'] == []
    events = obs['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 300
    checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(checks) == 44 and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)


def check_review():
    folder = HERE / 'projection'
    host = read(folder / 'host.json.gz')
    assert '1 failed, 0 skipped' in host['first']
    assert '[FAIL] responses_files_image_location_matches_submitted_source' in host['first']
    assert '3 tests, 3 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in read(folder / 'drivers.json.gz').items():
        compile(source, key, 'exec')
    first, final = [read(p / 'native.json') for p in (HERE, folder)]
    assert (first['engine'], first['server'], first['protocol']) == (
        final['prior'], final['prior_server'], final['prior_protocol'])
    previous, current = [read(p / 'sources.json.gz') for p in (HERE, folder)]
    assert previous.keys() == current.keys() and digest(gzip.decompress(
        (folder / 'sources.json.gz').read_bytes())) == final['source_manifest']
    assert {k: [v, current[k]] for k, v in previous.items() if v != current[k]} == final['changed']
    assert set(final['changed']) == {'src/server/chat_generation.cpp', 'src/server/file_expansion.cpp'}
    for key in final['changed']:
        assert current[key] == digest((ROOT / key).read_bytes())
        assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'], main: final['objects'][main]}
    for name, pin in [('first', first), ('units', final)]:
        link = read(folder / (name+'-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        for key, value in link['inputs'].items():
            content = ((ROOT if '/' in key else folder) / key).read_bytes()
            if name == 'first' and key == 'tests/server_responses_files_test.cpp':
                assert b''.join(content.split()) == b''.join(host['first_test'].encode().split())
                content = host['first_test'].encode()
            assert digest(content) == value
    for name, size, status in [('verified', 13, 'COMMAND_FAILED'), ('count', 6, 'COMPLETED')]:
        data = read(folder / (name+'.json.gz'))
        r, business = data['result'], data['business']
        assert (r['engine'], r['protocol'], r['ingress']) == (
            final['engine'], final['protocol'], read(HERE/'ingress.json')['binary'])
        assert r['starts'] == 1 and r['pid'] == business['model_pid'] and r['model_exit'] == 0
        assert r['ports_free'] and r['protected_unchanged'] and len(r['protected']) == 13
        assert r['registered_revision'] == 794 and r['runtime'] == dict(mtp_enabled=False, media_enabled=True)
        assert len(business['requests']) == len(data['messages']) == size
        lease, queries, events = data['lease'], data['queries'], data['events']
        assert lease['status'] == events[-1]['status'] == status
        assert lease['compute_backend'] == 'nvml' and lease['lease_inherited_by_child']
        nv = lease['nvml_session']
        assert nv['worker_reaped'] and nv['status'] == nv['shutdown']['status'] == 'OK'
        assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
        checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
        assert len(checks) == nv['queries'] == nv['completed_queries'] == len(queries)
        assert all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)
        assert not queries[-1]['pids'] and any(r['pid'] in q['pids'] for q in queries)
        assert all(q['status'] == 'OK' and q['worker_pid'] == nv['worker_pid'] for q in queries)
        assert any('shutdown complete (0 in-flight remaining)' in s for s in data['model'])
        quota, = [json.loads(s[s.index('{'):]) for s in data['model'] if 'server_destroyed' in s]
        assert quota['enabled'] and not any(quota[k] for k in (
            'entries', 'charged_bytes', 'live_bytes', 'poisoned', 'pending_bytes',
            'unknown_bytes', 'contract_failures', 'backend_failures'))
        requests, replies, codes = {}, {}, {}
        for c in business['requests']:
            k = c['name']
            encoded, wire = data['messages'][k]
            raw = base64.b64decode(encoded, validate=True)
            assert digest(raw) == c['request'] and digest(wire.encode()) == c['reply']
            assert c['method'] == 'POST' and c['owner'] == 'alpha'
            replies[k], codes[k] = json.loads(wire), c['actual']
            if k in ('geometry', 'mp4'):
                assert codes[k] == 200 and c['path'] == '/v1/files'
                payload = raw.split(b'Content-Type: application/octet-stream\r\n\r\n')[1].split(b'\r\n--fixture--')[0]
                if k == 'geometry':
                    assert payload[16:24] == bytes.fromhex('000000c900000001')
                else:
                    assert payload == (FIXTURES/'transition.mp4').read_bytes()
                continue
            requests[k] = json.loads(raw)
            assert c['path'] == ('/v1/chat/completions' if k == 'direct' else
                                 '/v1/responses/input_tokens' if k.endswith('-count') else '/v1/responses')
        def failure(key, code, at):
            error = replies[key]['error']
            assert codes[key] == 400 and (error['code'], error['param']) == (code, at)
        for case, index, part in [('tool', 1, 'output'), ('message', 0, 'content')]:
            at = f'input[{index}].{part}[1]'
            for k in [k for k in requests if k.startswith(case+'-')]:
                item = requests[k]['input'][index]
                if case == 'message':
                    assert item['role'] == 'assistant' and item['phase'] == 'commentary'
                else:
                    assert item['type'] == 'function_call_output' and item['call_id'] == 'p'
                clip, image = item[part]
                assert clip == dict(type='input_file', file_id=replies['mp4']['id'])
                if 'geometry' in k:
                    assert image == dict(type='input_image', file_id=replies['geometry']['id'], detail='low')
                else:
                    assert base64.b64decode(image['image_url'].split(',')[1]) == (
                        ROOT/'tests/fixtures/file_images/original.png').read_bytes()[:33]
            if name == 'verified':
                failure(case+'-geometry-count', 'invalid_request', 'store')
                failure(case+'-decode-count', 'invalid_request', 'store')
                failure(case+'-geometry-create', 'media_geometry_invalid', at)
                failure(case+'-decode', 'media_decode_invalid', at+'.image_url')
            else:
                failure(case+'-geometry-count', 'media_geometry_invalid', at)
                key = case+'-decode-count'
                assert codes[key] == 200 and replies[key]['input_tokens'] == business['counts'][case] > 0
        if name == 'verified':
            assert r['status'] == business['status'] == 'INCOMPLETE' and lease['child_returncode'] != 0
            failure('direct', 'media_decode_invalid', 'messages[0].content[0].image_url')
            assert codes['recovered'] == codes['recovered-count'] == 200
            output = replies['recovered']
            assert output['status'] == 'completed' and output['usage']['input_tokens'] == replies['recovered-count']['input_tokens'] == 1007
            assert json.loads(''.join(p['text'] for m in output['output'] if m['type'] == 'message'
                                      for p in m['content'] if p['type'] == 'output_text')) == dict(start='red', end='blue')
        else:
            assert r['status'] == business['status'] == 'PASS' and not business['errors']
            assert lease == read(folder/'lease.json') and lease['child_returncode'] == 0


def check_continuations():
    folder = HERE / 'continued'
    host = read(folder/'host.json.gz')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    name = 'responses_discovery_continuations_keep_video_input_locations'
    assert '[FAIL] ' + name in host['first'] and 'Missing original video part' in host['first']
    assert '4 tests, 3 passed, 1 failed, 0 skipped' in host['first']
    assert '[PASS] ' + name in host['units'] and '4 tests, 4 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    prev = HERE/'projection'
    first, final = [read(p/'native.json') for p in (prev, folder)]
    assert (first['engine'], first['server'], first['protocol']) == (
        final['prior'], final['prior_server'], final['prior_protocol'])
    previous, current = [read(p/'sources.json.gz') for p in (prev, folder)]
    assert previous.keys() == current.keys() and digest(gzip.decompress(
        (folder/'sources.json.gz').read_bytes())) == final['source_manifest']
    key = 'src/server/responses_file_search_execution.cpp'
    assert {k: [v, current[k]] for k, v in previous.items() if v != current[k]} == final['changed'] == {
        key: [previous[key], digest((ROOT/key).read_bytes())]}
    assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'], main: final['objects'][main]}
    for label, pin in [('first', first), ('units', final)]:
        link = read(folder/(label+'-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        for key, value in link['inputs'].items():
            assert digest(((ROOT if '/' in key else folder)/key).read_bytes()) == value


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    check_review()
    check_continuations()
    candidate = binary()
    host(read(HERE / 'host.json.gz'))
    data = read(HERE / 'device.json.gz')
    check_https(data, candidate)
    check_lease(data)
    print('PASS 156 host tests, 6 SDKs, 4 video roles, 20 HTTPS requests, 6 typed answers and shutdown, plus review corrections and 19 HTTPS requests including four rejected count bodies and 4 continuation checks')
