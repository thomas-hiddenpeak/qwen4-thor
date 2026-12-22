from pathlib import Path
import json
import os
import subprocess
import sys


def collect(root, work, sdk, port):
    a = json.loads((work/'http-065555/result.json').read_bytes())
    b = json.loads((work/'restart-065800/result.json').read_bytes())
    original = {x['name']:x for x in a['requests']}
    stored = {x['name']:x for x in b['requests']}
    assert stored['gone']['status']==404
    data = dict(rid=original['stored']['body']['id'],version=original['version-2']['body'],
                request=original['stored']['request'],expected=str(a['revision']))
    if not port:
        data['mock']=stored['stored-after-delete']['body']
    results = {}
    for version, package in json.loads(sdk.read_bytes()).items():
        cmd = ([package,'-IB',work/'stored.py',root] if version.startswith('python-') else
               ['node',work/'stored.mjs',root,package])
        p=subprocess.run([*cmd,str(port)],cwd=root,stdout=subprocess.PIPE,input=json.dumps(data).encode(),
                         env={k:v for k,v in os.environ.items() if not k.upper().startswith('OPENAI_')},timeout=25)
        if p.returncode:
            print('FAILED',version,flush=True)
            continue
        row=json.loads(p.stdout)
        assert row['sdk']==version
        results[version]=row
        print('PASS',version,flush=True)
    return results


if __name__=='__main__':
    stage=Path(__file__).resolve().parent
    assert len(collect(stage.parents[1],stage,Path(sys.argv[1]),0))==6
