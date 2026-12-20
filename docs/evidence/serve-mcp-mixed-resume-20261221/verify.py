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
PRIOR = HERE.parent / 'serve-mcp-review-submission-20261221'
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
    controls = json.dumps(dict(baseline=True,rows=baseline(rows))).encode()
    def test(key):
        branch, version = key
        root = work/branch
        cmd = ([sdk[version], '-IB', HERE/'client.py', root] if version.startswith('python-')
               else ['node', HERE/'client.mjs', root, sdk[version]])
        return json.loads(subprocess.check_output(cmd, input=controls if branch=="old" else sample, timeout=120))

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




def baseline(samples):
    return {k:v for k,v in samples['rows'].items() if k.endswith('/key')}


def expected_operation(label,row,beta,version):
    target = '/v1/responses'
    query = ['beta=true'] if beta else []
    target += '?' + '&'.join(query) if query else ''
    key = 'lookup-'+label
    sent = [['POST',target,key,row['body']]]
    if row['expected'] in ('local','cursor'):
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
             for beta in (False, True)}
    assert len(pairs)==656 and len(baseline(samples))==6
    counts, methods = Counter(), Counter()
    for version in VERSIONS:
        data = records['new'][version]
        old = records['old'][version]
        assert data['version']==old['version']==version.split('-')[1]
        for mode in (['node'] if version.startswith('node-') else ['sync','async_']):
            assert data[mode].keys()==pairs.keys()
            assert old[mode]==dict.fromkeys(baseline(samples),'unverified')
            for label,(row,beta) in pairs.items():
                stage = row['expected']
                before = [row.get('position'),False]
                after = before
                value = None
                if stage in ('approved','denied'):
                    proposal = row['source']['review'][0]['proposal']
                    value = [row['rid'],proposal['id'],proposal['arguments'],
                             'completed' if stage=='approved' else 'failed']
                    if row['mode']=='resume':
                        after = [12,True]
                sent = expected_operation(label,row,beta,version)
                actual = data[mode][label]
                assert json.dumps(actual,sort_keys=True)==json.dumps([stage,sent,before,after,value],sort_keys=True), (
                    version,mode,label,stage,actual[0],len(actual[1]),actual[2:4],[r[1] for r in actual[1]])
                counts[stage] += 1
                methods['writes'] += 1
                if len(sent)==2:
                    methods['replay_only' if sent[1][0]=='POST' else row['mode']] += 1
    print('60 baseline,',sum(counts.values()),'candidate',dict(counts),dict(methods))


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
        from native_check import verify_native
        verify_native(rows)
        subprocess.run(['node',HERE/'native_reader.mjs',ROOT],check=True)
