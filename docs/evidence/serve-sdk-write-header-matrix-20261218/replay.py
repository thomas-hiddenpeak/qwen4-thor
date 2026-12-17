from pathlib import Path
import sys,json,subprocess,hashlib,concurrent.futures,gzip
here=Path(__file__).resolve().parent
root=here.parents[2]
if len(sys.argv)!=3:
    raise SystemExit('Expected a local SDK path map and a fresh build subdirectory')
w=Path(sys.argv[2]).resolve()
if (root/'build').resolve() not in w.parents:
    raise SystemExit('Use a new subdirectory of build/')
w.mkdir(mode=0o700,parents=True,exist_ok=False)
sys.path.insert(0,str(root))
from tools.serve_audit.creation_recovery_matrix import bound_record,EVIDENCE
sdk=json.loads(Path(sys.argv[1]).read_bytes())
folder=EVIDENCE/'serve-environment-sdk-20261130'
data=(folder/'issued-six-sdk-wire.json').read_bytes()
assert hashlib.sha256(data).hexdigest()==json.loads((folder/'issued-six-sdk.json').read_bytes())['wire_sha256']
live=json.loads(data)
stage='serve-agent-session-retry-20261218'
wire=bound_record(EVIDENCE,stage,'wire.json.gz')
requests=bound_record(EVIDENCE,stage,'requests.json.gz')
business=bound_record(EVIDENCE,stage,'observation.json.gz')['after']['business']
rows={r['name']:r for r in business['requests']}
def program(name):
    lang=name.split('-')[0]
    r,path=live[name],sdk['sdks'][name]
    env,=[a for a in r['requests'] if a['method']=='POST' and a['path']=='/v1/agents/environments' and a['role']=='owner' and a['status']==201]
    args=dict(sdk=name,access=r['mode'],session=business['session'],cases=[dict(name='prewarm',
        body=env['body'],key='stable-prewarm',path=env['path'],status=201,reply=json.dumps(env['reply']))])
    for case,tag in [('create','create-1'),('update','update-1'),('cancel','cancel-1'),('unseen','new-key'),('tool','result-1')]:
        row=rows[tag]
        args['cases'].append(dict(name=case,body=json.loads(requests[tag+'.request']),reply=wire[tag+'.wire'],
            path=row['path'],key=row['key'],status=row['status']))
    cmd=[path,'-IB',here/'agent.py'] if lang=='python' else [sdk['node'],here/'agent.mjs',path]
    result=w/(name+'.json')
    p=subprocess.run(cmd,input=json.dumps(args).encode(),capture_output=True,timeout=35)
    if p.returncode:
        (w/(name+'.err')).write_bytes(p.stderr)
        print('failed',name,p.stderr.decode()[-340:],flush=True)
        return
    assert json.loads(p.stdout)['version']==name.split('-')[1]
    result.write_bytes(p.stdout)
    print('passed',name,flush=True)
with concurrent.futures.ThreadPoolExecutor(6) as pool:list(pool.map(program,sorted(sdk['sdks'])))
assert all((w/(name+'.json')).is_file() for name in sdk['sdks'])

observed=json.loads(gzip.decompress((here/'agents.json.gz').read_bytes()))
assert {s:json.loads((w/(s+'.json')).read_bytes()) for s in sdk['sdks']}==observed
