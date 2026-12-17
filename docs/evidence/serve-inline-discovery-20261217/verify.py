"""Recompute compatibility differences, including negative cases, without an SDK or GPU."""
from collections import Counter
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0, str(here))
from cases import cases, identity
from edges import rows, storage


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def check_link(data):
    link = data['link']
    parent = here.parent / 'serve-conversation-output-contracts-20261217'
    previous = here.parent / 'serve-responses-generation-graph-20261217'
    native = read(parent/'native.json')
    assert native['engine'] == link['engine'] == read(parent/'observation.json.gz')['after']['engine']
    assert link['source_manifest'] == native['source_manifest'] and link['inputs'] == 1156
    assert link['linked'] == read(previous/'recheck-build.json')['linked'] | {'libq4t_server.a':native['server']}
    assert link['probe_source'] == sha(previous/'recheck.cpp')
    assert data['logs']['link.log'].strip() == 'probe '+link['probe_sha256']
    assert read(parent/'unit.json.gz')['after-build']['after'] == data['store_probe']


def compare(data):
    all_hashes = set()
    for scope, fixture, key, baseline, trial in [
            ('discovery', dict(cases()), 'native', 'base', 'current'),
            ('edge', dict(rows()), 'edges-native', 'edges-initial', 'edges-checked')]:
        observed = data[key]
        alt = data['alternate'][scope]
        from_cases = {route+'/'+k:identity(body) for k,body in fixture.items()
                      for route in ('responses','input_tokens')}
        assert alt == {k:observed[k] for k in from_cases}
        if scope == 'edge':
            from_cases.update({'conversation/'+k:identity(v) for k,v in storage()})
            assert data['alternate']['append'] == {k:r for k,r in observed.items() if k.startswith('conversation/')}
        all_hashes.update(from_cases.values())
        assert observed.keys() == data[baseline].keys() == data[trial].keys() == from_cases.keys()
        changes = Counter()
        for k, r in observed.items():
            assert r['request']==from_cases[k] and r['status'] in (200,400,503)
            assert r['accepted'] is (r['status']==200) and r['accepted'] == (not r['code'])
            checks = data[trial][k]
            assert len(checks)==2 and set(checks.values())=={r['accepted']}
            assert data[baseline][k].keys()==checks.keys()
            changes.update((r['accepted'],previous) for previous in data[baseline][k].values())
        if scope=='discovery':
            assert changes == {(True,False):48,(False,True):228,(True,True):156,(False,False):20}
            for route in ('responses/','input_tokens/'):
                assert observed[route+'activations-129']['status']==503
                assert observed[route+'catalog-129']['status']==503
                assert observed[route+'merged-129']['status']==400
                assert observed[route+'additional-omitted']['accepted']
                assert not observed[route+'unfinished-hidden']['accepted']
        else:
            assert changes == {(False,True):20,(True,True):112,(False,False):92}
            assert observed['conversation/incomplete']['accepted']
            assert observed['conversation/developer-incompatible']['code']=='invalid_tool_output_schema'
    assert len(all_hashes)==178


def declarations(data):
    all_defs = read(root/'docs/serve-application-v1.schema.json')['$defs']
    delta = data['definitions']
    assert identity(all_defs)==delta['new'] and len(all_defs)==4892
    original = {key:value for key,value in all_defs.items() if key not in delta['added']}
    assert set(delta['changed']) == set(delta['original']) == {
        '1141','1148','agent_history_input_tokens_request','agent_history_response_compact',
        'agent_history_response_create','input_tokens_request_replay_input',
        'response_compact_replay_input','response_create_replay_input',
        'response_function_arguments','response_request_function','response_request_tools'}
    assert identity(original | delta['original'])==delta['old']
    spec = root/'docs/serve-openapi-bundle-v1.json'
    before, after = data['pointers']
    assert before['array']==after['array']==21 and before['count']==11451
    assert after['sha256']==sha(spec)
    doc = read(spec)
    stack = [doc]
    pointers = indices = 0
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        if not isinstance(node,dict):
            continue
        stack.extend(node.values())
        ref = node.get('$ref')
        if not isinstance(ref,str):
            continue
        assert ref.startswith('#/') and not re.search('~(?![01])',ref)
        pointers += 1
        target=doc
        for part in ref[2:].split('/'):
            key=part.replace('~1','/').replace('~0','~')
            if isinstance(target,list):
                assert re.fullmatch('0|[1-9][0-9]*',key)
                indices+=1
                key=int(key)
            target=target[key]
        assert isinstance(target,(dict,bool))
    assert pointers==after['count']==11629 and indices==21


def checks(data):
    logs=data['logs']
    assert 'TypeError: list indices' in logs['app.log']
    assert 'test_bundle_reference_array_indices_and_escaped_object_keys' in logs['app-fixed.log']
    assert 'Ran 35 tests' in logs['app-fixed.log'] and logs['app-fixed.log'].strip().endswith('OK')
    assert not any(data['suites']['exits'].values())
    total=0
    for key in data['suites']['commands']:
        if not key.startswith('test_'):
            continue
        log=logs['suite-'+key+'.log']
        assert log.strip().endswith('OK')
        total+=int(re.search(r'Ran (\d+) tests',log)[1])
    assert total==91
    wire = data['wire']
    assert wire['checked']==41 and not wire['rejected']
    assert all(sha(root/k)==h for k,h in wire['sources_sha256'].items())


if __name__ == '__main__':
    data=read(here/'observations.json.gz')
    check_link(data)
    compare(data)
    declarations(data)
    checks(data)
    print('L1: 178 inputs, 676 native comparisons, 126 unit tests, 41 stored wire records')
