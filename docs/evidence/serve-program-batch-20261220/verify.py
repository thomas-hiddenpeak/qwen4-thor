"""Verify the Thor program Batch spreadsheet repro and fix at the reviewed commit."""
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


def verify(review=False):
    stage = HERE/'review' if review else HERE
    def local(key):
        diff = read(HERE/'review'/'native.json')['changed']
        if not review and key in diff:
            return diff[key][0]
        return digest((ROOT/key).read_bytes())
    host = read(stage / 'host.json.gz')
    device = read(stage / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failures = {'responses_program_api_batch_sheet_prompt_origin' if review else
                'responses_program_api_sheet_stateless_continuation'}
    expected = re.findall(r'"(responses_\w+)"', (stage / 'entry.cpp').read_text())
    intro = stage/'first-entry.cpp'
    initial = re.findall(r'"(responses_\w+)"',intro.read_text())
    assert len(set(initial)) == len(initial) == (19 if review else 17) and failures.issubset(initial)
    added = set() if review else {'responses_program_api_batch_program_sheet_recovery'}
    assert set(expected) == set(initial)|added and len(expected) == 18+int(review)
    first_log = host['first']
    assert f'{len(initial)} tests, {len(initial)-1} passed, 1 failed, 0 skipped' in first_log
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', first_log, re.M)) == sorted(failures)
    if review:
        assert '400 invalid_program_state input: Program child identity was changed' in first_log
    else:
        assert '409 response_prepared_policy_changed' in host['interim']
        assert host['interim_pin']['engine'] != read(stage / 'native.json')['engine']
        assert first_log.count('400 invalid_program_state input[3]: Program replay requires verified sheet summaries') == 1
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(initial)-failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    total = len(expected)
    assert f'{total} tests, {total} passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE if review else HERE.parent/'serve-program-background-20261220'/'review'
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
    assert len(final['objects']) == (121 if review else 368)
    changed = {
        'include/q4t/server/chat_server.h',
        'include/q4t/server/client_policy.h',
        'include/q4t/server/responses_execution.h',
        'src/server/batch_budget.cpp',
        'src/server/batch_preparation.cpp',
        'src/server/chat_generation.cpp',
        'src/server/chat_responses.cpp',
        'src/server/client_policy.cpp',
        'src/server/responses_execution.cpp',
        'src/server/responses_execution_files.cpp',
        'src/server/responses_execution_inputs.cpp',
        'src/server/responses_state.cpp'}
    if review:
        changed = {'include/q4t/server/responses_execution.h','src/server/batch_jobs.cpp',
                   'src/server/responses_execution.cpp','src/server/responses_execution_inputs.cpp'}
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
    extra = {
        'tests/server_client_policy_test.cpp', 'tests/server_batch_preparation_test.cpp',
        'tests/server_responses_jobs_test.cpp', 'src/server/object_store.cpp',
        'src/server/object_worker.cpp', 'src/server/file_document_worker.cpp',
        'src/server/grammar_process.cpp', 'src/server/responses_jobs.cpp', 'rates.cpp'}
    if review:
        extra.add('tests/server_batch_jobs_test.cpp')
    assert rate_link['inputs'] == {
        k: digest(((ROOT if '/' in k else stage) / k).read_bytes()) for k in extra}
    names = re.findall(r'"(\w+)"', (stage/'rates.cpp').read_text())
    output = (stage/'rates.log').read_text()
    assert len(set(names)) == len(names) == (50 if review else 42)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', output, re.M)) == sorted(names)
    assert f'{len(names)} tests, {len(names)} passed, 0 failed, 0 skipped' in output
    if review:
        prior = host['paid_link']
        assert (prior['manifest'], prior['engine']) == (first['source_manifest'], first['engine'])
        assert prior['inputs']==rate_link['inputs']
        assert '50 tests, 49 passed, 1 failed, 0 skipped' in host['paid']
        name = 'batch_background_paid_error_survives_original_row_read_timeout'
        assert re.findall(r'^\[FAIL\] (\w+)$',host['paid'],re.M)==[name]
        assert set(re.findall(r'^\[PASS\] (\w+)$',host['paid'],re.M))==set(names)-{name}
    compile((stage/'rates.py').read_bytes(), 'rates.py', 'exec')
    print('PASS',len(names),'quota, Batch and model preparation regressions')
    print('PASS', total,'Thor cases including Batch freeze, reopen, transfer and cancellation')
    ingress = read(stage/'ingress.json')
    for key in ('business.py',):
        compile((stage/key).read_bytes(), key, 'exec')
    assert len(ingress['objects']) == 22
    for row in ingress['objects'].values():
        for key, value in row['inputs'].items():
            assert local(key) == value
    check_http(final, ingress, stage, review)


def check_http(native, ingress, stage, review):
    if not review:
        failed = read(stage/'poll-limit.json.gz')
        initial, result = failed['lease'], failed['result']
        assert initial['status']=='COMMAND_FAILED' and initial['child_returncode']==1
        assert result['model_exit']==0 and result['starts']==1 and result['ports_free']
        assert result['protected_unchanged'] and result['status']=='INCOMPLETE'
        assert result['engine']==native['engine'] and result['ingress']==ingress['binary']
        assert not any(failed['server_destroyed'][key] for key in
                       ('charged_bytes','unknown_bytes','live_bytes','pending_bytes','entries'))
        assert failed['events'][-1]['event']=='lease_released'
        assert all(q['status']=='OK' for q in failed['queries'])
        observed = failed['business']
        assert len(observed['requests'])==18 and observed['status']=='INCOMPLETE'
        assert failed['last']['status']=='in_progress'
        assert failed['last']['request_counts']==dict(total=5,completed=2,failed=2)
        assert observed['counts']['finish']['batch_settled_tokens_total']==4058
        assert failed['driver'].replace('time.sleep(4)','time.sleep(7)')==(stage/'business.py').read_text()
        print('Retained original 60-second polling failure at 4/5 rows, model exited and lease released')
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
        assert len(business['requests']) == len(batch['messages']) <= (15 if review else 28)
        for rec in business['requests']:
            key = rec['name']
            assert key not in calls and rec['owner'] == ('beta' if key.startswith('cross-') else 'alpha')
            calls[key] = rec
            source, reply = batch['messages'][key]
            for raw, field in ((source, 'request'), (reply, 'reply')):
                if '"redacted_sha256":' in raw or key in ('input', 'errors', 'output'):
                    assert re.fullmatch('[0-9a-f]{64}', rec[field])
                else:
                    assert digest(raw.encode()) == rec[field]
            if source:
                requests[key] = json.loads(source)
            responses[key] = json.loads(reply)
            assert rec['actual'] == rec['expected'] == (404 if key in (
                'cross-batch', 'cross-response', 'unstored') else 200)
            assert rec['method'] == ('POST' if key in ('input','batch','template') else 'GET')
        assert set(requests) == ({'template','input','batch'} if review else {'input','batch'})
        assert all(row['method']=='POST' and row['url']==api for row in requests['input'])
        bodies = {row['custom_id']:row['body'] for row in requests['input']}
        expected = {'stored'} if review else {'foreground','background','stored'}
        rejected = {'wrong-bg'} if review else {'wrong','wrong-bg'}
        assert set(bodies) == expected | rejected and len(requests['input']) == len(bodies)
        foreground = json.loads(previous['messages']['replay'][0])
        assert bodies['stored'] == json.loads(previous['messages']['stored'][0])
        if review:
            assert calls['template']['path']=='/v1/prompts'
            assert requests['template']=={'definition':{
                'request':{'instructions':'Use the program results.'},'variables':{}}}
        else:
            assert bodies['foreground'] == foreground
            assert bodies['background'] == dict(foreground,background=True,store=True)
        import base64
        import copy
        wrong = copy.deepcopy(foreground)
        child = next(x for x in wrong['input'] if x.get('type')=='function_call_output')['output'][0]
        original = base64.b64decode(child['file_data'],validate=True)
        assert original.count(b'219')==1
        child['file_data'] = base64.b64encode(original.replace(b'219',b'220')).decode()
        if review:
            assert bodies['wrong-bg']==dict(wrong,background=True,store=True,prompt={'id':responses['template']['id']})
        else:
            assert wrong == bodies['wrong']
            assert bodies['wrong-bg']==dict(wrong,background=True,store=True)
        assert responses['input']['purpose']=='batch' and calls['input']['path']=='/v1/files'
        assert requests['batch']==dict(input_file_id=responses['input']['id'],endpoint=api,completion_window='24h')
        polls = [key for key in responses if key.startswith('poll')]
        assert calls['batch']['path']=='/v1/batches'
        target = '/v1/batches/'+responses['batch']['id']
        assert calls['cross-batch']['path']==target
        assert polls==['poll'+str(i) for i in range(len(polls))] and 1 <= len(polls) <= (8 if review else 15)
        for k in polls:
            assert calls[k]['path']==target and responses[k]['id']==responses['batch']['id']
        done = responses[polls[-1]]
        assert done['status']=='completed' and done['request_counts']==dict(total=len(bodies),completed=len(expected),failed=len(rejected))
        rows = {}
        for label, field in [('output','output_file_id'),('errors','error_file_id')]:
            assert calls[label]['path']=='/v1/files/'+done[field]+'/content'
            for row in responses[label]:
                name = row['custom_id']
                assert name not in rows
                rows[name] = row['response']
        assert rows.keys()==bodies.keys()
        for name in rejected:
            assert rows[name]['status_code']==400
            error = rows[name]['body']['error']
            assert error['code']=='invalid_program_state' and error['param']=='input[6]'
        def only(body, kind):
            item, = [x for x in body['output'] if x['type']==kind]
            return item
        for name in expected:
            assert rows[name]['status_code']==200
            body = rows[name]['body']
            assert body['status']=='completed'
            reference = json.loads(previous['messages']['stored'][1])
            assert only(body,'program_output')['result']==only(reference,'program_output')['result']
            text, = [p['text'] for p in only(body,'message')['content'] if p['type']=='output_text']
            assert json.loads(text)==business['answers'][name]==dict(declared=219)
            assert body['usage']['total_tokens']==(856 if name=='stored' else 1414)
        if not review:
            bg = rows['background']['body']
            assert calls['read']['path']==api+'/'+bg['id']==calls['cross-response']['path']
            assert bg['output']==responses['read']['output'] and bg['usage']==responses['read']['usage']
            assert calls['unstored']['path']==api+'/'+rows['foreground']['body']['id']
        original = json.loads(previous['messages']['second'][1])
        assert calls['preserved']['path']==api+'/'+original['id']
        assert responses['preserved']['output']==original['output']
        rates = business['counts']['finish']
        assert not any(business['counts']['start'].values())
        assert all(not v for k,v in rates.items() if not k.startswith('batch_'))
        assert rates['batch_admitted_total']==len(bodies) and rates['batch_reserved_tokens']==0
        assert rates['batch_settled_tokens_total']==done['usage']['total_tokens']==(1471 if review else 4914)
        print('PASS one strict lease,',len(calls),'HTTPS requests,',len(expected),'correct answers,',
              len(rejected),'rejected,',done['usage']['total_tokens'],'tokens')


if __name__=='__main__':
    verify()
    verify(True)
