"""Check the retained SDK GET matrix, prior lookup behavior and source handoff."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import gzip
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = HERE.parent/'serve-recovery-request-binding-20261217'
sys.path[:0] = [str(HERE), str(ROOT)]
from cases import cases, INCLUDE
from tools.ci.client_handoff import FILES


def load(name, directory=HERE):
    data = (directory/name).read_bytes()
    return json.loads(gzip.decompress(data) if name.endswith('.gz') else data)


def check(records, scenarios):
    assert set(records)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                          'node-6.34.0','node-7.47.0'}
    counts=Counter()
    for name, rows in records.items():
        modes=['sync','async'] if name.startswith('python-') else ['node']
        expected=[(mode,case) for mode in modes for case in scenarios]
        assert len(rows)==len(expected)
        for result,(mode,case) in zip(rows,expected):
            assert result['mode']==mode and result['name']==case['name']
            assert result['outcome']==case['outcome']
            counts[result['outcome']]+=1
            attempt,=result['attempts']
            assert attempt['method']=='GET' and attempt['retry']=='0'
            assert attempt['path']=='/v1/responses/'+case['id']
            assert attempt['selector'] is case['selector']
            assert parse_qsl(attempt['query'],keep_blank_values=True)==[('include[]',v) for v in case['include']]
    assert counts==Counter({'completed':50,'queued':10,'in_progress':20,'invalid':100,
                            404:10,429:10,503:10})


def main():
    if not __debug__:
        raise RuntimeError('Verification needs assertions')
    result=load('results.json.gz')
    old,new=load('readback.json',OLD),load('readback.json')
    assert new['previous_archive_sha256']==old['final_archive_sha256']!=new['final_archive_sha256']
    assert new['files']=={k:sha256((ROOT/k).read_bytes()).hexdigest() for k in FILES}
    assert new['changed']==[k for k in FILES if new['files'][k]!=old['files'][k]]==list(FILES[5:])
    shape=(ROOT/'src/server/responses_item_shape.cpp').read_text()
    section=shape.split('Status ParseResponseIncludes(',1)[1].split('};',1)[0]
    for name in INCLUDE:
        assert '"'+name+'"' in section
    assert result['regression']==load('results.json.gz',OLD)['current']['results']
    assert sum(map(len,result['regression'].values()))==350
    assert 'Ran 193 tests' in result['tests']['py'] and result['tests']['py'].strip().endswith('OK')
    assert all(v in result['tests']['mjs'] for v in ('# pass 185\n','# fail 0\n','# skipped 0\n'))
    assert [s.split() for s in result['types'].splitlines()]==[
        ['Version','5.9.3'],['node-6.34.0','0'],['node-7.47.0','0']]
    positive=cases()
    check(result['current'],positive)
    alterations=[('method','POST'),('path','/v1/responses'),('retry','1'),
                 ('selector',True),('query','include[]=extra')]
    for key,value in alterations:
        bad=deepcopy(result['current'])
        bad['python-3.55.1'][0]['attempts'][0][key]=value
        try:
            check(bad,positive)
        except AssertionError:
            continue
        raise ValueError(key)
    print('210 one-shot GET observations, 350 unchanged receipt lookups, 378 reader tests, '
          '2 TypeScript checks and 5 rejected alterations.')


if __name__=='__main__':
    main()
