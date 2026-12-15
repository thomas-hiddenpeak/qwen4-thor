"""Check writer, execution, stored replay, loopback and standalone reader evidence offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-response-replay-content-20261215'
sys.path.insert(0, str(HERE))
import http_check
from prepare import fixtures, samples
from sdk_matrix import cases, dispatch, projections

SDKS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}


def read(p):
    return json.loads((HERE / p).read_bytes())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def check_builds():
    t, prior = read('thor.json'), read(PRIOR / 'thor.json')
    assert t['arch'] == 'aarch64' and 'Thor' in t['model']
    assert t['registered_revision'] == 788 and t['registered'] == prior['registered']
    assert t['seed'] == prior['seed'] and t['hosted_shell'] == prior['hosted_shell']
    assert t['lease']['status'] == t['release']['status'] == 'COMPLETED'
    assert t['release']['event'] == 'lease_released' and t['lease']['child_returncode'] == 0
    assert not any(t[k] for k in ('models_started','external_calls','device_publications'))
    reference = prior['builds']['after']
    assert t['reader'] == reference['program'] and len(reference['libraries']) == 14
    path = 'src/server/responses_output.cpp'
    assert set(t['change']) == {path}
    old, new = t['change'][path]
    assert new == sha(ROOT/path) != old
    assert old == read(PRIOR/'change-validation.json')['inputs'][path]
    assert new == read(ROOT/'docs/serve-input-semantics-v1.json')['sources_sha256'][path]
    assert new == read(ROOT/'tools/serve_audit/inventory.json')['sources_sha256'][path]
    inv = read('inventory.json')
    assert inv['inventory_current'] and inv['mutation_checks'] == 41 and not inv['errors']
    assert t['flags'] == prior['flags'] and '-Werror' in t['flags']
    units = dict((p.name,sha(p)) for p in [
        HERE.parent/'serve-response-replay-integrity-20261215/entry.cpp', PRIOR/'driver.cpp',
        HERE/'writer.cpp', ROOT/path, ROOT/'src/server/responses_api.cpp',
        ROOT/'src/server/object_store.cpp', ROOT/'src/server/object_worker.cpp',
        *(ROOT/'tests'/('server_responses_'+k+'_test.cpp') for k in ('api','background','execution'))])
    assert set(t['builds']) == {'base','fixed','writer','producer','probe'}
    for name, build in t['builds'].items():
        for field in ('production','protocol','compiler','sources','inputs','libraries'):
            assert build[field] == reference[field]
        new_writer = name in ('fixed','producer','probe')
        assert build['changed'] == ['src/server/responses_api.cpp'] + ([path] if new_writer else [])
        files = set(build['tests'])
        assert ('responses_output.cpp' in files) == new_writer
        assert ('responses_api.cpp' in files) == (name not in ('writer','producer'))
        assert ('writer.cpp' in files) == (name in ('writer','producer'))
        assert ('server_responses_execution_test.cpp' in files) == (name in ('base','fixed'))
        assert build['tests'] == {f:units[f] for f in files}
    tests = t['tests']
    names = (HERE/'selected.list').read_text().splitlines()
    assert len(set(names)) == 21
    assert tests['main'] == ['[PASS] '+k for k in names]+['21 tests, 21 passed, 0 failed, 0 skipped']
    failures = [s[7:] for s in tests['base'] if s.startswith('[FAIL] ')]
    assert len(set(failures)) == 3 and not set(failures).intersection(names)
    assert sum('response.output_item.added' in line for line in tests['base']) == 3
    assert tests['fixed-new'] == ['[PASS] '+k for k in failures]+['3 tests, 3 passed, 0 failed, 0 skipped']


def check_records():
    broken = {'typed','bad-schema','truncated','wrong-json'}
    for label in ('before','fixed'):
        replay = read(label+'-replay.json')
        records = {key:row for key,row,_ in samples(label)}
        assert len(records) == 9 and set(records) == set(replay)
        for name, row in records.items():
            receipt = replay[name]
            views = ('full','include','last','empty')
            assert receipt['get'] == 200 and receipt['foreign'] == 404
            assert receipt['count'] == len(row['events'])
            bad = label == 'before' and name in broken
            assert all(receipt[k] == (503 if bad else 200) for k in views)
            child = row['events'][7]['item']
            output = row['response']['output']
            assert child['agent']['agent_name'] == 'helper'
            if bad:
                assert len(output) == 1 and output[0] != child
                assert row['events'][8]['output_index'] == 0
            else:
                assert output[0] == child
                if name in broken:
                    assert len(output) == 2 and 'agent' not in output[1]
                    assert output[1]['id'] != child['id'] and row['events'][8]['output_index'] == 1
    for name, row in read('records.json').items():
        r = row['response']
        assert row['request']['max_tool_calls'] == 1
        first, receipt, child, parent = r['output']
        assert first['type'] == 'multi_agent_call' and receipt['type'] == 'multi_agent_call_output'
        assert first['call_id'] == receipt['call_id'] == 'call_spawn'
        assert child['id'] != parent['id'] and child == row['events'][11]['item']
        assert child['agent'] == {'agent_name':'root/reader'} and 'agent' not in parent
        key = 'refusal' if name == 'refusal' else 'text'
        assert child['content'][0][key] == 'child' and child['status'] == 'completed'
        assert parent['content'][0][key] == 'parent'
        assert parent['status'] == r['status'] == ('incomplete' if name == 'cut' else 'completed')
    _, inputs = fixtures()
    live = read('fixed-http.json')
    assert set(live) == SDKS
    for rows in live.values():
        assert set(rows) == {k+'/full' for k,v in inputs.items() if v['original']} | {
            'typed/suffix','wait/suffix','typed/tenant','legacy-typed/json','legacy-typed/suffix',
            'legacy-truncated/json','legacy-truncated/full'}
        http_check.verify(rows, inputs)


def check_clients():
    m = read('manifest.json')
    prev = read(HERE.parent/'serve-client-citation-order-20261215/manifest.json')
    assert m['standalone'].keys() == prev['standalone'].keys()
    assert all(sha(ROOT/k) == v for k,v in m['standalone'].items())
    assert {k for k,v in m['standalone'].items() if v != prev['standalone'][k]} == {
        'tools/serve_responses/stream_client.' + ext for ext in ('py','mjs','d.mts')}
    assert m['archive_sha256'] == '2c8e23e943c04a67c3cee8eb73a7d062a5e5ffacc2a5fc14b21614c451fc09f7'
    assert m['unit_python'][-1] == 'OK' and m['unit_python'][-3].startswith('Ran 117 tests')
    assert {'ℹ tests 111','ℹ pass 111','ℹ fail 0','ℹ skipped 0'} <= set(m['unit_node'])
    assert m['typescript_strict'] == 'pass' and not m['mock_external_requests']
    results = json.loads(gzip.decompress((HERE/'outcomes.json.gz').read_bytes()))
    allowed = {'typed','root-refusal','wait','truncated'}
    totals = {}
    for variant, group in [('old',cases()),('archive',cases()),('dispatch',dispatch())]:
        data = results[variant]
        assert set(data) == SDKS
        ok = bad = 0
        for sdk, runs in data.items():
            assert set(runs) == set(group)
            for name,row in group.items():
                base = name.removesuffix('-recover').removesuffix('-tail')
                lookup = name.endswith('-recover')
                saved = json.loads(row['saved'])
                accept = variant == 'dispatch' or base in allowed
                if variant == 'old':
                    accept = base in ('child-only','child-refusal','required','wait','truncated')
                modes = runs[name]
                assert set(modes) == ({'node'} if sdk.startswith('node-') else {'sync','asynchronous'})
                for result in modes.values():
                    last = {'wait':12, 'child-only':8, 'child-refusal':8, 'required':8}.get(base,14)
                    if variant == 'dispatch':
                        last = 19
                    pos = last if accept and not lookup else max(row['after'],1)
                    expected = [saved['status'] if accept else 'rejected',row['id'],
                                ['POST','GET'] if lookup else ['POST'],pos]
                    if accept:
                        expected.append(['call_client'] if base == 'wait' else [])
                        if variant == 'archive':
                            expected.append('{"id":9007199254740993}' if base == 'typed' else None)
                    assert result == expected, (sdk, name, result, expected)
                    ok += int(accept)
                    bad += int(not accept)
        totals[variant] = (ok,bad)
    assert totals == {'old':(150,120),'archive':(120,150),'dispatch':(90,0)}
    assert m['initial_commit'] == '85b4db2ea0c5448c93321bd007d786cc5c5b869c'
    raw = projections()
    assert len(raw) == 16
    for variant in ('initial','projections'):
        data = results[variant]
        assert set(data) == SDKS
        ok = bad = 0
        for sdk, runs in data.items():
            assert set(runs) == set(raw)
            for name, row in raw.items():
                base, label, mode = name.rsplit('-', 2)
                python = sdk.startswith('python-')
                accept = label == 'ok' or (variant == 'initial' and (python or base == 'truncated'))
                lookup = mode == 'recover'
                saved = json.loads(row['saved'])
                assert saved['output_text'].endswith('?') == (label == 'wrong')
                assert set(runs[name]) == ({'sync','asynchronous'} if python else {'node'})
                for result in runs[name].values():
                    expected = [saved['status'] if accept else 'rejected',row['id'],
                                ['POST','GET'] if lookup else ['POST'],
                                1 if lookup or not accept else 12 if base == 'wait' else 14]
                    if accept:
                        expected.extend([['call_client'] if base == 'wait' else [],
                                         '{"id":9007199254740993}' if base == 'typed' else None])
                    assert result == expected, (sdk,name,result,expected)
                    ok += int(accept)
                    bad += int(not accept)
        totals[variant] = (ok,bad)
    assert totals['initial'] == (148,12) and totals['projections'] == (80,80)
    print('24 native tests, 108 store views, 72 loopback reads, 228 client tests, SDK outcomes',totals)


if __name__ == '__main__':
    check_builds()
    check_records()
    check_clients()
