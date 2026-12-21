"""Offline client replay. No requests leave the in-memory transports."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import gzip
import json
import runpy
import subprocess
import sys


HERE = Path(__file__).resolve().parent
BASE = 'serve-compute-selectors-20261221'
NATIVE = 'serve-compaction-agents-20261221'


def inputs(root,probe):
    cases = runpy.run_path(str(HERE/'cases.py'))['cases']
    native = root / 'docs/evidence' / NATIVE
    rows = list(cases(native/'retained.json'))
    assert len({r['name'] for r in rows})==len(rows)
    if probe:
        rows=[r for r in rows if r['name'] in ('native','wait')]
    return rows


def collect(root, sdk, out, probe, alternate=None):
    paths=json.loads(sdk.read_bytes())
    src=alternate or root/'tools/serve_responses'
    prior=root/'docs/evidence'/BASE
    tags=runpy.run_path(str(prior/'replay.py'))['TAGS']
    rows=inputs(root,probe)
    payload=json.dumps(rows).encode()

    def run(tag):
        cmd=([paths[tag],'-IB',prior/'probe.py',src,'current'] if tag.startswith('python-')
             else ['node',prior/'probe.mjs',src,paths[tag],'current'])
        return json.loads(subprocess.check_output(cmd,input=payload,timeout=80))

    with ThreadPoolExecutor(3) as pool:
        results=dict(zip(tags,pool.map(run,tags),strict=True))
    out.write_bytes(gzip.compress(json.dumps(results,sort_keys=True).encode(),mtime=0))
    return rows,results


def check(rows,results,probe):
    total=0
    for tag,data in results.items():
        assert data['version']==tag.split('-')[1]
        auth=('key',) if tag=='python-2.8.1' else ('key','workload')
        modes=('sync','async_') if tag.startswith('python-') else ('node',)
        for mode in modes:
            group=data[mode]
            expected={}
            for row in rows:
                query=[['beta','true']] if row['beta'] else []
                selector='responses_multi_agent=v1' if row['agent'] else None
                for method in auth:
                    expected[method+'/'+row['name']]=dict(
                        trace=[['POST','/gateway/v1/responses/compact',query,'0',selector]],
                        outcome='reject' if probe else row['want'])
            assert group==expected,(tag,mode,[(k,group.get(k,{}).get('outcome'),v['outcome'])
                                                for k,v in expected.items() if group.get(k)!=v][:10])
            total+=len(group)
    assert total==len(rows)*18
    return total


if __name__=='__main__':
    root,sdk,out=map(Path,sys.argv[1:4])
    old=sys.argv[4]=='before'
    data=collect(root,sdk,out,old,Path(sys.argv[5]) if len(sys.argv)>5 else None)
    print('rows',len(data[0]),'observations',check(*data,old))
