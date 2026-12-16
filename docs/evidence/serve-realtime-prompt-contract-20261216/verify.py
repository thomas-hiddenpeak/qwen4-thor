"""Verify Prompt admission and isolated registry observations without a model."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OBS = json.loads(gzip.decompress((HERE/'records.json.gz').read_bytes()))
SAMPLES = json.loads((ROOT/'tools/serve_realtime/prompt_definitions.json').read_bytes())


def check_inputs():
    assert len(OBS['source']) == 10
    for name, (old, new) in OBS['source'].items():
        assert new != old and sha256((ROOT/name).read_bytes()).hexdigest() == new
    previous = HERE.parent/'serve-responses-read-memory-20261216'
    identity = json.loads((previous/'native.json').read_bytes())
    sources = json.loads(gzip.decompress((previous/'sources.json.gz').read_bytes()))
    build = OBS['build']
    assert len(sources) == identity['sources'] == build['inputs'] == 1152
    assert build['test_sources'] == {'registry.cpp': sha256((HERE/'registry.cpp').read_bytes()).hexdigest()}
    assert build['previous'] == identity['prior']
    assert build['changed'] == {k: v[1] for k, v in identity['changed'].items()}
    assert build['linked']['libq4t_server.a'] == identity['server']
    assert len(build['linked']) == 14
    for name, count in [('history_association', 17), ('stored_history', 8), ('prompt_validation', 5),
                        ('request_fields_contract', 8), ('prompt_contract', 7)]:
        test = OBS['tests']['test_'+name]
        assert test['status'] == 0 and test['log'].strip().endswith('OK')
        assert f'Ran {count} tests in ' in test['log']
    assert OBS['tests']['--check']['status'] == 0


def check_registry(ops):
    assert [r['status'] for a, r in ops] == [200]*10+[404, 409]+[400]*5+[200]*3+[404]
    assert [a['kind'] for a, r in ops] == ['POST']*5+['GET']*6+['POST']*7+['GET','DELETE','GET']
    root = '/v1/prompts'
    key = ops[0][1]['result']['id']
    path = root+'/'+key
    for index, name in enumerate(('first','second','file','image','tool')):
        row, reply = ops[index]
        assert row['path'] == (root if index == 0 else path+'/versions')
        assert row['value']['definition'] == SAMPLES[name]
        assert row['value'].get('expected_revision', 0) == index
        brief = reply['result']
        assert brief['id'] == key and brief['revision'] == index+1
        assert brief['default_version'] == str(index+1) and len(brief['versions']) == index+1
        read, snapshot = ops[index+5]
        assert read['path'] == path+'/versions/'+str(index+1)
        assert read['reopen'] == (index == 0)
        stored = snapshot['result']
        assert stored['object'] == 'prompt.version' and stored['id'] == key
        assert stored['version'] == str(index+1) and stored['definition'] == SAMPLES[name]
    assert ops[10][0]['scope'] == 'client:other' and ops[10][0]['path'] == path+'/versions/1'
    assert ops[10][1]['code'] == ops[20][1]['code'] == 'object_not_found'
    assert ops[11][1]['code'] == 'prompt_revision_conflict'
    assert ops[11][0]['value']['expected_revision'] == 3
    assert [a['value']['default_version'] for a,r in ops[12:18]] == ['1\n','01','0','9999999999','-1','1']
    assert all(r['code'] == 'invalid_prompt' for a,r in ops[12:17])
    final = ops[17][1]['result']
    assert final['revision'] == 6 and final['default_version'] == '1'
    assert ops[18][1]['result']['data'] == [final]
    assert ops[19][1]['result'] == {'id': key, 'object':'prompt.deleted','deleted':True}
    assert ops[20][0]['path'] == path


def check_observations():
    expected, ops = {}, []
    i = 0
    for group, source in [('native','cases'), ('more','more'), ('names','names')]:
        generator = runpy.run_path(str(HERE/(source+'.py')))['cases']
        cases = list(generator(ROOT) if source == 'cases' else generator())
        rows = list(map(json.loads, OBS['native'][group].splitlines()))
        for (key, body), (row, reply) in zip(cases, rows[:len(cases)], strict=True):
            assert row == dict(kind='validate', path=key, value=body)
            assert key not in expected and type(reply['ok']) is bool
            expected[key] = ('prompt_create', reply['ok'])
            i += 1
        for row, reply in rows[len(cases):]:
            ops.append((row, reply))
            if row['kind'] == 'POST':
                field = ('prompt_select' if 'default_version' in row['value'] else
                         'prompt_append' if 'expected_revision' in row['value'] else 'prompt_create')
                # 409 is a valid body with an obsolete revision, not a shape error.
                expected['input.'+str(i)] = (field, reply['status'] in (200,409))
            if reply['status'] == 200:
                name = {'prompt':'prompt_resource','prompt.version':'prompt_version',
                        'list':'prompt_list','prompt.deleted':'prompt_deleted'}[reply['result']['object']]
                expected['output.'+str(i)] = (name, True)
            i += 1
    check_registry(ops)
    assert len(expected) == 207 and sum(valid for name,valid in expected.values()) == 92
    for version in ('before', 'after'):
        checks = OBS[version]
        assert checks.keys() == expected.keys()
        for key, record in checks.items():
            assert (record['kind'],record['expected']) == expected[key]
            a,b,c,d = record['checks']
            assert type(a) is type(c) is bool and a is b and c is d
        for index in (0,2):
            rejected = {k for k,r in checks.items() if r['expected'] and not r['checks'][index]}
            accepted = {k for k,r in checks.items() if not r['expected'] and r['checks'][index]}
            if version == 'before':
                assert len(rejected) == 71 and len(accepted) == 16
                assert {'production.'+n for n in SAMPLES} <= rejected
            elif index == 0:
                assert not rejected and len(accepted) == 35
                assert all(k in ('key.too-wide','responses.tool_search_output.ok')
                           or '.name.' in k or k.startswith('history.') for k in accepted)
            else:
                assert not (accepted or rejected)


def check_reuse():
    archive = HERE.parent/'serve-realtime-prompt-business-review-20261120'
    with tarfile.open(archive/'records.tar.gz') as records:
        sdk = json.load(records.extractfile('business-02/run/alpha.sdk.json'))
    assert sdk['status'] == 'FAIL'
    values = [o['body'] for o in sdk['operations'] if o['route'].startswith('/v1/prompts')]
    assert len(values) == 6
    fixture = HERE.parent/'serve-prompt-output-fix-20261110/fixtures/prompt-wire.jsonl'
    values.extend(map(json.loads, fixture.read_bytes().splitlines()))
    assert len(values) == 20
    for i, (row, value) in enumerate(zip(OBS['replay'].splitlines(), values, strict=True)):
        index, kind, label = row.split()
        assert label == value.get('id', value.get('type','list')) and int(index) == i
        assert kind == {'prompt':'prompt_resource', 'prompt.version':'prompt_version',
                        'list':'prompt_list','prompt.deleted':'prompt_deleted',
                        'response':'response',None:'response_event'}[value.get('object')]


if __name__ == '__main__':
    check_inputs()
    check_observations()
    check_reuse()
    print('207 comparisons, 21 registry operations, 20 historical bodies and 45 tests verified.')
