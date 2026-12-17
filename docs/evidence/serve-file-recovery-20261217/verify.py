"""Offline check of the native reproducer, affected tests and actual TLS traces."""
import base64
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re

here = Path(__file__).resolve().parent
repo = here.parents[2]
delivery = here.parent / 'serve-combined-delivery-20261217'


def read(name):
    data = (here / name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_build():
    prior = json.loads((delivery / 'issued.json').read_bytes())['publication']
    packages = json.loads((delivery / 'registration/packages.json').read_bytes())
    old = read('readback.json')
    assert old['revision'] == prior['publication_revision'] == 794 and old['desired'] == 'STOPPED'
    for role in ('primary', 'fallback'):
        record = old['pair'][role]
        assert record['manifest'] == prior[role] == packages[role]['manifest_sha256']
        assert record['engine'] == packages[role]['binary']
        assert record['parameters'] == {'/v1/files': [], '/v1/uploads': [],
                                         '/v1/uploads/{upload_id}/parts': ['upload_id']}
    build = read('build.json.gz')
    links, first, final = build['links'], build['first'], build['native']
    baseline = links['baseline']
    assert baseline['engine'] == final['prior'] == prior['engine']
    assert baseline['linked']['libq4t_server.a'] == final['prior_server']
    assert build['ingress']['prior'] == old['pair']['primary']['ingress']
    assert len(build['ingress']['objects']) == 22
    assert len(final['objects']) == len(first['objects']) == 385
    assert final['sources'] == first['sources'] == 1157
    assert final['engine'] != first['engine'] != baseline['engine']
    assert {p for p, change in final['changed'].items() if change != first['changed'][p]} == {'src/server/files_http.cpp'}
    raw = gzip.decompress((here / 'sources.json.gz').read_bytes())
    assert hashlib.sha256(raw).hexdigest() == final['source_manifest']
    pins = json.loads(raw)
    assert len(pins) == final['sources']
    assert all(digest(repo / p) == pins[p] == pair[1] for p, pair in final['changed'].items())
    assert all(digest(repo / p) == v for unit in build['ingress']['objects'].values()
               for p, v in unit['inputs'].items())
    for key in ('baseline', 'candidate'):
        assert links[key]['inputs']['probe.cpp'] == digest(here / 'probe.cpp')
    for key in ('candidate', 'initial', 'r1/units', 'r1/host', 'config', 'header', 'units', 'host'):
        current = final if key in ('units', 'host') else first
        row = links[key]
        assert row['engine'] == current['engine']
        assert row.get('manifest', row.get('source_manifest')) == current['source_manifest']
        assert row['linked'] == baseline['linked'] | {'libq4t_server.a': current['server']}
    for k in ('header', 'config', 'units'):
        assert all(digest((repo if '/' in p else here) / p) == v for p, v in links[k]['inputs'].items())
    assert all(digest(repo / p) == v for p, v in links['host']['sources'].items())
    assert links['r1/host']['sources'] == links['host']['sources']
    return build


def verify_regression():
    checks = read('checks.json.gz')
    for side, expected in (('before', 6), ('after', 3)):
        rows = checks[side]
        assert [(r['operation'], r['retry']) for r in rows] == [
            (op, count) for op in ('file', 'upload', 'part') for count in range(2)]
        assert all(r['key_parsed'] == (side == 'after') for r in rows)
        assert len({r['resource']['id'] for r in rows}) == expected
        for i in (0, 2, 4):
            assert (rows[i]['resource'] == rows[i+1]['resource']) == (side == 'after')
    logs = checks['logs']
    case = 'uploads_recover_keyed_writes_after_interrupted_journal_apply'
    assert '32 passed, 1 failed, 0 skipped' in logs['selected.log'] and '[FAIL] '+case in logs['selected.log']
    assert 'HTTP/1.1 503' in checks['assertions'] and 'HTTP/1.1 504' in checks['assertions']
    assert logs['recheck.log'].count('status=504 error=object_commit_unknown') == 3
    assert '[PASS] '+case in logs['recheck.log']
    assert 'X-Should-Retry: false' in checks['assertions'] and 'suppress_automatic_retry' in checks['response']
    assert '2 tests, 0 passed, 2 failed' in logs['header-before.log']
    for log, names, count in (('selected.log', 'selected.txt', 33), ('affected.log', 'affected.txt', 10)):
        expected = set(logs[names].splitlines())
        assert len(expected) == count
        assert expected == set(re.findall(r'^\[PASS\] (\w+)$', logs[log]+(logs['recheck.log'] if count == 33 else ''), re.M))
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in logs['affected.log']
    assert 'client_file_configuration_emits_actual_schema_value' in logs['config2.log']
    assert '1 passed, 0 failed, 0 skipped' in logs['config2.log']
    for suite, n in [('contract', 45), ('job-0', 10), ('job-1', 34), ('job-2', 22), ('job-3', 17)]:
        output = logs[suite+'.log']
        assert f'Ran {n} tests' in output and output.strip().endswith('OK')
    assert not logs['job-7.log'] and not logs['semantics.log']
    audit = checks['inventory']
    assert audit['mutation_checks'] == 41 and not audit['errors'] and audit['inventory_current']


def verify_clients():
    data = read('clients.json.gz')
    assert [lease['status'] for lease in data['leases']] == ['COMMAND_FAILED', 'COMPLETED', 'COMPLETED']
    assert 'ModuleNotFoundError' in data['failure']['transport/python-3.42.1.log']
    assert data['starts'] == 0
    refused = data['refused']
    assert refused['closed'] and refused['records'] == 2 and not refused['parts'] and not refused['listed']['data']
    assert data['recovered'].keys() == refused['checks'].keys() == {
        'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert len({i for r in data['recovered'].values() for i in r['ids']}) == 18
    for tag, result in data['recovered'].items():
        assert result['version'] == refused['checks'][tag]['version'] == tag.split('-', 1)[1]
        assert len(result['events']) == 9 and result['parts'] == [result['ids'][2]] and result['received'] == 9
        paths = ['files', 'uploads', 'uploads/'+result['ids'][1]+'/parts']
        for name, expected, path in zip(('file', 'upload', 'part'), result['ids'], paths, strict=True):
            calls = [r for r in result['events'] if r['key'] == tag+'-'+name]
            assert [r['id'] for r in calls] == [expected]*3
            assert [r['path'] for r in calls] == ['/receipt/v1/'+path]*3
            assert [r['retry'] for r in calls] == ['0', '1', '0']
            assert [r['query'] for r in calls] == ['', '', 'q4t_replay_only=true']
            if name != 'upload':
                assert len({r['media'] for r in calls}) > 1
        calls = refused['checks'][tag]['events']
        assert [r['error'] for r in calls] == ['idempotency_key_conflict']*3 + ['stored_write_outcome_unknown']
        assert all((r['status'], r['retry'], r['should_retry']) == (409, '0', 'false') for r in calls)


def verify_device(build):
    data, lease, host = read('observation.json.gz'), read('lease.json'), read('thor.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['revision'] == 794 and host['registered_state'] == 'STOPPED'
    assert host['test_processes_remaining'] == host['cleanup']['child'] == 0
    assert host['cleanup']['removed'] and host['lease_released'] and host['credentials_removed']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0 and lease['lease_inherited_by_child']
    assert data['events'][0]['event'] == 'lease_acquired' and data['events'][-1]['event'] == 'lease_released'
    nvml = lease['nvml_session']
    assert nvml['worker_reaped'] and nvml['queries'] == nvml['completed_queries'] == len(data['queries']) > 0
    assert all(r['status'] == 'OK' for r in data['queries'])
    result = data['result']
    assert result['engine'] == build['native']['engine'] and result['protocol'] == build['native']['protocol']
    assert result['ingress'] == build['ingress']['binary']
    assert result['registered_engine'] == build['native']['prior'] and result['registered_revision'] == 794
    assert result['starts'] == 1 and result['model_exit'] == 0 and result['status'] == 'PASS'
    assert result['ports_free'] and result['protected_unchanged'] and len(result['protected']) == 13
    assert sum('released=1 outcome=success' in line for line in result['trace']) == 2
    assert any('shutdown complete (0 in-flight remaining)' in line for line in result['trace'])
    quota, = (json.loads(line[line.index('{'):]) for line in result['trace'] if 'server_destroyed' in line)
    assert not quota['poisoned'] and all(quota[k] == 0 for k in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes'))
    b = result['business']
    calls = {r['name']: r for r in b['requests']}
    assert len(calls) == len(b['requests']) == host['tls_requests'] == 41
    assert Counter(r['status'] for r in calls.values()) == {200: 26, 409: 14, 400: 1}
    assert calls['missing-prefix']['status'] == 400
    assert all(v['path'].startswith('/service/v1/') for k, v in calls.items() if k != 'missing-prefix')
    raw = lambda name: base64.b64decode(data['base64'][name+'.wire'], validate=True)
    answer = lambda name: json.loads(raw(name))
    body = lambda name: base64.b64decode(data['base64'][name+'.request'], validate=True)
    assert {k for k, v in calls.items() if not v['body_consumed']} == {'file-create','upload-create','part-create'}
    assert all(v['should_retry'] == 'false' for v in calls.values() if v['status'] == 409)
    for op in ('file', 'upload', 'part'):
        assert not raw(op+'-create') and calls[op+'-create']['status'] == 200
        assert answer(op+'-lookup') == answer(op+'-retry')
        assert calls[op+'-retry']['retry'] == 1 and calls[op+'-lookup']['path'].endswith('?q4t_replay_only=true')
        for suffix in ('-create', '-lookup', '-retry'):
            assert calls[op+suffix]['test_key'] == op
        assert answer(op+'-changed')['error']['code'] == 'idempotency_key_conflict'
        assert calls[op+'-foreign']['tenant'] == 'beta' and calls[op+'-no-key']['test_key'] is None
        for suffix in ('-unknown','-no-key','-foreign'):
            assert answer(op+suffix)['error']['code'] == 'stored_write_outcome_unknown'
    assert raw('original-content') == b'four\x00two\n'
    assert answer('original-list')['data'] == [answer('file-lookup')]
    assert answer('remove')['deleted'] and not answer('empty')['data']
    assert answer('deleted')['error']['code'] == 'stored_result_unavailable'
    assert answer('closed')['error']['code'] == 'upload_not_pending'
    merged = answer('finish')
    assert merged == answer('finish-again') == answer('current') and merged['status'] == 'completed'
    assert merged['id'] == answer('upload-lookup')['id'] == answer('part-lookup')['upload_id']
    assert answer('merged-list')['data'] == [merged['file']] and not answer('other-list')['data']
    line = raw('merged-content')
    assert line in body('part-create') and len(line) == merged['file']['bytes']
    assert json.loads(body('finish')) == dict(part_ids=[answer('part-lookup')['id']],
        md5=hashlib.md5(line, usedforsecurity=False).hexdigest())
    assert json.loads(body('batch'))['input_file_id'] == merged['file']['id']
    assert answer('poll2')['request_counts'] == dict(completed=1,failed=0,total=1)
    batch = answer('output')['response']['body']
    assert json.loads(line)['custom_id'] == answer('output')['custom_id']
    assert json.loads(body('chat')) == json.loads(line)['body'] and calls['chat']['tenant'] == 'beta'
    for r in (batch, answer('chat')):
        assert r['choices'][0]['message']['content'].strip() == '42'
    assert b['answers'] == host['answers'] == dict(chat='42', batch='42')
    obs = {r['label']:r for r in b['observations']}
    first, middle, previous, last = (obs[k] for k in ('baseline','reconciled','completed','complete'))
    assert first['generated'] == middle['generated'] and first['charged'] == middle['charged']
    assert previous['charged'] == last['charged']
    assert last['charged']-first['charged'] == batch['usage']['total_tokens'] == 88
    assert last['online']-first['online'] == answer('chat')['usage']['total_tokens'] == 88
    assert all(r['ready'] == 200 and r['events'] == first['events'] for r in b['observations'])
    assert last['objects']['state'] == 'ready' and last['optional'] == first['optional']
    assert not any(last[k] for k in ('reserved','body','active')) and not last['batches']['owned']


if __name__ == '__main__':
    verify_device(verify_build())
    verify_clients()
    verify_regression()
    print('Files, Uploads and Parts: 34 native tests, 128 contracts, six SDKs, 41 device requests')
