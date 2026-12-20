"""Audit recorded client work offline or regenerate it with the pinned SDKs."""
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
sys.path.insert(0, str(HERE))
from cases import cases

VERSIONS = ('python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0')
PRIOR = HERE.parent / 'serve-tool-wire-decimal-20261221'
DATA = HERE / 'observed.json.gz'


def receipts():
    old, new = [json.loads((d/'readback.json').read_bytes()) for d in (PRIOR, HERE)]
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in new['files'].items() if old['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('d.mts','mjs','py')]
    return dict(old=old, new=new)


def collect(sdk, work, rows, packages=None):
    packages = packages or receipts()
    sample = json.dumps(rows).encode()
    def test(key):
        branch, version = key
        root = work/branch
        cmd = ([sdk[version], '-IB', HERE/'client.py', root] if version.startswith('python-')
               else ['node', HERE/'client.mjs', root, sdk[version]])
        return json.loads(subprocess.check_output(cmd, input=sample, timeout=90))

    result = {}
    for label, pack in packages.items():
        for file, expected in pack['files'].items():
            assert sha256((work/label/file).read_bytes()).hexdigest() == expected
            if label == 'new':
                assert sha256((ROOT/file).read_bytes()).hexdigest() == expected
    keys = [(branch, v) for branch in packages for v in VERSIONS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (branch,v), run in zip(keys, pool.map(test, keys), strict=True):
            result.setdefault(branch, {})[v] = run
    return result


def expected_operation(label,row,beta,version):
    append = row['mode']=='append'
    target = '/v1/conversations/'+row['owner']+'/items' if append else '/v1/responses'
    query = ['beta=true'] if beta else []
    target += '?' + '&'.join(query) if query else ''
    key = 'lookup-'+label
    sent = [['POST',target,key,row['body']]]
    if row['expected']=='local':
        return sent
    if row['mode'] in ('get','resume'):
        if row['mode']=='resume':
            options = ['starting_after=0','stream=true']
            if version.startswith('node-'):
                options.reverse()
            query = options+query if version.startswith('python-2.') else query+options
        tail = '?'+'&'.join(query) if query else ''
        sent.append(['GET','/v1/responses/'+row['rid']+tail,None,None])
    else:
        sent.append(['POST',target,key,dict(row['body'],q4t_replay_only=True)])
    return sent


def verify(records, samples):
    assert records['archives']=={k:v['final_archive_sha256'] for k,v in receipts().items()}
    pairs = {('beta-' if beta else '')+name:(row,beta) for name,row in samples['rows'].items()
             for beta in ([False] if row['mode']=='append' else [False,True])}
    assert len(pairs)==142
    counts,methods = Counter(),Counter()
    def same(left,right):
        # Booleans, strings, absent fields and array order all contribute
        # to the operation. Allow only object key order to vary here.
        assert json.dumps(left,sort_keys=True)==json.dumps(right,sort_keys=True)
    for version in VERSIONS:
        old,new = (records[s][version] for s in ('old','new'))
        assert old['version']==new['version']==version.split('-')[1]
        for mode in (['node'] if version.startswith('node-') else ['sync','async_']):
            assert new[mode].keys()==old[mode].keys()==pairs.keys()
            for label,(row,beta) in pairs.items():
                prior,now = old[mode][label],new[mode][label]
                outcome,sent,start,end,value = now
                assert outcome==row['expected'],(version,label,outcome)
                assert prior[0]==('manual' if outcome=='local' else outcome)
                same(prior[1:],now[1:])
                same(sent,expected_operation(label,row,beta,version))
                counts[outcome]+=1
                methods['writes']+=1
                if len(sent)==2:
                    methods[sent[1][0]]+=1
                assert start==([0,False] if row['mode'] in ('get','resume') else [None,False])
                if row['mode']=='resume':
                    assert end==([28,True] if outcome=='answer' else [2,False])
                else:
                    assert start==end
                if outcome=='receipt':
                    assert value==[t['call_id'] for t in row['body']['items']]
                elif outcome=='answer':
                    same(value,row['answer'])
                elif outcome=='quality':
                    same(value,dict(publication_revision=795))
                elif outcome=='pending':
                    assert value==row['rid']
                else:
                    assert value is None
    assert counts==dict(answer=100,quality=40,receipt=50,protocol=420,pending=40,local=590,
                        stored_write_outcome_unknown=90,idempotency_key_conflict=90)
    print('1420 pairs',dict(counts),dict(methods))


def review(samples):
    # The first version accepted an impossible parent reference and used
    # the known ID to return the video answer even after a local change.
    parent = samples['rows']['video/get']
    owner = parent['body']['conversation']
    good = dict(parent['body'],conversation=dict(id=owner))
    bad = dict(parent['body'],conversation=dict(id=owner,previous_response_id='resp_other'))
    rows = dict(exact=dict(parent,body=good),extra=dict(parent,changed=bad))
    packages = dict(first=json.loads((HERE/'first.json').read_bytes()),new=receipts()['new'])
    file = HERE/'review.json.gz'
    if len(sys.argv)==3:
        records = collect(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]),
                          dict(samples,rows=rows),packages)
        records['archives'] = {k:v['final_archive_sha256'] for k,v in packages.items()}
    else:
        records = json.loads(gzip.decompress(file.read_bytes()))
    assert records['archives']=={k:v['final_archive_sha256'] for k,v in packages.items()}
    for version in VERSIONS:
        for mode in (['node'] if version.startswith('node-') else ['sync','async_']):
            for name, row in rows.items():
                for beta in (False,True):
                    label = ('beta-' if beta else '')+name
                    old, new = [records[k][version][mode][label] for k in packages]
                    sent = expected_operation(label,row,beta,version)
                    assert old==['answer',sent,[0,False],[0,False],row['answer']]
                    expected = old if name=='exact' else ['local',sent[:1],[0,False],[0,False],None]
                    assert new==expected
    if len(sys.argv)==3:
        file.write_bytes(gzip.compress(json.dumps(records,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    print('40 parent controls, 20 stopped before GET')


if __name__=='__main__':
    rows=cases()
    if len(sys.argv)==3:
        records=collect(json.loads(Path(sys.argv[1]).read_bytes()),Path(sys.argv[2]),rows)
        records['archives']={k:v['final_archive_sha256'] for k,v in receipts().items()}
        verify(records,rows)
        DATA.write_bytes(gzip.compress(json.dumps(records,sort_keys=True,separators=(',',':')).encode(),mtime=0))
    else:
        assert len(sys.argv)==1
        verify(json.loads(gzip.decompress(DATA.read_bytes())),rows)
    review(rows)
