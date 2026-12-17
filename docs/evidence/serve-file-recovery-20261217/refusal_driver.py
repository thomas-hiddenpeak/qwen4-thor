"""Private loopback with the native Files fixture and the actual TLS ingress."""
import json,os,sys,subprocess
from pathlib import Path
w=Path(__file__).resolve().parent
root=w.parents[1]
e=root/'docs/evidence'/w.name
sys.path.insert(0,str(root))
cfg=json.loads(Path(os.environ['Q4T_SDK_PLAN']).read_bytes())
out=w/sys.argv[1]
out.mkdir(mode=0o700)
os.environ.update(Q4T_FILES_HOST=str(w/'host'),Q4T_FILES_INGRESS=str(w/'q4t-ingress'),
    Q4T_TEST_OUTPUT_DIR=str(out),PYTHONDONTWRITEBYTECODE='1')
from tools.serve_responses.test_files_transport import Stack,certificates
cert=out/'certs'
certificates(cert)
server=Stack(out/'shared',cert,native=True,tls=True,prefix='/receipt',json_limit=65536)
try:
    ca=str(cert/'ca.pem')
    os.environ['NODE_EXTRA_CA_CERTS']=ca
    initial=dict(filename='a.txt',mime_type='text/plain',bytes=3,purpose='user_data')
    status,payload=server.request('POST','/v1/uploads',json.dumps(initial),
                {'Idempotency-Key':'original','Content-Type':'application/json'})
    assert status==200
    upload=json.loads(payload)
    data=json.dumps(dict(url=f'https://127.0.0.1:{server.port}/receipt/v1',
                         ca=ca,owner=server.key,id=upload['id'])).encode()
    checks={}
    for tag,sdk in cfg['sdks'].items():
        if len(sys.argv)>2 and tag not in sys.argv[2:]:continue
        cmd=[sdk,'-IB',e/'refusal.py'] if tag.startswith('python') else [cfg['node'],e/'refusal.mjs',sdk,tag[5:]]
        res=subprocess.run(cmd,cwd=root,input=data,capture_output=True,timeout=42)
        (out/(tag+'.log')).write_bytes(res.stderr+res.stdout)
        res.check_returncode()
        row=checks[tag]=json.loads(res.stdout)
        assert row['version']==tag.split('-',1)[1] and len(row['events'])==4
        assert [event['error'] for event in row['events']]==['idempotency_key_conflict']*3+['stored_write_outcome_unknown']
        assert all((r['retry'],r['should_retry'],r['status'])==('0','false',409) for r in row['events'])
        print(tag,len(row['events']),flush=True)
    code,page=server.request('GET','/v1/files')
    assert code==200 and not json.loads(page)['data'] and server.error is None
finally:
    server.close()
assert not server.thread.is_alive() and server.backend.poll()==0 and server.entry.poll() is not None
records=[json.loads(p.read_bytes())['record'] for p in (out/'shared/objects').glob('*.json') if not p.name.startswith('.')]
assert len(records)==2 and sum(r['id'].startswith('storedkey_') for r in records)==1
state=next(r['data'] for r in records if r['id']==upload['id'])
assert not state['parts'] and not state['received_bytes']
(out/'check.json').write_text(json.dumps(dict(checks=checks,upload=upload,listed=json.loads(page),
     parts=state['parts'],records=len(records),model_starts=0,closed=True),indent=2)+'\n')
