"""Record the actual upstream HTTP headers with each private entrypoint and CPU peer."""
from pathlib import Path
import hashlib,json,os,sys
from unittest import mock
root=Path.cwd()
sys.path.insert(0,str(root))
from tools.serve_recovery import test_gateway_nginx as peer
from tools.serve_gateway import gateway as gw
from tools.serve_recovery import gateway_config
from tools.serve_recovery.test_gateway import config

w=Path(__file__).resolve().parent
key,count='Idempotency-Key','X-Stainless-Retry-Count'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
mode=sys.argv[1]
assert mode in ('before','after','native')
native=Path(os.environ['Q4T_INGRESS']) if mode=='native' else None
ng=Path(os.environ['Q4T_TEST_NGINX'])
os.environ['Q4T_TEST_OUTPUT_DIR']=str(w/mode)
session='/v1/agents/sessions/agent_session_1'
conv='/v1/conversations/conv_a'
chat='/v1/chat/completions'
both=['/v1/batches','/v1/evals','/v1/evals/eval_one','/v1/evals/eval_one/runs',
      '/v1/files','/v1/uploads','/v1/uploads/upload_a/parts',
      chat,chat+'/chatcmpl-a','/v1/responses','/v1/conversations',conv,conv+'/items',session+'/events']
counts=[chat+'/chatcmpl-a',conv,conv+'/items/item_a']
rows=[]
fixture=peer.NginxTests()
fixture.setUpClass()
try:
    with mock.patch.object(peer,'NGINX',ng):
        stack=fixture.stack=peer.Stack(fixture.output,native_ingress=native)
    try:
        fixture.ready()
        received=[]
        class Capture(stack.servers[0].RequestHandlerClass):
            def application_path(self,method):
                return True
            def application(self,method):
                received.append(dict(method=method,path=self.path,fields={
                    k:self.headers.get_all(k) for k in (key,count) if k in self.headers}))
                super().application(method)
            def response(self,status,body):
                if isinstance(body,dict) and body.get('cpu_fixture') and 'path' in body:
                    stack.response_headers=[('X-Should-Retry','false')]
                    try:
                        return super().response(409,dict(error=dict(code='unknown_fixture')))
                    finally:
                        stack.response_headers=[]
                return super().response(status,body)
        for server in stack.servers:
            server.RequestHandlerClass=Capture
        def drive(method,path,category):
            headers={count:'2',key:'test-receipt'}
            data=b'{}' if method=='POST' else None
            if path.startswith('/v1/agents/'):headers['OpenAI-Beta']='agents=v1'
            if method=='POST' and (path.split('?')[0]=='/v1/files' or path.split('?')[0].endswith('/parts')):
                headers['Content-Type']='multipart/form-data; boundary=cpu-route'
                data=(b'--cpu-route\r\nContent-Disposition: form-data; name="file"; filename="fixture.txt"\r\n'
                      b'Content-Type: text/plain\r\n\r\nactual CPU bytes\r\n--cpu-route--\r\n')
            received.clear()
            status,h,body=stack.request(data,path=path,method=method,extra=headers)
            retry=[v for k,v in h.items() if k.lower()=='x-should-retry']
            rows.append(dict(stage=category,method=method,path=path,status=status,retry=retry,received=list(received)))
            print(method,path,status,list(received[0]['fields']) if received else [],retry,flush=True)
            assert status==409 and body['error']['code']=='unknown_fixture' and retry==['false']
            assert len(received)==1 and received[0]['path']==path
        for p in both:drive('POST',p,'both')
        for p in ['/v1/agents/sessions',session]:drive('POST',p,'count')
        for p in counts:drive('DELETE',p,'count')
        drive('POST','/v1/agents/environments','key')
        for p in ['/v1/files','/v1/uploads','/v1/uploads/upload_a/parts']:
            drive('POST',p+'?q4t_replay_only=true','both')
        for p in [chat+'/chatcmpl-a?q4t_history_id=source',conv+'/items/item_a?include=example']:
            drive('DELETE',p,'count')
        for p in ['/v1/uploads/upload_a/cancel','/v1/uploads/upload_a/complete','/v1/batches/batch_a/cancel',
                  '/v1/responses/resp_one/cancel']:
            drive('POST',p,'none')
        for p in [session,conv,chat+'/chatcmpl-a','/v1/files']:
            drive('GET',p,'none')
    finally:
        fixture.tearDown()
finally:
    fixture.tearDownClass()
(w/(mode+'.json')).write_text(json.dumps(dict(mode=mode,binary=sha(native or ng),
    source=sha(root/'tools/serve_gateway/gateway.py'),rows=rows,cleanup=True),indent=2)+'\n')
