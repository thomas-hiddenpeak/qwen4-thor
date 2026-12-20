"""Offline verification of CPU repro, service behavior and independent SDK continuations."""
import base64
import gzip
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent/'serve-audio-refusal-citations-20261220'
OLDER = HERE.parent/'serve-compact-tools-20261220'
PUB = json.loads((HERE.parent/'serve-combined-delivery-20261217/issued.json').read_bytes())['publication']


def read(name, directory=HERE):
    path = directory/name
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_bytes())


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def host():
    native = read('native.json')
    base = read('native.json', BASE)
    src = 'src/server/responses_compaction.cpp'
    test = 'tests/server_responses_compaction_test.cpp'
    old, now = read('sources.json.gz', BASE), read('sources.json.gz')
    assert old.keys() == now.keys() and len(now) == 1157
    assert sha(gzip.decompress((HERE/'sources.json.gz').read_bytes())) == native['source_manifest']
    assert {k for k in old if old[k] != now[k]} == {src}
    assert native['changed'] == {src: [old[src], now[src]]} and now[src] == sha((ROOT/src).read_bytes())
    for key in ('engine', 'server', 'protocol'):
        assert base[key] == native['prior' if key == 'engine' else 'prior_'+key] != native[key]
    assert len(native['objects']) == 8 and 'CMakeFiles/q4t_server.dir/'+src+'.o' in native['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert native['retained'] == {**base['retained'], main: native['objects'][main],
                                  'libq4t_server.a': native['server']}
    tests = set(re.findall(r'Q4T_TEST\(\s*(\w+)\)', (ROOT/test).read_text()))
    failures = {'compaction_resolved_custom_media_round_trips_as_input',
                'compaction_custom_status_projection_is_local_and_checked',
                'compaction_custom_file_preserves_execution_and_owner'}
    assert len(tests) == 47 and failures <= set((ROOT/'tools/release/required_host_tests.txt').read_text().splitlines())
    h = read('host.json.gz')
    assert 'Thor' in h['model'] and h['arch'] == 'aarch64'
    for name, code in h['drivers'].items():
        compile(code, name, 'exec')
    assert h['audit']['mutation_checks'] == 41 and not h['audit']['errors']
    assert 'Ran 10 tests' in h['contract'] and h['contract'].rstrip().endswith('OK')
    assert h['before'].count('input.status Unknown item field') == 4
    assert '46 tests, 42 passed, 4 failed' in h['original-first']
    for tag, build, bad in [('first', base, failures), ('units', native, set())]:
        link = read(tag+'-link.json')
        assert (link['manifest'], link['engine']) == (build['source_manifest'], build['engine'])
        assert link['linked']['libq4t_server.a'] == build['server']
        assert link['inputs'] == {test: sha((ROOT/test).read_bytes()), 'entry.cpp': sha((HERE/'entry.cpp').read_bytes())}
        assert set(re.findall(r'^\[FAIL\] (\w+)$', h[tag], re.M)) == bad
        assert set(re.findall(r'^\[PASS\] (\w+)$', h[tag], re.M)) == tests - bad
        assert f'47 tests, {47-len(bad)} passed, {len(bad)} failed, 0 skipped' in h[tag]
    return native


def device(run, lease, native, passed):
    result, ledger = run['result'], run['ledger']
    assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
    start, stop = run['events']
    assert start['event'] == 'lease_acquired' and stop['event'] == 'lease_released'
    assert start['pid'] == stop['pid'] == lease['finished']['pid']
    assert stop['status'] == lease['status'] == ('COMPLETED' if passed else 'COMMAND_FAILED')
    assert lease['child_returncode'] == (0 if passed else 1)
    assert 0 < stop['monotonic'] - start['monotonic'] < 600 and run['queries'] >= run['poll_count'] > 0
    assert result['status'] == ('PASS' if passed else 'INCOMPLETE')
    assert result['engine'] == native['engine'] != result['registered_engine'] == PUB['engine']
    assert result['protocol'] == native['protocol'] and result['starts'] == 1
    assert result['ingress'] == read('ingress.json', HERE.parent/'serve-batch-network-20261220')['binary']
    assert result['registered_revision'] == PUB['publication_revision'] == 794
    assert result['manifest'] == PUB['primary'] and PUB['desired'] == 'STOPPED'
    assert len(result['protected']) == PUB['protected_files'] == 13 and result['protected_unchanged']
    assert result['ports_free'] and result['model_exit'] == 0 and ledger['enabled'] and ledger['peak_bytes'] > 0
    assert not any(ledger[k] for k in ('poisoned', 'entries', 'charged_bytes', 'pending_bytes', 'live_bytes',
                                       'unknown_bytes', 'contract_failures', 'backend_failures'))
    wire = run['wire']
    rows = run['progress']['requests']
    assert len(wire) == 2*len(rows)
    for i, row in enumerate(rows):
        assert row['method'] == 'POST'
        assert row['actual'] == (502 if i == len(rows)-1 and not passed else row['expected'])
        for field, end in [('request', '.request'), ('reply', '.wire')]:
            assert sha(wire[row['name']+end].encode()) == row[field]
    if passed:
        assert result['business']['requests'] == rows and result['business']['status'] == 'PASS'
    return {k:json.loads(v) for k, v in wire.items()}


def replies():
    native = host()
    prior = read('prior.json.gz')
    responses = {}
    for key, count, code in [('short', 7, 'compaction_not_reduced'), ('full', 4, ''),
                             ('hashes', 5, 'compaction_refused')]:
        data = prior[key]
        assert len(data['progress']['requests']) == count
        responses[key] = device(data, data['lease'], native, not code)
        if code:
            assert responses[key]['beta.wire']['error']['code'] == code
        tag = 'standard' if code else 'beta'
        assert data['progress']['answers'][tag] == '794'
    assert responses['short']['changed.wire']['error']['code'] == 'invalid_encrypted_content'
    assert responses['short']['extra.wire']['error']['param'] == 'input[2].unexpected'
    run, lease = read('https.json.gz'), read('lease.json')
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['completed_queries'] == run['queries']
    wire = device(run, lease, native, True)
    assert all(row['result']['protected'] == run['result']['protected'] for row in prior.values())
    rows = {r['name']:r for r in run['progress']['requests']}
    assert len(rows) == 8 and rows['cross_owner']['owner'] == 'beta'
    assert all(row['owner'] == 'alpha' for name, row in rows.items() if name != 'cross_owner')
    for tag, prior_key in [('standard', 'hashes'), ('beta', 'full')]:
        source = wire[tag+'.request']
        assert run['wire'][tag+'.request'] == prior[prior_key]['wire'][tag+'.request']
        assert rows[tag]['path'] == '/v1/responses/compact'+('?beta=true' if tag == 'beta' else '')
        assert rows[tag]['actual'] == rows[tag+'_resume']['actual'] == 200
        compact = wire[tag+'.wire']
        assert compact['object'] == 'response.compaction'
        usage = compact['usage']
        assert usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens']
        assert (usage['output_tokens'] > 0 if tag == 'beta' else usage['total_tokens'] == 0)
        out = compact['output']
        seal = out[-1]
        assert seal['type'] == 'compaction' and seal['encrypted_content'].startswith('q4tc1:'+seal['id']+':q4t1:')
        pair = out[-4:-2] if tag == 'beta' else out[-3:-1]
        assert pair == (source['input'][-3:-1] if tag == 'beta' else source['input'][-2:])
        a, b = pair
        assert (a['type'], b['type']) == ('custom_tool_call', 'custom_tool_call_output')
        assert 'status' not in a and 'status' not in b and a['call_id'] == b['call_id']
        assert base64.b64decode(b['output'][0]['file_data'].split(',',1)[1], validate=True) == b'publication_revision = 794\n'
        resume = wire[tag+'_resume.request']
        assert resume['input'][:len(out)] == out and len(resume['input']) == len(out)+(tag == 'standard')
        assert rows[tag+'_resume']['path'] == '/v1/responses'
        final = wire[tag+'_resume.wire']
        assert final['status'] == 'completed'
        text = ''.join(p['text'] for m in final['output'] if m['type']=='message'
                       for p in m['content'] if p['type']=='output_text').strip()
        assert text == run['result']['business']['answers'][tag] == '794'
    assert wire['cross_owner.request'] == wire['standard_resume.request']
    assert wire['cross_owner.wire']['error']['code'] == 'invalid_encrypted_content'
    for name, param in [('orphan','input[2].call_id'), ('duplicate','input[3].call_id'),
                        ('public_status','input[1].status'), ('cross_owner','input[3].encrypted_content')]:
        assert rows[name]['actual'] == 400 and wire[name+'.wire']['error']['param'] == param
    return wire


def clients(wire):
    pins = read('files.json')
    assert pins['previous'] == read('files.json', OLDER)['current']
    for name, value in pins['current'].items():
        assert sha((ROOT/'tools/serve_responses'/name).read_bytes()) == value
    sdk = read('sdk.json.gz')
    previous = read('observations.json.gz', OLDER)
    assert sdk.keys() == previous.keys() and len(sdk) == 4
    for version, record in sdk.items():
        assert 'Ran 27 tests' in record['tests'] and record['tests'].rstrip().endswith('OK')
        assert record['previous'] == previous[version]['new']
        assert record['old']['version'] == record['new']['version'] == version[7:]
        for mode in ('sync', 'async_'):
            assert len(record['previous'][mode]) == 216
            for tag in ('standard', 'beta'):
                old, new = [record[k][mode][tag] for k in ('old', 'new')]
                assert old['missing'] == ['custom_tool_call','custom_tool_call_output']
                expected = []
                for name, path in [(tag, '/v1/responses/compact'+('?beta=true' if tag=='beta' else '')),
                                   (tag+'_resume', '/v1/responses')]:
                    raw = json.dumps(wire[name+'.request'], sort_keys=True, separators=(',', ':')).encode()
                    expected.append([path, sha(raw)])
                assert old['calls'] == expected[:1] and new == dict(calls=expected,answer='794')


def persistence(parent):
    previous, prefix = ('owned-', 'parent-') if parent else ('', 'owned-')
    base, native = read(previous+'native.json'), read(prefix+'native.json')
    src = 'src/server/responses_execution.cpp' if parent else 'src/server/responses_state.cpp'
    old, now = read(previous+'sources.json.gz'), read(prefix+'sources.json.gz')
    assert old.keys() == now.keys() and len(now) == 1157
    assert sha(gzip.decompress((HERE/(prefix+'sources.json.gz')).read_bytes())) == native['source_manifest']
    assert {k for k in old if old[k] != now[k]} == {src}
    assert native['changed'] == {src:[old[src],now[src]]} and now[src] == sha((ROOT/src).read_bytes())
    if parent:
        assert all(sha((ROOT/k).read_bytes()) == v for k, v in now.items())
    for key in ('engine', 'server', 'protocol'):
        assert base[key] == native['prior' if key == 'engine' else 'prior_'+key] != native[key]
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert len(native['objects']) == 9 and 'CMakeFiles/q4t_server.dir/'+src+'.o' in native['objects']
    assert native['retained'] == {**base['retained'],main:native['objects'][main],'libq4t_server.a':native['server']}
    h = read(prefix+'host.json.gz')
    assert h['audit']['mutation_checks'] == 41 and not h['audit']['errors']
    for name, code in h['drivers'].items():
        compile(code,name,'exec')
    case = 'responses_async_incomplete_custom_item_replays_only_before_its_seal'
    assert case in (ROOT/'tools/release/required_host_tests.txt').read_text().splitlines()
    sources = ['tests/server_responses_async_test.cpp', 'tests/server_responses_compaction_test.cpp']
    selected = {t for s in sources for t in re.findall(r'Q4T_TEST\(\s*(\w+)\)', (ROOT/s).read_text())}
    added = {f'responses_async_{kind}_custom_compaction_keeps_saved_lifecycle'
             for kind in ('failed', 'cancelled')}
    assert added <= set((ROOT/'tools/release/required_host_tests.txt').read_text().splitlines())
    if not parent:
        selected -= added
        assert 'item_identity_conflict' in h['first']
    count = 67 if parent else 65
    assert len(selected) == count
    for tag, build, bad in [('first',base,added if parent else {case}), ('units',native,set())]:
        link = h[tag+'_link']
        assert link['manifest'] == build['source_manifest'] and link['engine'] == build['engine']
        assert link['linked']['libq4t_server.a'] == build['server']
        expected = {s:sha((ROOT/s).read_bytes()) for s in sources}
        if not parent:  # Preceding 65-test fixture before adding the two parent cases.
            expected[sources[0]] = '4bc40869661dc15afa53b6ac3468c53c65c997acab2d9006bc038b40dd0a6159'
        assert link['inputs'] == {**expected,'entry.cpp':sha((HERE/'entry.cpp').read_bytes())}
        assert set(re.findall(r'^\[FAIL\] (\w+)$', h[tag], re.M)) == bad
        assert set(re.findall(r'^\[PASS\] (\w+)$', h[tag], re.M)) == selected-bad
        assert f'{count} tests, {count-len(bad)} passed, {len(bad)} failed, 0 skipped' in h[tag]
    run, lease = read(prefix+'https.json.gz'), read(prefix+'lease.json')
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['completed_queries'] == run['queries']
    data = device(run,lease,native,True)
    assert run['result']['protected'] == read('https.json.gz')['result']['protected']
    rows = run['progress']['requests']
    if parent:
        assert h['probe_link']['engine'] == native['engine']
        assert h['probe_link']['inputs'] == {'probe.cpp':sha((HERE/'seed.cpp').read_bytes())}
        assert h['probe_link']['linked'] == h['units_link']['linked']
        assert [r['name'] for r in rows] == ['failed','failed_resume','cancelled','cancelled_resume']
        assert all(r['owner']=='alpha' and r['actual']==200 for r in rows)
        for name, status, suffix in [('failed','incomplete',''), ('cancelled','in_progress','?beta=true')]:
            seed = run['seed'][name]
            item = seed['call']
            assert run['stored'][name] == dict(history=item,own_input=item,reference=item)
            assert seed['status'] == name and item['status'] == status and item['async'] is True
            assert item['type'] == 'custom_tool_call' and item['caller']=={'type':'direct'}
            assert data[name+'.request']['previous_response_id'] == seed['id']
            assert next(r for r in rows if r['name']==name)['path']=='/v1/responses/compact'+suffix
            out = data[name+'.wire']['output']
            assert len(out)==4 and out[1]=={k:v for k,v in item.items() if k!='status'}
            assert out[-1]['type']=='compaction'
            assert data[name+'_resume.request']['input']==out
            answer=data[name+'_resume.wire']
            assert answer['status']=='completed' and answer['store'] is True
            assert all(m['type'] not in ('custom_tool_call','function_call') for m in answer['output'])
            assert ''.join(p['text'] for m in answer['output'] if m['type']=='message'
                           for p in m['content'] if p['type']=='output_text').strip() == '794'
        return
    assert [(r['name'],r['owner'],r['actual']) for r in rows] == [
        ('create','alpha',200), ('read','alpha',200), ('resume','alpha',200),
        ('conflict','alpha',409), ('foreign','beta',400)]
    assert rows[1]['path'] == '/v1/responses/compact?beta=true'
    assert all(r['path']=='/v1/responses' for r in rows if r['name']!='read')
    user, call, result, question = data['create.request']['input']
    assert data['read.request']['input'] == [user, *[dict(type='item_reference', id=i['id']) for i in (call,result)]]
    window = data['read.wire']['output']
    assert window[1:3] == [call,result] and window[-1]['type'] == 'compaction'
    assert data['resume.request']['input'] == [*window,question]
    assert data['foreign.request'] == data['resume.request']
    assert data['foreign.wire']['error']['code'] == 'invalid_encrypted_content'
    assert data['conflict.wire']['error']['code'] == 'item_identity_conflict'
    changed = data['conflict.request']['input'][1]
    assert changed.pop('input') == 'profile_revision'
    changed['input'] = 'publication_revision'
    assert data['conflict.request'] == data['resume.request']
    for tag in ('create','resume'):
        reply = data[tag+'.wire']
        assert reply['status']=='completed' and reply['store'] is True and data[tag+'.request']['store'] is True
        assert ''.join(p['text'] for m in reply['output'] if m['type']=='message'
                       for p in m['content'] if p['type']=='output_text').strip() == '794'


if __name__ == '__main__':
    persistence(False)
    persistence(True)
    clients(replies())
    print('PASS 3 native reproductions, 67 final host tests, 10 contracts, 8+5+4 HTTPS requests, '
          '16 SDK pairs and 1728 previous controls. Two 502 responses preserved.')
