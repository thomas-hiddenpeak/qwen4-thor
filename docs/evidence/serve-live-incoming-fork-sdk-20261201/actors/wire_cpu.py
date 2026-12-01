"""Verify the actual body, accessor, owner key and return type of each scoped call over local TLS."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import hashlib
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import threading
import uuid

here=Path(__file__).resolve().parent
root=here.parents[1]
sys.path.insert(0,str(root))
from tools.serve_realtime.ingress_fixture import certificate
from tools.serve_service.package import save

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        self.connection.settimeout(4)
        v=self.server
        size=int(self.headers['content-length'])
        assert 0<size<=32768
        body=self.rfile.read(size)
        assert json.loads(body)==v.body and self.path==v.path
        key=self.headers['authorization']
        role=next(r for r,k in v.keys.items() if key=='Bearer '+k)
        code=v.success if role=='alpha' else 404
        raw=(json.dumps(v.success_body).encode() if code==201 else b'') if code<300 else b'{"error":{"code":"object_not_found","message":"Unknown call","type":"invalid_request_error","param":null}}'
        trace='req-'+uuid.uuid4().hex
        v.observed.append(dict(role=role,status=code,bytes=len(raw),path=self.path,trace=trace,
          version=self.headers['x-stainless-package-version'],lang=self.headers['x-stainless-lang'],
          request_sha256=hashlib.sha256(body).hexdigest(),reply_sha256=hashlib.sha256(raw).hexdigest()))
        self.send_response(code); self.send_header('content-type','application/json')
        self.send_header('content-length',str(len(raw)));self.send_header('x-request-id',trace)
        self.end_headers();self.wfile.write(raw)
def client(rt,sdk,arg):
    program=([rt,'-I','-B',here/'controls.py'] if sdk.startswith('python') else [arg.get('node','node'),here/'controls.mjs',rt])
    p=subprocess.run(program,input=json.dumps(dict(arg,sdk=sdk)),text=True,capture_output=True,timeout=20,
        env={**os.environ,'NODE_EXTRA_CA_CERTS':arg['ca'],'NO_PROXY':'*'})
    if p.returncode:
        loc=re.findall(r'controls\.(?:py|mjs)(?:", line |:)(\d+)',p.stderr)
        raise ValueError(f'{sdk} {arg["family"]} {arg["action"]} failed in reader at {loc}')
    return json.loads(p.stdout)
def main():
    out=here/sys.argv[1]
    out.mkdir(mode=0o700)
    versions=json.loads((root.parent/'agent-history-sdk-src/build/live-call-sdk/issued-03/plan.json').read_bytes())['sdks']
    tls=certificate(out/'tls')
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(tls['certificate'],tls['key'])
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        server.keys={r:secrets.token_hex(32) for r in ('alpha','beta')}
        t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
        base='https://127.0.0.1:'+str(server.server_address[1])+'/v1'
        passed,failed=[],[]
        for sdk,rt in versions.items():
            for family,op,body in (('live','fork',dict(transport=dict(type='webrtc',sdp='v=0\r\n'),
                            session=dict(store=False))),('live','accept',{'session':{'type':'live','model':'qwen3.8-flash-next'}}),
                    ('realtime','accept',{'type':'realtime','model':'qwen3.8-flash-next','audio':{'input':{'turn_detection':None}}}),
                    ('realtime','refer',{'target_uri':'tel:+12025550143'})):
                handle=('live_' if family=='live' else 'rtc_')+uuid.uuid4().hex
                server.body=body
                server.path='/v1'+('/live/sessions/' if family=='live' else '/realtime/calls/')+handle+'/'+op
                server.success=201 if op=='fork' else 200
                server.success_body=dict(session={'id':'live_'+uuid.uuid4().hex},transport={'type':'webrtc','sdp':'v=0\r\n'})
                for role in ('beta','alpha'):
                    server.observed=[]
                    try:
                        res=client(rt,sdk,dict(base=base,ca=tls['certificate'],key=server.keys[role],role=role,family=family,
                            action=op,id=handle,body=body,expected=server.success if role=='alpha' else 404))
                        row=res['row']
                        assert len(server.observed)==1 and all(row[k]==v for k,v in server.observed[0].items())
                        assert row['mode']==('generic' if family=='live' and sdk in ('python-2.8.1','python-2.33.0','node-6.34.0') else 'resource')
                        assert res['created']==(server.success_body if row['status']==201 else None)
                        passed.append(row)
                    except Exception as exc:
                        failed.append(dict(sdk=sdk,family=family,action=op,role=role,error=str(exc),observed=server.observed))
                save(out/'rows.json',dict(passed=passed,failed=failed,model_starts=0,production_requests=0))
        server.shutdown();t.join(2)
        assert not t.is_alive() and len(passed)==48 and not failed,(len(passed),failed)
        print('48 stock SDK TLS fixture observations, no model starts or production requests',flush=True)
if __name__=='__main__':main()
