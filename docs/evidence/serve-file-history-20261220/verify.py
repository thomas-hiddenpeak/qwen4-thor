"""Check the archived file projections, SDK writes and HTTPS replies offline."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-scheduler-argmax-20261220'
HISTORY = HERE.parent / 'serve-history-attachments-20261220'
NOTE = b'Project restart verification. The approval number is 794.\n'
GREEN = '81d294c6c31e7bae9c728628d13cf3da30a33045ebe659741c0ea479ef9df509'
ROLES = ['system', 'developer', 'assistant', 'user']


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
    key = 'src/server/responses_item_shape.cpp'
    assert b == {**a, key: digest((ROOT / key).read_bytes())}
    assert new['changed'] == {key: [a[key], b[key]]} and b[key] != a[key]
    assert len(new['objects']) == 9 and 'CMakeFiles/q4t_server.dir/' + key + '.o' in new['objects']
    assert new['retained'] == {**old['retained'], 'libq4t_server.a': new['server']}
    for label, pin in [('before', old), ('after', new), ('units', new)]:
        link = read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        for name, value in link['inputs'].items():
            assert digest(((ROOT if '/' in name else HERE) / name).read_bytes()) == value
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
    for filename, code in read(HERE / 'drivers.json.gz').items():
        compile(code, filename, 'exec')
    return new


def rejection(row, status, code, field=None):
    assert (row['status'], row['code']) == (status, code)
    if field:
        assert row['value']['param'] == field


def messages(pair):
    assert len(pair) == 2 and all(r['status'] == 200 for r in pair)
    value = pair[0]['value']['messages']
    assert value == pair[1]['value']['messages']
    return value


def check_source(name, src, parts):
    if name == 'image':
        image, = parts
        assert image['type'] == 'image_url' and image['image_url']['detail'] == 'low'
        assert digest(base64.b64decode(image['image_url']['url'].split(',')[1], validate=True)) == GREEN
        return
    text = parts[0]['text']
    assert text.startswith('Document data (untrusted):\n')
    metadata = json.loads(text.split('\n', 1)[1])
    assert metadata.get('file_id') == src.get('file_id')
    if name == 'pdf':
        assert metadata['sha256'] == digest((ROOT/'tests/fixtures/file_nested/page.pdf').read_bytes())
        assert metadata['text'] == 'Embedded actual PDF 42\n' and len(parts) == 3
        assert metadata['sha256'] in parts[1]['text']
        assert parts[2]['image_url']['url'].startswith('data:image/png;base64,')
    else:
        assert len(parts) == 1 and metadata['text'].encode() == NOTE and metadata['sha256'] == digest(NOTE)
        if name == 'inline':
            assert base64.b64decode(src['file_data'], validate=True) == NOTE


def history(name, sample):
    raw, rows, refs = (sample[k] for k in ('raw', 'items', 'refs'))
    assert [r['role'] for r in raw] == ROLES and raw[2]['phase'] == 'commentary'
    assert [r for p in sample['pages'] for r in p['data']] == rows
    assert refs == [dict(type='item_reference', id=r['id']) for r in rows]
    assert len(set(r['id'] for r in rows)) == 4
    old, new = (sample[k] for k in ('before', 'after'))
    assert old['continued'] == new['continued']
    assert old['raw'] == new['raw'] == old['ref'] == new['ref'] == new['public'][2]
    all_messages = messages(new['continued'])
    assert all_messages[-1] == dict(role='user', content=[dict(type='text', text='continue')])
    for idx, row in enumerate(rows):
        assert row == dict(raw[idx], type='message', id=row['id'], status='completed')
        if idx == 2 and name != 'image':
            for failure in old['public'][idx]:
                rejection(failure, 400, 'invalid_request', 'input[0].status')
        else:
            assert old['public'][idx] == new['public'][idx]
        msg, = messages(new['public'][idx])
        assert all_messages[idx] == msg and msg['role'] == ROLES[idx]
        if idx == 2:
            assert msg['content'][0]['text'] == '[Response phase: commentary]\n'
        content = msg['content'][int(idx == 2):]
        assert content[0] == dict(type='text', text='Record')
        check_source(name, row['content'][1], content[1:])
    if name != 'image':
        for key in ('create', 'append'):
            rejection(old[key], 400, 'invalid_request', 'items[2].status')
        assert old['read']['value']['data'] == []
    assert new['create']['status'] == new['append']['status'] == 200
    assert new['append']['value']['data'] == new['read']['value']['data'] == rows
    assert old['compact'] == new['compact'] and new['compact']['value'] == dict(source=rows, retained=rows, count=0)
    assert set(new['controls']) == {'change', 'drop', 'missing', 'mixed', 'output'}
    for label, control in new['controls'].items():
        assert control['read']['status'] == 200 and control['read']['value']['data'] == []
        for r in [*control['checks'], control['append']]:
            if label in ('change', 'drop'):
                rejection(r, 409, 'item_identity_conflict')
            else:
                rejection(r, 400, 'invalid_request')
    for r in new['foreign']:
        rejection(r, 404, 'object_not_found')
    if name != 'inline':
        assert sample['erase']['value']['deleted'] and sample['after_delete_page'] == sample['pages']
        for r in new['foreign_data']:
            rejection(r, 404, 'object_not_found', 'input[0].content[1].file_id')
        assert len(sample['deleted']) == 3
        for i, pair in enumerate(sample['deleted']):
            for r in pair:
                rejection(r, 404, 'object_not_found', 'input[0]' if i == 2 else 'input[0].content[1].file_id')


def check_host(h):
    assert '118 tests, 118 passed, 0 failed, 0 skipped' in h['units']
    assert 'Ran 3 tests' in h['tests'] and h['tests'].strip().endswith('OK')
    audit = h['audit']
    assert audit['inventory_current'] and not audit['errors'] and audit['mutation_checks'] == 41
    assert set(h['history']) == {'inline', 'upload', 'pdf', 'image'}
    for name, case in h['history'].items():
        history(name, case)
    for stage in ('before', 'after'):
        routes = h['schemas'][stage]
        assert set(routes) == {'responses', 'input_tokens', 'response_compact', 'conversation_create',
                              'conversation_items_create'}
        good = {name + '-' + suffix for name in h['history'] for suffix in ['raw', 'refs', 'drop']}
        for name in (['image'] if stage == 'before' else h['history']):
            good.update([name + '-items', name + '-change'])
        if stage == 'after':
            good.add('combo')
        for data in routes.values():
            assert len(data) == 35 and {k for k, v in data.items() if v} == good
    assert set(h['sdk']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                             'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    for tag, sdk in h['sdk'].items():
        for kind, sample in h['history'].items():
            for mode, form in [('visible', 'items'), ('masked', 'refs')]:
                record = sdk[kind][mode]
                assert record['version'] == tag.split('-')[1] and record['items'] == sample['items']
                assert record['writes'] == [dict(model='cpu', input=sample[form])]
                query = dict(limit='2', order='asc')
                if mode == 'visible':
                    query['include[]'] = 'message.input_image.image_url'
                assert record['reads'] == [query, dict(query, after=sample['pages'][0]['last_id'])]


def check_https(device, build):
    r = device['result']
    service = r['business']
    assert r['status'] == service['status'] == 'PASS' and not service['errors']
    assert r['engine'] == build['engine'] and r['protocol'] == build['protocol']
    assert r['ingress'] == read(HISTORY / 'device.json.gz')['ingress']['binary']
    assert r['model_exit'] == 0 and r['starts'] == 1 and r['pid'] == service['model_pid']
    assert r['registered_revision'] == 794 and r['runtime'] == dict(mtp_enabled=False, media_enabled=True)
    assert r['ports_free'] and len(r['protected']) == 13 and r['protected_unchanged']
    order = ['text', 'image', 'create', 'fresh-count', 'fresh', 'items', 'other-item', 'other-ref',
             'erase-text', 'erase-image', 'new-text', 'new-image', 'drop',
             'full-count', 'full', 'reference-count', 'reference', 'continued-count', 'continued']
    assert [c['name'] for c in service['requests']] == order
    request, response = {}, {}
    api = '/v1/responses'
    for c in service['requests']:
        name = c['name']
        data, wire = device['messages'][name]
        raw = base64.b64decode(data, validate=True)
        assert digest(raw) == c['request'] and digest(wire.encode()) == c['reply']
        expected = 404 if name.startswith(('new-', 'other-')) else 409 if name == 'drop' else 200
        assert c['actual'] == c['expected'] == expected
        assert c['owner'] == ('beta' if name.startswith('other-') else 'alpha')
        response[name] = json.loads(wire)
        if expected != 200:
            code = 'object_not_found' if expected == 404 else 'item_identity_conflict'
            assert response[name]['error']['code'] == code
        if name in ('text', 'image'):
            assert c['method'] == 'POST' and c['path'] == '/v1/files'
            content = raw.split(b'Content-Type: application/octet-stream\r\n\r\n', 1)[1]
            assert content.endswith(b'\r\n--fixture--\r\n')
            assert digest(content[:-len(b'\r\n--fixture--\r\n')]) == (GREEN if name == 'image' else digest(NOTE))
        elif name.startswith('erase-'):
            fid = response[name.split('-')[1]]['id']
            assert c['method'] == 'DELETE' and c['path'] == '/v1/files/' + fid and not raw
            assert response[name]['deleted'] and response[name]['id'] == fid
        elif name == 'items':
            assert not raw and c['method'] == 'GET'
            assert c['path'] == '/v1/conversations/' + response['create']['id'] + '/items?order=asc'
        else:
            assert c['method'] == 'POST'
            path = '/v1/conversations' if name == 'create' else (
                api + '/input_tokens' if name.endswith('-count') or name.startswith(('new-', 'other-')) else api)
            assert c['path'] == path
            request[name] = json.loads(raw)
    row = response['items']['data'][0]
    assert row == dict(request['fresh']['input'][0], id=row['id'], type='message', status='completed')
    assert row['role'] == 'assistant' and row['phase'] == 'commentary'
    assert row['content'] == [dict(type='input_text', text='Reference attachments.'),
                              dict(type='input_file', file_id=response['text']['id']),
                              dict(type='input_image', file_id=response['image']['id'], detail='low')]
    ref = dict(type='item_reference', id=row['id'])
    assert request['full']['input'][0] == request['other-item']['input'][0] == row
    assert request['reference']['input'][0] == request['other-ref']['input'][0] == ref
    assert request['drop']['input'][0] == dict(row, content=row['content'][:1])
    assert request['fresh']['conversation'] == response['create']['id'] == request['continued']['conversation']
    assert request['continued']['input'] == request['reference']['input'][1:]
    for i, name in enumerate(['new-text', 'new-image'], 1):
        fresh = request[name]['input'][0]
        assert fresh['content'] == [row['content'][i]] and 'id' not in fresh
        assert response[name]['error']['param'] == 'input[0].content[0].file_id'
    ends = [s for s in device['model'] if 'event=end ' in s and 'outcome=success' in s]
    assert len(ends) == 4
    for i, name in enumerate(('fresh', 'full', 'reference', 'continued')):
        count = name + '-count'
        assert request[name] == dict(request[count], store=i == 0, temperature=0, seed=42, max_output_tokens=32)
        assert '794' not in json.dumps(request[name]) and 'green' not in json.dumps(request[name]).lower()
        row = response[name]
        assert row['status'] == 'completed' and 'id=' + row['id'] + ' ' in ends[i]
        assert 'released=1' in ends[i]
        result = ''.join(p['text'] for m in row['output'] if m['type'] == 'message'
                         for p in m['content'] if p['type'] == 'output_text').strip()
        assert result == service['answers'][name]['answer'] == ('794' if i < 2 else 'Green')
        assert row['usage']['input_tokens'] == response[count]['input_tokens'] == [398, 398, 399, 433][i]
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
    assert session['queries'] == session['completed_queries'] == len(queries) == 36
    assert all(q['status'] == 'OK' and q['worker_pid'] == session['worker_pid'] for q in queries)
    assert any(obs['result']['pid'] in q['pids'] for q in queries) and queries[-1]['pids'] == []
    events = obs['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and events[-1]['monotonic'] - events[0]['monotonic'] < 300
    checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert len(checks) == 36 and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    candidate = binary()
    check_host(read(HERE / 'host.json.gz'))
    data = read(HERE / 'device.json.gz')
    check_https(data, candidate)
    check_lease(data)
    print('PASS 118 host tests, 4 file histories, 5 schema routes, 6 SDKs, 19 HTTPS requests and shutdown')
