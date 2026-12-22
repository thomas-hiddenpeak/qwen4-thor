"""Verify caller-visible Chat token scores and unchanged adjacent counters."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import gzip
import json
import math
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREV = HERE.parent/'serve-chat-generation-fields-20261222'
TAGS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')


def read(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz' else p.read_bytes())


def packages():
    previous,current = [read(d/'readback.json') for d in (PREV,HERE)]
    assert current['previous_archive_sha256']==previous['final_archive_sha256']!=current['final_archive_sha256']
    assert previous['files'].keys()==current['files'].keys() and len(current['files'])==8
    assert sorted(k for k,v in current['files'].items() if previous['files'][k]!=v)==sorted(current['changed'])==[
        'tools/examples/chat_client.py','tools/examples/js/chat_client.mjs',
        'tools/serve_responses/stream_client.mjs','tools/serve_responses/stream_client.py']
    for p,h in current['files'].items():
        assert sha256((ROOT/p).read_bytes()).hexdigest()==h, p


def reference():
    plan = dict(runpy.run_path(str(HERE/'cases.py'))['cases']())
    assert len(plan)==56
    assert sha256(json.dumps(plan).encode()).hexdigest()=='3fbaaf978128466d1f222fcaf0cf8162565f254d2c6fad302aa6e0901ddb553d'
    judge = {}
    for name,row in plan.items():
        family,which,variant = name.split('/')
        raw = json.loads(row['literal'],parse_float=Decimal)
        valid = type(raw) in (int,Decimal) and raw<=0 and math.isfinite(float(raw)) and (raw==0 or float(raw)!=0)
        assert valid==(variant in ('zero','signed','large-zero','ordinary','close','small','large'))
        body = json.loads(row['reply'],parse_float=Decimal)
        events = [json.loads(line[6:],parse_float=Decimal) for line in row['sse'].splitlines()
                  if line.startswith('data: {')]
        assert len(events)==4 and row['sse'].endswith('data: [DONE]\n\n')
        for wire in (body,events[1]):
            item = wire['choices'][0]['logprobs'][family][0]
            score = (item if which=='token' else item['top_logprobs'][0])['logprob']
            assert type(score) is type(raw) and score==raw
        judge[name] = valid
    return judge


def check(side,judge):
    data = read(HERE/(side+'.json.gz'))
    assert set(data)==set(TAGS)
    totals = Counter()
    for tag in TAGS:
        py = tag.startswith('python-')
        modes = ['sync','asynchronous'] if py else ['node']
        assert set(data[tag])=={'tag',*modes} and data[tag]['tag']==tag
        for mode in modes:
            cases = data[tag][mode]
            assert cases.keys()==judge.keys()
            for name,paths in cases.items():
                assert set(paths)==({'metadata'} if mode=='asynchronous' else {'reply','sse','metadata'})
                variant = name.split('/')[-1]
                for path,result in paths.items():
                    assert result is True or type(result) is str and result
                    expected = judge[name]
                    if side=='old':
                        if variant in ('underflow','positive-tiny') and (py or path=='metadata'):
                            expected = True
                        if not py and (variant=='large' or variant=='close' and path!='metadata'):
                            expected = False
                    assert (result is True)==expected,(tag,mode,name,path,result)
                    totals[path]+=1
                    if expected:
                        totals['accepted']+=1
                    if expected!=judge[name]:
                        totals['false_accept' if expected else 'false_reject']+=1
    wanted = Counter(reply=336,sse=336,metadata=560,accepted=616)
    if side=='old':
        wanted.update(false_accept=144,false_reject=40,accepted=104)
    assert totals==wanted, totals
    print(side,totals)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    packages()
    judge = reference()
    for side in ('old','new'):
        check(side,judge)
    assert read(HERE/'adjacent.json.gz')==read(PREV/'new.json.gz')
    print('unchanged generation checks',1188+1242+1980)
