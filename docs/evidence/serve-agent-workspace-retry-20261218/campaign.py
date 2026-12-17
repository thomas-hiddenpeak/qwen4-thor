"""Bounded loopback TLS checks for workspace and session persistence."""
import concurrent.futures
import contextlib
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
root = Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_responses.test_files_transport import Stack, certificates

def load(path):
    return json.loads(path.read_bytes())

def save(path,value):
    with path.open('x') as f:
        json.dump(value,f,indent=2)

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(mode=0o700)
sdk = load(Path(sys.argv[1]))
ids = load(Path(sys.argv[3])/'info.json')
source = Path(sys.argv[3])/'objects'
selected = sorted(sys.argv[4:] or sdk['sdks'])
cert = out/'cert'
certificates(cert)
with (root/'docs/evidence/serve-eval-client-contract-20261207/matrix.csv').open() as f:
    methods = {(r['sdk'],r['method'],'/v1'+r['path']):r['sdk_access'] for r in csv.DictReader(f)}
root_env = '/v1/agents/environments'
root_session = '/v1/agents/sessions/'+ids['session_id']
artifact = root_session+'/artifacts/'+ids['id']
files = root_env+'/'+ids['environment_id']+'/files'
paths = dict(prewarm=root_env,file=files,session=root_session,artifact=artifact)
bodies = dict(prewarm=dict(environment=dict(type='openai_hosted')),
              file=dict(type='inline',path='/workspace/change',data='eA=='))
checks = []
results = dict(seed=ids, paths=paths, bodies=bodies, checks=checks, sdks=selected,
               binary=digest(os.environ['Q4T_FILES_HOST']), ingress=digest(os.environ['Q4T_FILES_INGRESS']))
servers = []

def raw(server, method, path, status, *, peer=False, data=None, retry=None, key=None, code=None):
    headers = {'OpenAI-Beta':'agents=v1', 'Content-Type':'application/json'}
    if key:
        headers['Idempotency-Key'] = key
    if retry is not None:
        headers['X-Stainless-Retry-Count'] = str(retry)
    if peer:
        headers['Authorization'] = 'Bearer '+server.other_key
    result, wire = server.request(method,path,json.dumps(data) if data else None,headers)
    item = dict(method=method,path=path,status=result,peer=peer,key=key,retry=retry,
                wire=wire.decode())
    checks.append(item)
    print(method,path[:44],result,flush=True)
    assert result==status, (item, status)
    if code:
        assert json.loads(wire)['error']['code']==code
    return wire

def program(name):
    p = sdk['sdks'][name]
    python = name.startswith('python-')
    cmd = [p,'-IB',here/'client.py'] if python else [sdk['node'],here/'client.mjs',p]
    access = methods[name,'POST',root_env]
    args = dict(paths=paths, bodies=bodies, cases=list(paths),sdk=name,access=access,
                sessions='https://127.0.0.1:'+str(hist.port),
                workspaces='https://127.0.0.1:'+str(work.port),
                token=hist.key,ca=str(cert/'ca.pem'), **ids)
    assert hist.key==work.key
    res=subprocess.run(cmd,input=json.dumps(args).encode(),capture_output=True,timeout=50,
                       env=dict(os.environ,NODE_EXTRA_CA_CERTS=args['ca']))
    if res.returncode:
        (out/(name+'.err')).write_bytes(res.stderr)
        print('failed',name,res.returncode,flush=True)
        return False
    save(out/(name+'.json'),json.loads(res.stdout))
    print('passed',name,flush=True)
    return True

@contextlib.contextmanager
def stack(label,environment=False):
    dest = out/label
    opts = dict(environment_fixture=environment,history_objects=source)
    with contextlib.closing(Stack(dest,cert,json_limit=65536,**opts)) as s:
        servers.append(s)
        yield s

completed = []
try:
    with stack('history') as hist, stack('workspaces',True) as work:
        before = raw(hist,'GET',root_session,200)
        assert raw(hist,'GET',artifact+'/content',200)==b'q4t'
        previous = raw(work,'GET',files,200)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            completed = list(pool.map(program,selected))
        assert raw(hist,'GET',root_session,200)==before
        assert raw(hist,'GET',artifact+'/content',200)==b'q4t'
        assert raw(work,'GET',files,200)==previous
        if all(completed):
            rows=[r['prewarm']['result'] for name in selected
                  for r in load(out/(name+'.json'))['reports'].values()]
            assert len(set(rows))==len(rows)
            listing=json.loads(raw(work,'GET',root_env+'?limit=50',200))
            assert {r['id'] for r in listing['data']}==set(rows) | {ids['environment_id']}
        raw(hist,'DELETE',artifact,404,peer=True)
        raw(hist,'DELETE',artifact,200,retry=0)
        raw(hist,'GET',artifact,404)
        raw(hist,'DELETE',root_session,200)
        raw(hist,'GET',root_session,404)
        raw(work,'POST',files,201,data=bodies['file'],retry=0)
        assert b'change' in raw(work,'GET',files,200)
        unknown='stored_write_outcome_unknown'
        for key, peer in [(None,False),('unused',False),(selected[0]+'-async',True)]:
            raw(work,'POST',root_env,409,data=bodies['prewarm'],retry=1,key=key,peer=peer,code=unknown)
        raw(work,'POST',root_env,409,data=dict(environment=dict(type='openai_hosted',files=[])),
            key=selected[0]+'-async',retry=1,code='idempotency_key_conflict')
        assert all(completed)
finally:
    results['stopped']=[dict(core=s.backend.poll(),entry=s.entry.poll(),error=str(s.error)) for s in servers]
    save(out/'checks.json',results)
assert all(s.backend.poll()==0 and s.entry.poll() is not None and not s.error for s in servers)
