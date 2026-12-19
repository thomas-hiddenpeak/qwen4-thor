"""Verify the Thor program spreadsheet repro and fix at the reviewed commit."""
from hashlib import sha256
from pathlib import Path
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


def verify(review):
    stage = HERE/'review' if review else HERE
    revisions = read(HERE/'review'/'native.json')['changed']
    def local(key):
        if not review and key in revisions:
            return revisions[key][0]
        return digest((ROOT/key).read_bytes())
    host = read(stage / 'host.json.gz')
    device = read(stage / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failures = {'responses_program_api_background_sheet_admission'}
    expected = re.findall(r'"(responses_\w+)"', (stage / 'entry.cpp').read_text())
    intro = stage/('first-entry.cpp' if review else 'entry.cpp')
    initial = re.findall(r'"(responses_\w+)"',intro.read_text())
    assert len(set(initial)) == len(initial) == 16 and failures.issubset(initial)
    added = {'responses_program_api_background_sheet_transfer'} if review else set()
    assert set(expected) == set(initial)|added and len(expected) == 16+int(review)
    first_log = host['first']
    assert '16 tests, 15 passed, 1 failed, 0 skipped' in first_log
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', first_log, re.M)) == sorted(failures)
    if review:
        assert 'usage(failed.value)' in first_log and 'CHECK failed' in first_log
    else:
        assert first_log.count('400 invalid_program_state input[3]: Program replay requires verified sheet summaries') == 1
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(initial)-failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    total = 16+int(review)
    assert f'{total} tests, {total} passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE if review else HERE.parent/'serve-program-sheets-20261220'/'review'
    first, final = [read(p / 'native.json') for p in (previous, stage)]
    assert (first['engine'], first['server'], first['protocol']) == (
        final['prior'], final['prior_server'], final['prior_protocol'])
    manifests = []
    for folder, pin in [(previous, first), (stage, final)]:
        raw = gzip.decompress((folder / 'sources.json.gz').read_bytes())
        assert digest(raw) == pin['source_manifest']
        manifests.append(json.loads(raw))
        assert len(manifests[-1]) == pin['sources'] == 1157
    before, after = manifests
    assert before.keys() == after.keys()
    assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == final['changed']
    assert len(final['objects']) == 368
    changed = {
        'include/q4t/server/client_policy.h',
        'src/server/chat_model_step.cpp',
        'src/server/chat_model_step.h',
        'src/server/chat_responses.cpp',
        'src/server/client_policy.cpp',
        'src/server/model_preparation.cpp',
        'src/server/responses_api.cpp',
        'src/server/responses_state.cpp'} if review else {
        'include/q4t/server/client_policy.h',
        'include/q4t/server/file_expansion.h',
        'include/q4t/server/responses_api.h',
        'include/q4t/server/responses_execution.h',
        'include/q4t/server/responses_state.h',
        'src/server/chat_generation.cpp',
        'src/server/chat_responses.cpp',
        'src/server/client_policy.cpp',
        'src/server/file_expansion.cpp',
        'src/server/responses_api.cpp',
        'src/server/responses_execution.cpp',
        'src/server/responses_execution_files.cpp',
        'src/server/responses_state.cpp'}
    assert set(final['changed']) == changed
    for key in final['changed']:
        assert local(key) == after[key]
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    first_test = host['first_test'].encode()
    for label, pin in [('first', first), ('units', final)]:
        link = read(stage / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        for key, value in link['inputs'].items():
            if label == 'first':
                raw = first_test if key == test else intro.read_bytes()
            elif not review and key == test:
                raw = gzip.decompress((HERE/'review'/'baseline.cpp.gz').read_bytes())
            else:
                raw = ((ROOT if '/' in key else stage) / key).read_bytes()
            assert digest(raw) == value
    rate_link = read(stage / 'rates-link.json')
    assert (rate_link['manifest'], rate_link['engine']) == (final['source_manifest'], final['engine'])
    assert rate_link['linked'] == link['linked']
    rate_test = 'tests/server_client_policy_test.cpp'
    assert rate_link['inputs'] == {
        k: digest((p/k).read_bytes()) for k,p in [(rate_test, ROOT), ('rates.cpp', stage)]}
    names = re.findall(r'"(\w+)"', (stage/'rates.cpp').read_text())
    output = (stage/'rates.log').read_text()
    assert len(set(names)) == len(names) == 25
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', output, re.M)) == sorted(names)
    assert '25 tests, 25 passed, 0 failed, 0 skipped' in output
    compile((stage/'rates.py').read_bytes(), 'rates.py', 'exec')
    print('PASS 25 quota and model preparation regressions')
    print('PASS', total,'Thor cases including paid queue restart, cancellation, timeout and client limits')
    ingress = read(stage/'ingress.json')
    for key in ('business.py',):
        compile((stage/key).read_bytes(), key, 'exec')
    assert len(ingress['objects']) == 22
    for row in ingress['objects'].values():
        for key, value in row['inputs'].items():
            assert local(key) == value
    check_http(final, ingress, stage, review)


def check_http(native, ingress, stage, review):
    batches = read(stage/'https.json.gz')
    assert len(batches) == 1
    requests = {}
    responses = {}
    calls = {}
    api = '/v1/responses'
    for batch in batches:
        lease = read(stage / 'lease.json')
        status = 'COMPLETED'
        assert lease['status'] == status and lease['child_returncode'] == 0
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
        assert r['status'] == business['status'] == 'PASS'
        assert r['business'] == business
        assert (r['engine'], r['protocol'], r['ingress']) == (
            native['engine'], native['protocol'], ingress['binary'])
        assert r['registered_revision'] == 794 and r['runtime'] == dict(mtp_enabled=False,media_enabled=True)
        assert r['starts'] == 1 and r['pid'] == business['model_pid'] and r['model_exit'] == 0
        assert r['ports_free'] and r['protected_unchanged'] and len(r['protected']) == 13
        previous = read(HERE.parent/'serve-program-sheets-20261220'/'https.json.gz')[0]
        assert r['protected'] == previous['result']['protected']
        ledger = batch['shutdown']
        assert ledger['enabled'] and not any(ledger[k] for k in (
            'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
            'backend_failures', 'contract_failures'))
        assert len(business['requests']) == len(batch['messages']) <= 14
        for rec in business['requests']:
            key = rec['name']
            assert key not in calls and rec['owner'] == ('beta' if key=='other' else 'alpha')
            calls[key] = rec
            source, reply = batch['messages'][key]
            for raw, field in ((source, 'request'), (reply, 'reply')):
                if '"redacted_sha256":' in raw:
                    assert re.fullmatch('[0-9a-f]{64}', rec[field])
                else:
                    assert digest(raw.encode()) == rec[field]
            if source:
                requests[key] = json.loads(source)
                url = '/v1/requests/cancel' if key in ('cancel','stale') else api
                assert rec['method']=='POST' and rec['path'] == url
            else:
                assert rec['method']=='GET'
            responses[key] = json.loads(reply)
            expected = {'other':404, 'changed':400, 'limited':429, 'full':503, 'cancel':202,
                        'waiting':499, 'short':408, 'stale':404}.get(key, 200)
            assert rec['actual'] == rec['expected'] == expected
            if 'usage' in rec:
                assert responses[key]['usage'] == rec['usage']

    if review:
        return after_review(business, calls, requests, responses, previous)
    from base64 import b64decode
    assert list(calls) == ['reopen', 'submit', 'poll0', 'poll1', 'other',
                           'changed', 'limited', 'preserved', 'read']
    assert set(requests) == {'submit', 'changed', 'limited'}
    original = {k: json.loads(v[1]) for k, v in previous['messages'].items()}
    submitted = requests['submit']
    assert submitted == requests['limited'] == {
        **json.loads(previous['messages']['replay'][0]), 'store': True, 'background': True}
    assert responses['reopen'] == responses['preserved']
    assert responses['reopen']['output'] == original['second']['output']
    assert calls['reopen']['path'] == calls['preserved']['path'] == api+'/'+original['second']['id']
    for name, state in zip(('submit', 'poll0', 'poll1'), ('queued', 'in_progress', 'completed')):
        item = responses[name]
        assert item['status'] == state and item['background']
        assert item['id'] == responses['read']['id']
        assert 'accepted_sheet_usage' not in json.dumps(item)
    answer = responses['read']
    assert answer == responses['poll1'] and answer['id'] != original['second']['id']
    assert all(calls[k]['path'] == api+'/'+answer['id'] for k in ('poll0','poll1','other','read'))
    assert 'error' in responses['other'] and 'output' not in responses['other']
    result = lambda row: next(x['result'] for x in row['output'] if x['type']=='program_output')
    assert result(answer) == result(original['stored']) == result(original['replay'])
    text, = [x['text'] for i in answer['output'] if i['type']=='message'
             for x in i['content'] if x['type']=='output_text']
    receipt = read(HERE.parent/'serve-combined-delivery-20261217'/'issued.json')
    rows = [['metric','methods'], ['required',str(receipt['required_methods'])],
            ['declared',str(receipt['declared_methods'])], ['exact',str(receipt['exact_success_declarations'])]]
    assert json.loads(text) == {'declared':219} == business['answers']['background']
    assert rows[2][1] == '219'
    def data(item):
        return item['input'][5]['output'][0]['file_data']
    expected = ''.join(','.join(row)+'\n' for row in rows).encode()
    assert b64decode(data(submitted),validate=True) == expected
    changed = requests['changed']
    assert b64decode(data(changed),validate=True) == expected.replace(b'219', b'220')
    changed['input'][5]['output'][0]['file_data'] = data(submitted)
    assert changed == submitted
    assert submitted['input'][6]['call_id'] == next(
        i['call_id'] for i in original['second']['output'] if i['type']=='function_call')
    error = responses['changed']['error']
    assert (error['code'],error['param']) == ('invalid_program_state','input[6]')
    assert responses['limited']['error']['code'] == 'client_rpm_exhausted'
    assert not any(calls['limited']['preparation'].values())
    usage = answer['usage']
    for key, tag, normal, rejected in [('input_tokens','Input-Tokens',441,445),
                                       ('output_tokens','Output-Tokens',117,170)]:
        assert usage[key] == original['replay']['usage'][key]
        assert usage[key]-original['stored']['usage'][key] == normal
        assert calls['submit']['preparation'][tag] == normal
        assert calls['changed']['preparation'][tag] == rejected
    assert calls['submit']['preparation']['Model-Steps'] == calls['changed']['preparation']['Model-Steps'] == 1
    assert usage['total_tokens'] == usage['input_tokens']+usage['output_tokens'] == 1414
    for key, count, tokens in [('start',0,0),('success',1,1414),('finish',2,1414+445+170)]:
        assert business['counts'][key] == dict(requests=count,admitted_total=count,
                                              reserved_tokens=0,tokens=tokens,settled_tokens_total=tokens)
    print('PASS 1 lease, 9 TLS requests, answer 219, 1 admission / 1414 tokens, 400, 404, 429 and cleanup')


def after_review(business, calls, requests, responses, previous):
    prior = {k: json.loads(v[1]) for k, v in previous['messages'].items()}
    assert set(requests) == {'full','waiting','cancel','stale','short','submit'}
    submitted = {**json.loads(previous['messages']['replay'][0]),
                 'store': True, 'background': True}
    assert submitted == requests['full'] == requests['submit']
    assert requests['short'] == {**submitted, 'request_timeout_ms': 650}
    assert requests['waiting'] == {**submitted, **requests['cancel']}
    assert requests['cancel'] == requests['stale']
    assert re.fullmatch('[0-9a-f]{64}',requests['cancel']['cancel_token']['redacted_sha256'])
    assert responses['cancel'] == {'cancel_requested': True}
    for name, code in {'full':'capacity_exhausted','stale':'request_not_found',
                       'waiting':'request_cancelled','short':'request_deadline_exceeded'}.items():
        assert responses[name]['error']['code'] == code and 'id' not in responses[name]
        assert not any(calls[name]['preparation'].values())
    assert calls['submit']['preparation'] == {'Model-Steps':1, 'Input-Tokens':441,'Output-Tokens':117}
    polls = [k for k in calls if k.startswith('poll')]
    assert 1 <= len(polls) <= 5 and len(calls) == 7 + len(polls)
    queued = responses['submit']
    assert queued['status']=='queued'
    target = '/v1/responses/'+queued['id']
    assert all(calls[k]['path']==target and responses[k]['id']==queued['id'] for k in polls)
    answer = responses[polls[-1]]
    assert answer['status']=='completed' and answer['usage']['total_tokens']==1414
    text, = [x['text'] for i in answer['output'] if i['type']=='message'
             for x in i['content'] if x['type']=='output_text']
    assert json.loads(text) == {'declared':219} == business['answers']['background']
    assert responses['preserved']['output'] == prior['second']['output']
    assert calls['preserved']['path']=='/v1/responses/'+prior['second']['id']
    for k, rpm, tokens, reserved, rejected in [('start',0,0,0,0),('active',1,0,8633,0),
            ('cancelled',1,0,0,1),('expired',2,0,0,1),('finish',3,1414,0,1)]:
        values = business['counts'][k]
        assert values == dict(requests=rpm,admitted_total=rpm,tokens=tokens,
                              settled_tokens_total=tokens,reserved_tokens=reserved,
                              q4t_text_admission_rejected_total=rejected,
                              q4t_active_chats=int(k=='active'))
    print('PASS post-review lease, saturation, cancellation, short deadline and answer 219')


if __name__ == '__main__':
    verify(False)
    verify(True)
