"""Verify the Thor Batch pinned files and delayed proof at the reviewed commit."""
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


def verify():
    stage = HERE
    originals = read(stage/'review/originals.json.gz')
    def local(key):
        if key in originals:
            return digest(originals[key].encode())
        return digest((ROOT/key).read_bytes())
    host = read(stage / 'host.json.gz')
    device = read(stage / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failures = {'responses_program_api_batch_file_after_proof'}
    expected = re.findall(r'"(responses_\w+)"', (stage / 'entry.cpp').read_text())
    intro = stage/'first-entry.cpp'
    initial = re.findall(r'"(responses_\w+)"',intro.read_text())
    assert len(set(initial)) == len(initial) == 20 and failures.issubset(initial)
    assert expected == initial
    first_log = host['first']
    assert '20 tests, 19 passed, 1 failed, 0 skipped' in first_log
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', first_log, re.M)) == sorted(failures)
    assert '400 invalid_program_state input[5].output[0].file_id' in first_log
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(initial)-failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    total = 20
    assert f'{total} tests, {total} passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent/'serve-batch-policy-20261220'/'handoff'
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
    assert len(final['objects']) == 292
    changed = set([
        "include/q4t/server/file_expansion.h",
        "include/q4t/server/file_input.h",
        "include/q4t/server/file_source.h",
        "include/q4t/server/files.h",
        "src/server/batch_preparation.cpp",
        "src/server/file_expansion.cpp",
        "src/server/file_input.cpp",
        "src/server/file_source.cpp",
        "src/server/files.cpp",
        "src/server/responses_execution.cpp",
        "src/server/responses_execution_inputs.cpp"
])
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
            else:
                raw = (originals[key].encode() if key in originals else
                       ((ROOT if '/' in key else stage) / key).read_bytes())
            assert digest(raw) == value
    rate_link = read(stage / 'rates-link.json')
    assert (rate_link['manifest'], rate_link['engine']) == (final['source_manifest'], final['engine'])
    assert rate_link['linked'] == link['linked']
    extra = {
        'tests/server_client_policy_test.cpp', 'tests/server_batch_preparation_test.cpp',
        'tests/server_responses_jobs_test.cpp', 'src/server/object_store.cpp',
        'src/server/object_worker.cpp', 'src/server/file_document_worker.cpp',
        'src/server/grammar_process.cpp', 'src/server/responses_jobs.cpp', 'rates.cpp'}
    extra.add('tests/server_batch_jobs_test.cpp')
    assert rate_link['inputs'] == {
        k: digest(originals[k].encode() if k in originals else
                  ((ROOT if '/' in k else stage) / k).read_bytes()) for k in extra}
    names = re.findall(r'"(\w+)"', (stage/'rates.cpp').read_text())
    output = (stage/'rates.log').read_text()
    assert len(set(names)) == len(names) == 60
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', output, re.M)) == sorted(names)
    assert '60 tests, 60 passed, 0 failed, 0 skipped' in output
    compile((stage/'rates.py').read_bytes(), 'rates.py', 'exec')
    print('PASS 60 quota and Batch jobs regressions')
    print('PASS', total,'program cases including pinned files, row recovery and cancellation')
    trial=host['fixture']
    attempt=json.loads(trial['fixture-link.json'])
    assert attempt['engine']==final['engine'] and attempt['linked']==link['linked']
    assert attempt['inputs']==dict(link['inputs'], **{test:digest(trial['fixture.cpp'].encode())})
    assert '409 batch_state_conflict' in trial['fixture-failed.log']
    assert '20 tests, 19 passed, 1 failed' in trial['fixture-failed.log']
    assert '[FAIL] responses_program_api_batch_file_after_proof' in trial['fixture-failed.log']
    ingress = read(stage/'ingress.json')
    for key in ('business.py',):
        compile((stage/key).read_bytes(), key, 'exec')
    assert len(ingress['objects']) == 22
    for row in ingress['objects'].values():
        for key, value in row['inputs'].items():
            assert local(key) == value
    check_http(final, ingress, stage)


def check_http(native, ingress, stage):
    trial=read(stage/'short.json.gz')
    failed=read(stage/'short-lease.json')
    assert failed['child_returncode']==1 and failed['status']=='COMMAND_FAILED'
    assert trial['business']['status']=='INCOMPLETE'
    assert trial['result']['engine']==native['engine']
    assert trial['result']['ports_free'] and trial['result']['protected_unchanged']
    assert trial['result']['model_exit']==0
    last=json.loads(trial['messages']['poll8'][1])
    assert last['status']=='in_progress' and last['request_counts']==dict(total=5,completed=2,failed=1)
    assert trial['shutdown']['live_bytes']==trial['shutdown']['entries']==0
    print('Verified original short polling failure and cleanup')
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
        previous = read(HERE.parent/'serve-batch-policy-20261220'/'handoff'/'https.json.gz')[0]
        assert r['protected'] == previous['result']['protected']
        ledger = batch['shutdown']
        assert ledger['enabled'] and not any(ledger[k] for k in (
            'poisoned', 'entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
            'backend_failures', 'contract_failures'))
        assert len(business['requests']) == len(batch['messages']) <= 24
        for rec in business['requests']:
            key = rec['name']
            assert key not in calls and rec['owner'] == ('beta' if key in ('cross-batch','cross-response','foreign') else 'alpha')
            calls[key] = rec
            source, reply = batch['messages'][key]
            for raw, field in ((source, 'request'), (reply, 'reply')):
                if '"redacted_sha256":' in raw or key in ('input','upload', 'errors', 'output'):
                    assert re.fullmatch('[0-9a-f]{64}', rec[field])
                else:
                    assert digest(raw.encode()) == rec[field]
            if source:
                requests[key] = json.loads(source)
            responses[key] = json.loads(reply)
            assert rec['actual'] == rec['expected'] == (404 if key in (
                'cross-batch', 'cross-response', 'unstored','foreign','gone') else 200)
            assert rec['method'] == ('POST' if key in ('input','upload','batch') else 'DELETE' if key=='remove' else 'GET')
        assert set(requests) == {'input','batch','upload'}
        assert all(row['method']=='POST' and row['url']==api for row in requests['input'])
        bodies = {row['custom_id']:row['body'] for row in requests['input']}
        assert list(bodies)==['anchor','wrong','foreground','wrong-bg','background']
        assert requests['upload']==dict(content='{"ack":true}')
        ack=responses['upload']
        assert ack['purpose']=='user_data' and ack['filename']=='ack.txt' and ack['bytes']==12
        path='/v1/files/'+ack['id']
        assert all(calls[n]['path']==path for n in ('foreign','remove','gone'))
        assert responses['remove']['deleted'] and responses['remove']['id']==ack['id']
        order=list(calls)
        assert order.index('wait1')<order.index('remove')<order.index('gone')<order.index('poll0')
        for k in ('foreground','wrong','background','wrong-bg'):
            body=bodies[k]
            assert body.get('background',False)==body['store']==(k in ('background','wrong-bg'))
            assert body['input'][7]['output']==[dict(type='input_file',file_id=ack['id'])]
            assert body['input'][7]['call_id']==body['input'][6]['call_id']
            assert body['max_output_tokens']==512
            import base64
            csv=base64.b64decode(body['input'][5]['output'][0]['file_data'],validate=True)
            assert (b'219' in csv)==(k in ('foreground','background'))
            assert (b'220' in csv)==(k in ('wrong','wrong-bg'))
        assert calls['input']['path']=='/v1/files' and calls['batch']['path']=='/v1/batches'
        assert requests['batch']==dict(input_file_id=responses['input']['id'],endpoint=api,completion_window='24h')
        target='/v1/batches/'+responses['batch']['id']
        assert calls['cross-batch']['path']==target
        counts=business['counts']
        assert set(counts)=={'start','waiting1','finish'}
        assert not any(counts['start'].values())
        assert len(business['waiting'])==len(business['policies'])==1
        for step, (limit,rpm) in enumerate([(512,5)],1):
            name='wait'+str(step)
            assert calls[name]['path']==target
            assert responses[name]['status']=='in_progress'
            assert responses[name]['request_counts']==dict(total=5,completed=step,failed=0)
            waiting=business['waiting'][step-1]
            assert waiting['rate_waiting']==1 and waiting['revision']==step-1
            assert waiting['rate_deferrals']>=step
            assert business['policies'][step-1]==dict(revision=step,output=limit,rpm=rpm,applied=True,owner=r['pid'])
            rate=counts['waiting'+str(step)]
            assert rate['batch_admitted_total']==step and not rate['batch_reserved_tokens']
        polls=[k for k in responses if k.startswith('poll')]
        assert polls==['poll'+str(i) for i in range(len(polls))] and 1<=len(polls)<=10
        assert all(calls[k]['path']==target for k in polls)
        done=responses[polls[-1]]
        assert done['status']=='completed' and done['request_counts']==dict(total=5,completed=3,failed=2)
        rows={}
        for label,field in [('output','output_file_id'),('errors','error_file_id')]:
            assert calls[label]['path']=='/v1/files/'+done[field]+'/content'
            for row in responses[label]:
                name=row['custom_id']
                assert name not in rows
                rows[name]=row
        assert rows.keys()==bodies.keys()
        for k in ('wrong','wrong-bg'):
            row=rows[k]['response']
            assert row['status_code']==400
            error=row['body']['error']
            assert error['code']=='invalid_program_state' and error['param']=='input[6]'
        anchor=rows['anchor']['response']
        assert anchor['status_code']==200
        assert business['answers']['anchor']==42
        assert [p['text'] for msg in anchor['body']['output'] if msg['type']=='message'
                for p in msg['content'] if p['type']=='output_text']==['42']
        paid=anchor['body']['usage']['total_tokens']
        for k in ('foreground','background'):
            row=rows[k]['response']
            assert row['status_code']==200
            body=row['body']
            assert body['status']=='completed' and body['max_output_tokens']==512
            for field in ('batch_sources','batch_file_id','input_snapshot_'):
                assert field not in json.dumps(body)
            text,=[p['text'] for msg in body['output'] if msg['type']=='message'
                   for p in msg['content'] if p['type']=='output_text']
            assert json.loads(text)==business['answers'][k]=={'declared':219}
            program,=[p for p in body['output'] if p['type']=='program_output']
            sheet=json.loads(program['result'].split('\n',1)[1])['sheets'][0]
            assert ['declared','219'] in sheet['rows'] and sheet['augmentation']['headers']==['metric','methods']
            paid+=body['usage']['total_tokens']
            key='read' if k=='background' else 'unstored'
            assert calls[key]['path']==api+'/'+body['id']
            if k=='background':
                assert calls['cross-response']['path']==calls[key]['path']
                assert responses[key]['usage']==body['usage'] and responses[key]['output']==body['output']
        assert all(not v for stage in counts.values() for k,v in stage.items() if not k.startswith('batch_'))
        assert counts['finish']['batch_admitted_total']==5 and counts['finish']['batch_reserved_tokens']==0
        assert paid==business['succeeded_usage']
        assert business['rejected_usage']==2*(445+170)
        assert counts['finish']['batch_settled_tokens_total']==done['usage']['total_tokens']==paid+2*(445+170)
        print('PASS frozen raw source and deletion,',len(calls),'HTTPS requests, 5 rows, 3 answers,',
              done['usage']['total_tokens'],'Batch tokens')


if __name__=='__main__':
    verify()
    import runpy
    runpy.run_path(str(HERE/'review/verify.py'),run_name='__main__')
