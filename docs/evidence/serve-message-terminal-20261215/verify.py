"""Verify the stored evidence without a network, model or GPU."""
from hashlib import sha256
from pathlib import Path
import gzip
import json
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0,str(HERE))
from scenarios import GOOD, BAD_STATE, BAD_STREAM, PRIOR, records, clients, probabilities, loopback
from http_check import verify

SDKS = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}


def read(p):
    return json.loads((HERE/p).read_bytes())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def builds():
    t, prior = read('thor.json'), read(PRIOR/'thor.json')
    assert t['arch'] == 'aarch64' and 'Thor' in t['model']
    assert t['registered_revision'] == 788 and t['registered'] == prior['registered']
    assert t['reader'] == prior['builds']['probe']['program']
    assert t['seed'] == prior['seed'] and t['hosted_shell'] == prior['hosted_shell']
    assert t['flags'] == prior['flags'] and '-Werror' in t['flags']
    assert t['lease']['child_returncode'] == 0 and t['lease']['status'] == t['release']['status'] == 'COMPLETED'
    assert t['release']['event'] == 'lease_released'
    assert not any(t[k] for k in ('models_started','external_calls','device_publications'))
    path = 'src/server/responses_state.cpp'
    assert set(t['change']) == {path}
    old,new = t['change'][path]
    assert old == read(PRIOR/'change-validation.json')['inputs'][path]
    assert old != new == sha(ROOT/path)
    for f in ('docs/serve-input-semantics-v1.json','tools/serve_audit/inventory.json'):
        assert new == read(ROOT/f)['sources_sha256'][path]
    inv = read('inventory.json')
    assert inv['inventory_current'] and inv['mutation_checks']==41 and not inv['errors']
    sources = {p.name:sha(p) for p in [
        HERE/'summary.cpp', HERE.parent/'serve-response-replay-content-20261215/driver.cpp',
        HERE.parent/'serve-response-replay-integrity-20261215/entry.cpp',
        *(ROOT/'src/server'/(name+'.cpp') for name in (
            'responses_api','responses_state','responses_output','object_store','object_worker')),
        *(ROOT/'tests'/('server_responses_'+name+'_test.cpp') for name in (
            'api','state','execution','background'))]}
    assert set(t['builds']) == {'base','fixed','probe','producer'}
    ref = prior['builds']['fixed']
    assert len(ref['libraries']) == 14 and ref['inputs'] == 1152
    for name,b in t['builds'].items():
        for k in ('libraries','protocol','compiler','sources','inputs','production'):
            assert b[k] == ref[k]
        assert b['changed'] == ref['changed']+([] if name=='base' else [path])
        assert ('responses_state.cpp' in b['tests']) == (name in ('fixed','probe'))
        assert ('server_responses_state_test.cpp' in b['tests']) == (name in ('base','fixed'))
        assert ('summary.cpp' in b['tests']) == (name=='producer')
        assert b['tests'] == {k:sources[k] for k in b['tests']}
    tests = t['tests']
    failed = [s[7:] for s in tests['base'] if s.startswith('[FAIL] ')]
    assert len(set(failed)) == 2 and all(s.startswith('responses_terminal_') for s in failed)
    assert tests['new'] == ['[PASS] '+name for name in failed]+['2 tests, 2 passed, 0 failed, 0 skipped']
    existing = (HERE/'selected.list').read_text().splitlines()
    assert len(set(existing)) == 32 and not set(existing).intersection(failed)
    assert tests['main'] == ['[PASS] '+name for name in existing]+['32 tests, 32 passed, 0 failed, 0 skipped']


def storage():
    before,after = read('before.json'),read('after.json')
    suite = records()
    assert set(before)==set(after)==set(suite)==GOOD|BAD_STATE|BAD_STREAM
    assert len(suite)==22
    for name,row in suite.items():
        last = len(row['events'])-1
        assert set(before[name])==set(after[name])=={'get','full','include','last','empty','foreign'}
        if name not in BAD_STATE:
            assert before[name]==after[name]
        for group in (before,after):
            for mode,x in group[name].items():
                invalid = name in BAD_STATE and group is after
                corrupt = name in BAD_STREAM or name=='partial-open'
                denied = invalid or (mode!='get' and corrupt)
                status = 404 if mode=='foreign' else 503 if denied else 200
                assert x['http']==status,(name,mode,x)
                if status!=200 or mode in ('get','empty'):
                    assert x['wire']==sha256(b'').hexdigest()
                else:
                    assert x['wire']!=sha256(b'').hexdigest()
                cursor = {'last':last-1,'empty':last}.get(mode,-1)
                assert x['cursor']==(last if status==200 and mode!='get' else cursor)
    live = read('fixed-http.json')
    _,cases=loopback()
    assert set(live)==SDKS
    for rows in live.values():
        assert set(rows)=={k+'/full' for k,v in cases.items() if v['original']} | {
            'typed/suffix','partial/suffix','typed/tenant','root-open/json','root-open/suffix',
            'agent-open/json','agent-open/full','cut-delta/json','cut-delta/full',
            'partial-label/json','partial-label/suffix'}
        verify(rows,cases)


def readers():
    m = read('manifest.json')
    old = read(PRIOR/'manifest.json')
    assert m['standalone'].keys()==old['standalone'].keys()
    assert all(v==sha(ROOT/k) for k,v in m['standalone'].items())
    assert {k for k,v in m['standalone'].items() if old['standalone'][k]!=v} == {
        'tools/serve_responses/stream_client.'+ext for ext in ('py','mjs')}
    assert m['archive_sha256']=='d8a4e8923f8a86268bdb9c3b85d5084bf60d79fbdb588885232d1032c71d6dfa'
    assert m['unit_python'][-3].startswith('Ran 121 tests') and m['unit_python'][-1]=='OK'
    assert {'ℹ tests 115','ℹ pass 115','ℹ fail 0','ℹ skipped 0'} <= set(m['unit_node'])
    assert old['typescript_strict']=='pass' and not m['mock_external_requests']
    path = HERE.parent/'serve-responses-business-20261109/business-01/probabilities-replay.wire'
    original = [json.loads(x[6:]) for x in path.read_text().splitlines() if x.startswith('data: {')]
    assert original==read('probability.json')['events']
    results = json.loads(gzip.decompress((HERE/'outcomes.json.gz').read_bytes()))
    assert set(results)=={'old','old-scores','archive','archive-scores'}
    totals={}
    for version,runs in results.items():
        scores = version.endswith('-scores')
        previous = version.startswith('old')
        suite = probabilities() if scores else clients()
        assert set(runs)==SDKS and len(suite)==(18 if scores else 66)
        n=ok=0
        for sdk,observations in runs.items():
            assert set(observations)==set(suite)
            for name,row in suite.items():
                base = name.removesuffix('-resume').removesuffix('-recover')
                lookup = name.endswith('-recover')
                saved = json.loads(row['saved'])
                valid = base in ({'complete','cut'} if scores else GOOD)
                if previous:
                    valid = scores or base not in ('root-open','root-cut','bad-reasoning')
                cursor = max(1,row['after'])
                if valid and not lookup:
                    cursor = 9 if scores else 12 if base in ('wait','wait-open') else 14
                expected = [saved['status'] if valid else 'rejected',row['id'],
                            ['POST','GET'] if lookup else ['POST'],cursor]
                if valid:
                    expected.append(['call_client'] if base in ('wait','wait-open') else [])
                    if 'text' in row['request']:
                        expected.append('{"id":9007199254740993}' if saved['id']=='resp_typed' else None)
                modes = observations[name]
                assert set(modes)==({'sync','asynchronous'} if sdk.startswith('python-') else {'node'})
                for result in modes.values():
                    assert result==expected,(version,sdk,name,result,expected)
                    n+=1
                    ok+=valid
        totals[version]=(ok,n-ok)
    assert totals=={'old':(570,90),'old-scores':(180,0),'archive':(180,480),'archive-scores':(60,120)}
    print('34 native tests, 22 paired records x 6 views, 90 SDK HTTP reads, 236 unit tests',totals)


if __name__=='__main__':
    builds()
    storage()
    readers()
