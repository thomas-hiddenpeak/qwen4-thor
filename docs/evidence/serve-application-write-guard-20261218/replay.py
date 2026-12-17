from pathlib import Path
import concurrent.futures
import json
import subprocess
import sys

here=Path(__file__).resolve().parent
versions=json.loads(Path(sys.argv[1]).read_bytes())
source=Path(sys.argv[2])
out=Path(sys.argv[3]).resolve()
assert (Path.cwd()/'build').resolve() in out.parents
out.mkdir(parents=True, mode=0o700)
routes=json.loads((here/'routes.json').read_bytes())
live=json.loads((source/'business.json').read_bytes())
assert live['status']=='PASS' and len(routes)==40
request={r['name']:r for r in live['requests']}
rows=[]
for i,route in enumerate(routes):
    name='guard-'+str(i)
    r=request[name]
    assert r['method']==route['method'] and r['path']==route['uri'] and r['beta']==route['beta']
    assert r['count']==['1'] and r['retry']==['false'] and r['status']==409
    body=(source/(name+'.request')).read_text() if r['method']=='POST' else ''
    assert body==('{}' if r['method']=='POST' else '')
    wire=(source/(name+'.wire')).read_text()
    assert json.loads(wire)['error']['code']=='stored_write_outcome_unknown'
    rows.append(dict(route,status=r['status'],wire=wire,body=body,stop=r['retry'][0]))

def program(name):
    item=versions['sdks'][name]
    program=([item,'-IB',here/'sdk.py'] if name.startswith('python-') else
             [versions['node'],here/'sdk.mjs',item])
    r=subprocess.run(program,input=json.dumps(dict(sdk=name,rows=rows)).encode(),
                     capture_output=True,timeout=76)
    if r.returncode:
        (out/(name+'.err')).write_bytes(r.stderr)
        print('failed',name,flush=True)
        return False
    assert json.loads(r.stdout)['version']==name.split('-')[1]
    (out/(name+'.json')).write_bytes(r.stdout)
    print('passed',name,flush=True)
    return True

with concurrent.futures.ThreadPoolExecutor(6) as pool:
    assert all(list(pool.map(program,sorted(versions['sdks']))))
