"""Verify review failures and the targeted second Thor lease."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    data = (HERE/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def rows(name):
    return (HERE/name).read_text().splitlines()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def revision(first):
    revised = read('revised-native.json.gz')
    assert revised['engine'] != first['engine'] and revised['protocol'] != first['protocol']
    assert all(revised[key] == first[key] for key in ('prior', 'prior_protocol', 'prior_server'))
    assert set(first['changed']) == set(revised['changed'])
    old = read('sources.json.gz')
    current = read('revised-sources.json.gz')
    assert old.keys() == current.keys() and len(current) == revised['sources']
    assert hashlib.sha256(gzip.decompress((HERE/'revised-sources.json.gz').read_bytes())).hexdigest() == revised['source_manifest']
    delta = {name for name in current if old[name] != current[name]}
    assert delta == {'src/server/responses_'+name+'.cpp' for name in ('compaction', 'input', 'state')}
    for name, (before, after) in revised['changed'].items():
        assert before == first['changed'][name][0]
        assert current[name] == digest(ROOT/name) == after
        if name in delta:
            obj = 'CMakeFiles/q4t_server.dir/'+name+'.o'
            assert first['objects'][obj] != revised['objects'][obj]
    old_tests = read('units-link.json')['inputs']
    new_tests = read('revised-units-link.json')['inputs']
    failed = read('review-link.json')
    assert failed['engine'] == first['engine'] and failed['linked']['libq4t_server.a'] == first['server']
    assert old_tests.keys() == failed['inputs'].keys() == new_tests.keys()
    assert {k for k in old_tests if old_tests[k]!=new_tests[k]} == {
        'tests/server_responses_'+c+'_test.cpp' for c in ('api', 'compaction', 'input')}
    # clang-format ran on the changed lines after reproducing the failures.
    assert {k for k in new_tests if new_tests[k]!=failed['inputs'][k]} == {
        'tests/server_responses_'+c+'_test.cpp' for c in ('input', 'compaction')}
    for name in ('units', 'probe'):
        link = read('revised-'+name+'-link.json')
        assert link['engine'] == revised['engine'] and link['manifest'] == revised['source_manifest']
        assert link['linked']['libq4t_server.a'] == revised['server']
        for path, expected in link['inputs'].items():
            assert digest((ROOT if '/' in path else HERE)/path) == expected
    initial = rows('review-failed.txt')
    assert initial[-1] == '3 tests, 0 passed, 3 failed, 0 skipped'
    failed_names = {v[7:] for v in initial if v.startswith('[FAIL] ')}
    assert failed_names == {'responses_public_selectors_cannot_name_private_adapters',
                            'responses_computer_resume_and_safety_checks_use_stored_call',
                            'compaction_retains_computer_checks_and_parallel_results'}
    required = rows('revised-required.txt')
    passed = rows('revised-units.txt')
    assert len(set(required)) == len(required) == 32
    assert set(rows('required.txt')) | failed_names <= set(required)
    assert passed[-1] == '32 tests, 32 passed, 0 failed, 0 skipped'
    assert sorted(passed[:-1]) == sorted('[PASS] '+name for name in required)
    before, after = rows('aliases-before.txt'), rows('aliases-after.txt')
    cases = [json.loads(line) for line in rows('aliases.jsonl')]
    assert len(before) == len(after) == 32 and len(cases) == 8
    for i, case in enumerate(cases):
        assert case['tools'][0]['type'] == ('computer' if i<4 else 'computer_use_preview')
        public = len(case['tools']) == 2
        assert public == bool(i%2)
        for j in range(3):
            k = i*4+j
            assert before[k].startswith('OK ')
            if public:
                assert before[k] == after[k] and 'q4t_ns_' in after[k]
            else:
                at = 'tool_choice.name' if i%4==0 else 'tool_choice.tools[0].name'
                assert 'q4t_builtin_computer' in before[k]
                assert after[k] == at+' Unknown public tool selector'
    return revised


def verify(first, original):
    revised = revision(first)
    lease = read('revised-lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    assert lease['nvml_session']['worker_reaped'] and lease['nvml_session']['completed_queries']>0
    thor = read('revised-thor.json.gz')
    assert (thor['engine'],thor['protocol']) == (revised['engine'],revised['protocol'])
    assert all(original[k] == thor[k] for k in ('protected','registered','revision','client'))
    assert thor['status']=='PASS' and thor['starts']==1 and thor['elapsed']<510
    assert thor['ports_free'] and thor['protected_unchanged'] and thor['model_exit']==0
    assert len(thor['checks'])==12 and all(v is True for v in thor['checks'].values())
    data = {r['name']:r for r in thor['requests']}
    assert len(data) == len(thor['requests']) == 12
    assert {k for k,r in data.items() if r['create']} == {'review','nonstored','card'}
    for name, field in [('direct','tool_choice.name'),('allowed','tool_choice.tools[0].name')]:
        assert data[name]['status']==400 and data[name]['response']['error']['param']==field
        assert data[name+'-public']['status']==200 and data[name+'-public']['response']['input_tokens']>0
        assert data[name]['path']==data[name+'-public']['path']=='/v1/responses/input_tokens'+(
            '?beta=true' if name=='allowed' else '')
    action, = data['review']['response']['output']
    assert action['actions']==[dict(type='move',x=7,y=9)] and len(action['pending_safety_checks'])==1
    for name in ('exact','cleared','altered','nonstored'):
        row = data[name]
        proposed, result = row['request']['input']
        assert 'acknowledged_safety_checks' not in result
        assert result['call_id']==action['call_id'] and result['output']['file_id']=='file_absent'
        if name=='exact':
            assert proposed==action and row['status']==400
            assert row['response']['error']['param']=='input[1].acknowledged_safety_checks'
        else:
            assert row['status']==409 and row['response']['error']['code']=='item_identity_conflict'
            assert proposed == (dict(action,actions=[dict(type='wait')]) if name=='altered'
                                else dict(action,pending_safety_checks=[]))
    assert data['nonstored']['request']['store'] is False
    answer = data['card']['response']
    count = data['card-count']
    assert count['request']['input'] == data['card']['request']['input']
    assert 'reasoning' not in count['request'] and data['card']['request']['reasoning']=={'effort':'none'}
    assert count['response']['input_tokens']==358 and answer['usage']['input_tokens']==360
    assert answer['output'][-1]['content'][0]['text'].strip()=='RED'
    assert all(data['card-stored']['response'][k]==answer[k] for k in ('id','output'))
    print('All 3 regressions reproduced before repair. 32 native checks and 12 targeted HTTP requests passed.')
