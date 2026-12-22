"""Offline checks of the effective project, operation and cursor at each SDK transport."""
from collections import Counter
import gzip
import json
from pathlib import Path
import runpy
from urllib.parse import parse_qsl, urlsplit

HERE=Path(__file__).resolve().parent
SOURCE=runpy.run_path(str(HERE/'collect.py'))
BODY=dict(input='Q',store=True)
LOOKUP=dict(q4t_replay_only=True)
ROUTES={
    'write':('POST','responses',BODY),
    'delete':('DELETE','responses/resp_a',None),
    'recover':('POST','responses',dict(BODY,**LOOKUP)),
    'get':('GET','responses/resp_a',None),
    'resume':('GET','responses/resp_a',None),
    'cancel':('POST','responses/resp_a/cancel',None),
    'stored':('POST','conversations',LOOKUP),
    'eval':('POST','evals',LOOKUP),
}
RESERVED=['key','count','beta']


def operation(wire,op,beta):
    method,target,body,key,flags,retry,credential=wire[:7]
    url=urlsplit(target)
    verb,path,content=ROUTES[op]
    assert method==verb and url.path=='/record/v1/'+path
    assert not (url.scheme or url.netloc or url.fragment)
    expected={'beta':'true'} if beta else {}
    if op=='resume':
        expected.update(starting_after='0',stream='true')
    assert sorted(parse_qsl(url.query,keep_blank_values=True,strict_parsing=True))==sorted(expected.items())
    assert flags==(['responses_multi_agent=v1'] if beta else [])
    assert key==(['chosen'] if content is not None else [])
    assert body==content and retry==['0'] and credential is True


def check(before):
    name='before' if before else 'after'
    with gzip.open(HERE/(name+'.json.gz')) as src:
        runs=json.load(src)
    assert set(runs)==set(SOURCE['TAGS'])
    counts=Counter()
    modes=SOURCE['MODES']+([] if before else RESERVED)
    assert set(SOURCE['ROUTES'])==set(ROUTES) and len(modes)==(7 if before else 10)
    for version,clients in runs.items():
        modern=version.startswith('python-3.')
        assert set(clients)=={'sync','async_'}
        for results in clients.values():
            assert len(results)==14*len(modes)
            for op in ROUTES:
                for beta in ([False] if op in ('stored','eval') else [False,True]):
                    for fault in modes:
                        status,attempts=results[op+('/beta/' if beta else '/ordinary/')+fault]
                        if not before and fault=='transport':
                            assert status=='stopped' and attempts==[]
                        elif modern and fault in RESERVED:
                            assert status=='reserved' and attempts==[]
                        else:
                            assert status==('lost' if fault=='lost' else '404')
                            wire,=attempts
                            operation(wire,op,beta)
                            default=[None]*4 if fault=='absent' else ['one','original','first',None]
                            want=default.copy()
                            if before:
                                if fault=='absent':
                                    want[:2]=['other','other']
                                if fault=='defaults':
                                    want[2]='other'
                                if fault=='transport' or modern and fault=='environment':
                                    want[3]='other'
                            assert wire[7:]==want
                            if default!=want:
                                status='changed'
                        counts[status]+=1
    assert counts==({'changed':392,'404':280,'lost':112} if before else
                     {'404':728,'lost':112,'stopped':112,'reserved':168})
    print(name,dict(counts))


def preflight():
    for stage in ('initial','final'):
        row=json.loads((HERE/(stage+'-preflight.json')).read_bytes())
        assert row['version']=='3.55.1'
        assert row['results']=={f'{mode}/{beta}/{sync}':
                                'allowed' if stage=='initial' or mode=='clean' else 'stopped'
                                for mode in ('count','key','clean')
                                for beta in (False,True) for sync in (False,True)}


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    check(True)
    check(False)
    preflight()
