"""Verify the two pinned standalone readers with real SDKs and isolated transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN = HERE.parent/'serve-structured-dispatch-20261220'
PRIOR = HERE.parent/'serve-chat-raw-output-20261221'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
sys.path.insert(0,str(HERE))
from cases import fixtures


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def versions():
    return dict(old=read(PRIOR/'readback.json'),new=read(HERE/'readback.json'))


def collect(work, sdk, rows):
    data = json.dumps(rows).encode()
    result = {}

    def run(tag):
        cmd = ([sdk[tag],'-IB',RUN/'read.py',home] if tag.startswith('python-') else
               ['node',RUN/'read.mjs',home,sdk[tag]])
        values = json.loads(subprocess.check_output(cmd,input=data,timeout=90))
        assert values.pop('tag')==tag
        return tag,values

    for side,info in versions().items():
        home = work/side
        assert digest(work/(side+'.tar.gz'))==info['final_archive_sha256']
        assert all(digest(home/f)==h for f,h in info['files'].items())
        with ThreadPoolExecutor(3) as pool:
            result[side]=dict(sha256=info['final_archive_sha256'],clients=dict(pool.map(run,TAGS)))
    return result


def expected(side, name, row):
    kind = name.split('/')[0]
    mode = row['mode']
    if kind in ('removed','bad-schema'):
        result = 'rejected'
    elif kind in ('failed','incomplete'):
        result = kind
    elif kind in ('original','progress','child'):
        result = 'answer'
    elif kind=='final-refusal':
        result = 'completed'
    else:
        assert kind in ('root','explicit-root','empty','mixed','json-object')
        result = 'answer' if side=='old' else 'completed'
    # GET lookup checks the terminal without marking an interrupted SSE as complete.
    reads = [False] if mode in ('get','key-json') else [True,False] if mode=='lookup' else [True]
    committed = mode in ('stream','numeric') and result!='rejected'
    sequence = (row['last'] if committed else row['after'] if mode=='numeric' else
                1 if mode in ('lookup','stream') else None)
    return [reads,result,committed,sequence]


def verify(values, rows):
    assert len(rows)==150 and sum(r['beta'] for r in rows.values())==75
    versions_used = versions()
    old,new = versions_used['old'],versions_used['new']
    assert old['final_archive_sha256']==new['previous_archive_sha256']!=new['final_archive_sha256']
    assert len(new['files'])==8 and new['files'].keys()==old['files'].keys()
    assert all(digest(ROOT/f)==h for f,h in new['files'].items())
    assert sorted(f for f,h in new['files'].items() if old['files'][f]!=h)==new['changed']==[
        'tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    assert set(values)==set(versions_used)
    totals = {}
    for side,info in versions_used.items():
        assert values[side]['sha256']==info['final_archive_sha256']
        clients = values[side]['clients']
        assert set(clients)==set(TAGS)
        totals[side]=Counter()
        for tag, runs in clients.items():
            assert set(runs)==({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
            for obs in runs.values():
                assert obs.keys()==rows.keys()
                for name,row in rows.items():
                    assert obs[name]==expected(side,name,row),(tag,side,name,obs[name])
                    totals[side][obs[name][1]]+=1
    for side,count in [('old',960),('new',360)]:
        assert totals[side]==dict(answer=count,completed=1080-count,rejected=180,failed=120,incomplete=120)
    print('1500 paired SDK runs, 600 prior unsafe extractions, 360 preserved answers,',
          '120 final refusals, 180 rejected, 240 unsuccessful terminals')


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    rows = fixtures()
    if len(sys.argv)==3:
        work = Path(sys.argv[1]).resolve()
        obs = collect(work,read(Path(sys.argv[2])),rows)
        verify(obs,rows)
        (work/'observations.json.gz').write_bytes(gzip.compress(
            json.dumps(obs,separators=(',',':'),sort_keys=True).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        verify(json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes())),rows)
