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
    checks={}
    for tag,sdk in cfg['sdks'].items():
        if len(sys.argv)>2 and tag not in sys.argv[2:]:continue
        data=json.dumps(dict(url=f'https://127.0.0.1:{server.port}/receipt/v1',
                             ca=ca,owner=server.key,tag=tag)).encode()
        cmd=[sdk,'-IB',e/'lookup.py'] if tag.startswith('python') else [cfg['node'],e/'lookup.mjs',sdk,tag[5:]]
        res=subprocess.run(cmd,cwd=root,input=data,capture_output=True,timeout=48)
        (out/(tag+'.log')).write_bytes(res.stderr+res.stdout)
        res.check_returncode()
        row=checks[tag]=json.loads(res.stdout)
        assert row['version']==tag.split('-',1)[1] and len(row['events'])==9
        for action,identity in zip(('file','upload','part'),row['ids'],strict=True):
            group=[r for r in row['events'] if r['key']==tag+'-'+action]
            assert [r['id'] for r in group]==[identity]*3,group
            assert [r['retry'] for r in group]==['0','1','0'],group
            assert [r['query'] for r in group]==['','','q4t_replay_only=true']
            path={'file':'files','upload':'uploads','part':'uploads/'+row['ids'][1]+'/parts'}[action]
            assert all(r['path']=='/receipt/v1/'+path for r in group)
            if action!='upload':assert len(set(r['media'] for r in group))>1
        print(tag,'recovered',len(row['events']),flush=True)
    code,data=server.request('GET','/v1/files')
    listed=json.loads(data)
    assert code==200 and not listed['has_more']
    assert sorted(f['id'] for f in listed['data'])==sorted(row['ids'][0] for row in checks.values())
    assert server.error is None
finally:
    server.close()
assert not server.thread.is_alive() and server.backend.poll()==0 and server.entry.poll() is not None
(out/'check.json').write_text(json.dumps(dict(checks=checks,listed=listed,model_starts=0,closed=True),indent=2)+'\n')
