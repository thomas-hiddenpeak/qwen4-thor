from pathlib import Path
from unittest import mock
import json,os,subprocess,sys
here=Path(__file__).resolve().parent
root=here.parents[2]
if len(sys.argv)!=3:
    raise SystemExit('Expected a local SDK path map and a fresh build subdirectory')
w=Path(sys.argv[2]).resolve()
if (root/'build').resolve() not in w.parents:
    raise SystemExit('Use a new subdirectory of build/')
w.mkdir(mode=0o700,parents=True,exist_ok=False)
sys.path.insert(0,str(root))
from tools.serve_recovery import test_gateway_nginx as peer
os.environ['Q4T_TEST_OUTPUT_DIR']=str(w/'zero-length')
paths=json.loads(Path(sys.argv[1]).read_bytes())
for mode in ('native','optional'):
    fixture=peer.NginxTests()
    fixture.setUpClass()
    try:
        with mock.patch.object(peer,'NGINX',Path(os.environ['Q4T_TEST_NGINX'])):
            ingress=Path(os.environ['Q4T_INGRESS']) if mode=='native' else None
            s=fixture.stack=peer.Stack(fixture.output,native_ingress=ingress)
        try:
            fixture.ready()
            attempts=[]
            class Accepted(s.servers[0].RequestHandlerClass):
                def application(self,method):
                    assert method=='POST' and self.path=='/v1/agents/sessions/agent_session_1/events'
                    data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    assert data==dict(events=[dict(type='agent.session.input.cancel')])
                    assert self.headers['OpenAI-Beta']=='agents=v1'
                    assert self.headers.get_all('Idempotency-Key')==['stable']
                    attempts.append(self.headers.get_all('X-Stainless-Retry-Count', []))
                    self.send_response(202)
                    self.send_header('Content-Length','0')
                    self.send_header('Content-Type','application/json')
                    self.send_header('Connection','close')
                    self.end_headers()
                    self.close_connection=True
            for p in s.servers:p.RequestHandlerClass=Accepted
            config=dict(sdk=paths['sdks']['node-6.34.0'],port=s.value['policy']['listen_port'],fixture='A'*40)
            result=subprocess.run([paths['node'],here/'empty.mjs'],input=json.dumps(config).encode(),
                                  capture_output=True,timeout=15)
            print(mode, attempts, result.returncode,flush=True)
            if result.returncode:
                (w/('empty-'+mode+'.err')).write_bytes(result.stderr)
                result.check_returncode()
            assert attempts==[[] if ingress else ['0'],['1']]
            (w/('empty-'+mode+'.json')).write_text(json.dumps(dict(json.loads(result.stdout),attempts=attempts))+'\n')
        finally:fixture.tearDown()
    finally:fixture.tearDownClass()
