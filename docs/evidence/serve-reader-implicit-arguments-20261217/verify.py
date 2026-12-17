"""Reconcile original, first candidate and published readers with the host planner."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import gzip
import json
import sys

here=Path(__file__).resolve().parent
root=here.parents[2]
sys.path[:0]=[str(here),str(root)]
from cases import cases
from tools.ci.client_handoff import FILES

def read(p):
    raw=p.read_bytes()
    return json.loads(gzip.decompress(raw) if p.suffix=='.gz' else raw)


def readers(data):
    previous=read(here.parent/'serve-chat-file-sources-20261217/readback.json')
    new=read(here/'readback.json')
    assert previous['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert new['files']=={k:sha256((root/k).read_bytes()).hexdigest() for k in FILES}
    assert [k for k in FILES if previous['files'][k]!=new['files'][k]]==new['changed']==list(FILES[-2:])
    assert data['trial_package']['previous_archive_sha256']==previous['final_archive_sha256']
    assert data['trial_package']['final_archive_sha256']!=new['final_archive_sha256']
    source=here.parent/'serve-invocation-type-20261217'
    link=read(here/'link.json')
    baseline=read(source/'native.json')
    assert link['inputs']==1156 and link['engine']==baseline['engine']
    assert link['source_manifest']==baseline['source_manifest']
    assert link['probe_source']==sha256((here/'probe.cpp').read_bytes()).hexdigest()
    assert link['linked']==read(source/'unit.json.gz')['link']['linked']
    tests=data['final_tests']
    assert 'Ran 203 tests' in tests['py'] and tests['py'].strip().endswith('OK')
    assert all(marker in tests['mjs'] for marker in ['# pass 195\n','# fail 0\n','# skipped 0\n'])
    assert 'test_live_schema_replacement_and_recursion' in data['trial_tests']['py']
    assert 'FAILED (errors=1)' in data['trial_tests']['py']
    assert 'not ok' in data['trial_tests']['mjs'] and '# fail 1\n' in data['trial_tests']['mjs']


def check(data):
    primary,extra=list(cases()),list(cases(True))
    wire=primary+extra
    assert data['wire']==sha256(json.dumps(wire,sort_keys=True).encode()).hexdigest()
    native={r['name']:r for r in data['native']}
    assert [r['name'] for r in wire]==list(native) and len(native)==177
    assert sum(r['accepted'] for r in native.values())==96
    assert native['eager-absent-1']['parameters']==dict(type='object',properties={},required=[],additionalProperties=False)
    assert native['eager-recursive-missing']['parameters']['required']==['n','child']
    assert not native['eager-recursive-missing']['accepted'] and native['eager-recursive-null']['accepted']
    assert all(not native['eager-'+k]['strict'] for k in ('open-0','unknown','unknown-nested','bad-target'))
    sdks={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for phase,standard,boundary in [('before','before','before-extra'),('initial','after','trial-extra'),
                                     ('verified','final','final-extra')]:
        results=Counter()
        for suite,samples in [(standard,primary),(boundary,extra)]:
            assert data[suite].keys()==sdks
            for sdk,rows in data[suite].items():
                modes=['node'] if sdk.startswith('node') else ['sync','async']
                wanted=[(mode,c) for mode in modes for c in samples]
                for row,(mode,sample) in zip(rows,wanted,strict=True):
                    assert row['mode']==mode and row['name']==sample['name']
                    assert row['sent']==[['GET','/v1/responses/'+sample['id'],s,'0'] for s in (False,True)]
                    answer=row['outcomes']
                    assert len(answer)==2 and answer[0]==answer[1]
                    assert answer[0] in ('ok','Function arguments differ from declaration')
                    results[native[row['name']]['accepted'],answer[0]=='ok']+=2
        expected={(True,True):1920,(False,False):1620}
        if phase=='before':
            expected.update({(False,False):340,(False,True):1280})
        if phase=='initial':
            expected.update({(True,True):1740,(True,False):180})
        assert results==expected,(phase,results)


if __name__=='__main__':
    data=read(here/'results.json.gz')
    readers(data)
    check(data)
    print('L1: 177 native default decisions, 3540 SDK reads per version, 1280 mismatches corrected, 398 reader tests')
