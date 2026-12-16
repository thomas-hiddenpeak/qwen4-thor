"""Re-use native error bodies, check actual SDK wire parameters without a server."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from matrix import fixtures, MODEL
CASES='''chat-prediction-missing-type chat-prediction-breakpoint chat-choice-type
chat-choice-subset-unknown chat-choice-subset-duplicate chat-choice-named-custom
chat-selection-legacy chat-selection-different chat-bias-alias completion-bias-alias
completion-candidates-choose-stream completion-candidates-below completion-candidates-selection136
completion-candidates-strings130'''.split()


def requests(reference):
    source=dict(fixtures())
    result={}
    for name in CASES:
        error=reference[name]['native']['response']
        resource=error['error']['code']=='completion_resource_exhausted'
        path='/v1/chat/completions' if name.startswith('chat-') else '/v1/completions'
        body=dict(json.loads(source[name]['raw']), model=MODEL)
        result[name]=dict(body=body, status=503 if resource else 400, path=path, error=error)
    return result


def python_rows(rows):
    result={}
    for name,row in rows.items():
        if name.startswith('completion-') and 'prompt' not in row['body']:
            row=dict(row,body=dict(row['body'],prompt=None))
        result[name]=row
    return result


def check(data,rows):
    assert set(data)=={'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    for key,version in data.items():
        assert key==version['version']
        assert set(version['cases'])==set(rows)
        python=key.startswith('python-')
        expected=python_rows(rows) if python else rows
        if python:
            assert version['missing']==[k for k in rows if expected[k]!=rows[k]]
        for name,item in version['cases'].items():
            ref=expected[name]
            err=ref['error']['error']
            assert item==dict(body=ref['body'],status=ref['status'],code=err['code'],param=err['param']),(key,name,item,ref)


if __name__=='__main__':
    plan=json.loads(Path(sys.argv[1]).read_bytes())
    rows=requests(json.loads((HERE/'after.json').read_bytes()))
    def run(key):
        path=plan['sdks'][key]
        if key.startswith('node-') and len(sys.argv)>2:
            return key,json.loads(Path(sys.argv[2]).read_bytes())[key]
        args=[plan['node'],HERE/'request.mjs',path] if key.startswith('node-') else [path,'-IB',HERE/'request.py']
        cmd=subprocess.run(args,input=json.dumps(rows),capture_output=True,text=True,timeout=60)
        if cmd.returncode:
            print(key,cmd.stderr[-450:],flush=True)
            return key,{}
        return key,json.loads(cmd.stdout)
    with ThreadPoolExecutor(4) as pool:
        results=dict(pool.map(run,plan['sdks']))
    with (HERE/'sdk-verified.json').open('x') as f:json.dump(results,f)
    check(results,rows)
    print(len(results),len(rows),len(results)*len(rows),'mock POSTs, zero retries')
