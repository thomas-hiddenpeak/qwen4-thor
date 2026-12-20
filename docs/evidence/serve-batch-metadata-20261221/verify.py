"""Replay the recorded contract comparison, with optional native and SDK checks."""
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from vectors import cases, project

VERSIONS = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}


def verify(data):
    original = cases()
    expected = {k:ok for k,(_,ok) in original.items()}
    assert len(expected)==23 and sum(expected.values())==11
    assert data['native']=={k:200 if ok else 400 for k,ok in expected.items()}
    assert set(data['current'])==set(data['previous'])=={
        f'serve-openapi{suffix}-v1/{route}' for suffix in ('','-bundle')
        for route in ('request','create','lookup','cancel','list')}
    for label,actual in data['current'].items():
        assert actual==expected,label
        assert data['previous'][label]==dict(expected,blank=False,mixed=False,full_blank=False)
    assert set(data['sdk'])==VERSIONS
    for name,observation in data['sdk'].items():
        runtime,version = name.split('-')
        assert observation['version']==version
        assert set(observation)==({'version','sync','async_'} if runtime=='python' else {'version','async_'})
        for mode,values in observation.items():
            if mode!='version':
                assert values=={k:2 if ok else 0 for k,ok in expected.items()}
    print('Batch metadata: native 11/12, 230 contract checks (30 corrected), 110 SDK round trips, 120 local rejections')


def replay(binary, plan, data):
    from surfaces import results
    vectors = cases()
    raw = ''.join(json.dumps(request,ensure_ascii=False)+'\n' for request,_ in vectors.values())
    output = subprocess.check_output([binary],input=raw,text=True,timeout=30)
    assert output.splitlines()==[f"{data['native'][key]} 2592000" for key in vectors]
    assert results(Path.cwd())==data['current']
    settings = json.loads(plan.read_bytes())
    payload = json.dumps({k:[body,project(body)[0],ok] for k,(body,ok) in vectors.items()}).encode()
    for key in VERSIONS:
        sdk = settings['sdks'][key]
        cmd = ([sdk,'-IB',HERE/'python_probe.py'] if key.startswith('python-') else
               [settings['node'],HERE/'node_probe.mjs',sdk])
        assert json.loads(subprocess.check_output(cmd,input=payload,timeout=50))==data['sdk'][key]


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('Run without optimization')
    recorded = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    verify(recorded)
    if len(sys.argv)>1:
        binary,plan = map(Path,sys.argv[1:])
        replay(binary,plan,recorded)
