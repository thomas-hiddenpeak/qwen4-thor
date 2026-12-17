"""Check both gateways reject ambiguous counter metadata before dispatch."""
from pathlib import Path
from unittest import mock
import http.client,json,os,sys
w=Path(__file__).resolve().parent
sys.path.insert(0,str(Path.cwd()))
from tools.serve_recovery import test_gateway_nginx as peer
os.environ['Q4T_TEST_OUTPUT_DIR']=str(w/'malformed')
counter='X-Stainless-Retry-Count'
tests=[[(counter,'0'),(counter.lower(),'1')],[(counter,'1,2')],
       [(counter,'1'),('Connection',counter)],[(counter,'1'),('Trailer',counter)]]
out={}
for mode in ('native','optional'):
    fixture=peer.NginxTests()
    fixture.setUpClass()
    try:
        with mock.patch.object(peer,'NGINX',Path(os.environ['Q4T_TEST_NGINX'])):
            ingress=Path(os.environ['Q4T_INGRESS']) if mode=='native' else None
            s=fixture.stack=peer.Stack(fixture.output,native_ingress=ingress)
        try:
            fixture.ready()
            codes=out[mode]=[]
            for method,target in [('POST','/v1/batches'),('DELETE','/v1/conversations/conv_one')]:
                for fields in tests:
                    c=http.client.HTTPConnection('127.0.0.1',s.value['policy']['listen_port'],timeout=5)
                    try:
                        c.putrequest(method,target)
                        c.putheader('Authorization','Bearer '+'A'*40)
                        c.putheader('Content-Length','0')
                        for k,v in fields:c.putheader(k,v)
                        c.endheaders()
                        res=c.getresponse()
                        codes.append(res.status)
                        res.read()
                    finally:c.close()
            print(mode,codes,len(s.application_requests),flush=True)
            assert not s.application_requests and codes==[400]*8
        finally:fixture.tearDown()
    finally:fixture.tearDownClass()
(w/'invalid.json').write_text(json.dumps(out)+'\n')
