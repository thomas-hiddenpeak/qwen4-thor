"""Regression for hosted tools in archived discovery results."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from cases import fixture,wire

SECOND = '09ff0beb2d0e79181bbba34129a9a22b6ac28bd1ceeb0c002c0fbfa5ef28222a'
RESULT = HERE/'hosted.json.gz'


def examples():
    samples = fixture()
    base = {row['name']:row for row in samples['rows']}
    out = []
    for kind in ('tool_search_output','additional_tools'):
        for family in ('file_search','web_search'):
            for variant,number in [('same','17.0'),('changed','17.01'),('rounded','17.00000000000000001')]:
                row = deepcopy(base[f'append/{kind}/match'])
                def tools(value):
                    if family=='file_search':
                        return [dict(type=family,vector_store_ids=['vs_a'],
                                     filters=dict(type='eq',key='rank',value=value))]
                    return [dict(type=family,search_content_types=['image'],image_settings=dict(max_results=value))]
                page = json.loads(row['raw'])
                page['data'][0]['tools'] = tools('@number@')
                row['saved'][0]['tools'] = tools(17)
                row.update(name=f'{kind}/{family}/{variant}',raw=wire(page,number),valid=variant=='same')
                out.append(row)
    return dict(rows=out,capabilities=samples['capabilities'])


def capture(work,sdk):
    from verify import VERSIONS
    versions = {}
    sample = json.dumps(examples()).encode()
    for side in ('second','new'):
        archive = work/(side+'.tar.gz')
        versions[side] = dict(sha256=sha256(archive.read_bytes()).hexdigest())
        with tarfile.open(archive) as tar:
            files = [e for e in tar if e.isfile()]
            assert len(files)==8 and all(tar.extractfile(e).read()==(work/side/e.name).read_bytes() for e in files)
    def run(job):
        side,v = job
        cmd = [sdk[v],'-IB',HERE/'read.py',work/side] if v.startswith('python-') else [
            'node',HERE/'read.mjs',work/side,sdk[v]]
        return json.loads(subprocess.check_output(cmd,input=sample,timeout=90))
    jobs = [(s,v) for s in versions for v in VERSIONS]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (s,v),result in zip(jobs,pool.map(run,jobs),strict=True):
            versions[s][v] = result
    RESULT.write_bytes(gzip.compress(json.dumps(versions,sort_keys=True,separators=(',',':')).encode(),mtime=0))


def check():
    from verify import VERSIONS,request
    versions = json.loads(gzip.decompress(RESULT.read_bytes()))
    assert versions['second']['sha256']==SECOND
    assert versions['new']['sha256']==json.loads((HERE/'readback.json').read_bytes())['final_archive_sha256']
    counts = Counter()
    rows = examples()['rows']
    for v in VERSIONS:
        old,new = (versions[side][v] for side in ('second','new'))
        assert old['version']==new['version']==v.split('-')[1]
        for mode in (['node'] if v.startswith('node-') else ['sync','async_']):
            assert old[mode].keys()==new[mode].keys()=={row['name'] for row in rows}
            for row in rows:
                name = row['name']
                current,prior = new[mode][name],old[mode][name]
                ok = row['valid']
                assert prior[1:]==current[1:]==[request(row,v),None,None]
                assert current[0]==('ok' if ok else 'read'),(v,mode,name,current[0])
                missed = mode!='node' and name.endswith('/rounded')
                assert prior[0]==('ok' if ok or missed else 'read'),(v,mode,name,prior[0])
                counts['accepted' if ok else 'rejected'] += 1
                counts['misconfirmed'] += int(missed)
    print('hosted discovery controls',dict(counts))


if __name__=='__main__':
    if len(sys.argv)==3:
        capture(Path(sys.argv[2]),json.loads(Path(sys.argv[1]).read_bytes()))
    check()
