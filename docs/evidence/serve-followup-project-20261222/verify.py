"""Check the same project and operation on each Responses input page."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys
from urllib.parse import parse_qsl, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KEY = runpy.run_path(str(ROOT/'docs/evidence/serve-tool-key-inputs-20261222/verify.py'))
VERSIONS = KEY['PRIOR']['VERSIONS']


def sample():
    row = KEY['BUILD']['cases']()['allow/captured']
    assert row['calls']==5 and len(row['pages'])==4 and row['outcome']=='answer'
    return row


def collect(sdk, root=ROOT):
    assert set(sdk)==set(VERSIONS)
    payload = KEY['canonical'](sample())
    def run(name):
        cmd = ([sdk[name],'-IB',HERE/'client.py',root] if name.startswith('python-')
               else ['node',HERE/'client.mjs',root,sdk[name]])
        return json.loads(subprocess.check_output(cmd,cwd=root,input=payload,timeout=60))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(VERSIONS,pool.map(run,VERSIONS),strict=True))



def expected_headers(tag,case,index,before):
    normal = ['original','first',None]
    start = 0 if case=='environment-initial' else 3 if case.endswith('page') else 1
    if not before or index<start:
        return normal
    if case.startswith('defaults'):
        return ['other','second',None]
    if case in ('values','headers-page'):
        return ['original','second',None]
    if case.startswith('transport') or (case.startswith('environment') and tag.startswith(('python-3','node-7'))):
        return ['original','first','other']
    return normal


def check_route(sample,requests,route,beta,tag,case,before):
    drift = False
    for i,(method,path,key,body,*headers) in enumerate(requests):
        assert headers==expected_headers(tag,case,i,before),(tag,case,i)
        drift |= headers!=['original','first',None]
        target = '/record/v1/responses'
        query = {'beta':'true'} if beta else {}
        if route=='key' and i==0:
            assert method=='POST' and key==sample['key']
            assert KEY['canonical'](body)==KEY['canonical'](dict(sample['body'],q4t_replay_only=True))
        else:
            assert method=='GET' and key is None and body is None
            target += '/'+sample['rid']
            if i:
                target += '/input_items'
                query.update(limit=str(sample['limit']),order='asc')
                if i>1:
                    query['after'] = sample['pages'][i-2]['last_id']
        uri = urlsplit(path)
        assert not (uri.scheme or uri.netloc or uri.fragment)
        assert uri.path==target and sorted(parse_qsl(uri.query,keep_blank_values=True))==sorted(query.items())
    return drift


def check(before):
    data = sample()
    records = json.loads(gzip.decompress((HERE/('before.json.gz' if before else 'after.json.gz')).read_bytes()))
    assert set(records)==set(VERSIONS)
    outcomes,requests = Counter(),Counter()
    for tag,entry in records.items():
        python = tag.startswith('python-')
        modes = ['sync','async_'] if python else ['node']
        assert set(entry)=={'version',*modes} and entry['version']==tag.split('-')[1]
        cases = ['control','defaults','defaults-page','environment-initial','environment','environment-page','lost']
        cases += ['transport','transport-page'] if python else ['values','headers-page']
        for mode in modes:
            assert len(entry[mode])==len(cases)*4
            for case in cases:
                for route in ('key','id'):
                    for version in ('normal','beta'):
                        status,trace = entry[mode]['/'.join([route,version,case])]
                        if case=='lost':
                            assert status=='lost' and len(trace)==4
                        elif not before and case.startswith('transport'):
                            assert status=='stopped' and len(trace)==(1 if case=='transport' else 3)
                        else:
                            assert status=='delivered' and len(trace)==5
                        drift = check_route(data,trace,route,version=='beta',tag,case,before)
                        outcomes['changed' if drift else status]+=1
                        requests.update(row[0] for row in trace)
    assert outcomes==(dict(changed=220,delivered=100,lost=40) if before else dict(delivered=256,stopped=64,lost=40))
    assert requests==dict(POST=180,GET=1580 if before else 1388)
    print('original' if before else 'current',dict(outcomes),dict(requests))
    return records


def business(sdk):
    previous = runpy.run_path(str(HERE.parent/'serve-followup-structured-20261222/verify.py'))
    samples = previous['BUILD']['cases']()
    records = previous['collect'](samples,sdk)
    previous['check'](samples,records)
    previous['check_sdk_proposals'](records)
    assert records==json.loads(gzip.decompress(previous['DATA'].read_bytes()))


if __name__=='__main__':
    check(True)
    after = check(False)
    if len(sys.argv)==2:
        sdk = json.loads(Path(sys.argv[1]).read_bytes())
        assert collect(sdk)==after
        business(sdk)
    elif len(sys.argv)!=1:
        raise SystemExit('Optionally pass an SDK path table under an exclusive lease')
