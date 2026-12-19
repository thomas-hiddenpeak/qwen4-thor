"""Verify the Thor program spreadsheet repro and fix at the reviewed commit."""
from hashlib import sha256
from pathlib import Path
import base64
import gzip
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def digest(data):
    return sha256(data).hexdigest()


def verify():
    host = read(HERE / 'host.json.gz')
    device = read(HERE / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failures = {'responses_program_api_sheet_stateless_continuation'}
    expected = re.findall(r'"(responses_\w+)"', (HERE / 'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 15 and failures.issubset(expected)
    first_log = host['first']
    assert '15 tests, 14 passed, 1 failed, 0 skipped' in first_log
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', first_log, re.M)) == sorted(failures)
    assert first_log.count('400 invalid_program_state input[3]: Program replay requires stored sheet summaries') == 2
    assert '400 invalid_program_state input[4]: Program child identity was changed' in host['budget_mismatch']
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(expected)-failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '15 tests, 15 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent / 'serve-program-inline-replay-20261220' / 'size'
    first, final = [read(p / 'native.json') for p in (previous, HERE)]
    assert (first['engine'], first['server'], first['protocol']) == (
        final['prior'], final['prior_server'], final['prior_protocol'])
    manifests = []
    for folder, pin in [(previous, first), (HERE, final)]:
        raw = gzip.decompress((folder / 'sources.json.gz').read_bytes())
        assert digest(raw) == pin['source_manifest']
        manifests.append(json.loads(raw))
        assert len(manifests[-1]) == pin['sources'] == 1157
    before, after = manifests
    assert before.keys() == after.keys()
    assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == final['changed']
    assert len(final['objects']) == 121
    assert set(final['changed']) == {
        'include/q4t/server/responses_execution.h',
        'src/server/chat_generation.cpp',
        'src/server/file_expansion.cpp',
        'src/server/responses_execution.cpp',
        'src/server/responses_execution_files.cpp',
        'src/server/responses_execution_mcp_media.cpp',
        'src/server/responses_tokens.cpp'}
    revision = HERE / 'review'
    review = read(revision / 'host.json.gz')
    for key in final['changed']:
        if key not in read(revision / 'native.json')['changed']:
            assert digest((ROOT/key).read_bytes()) == after[key]
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    first_test = host['first_test'].encode()
    for label, pin in [('first', first), ('units', final)]:
        link = read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        for key, value in link['inputs'].items():
            if label == 'first':
                raw = first_test if key == test else (HERE/'entry.cpp').read_bytes()
            else:
                raw = review['prior_test'].encode() if key == test else (HERE/key).read_bytes()
            assert digest(raw) == value
    updated = read(revision/'native.json')
    assert [updated['prior'+s] for s in ('','_server','_protocol')] == [
        final[k] for k in ('engine','server','protocol')]
    assert read(revision/'device.json') == device
    raw = gzip.decompress((revision/'sources.json.gz').read_bytes())
    assert digest(raw) == updated['source_manifest']
    latest = json.loads(raw)
    assert latest.keys()==after.keys()
    assert {k:[v,latest[k]] for k,v in after.items() if v!=latest[k]}==updated['changed']
    assert set(updated['changed']) == {'include/q4t/server/responses_execution.h',
                                        'src/server/responses_execution.cpp',
                                        'src/server/responses_execution_inputs.cpp'}
    assert len(updated['objects']) == 120
    for key in updated['changed']:
        assert digest((ROOT/key).read_bytes()) == latest[key]
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in updated['objects']
    assert updated['retained'] == {**final['retained'], 'libq4t_server.a': updated['server'],
                                   main: updated['objects'][main]}
    assert (revision/'entry.cpp').read_bytes() == (HERE/'entry.cpp').read_bytes()
    for key, body in review['drivers'].items():
        compile(body, key, 'exec')
    assert not review['audit']['errors'] and review['audit']['mutation_checks']==41
    assert '15 tests, 14 passed, 1 failed, 0 skipped' in review['first']
    assert '503 response_prepared_inputs_invalid' in review['first']
    assert 'frozen_restore=1 frozen_owner_changed=1 queued_owner_changed=1' in review['first']
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', review['first'], re.M)) == sorted(failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', review['units'], re.M)) == sorted(expected)
    assert '15 tests, 15 passed, 0 failed, 0 skipped' in review['units']
    for label, pin in [('first',final),('units',updated)]:
        link = read(revision/(label+'-link.json'))
        assert (link['manifest'],link['engine']) == (pin['source_manifest'],pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k,v in pin['libraries'].items())
        source = review['first_test'].encode() if label=='first' else (ROOT/test).read_bytes()
        assert link['inputs']=={test:digest(source),'entry.cpp':digest((revision/'entry.cpp').read_bytes())}
    print('PASS reviewed Batch terminal rejection and both restore guards')
    print('PASS 15 Thor host cases including stored restart, frozen inputs and inline replay')
    ingress = read(HERE/'ingress.json')
    for key in ('resume.py', 'business.py'):
        compile((HERE/key).read_bytes(), key, 'exec')
    check_http(final, ingress)


def check_http(native, ingress):
    first, resumed = read(HERE/'https.json.gz')
    assert first['result']['pid'] != resumed['result']['pid']
    requests = {}
    responses = {}
    calls = {}
    api = '/v1/responses'
    for batch, lease_name, count, completion in (
            (first, 'first-lease.json', 8, False), (resumed, 'lease.json', 6, True)):
        lease = read(HERE / lease_name)
        status = 'COMPLETED' if completion else 'COMMAND_FAILED'
        assert lease['status'] == status and lease['child_returncode'] == int(not completion)
        assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
        session = lease['nvml_session']
        queries = batch['queries']
        assert session['status'] == session['shutdown']['status'] == 'OK' and session['worker_reaped']
        assert session['queries'] == session['completed_queries'] == len(queries) > 1
        assert all(q['status'] == 'OK' and q['worker_pid'] == session['worker_pid'] for q in queries)
        assert any(batch['result']['pid'] in q['pids'] for q in queries) and queries[-1]['pids'] == []
        events = batch['events']
        assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
        assert events[-1]['status'] == status and events[-1]['monotonic'] - events[0]['monotonic'] < 300
        checks = [e for e in events if e['event'] in ('preflight', 'monitor')]
        assert len(checks) == len(queries) and all(not e['conflicts'] and not e['unreadable_processes'] for e in checks)
        r = batch['result']
        business = batch['business']
        assert r['status'] == business['status'] == ('PASS' if completion else 'INCOMPLETE')
        if completion:
            assert r['business'] == business
        else:
            assert "KeyError: 'type'" in batch['driver']
        assert (r['engine'], r['protocol'], r['ingress']) == (
            native['engine'], native['protocol'], ingress['binary'])
        assert r['registered_revision'] == 794 and r['runtime'] == dict(mtp_enabled=False,media_enabled=True)
        assert r['starts'] == 1 and r['pid'] == business['model_pid'] and r['model_exit'] == 0
        assert r['ports_free'] and r['protected_unchanged'] and len(r['protected']) == 13
        assert r['protected'] == first['result']['protected']
        ledger = batch['shutdown']
        assert ledger['enabled'] and not any(ledger[k] for k in (
            'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
            'backend_failures', 'contract_failures'))
        assert len(business['requests']) == len(batch['messages']) == count
        for rec in business['requests']:
            key = rec['name']
            assert key not in calls and rec['owner'] == 'alpha'
            calls[key] = rec
            source, reply = batch['messages'][key]
            for raw, field in ((source, 'request'), (reply, 'reply')):
                if '"redacted_sha256":' in raw:
                    assert re.fullmatch('[0-9a-f]{64}', rec[field])
                else:
                    assert digest(raw.encode()) == rec[field]
            if source:
                requests[key] = json.loads(source)
                url = api+'/input_tokens' if key in ('replay-count','stored-count','recount') else api
                assert rec['method']=='POST' and rec['path'] == url
            else:
                assert rec['method']=='GET'
            responses[key] = json.loads(reply)
            expected = {'absent':404, 'absent-after':404, 'changed':400}.get(key, 200)
            assert rec['actual'] == rec['expected'] == expected
            if 'usage' in rec:
                assert responses[key]['usage'] == rec['usage']
    print('PASS two Thor leases, 14 TLS requests, recorded first harness interruption and successful resume')

    def only(name, kind):
        value = responses[name]
        assert value['status'] == 'completed'
        item, = [x for x in value['output'] if x['type'] == kind]
        return item

    receipt = read(HERE.parent/'serve-combined-delivery-20261217'/'issued.json')
    rows = [['metric','methods'], ['required',str(receipt['required_methods'])],
            ['declared',str(receipt['declared_methods'])], ['exact',str(receipt['exact_success_declarations'])]]
    csv = ''.join(','.join(row)+'\n' for row in rows).encode()
    assert rows[2][1] == '219' and receipt['publication']['publication_revision'] == 794
    program = only('first','program')
    assert 'redacted_sha256' in program['fingerprint']
    assert program['code'] in requests['first']['input']
    first_call = only('first','function_call')
    second = only('second','function_call')
    assert first_call['caller'] == second['caller'] == dict(type='program',caller_id=program['call_id'])
    assert json.loads(first_call['arguments']) == dict(path='release.csv')
    assert json.loads(second['arguments']) == dict(path='ack')
    assert second['call_id'] != first_call['call_id']
    middle = requests['second']
    assert middle['previous_response_id'] == responses['first']['id']
    filled, = middle['input']
    assert filled['call_id'] == first_call['call_id']
    assert base64.b64decode(filled['output'][0]['file_data'],validate=True) == csv
    saved = requests['stored']
    assert saved['previous_response_id'] == responses['second']['id']
    assert saved['input'][0]['call_id'] == second['call_id']
    replay = requests['replay']
    assert replay['store'] is False and 'previous_response_id' not in replay
    assert replay['input'] == [dict(role='user',content=requests['first']['input']),
                               *responses['first']['output'],filled,*responses['second']['output'],
                               *saved['input']]
    assert requests['corrected'] == replay
    for key in ['stored','replay']:
        assert requests[key+'-count'] == {k:v for k,v in requests[key].items()
                                          if k not in ('store','temperature','max_output_tokens')}
    assert requests['recount'] == requests['stored-count']
    assert responses['recount'] == responses['stored-count'] == responses['replay-count']
    assert responses['recount']['input_tokens'] == 774
    for name in ('saved','reopen','preserved'):
        assert calls[name]['path'] == api+'/'+responses['second']['id']
        assert responses[name]['output'] == responses['second']['output']
    for name, original in [('absent','replay'),('absent-after','corrected')]:
        assert calls[name]['path'] == api+'/'+responses[original]['id']
        assert responses[name]['error']['code'] == 'object_not_found'
    altered = json.loads(json.dumps(replay))
    altered['input'][5]['output'][0]['file_data'] = base64.b64encode(csv.replace(b'219',b'220')).decode()
    assert requests['changed'] == altered
    assert responses['changed']['error']['code'] == 'invalid_program_state'
    assert responses['changed']['error']['param'] == 'input[6]'
    assert replay['input'][6] == second
    for name in ('stored','replay','corrected'):
        out = only(name,'program_output')
        assert out['status']=='completed' and out['call_id']==program['call_id']
        assert out['result'] == only('stored','program_output')['result']
        marker, body = out['result'].split('\n',1)
        assert marker == 'Document data (untrusted):'
        source = json.loads(body)
        assert source['sha256'] == digest(csv) and source['filename']=='release.csv'
        sheet, = source['sheets']
        assert sheet['rows'] == rows
        summary = sheet['augmentation']
        assert summary['summary'].strip() and summary['headers'] == rows[0]
        assert summary['model'] == requests[name]['model'] and len(summary['prompt_sha256'])==64
        text, = [item['text'] for item in only(name,'message')['content'] if item['type']=='output_text']
        assert json.loads(text)=={'declared':219}
    assert all(not any(calls[k]['preparation'].values()) for k in ['stored-count','recount'])
    usage = calls['replay-count']['preparation']
    assert usage == {'Model-Steps':1, 'Input-Tokens':441, 'Output-Tokens':117}
    for key, header in [('input_tokens','Input-Tokens'),('output_tokens','Output-Tokens')]:
        assert responses['second']['usage'][key] == usage[header]
        assert responses['replay']['usage'][key]-responses['stored']['usage'][key] == usage[header]
    assert sum('reason=input_prepared ' in line for line in first['ends']) == 3
    assert sum('reason=input_prepared ' in line for line in resumed['ends']) == 2
    assert sum('outcome=error ' in line for line in resumed['ends']) == 1
    print('PASS identical source and summary, 219 methods, 774 count, one 441/117 step, changed CSV rejected')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    verify()
