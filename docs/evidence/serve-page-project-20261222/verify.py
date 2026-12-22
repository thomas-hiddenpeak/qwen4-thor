"""Use the observed container and Files records in the same six SDK transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
CONTAINER=runpy.run_path(str(HERE.parent/'serve-container-observation-20261220/verify.py'))
FILES=runpy.run_path(str(HERE.parent/'serve-files-page-identity-20261220/verify.py'))
VERSIONS=CONTAINER['TAGS']


def sample():
    container=next(c for c in CONTAINER['CASES'] if c['name']=='same-name')
    files=next(c for c in FILES['CASES'] if c['name']=='smaller')
    assert len(container['plan'])==2 and [s for s,body in files['plan']]==[200,503,200]
    # Change the owner, address or application headers independently and in combination.
    shared=['control','key','base','owner','headers','dynamic','environment','initial','all','lost']
    return dict(container=container,files=files,shared=shared,reduce=['reduce-headers','reduce-all'],
                python=['transport'],node=['values'],extra_python=['reduce-transport'])


def collect(sdk):
    assert set(sdk)==set(VERSIONS)
    payload=json.dumps(sample()).encode()

    def run(tag):
        cmd=([sdk[tag],'-IB',HERE/'client.py'] if tag.startswith('python-') else
             ['node',HERE/'client.mjs',sdk[tag]])
        return json.loads(subprocess.check_output(cmd,cwd=ROOT,timeout=60,input=payload))

    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(VERSIONS,pool.map(run,VERSIONS),strict=True))


def regress(sdk):
    def one(kind):
        if kind=='container':
            actual=CONTAINER['collect'](sdk)
            CONTAINER['verify'](actual)
            assert actual==json.load(gzip.open(CONTAINER['HERE']/'observed.json.gz'))
        else:
            actual=FILES['replay'](sdk,FILES['SOURCE'])
            FILES['verify'](FILES['saved'](FILES['HERE']/'before.json.gz'),actual)
            assert actual==FILES['saved'](FILES['HERE']/'after.json.gz')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(one,('container','files')))
    print('882 container results and 486 Files results unchanged')


def check_get(data,tag,route,name,index,record,before):
    container=route=='container'
    fault=name.removeprefix('reduce-')
    changed=before and index>=(2 if name.startswith('reduce-') else 1)
    rotated=changed and container
    moved=rotated and fault in ('all','base','dynamic')
    owner=rotated and fault in ('all','owner')
    key=not (rotated and fault in ('all','key'))
    header=changed and fault in ('all','headers','values')
    extra=(changed and fault=='transport' or before and tag.startswith(('python-3','node-7'))
           and (fault=='initial' or rotated and fault=='environment'))
    host,target,*fields=record
    url=urlsplit(target)
    path=('/next/v1/' if moved else '/record/v1/')+('containers' if container else 'files')
    assert not (url.scheme or url.netloc or url.fragment)
    assert url.path==path and host==('other.invalid' if moved else 'q4t.invalid')
    assert fields==[key,'other' if owner else 'original','other' if owner else 'one',
                    'other' if header else 'first','other' if extra else None]
    query=dict(limit=100,order='desc') if container else dict(data['files']['query'])
    if index:
        query['after']=json.loads(data[route]['plan'][0][1])['last_id']
    if index==2:
        query['limit']//=2
    assert sorted(parse_qsl(url.query,keep_blank_values=True))==sorted((k,str(v)) for k,v in query.items())
    return moved or owner or not key or header or extra


def check(before):
    data=sample()
    saved=json.load(gzip.open(HERE/('before.json.gz' if before else 'after.json.gz')))
    assert set(saved)==set(VERSIONS)
    totals={'container':Counter(),'files':Counter()}
    for tag,result in saved.items():
        python=tag.startswith('python-')
        modes=['sync','async_'] if python else ['node']
        assert result['version']==tag.split('-')[1] and set(result)=={'version',*modes}
        cases=data['shared']+data['python' if python else 'node']
        extra=data['reduce']+(data['extra_python'] if python else [])
        for mode in modes:
            rows=result[mode]
            assert len(rows)==2*len(cases)+len(extra)
            for route,count in totals.items():
                files=route=='files'
                for name in cases+(extra if files else []):
                    outcome,seen,trace=rows[route+'/'+name]
                    if name=='lost':
                        assert outcome=='lost' and len(trace)==2
                    elif not before and name.endswith('transport'):
                        assert outcome=='stopped' and len(trace)==(2 if name=='reduce-transport' else 1)
                    else:
                        assert outcome=='ok' and len(trace)==(3 if files else 2)
                    wanted=data['files']['seen'] if files else [data['container']['key']]
                    assert seen==(wanted if outcome=='ok' else wanted[:int(files)])
                    changed=[check_get(data,tag,route,name,i,row,before) for i,row in enumerate(trace)]
                    count['changed' if any(changed) else outcome]+=1
                    count['gets']+=len(trace)
    assert totals['container']==(dict(changed=80,ok=20,lost=10,gets=220) if before
                                 else dict(ok=92,stopped=8,lost=10,gets=212))
    assert totals['files']==(dict(changed=63,ok=65,lost=10,gets=404) if before
                             else dict(ok=112,stopped=16,lost=10,gets=380))
    print('original' if before else 'current',totals)
    return saved


if __name__=='__main__':
    check(True)
    after=check(False)
    if len(sys.argv)==2:
        sdk=json.loads(Path(sys.argv[1]).read_bytes())
        assert collect(sdk)==after
        regress(sdk)
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path table under an exclusive lease')
