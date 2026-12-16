"""Observe both gateway implementations with a private CPU-only backend."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
import unittest

root, native, nginx, folder = (Path(i).resolve() for i in sys.argv[1:])
os.umask(0o077)
folder.mkdir(exist_ok=False)
os.environ['Q4T_TEST_OUTPUT_DIR'] = str(folder)
sys.path.insert(0,str(root))
from tools.serve_recovery import test_gateway_nginx as fixture

fixture.NGINX = nginx
field = 'Idempotency-Key'
report = {}


class RoundTrip(fixture.NginxTests):
    binary = None

    def setUp(self):
        self.stack = fixture.Stack(self.output, native_ingress=self.binary)

    def test_retry_field(self):
        self.ready()
        observed = []
        context = self.stack
        handler = context.servers[0].RequestHandlerClass
        assert handler is context.servers[1].RequestHandlerClass
        application = handler.application
        def capture(peer, method):
            observed.append([method, peer.path, peer.headers.get_all(field) or []])
            return application(peer, method)
        handler.application = capture
        post = handler.do_POST
        def generation(peer):
            if peer.path == '/v1/chat/completions':
                observed.append(['POST', peer.path, peer.headers.get_all(field) or []])
            return post(peer)
        handler.do_POST = generation
        chat = '/v1/chat/completions/chatcmpl-test'
        conv = '/v1/conversations/conv_repeat'
        rows = []
        kind = 'native' if self.binary else 'nginx'
        def call(method,path,headers,expected,forwarded):
            with self.subTest(impl=kind,method=method,path=path,extra=headers):
                n = len(observed)
                h = http.client.HTTPConnection('127.0.0.1',context.value['policy']['listen_port'],timeout=5)
                try:
                    h.putrequest(method,path)
                    h.putheader('Authorization','Bearer '+'A'*40)
                    body = b'{}' if method=='POST' else b''
                    h.putheader('Content-Type','application/json')
                    h.putheader('Content-Length',str(len(body)))
                    for k,v in headers:h.putheader(k,v)
                    h.endheaders(body)
                    resp = h.getresponse()
                    resp.read()
                    rows.append(dict(method=method,path=path,headers=headers,status=resp.status,
                                     received=observed[n:]))
                    self.assertEqual(resp.status,expected)
                    self.assertEqual(observed[n:], [] if expected!=200 else [[method,path,forwarded]])
                finally:
                    h.close()
        event = '/v1/agents/sessions/agent_session_one/events'
        env = '/v1/agents/environments'
        headers = [(field,'q4t-project-event-03'),('OpenAI-Beta','agents=v1')]
        for path in (event,env,chat,'/v1/conversations',conv,conv+'/items',
                     conv+'/items?include%5B%5D=message.input_image.image_url'):
            call('POST',path,headers,200,['q4t-project-event-03'])
            call('POST',path,headers[1:],200,[])
        for method,path in [('GET',env),('POST','/v1/agents/sessions'),
                            ('GET',conv),('GET',chat),('GET',conv+'/items'),('POST','/v1/chat/completions'),('POST','/v1/responses')]:
            call(method,path,headers,200,[])
        report[kind]=dict(cases=rows,sha256=hashlib.sha256((self.binary or nginx).read_bytes()).hexdigest())
        (folder/'probe.json').write_text(json.dumps(report,indent=2)+'\n')


class Native(RoundTrip):
    binary = native


suite = unittest.TestSuite(cls('test_retry_field') for cls in (RoundTrip,Native))
result=unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful() or result.testsRun!=2 or result.skipped:
    sys.exit(1)
