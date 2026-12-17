"""Replay captured nonstandard SDK requests through loopback gateways to a CPU peer."""
from hashlib import sha256
import json
import os
from pathlib import Path
import base64
from http.client import HTTPConnection
import time
import sys
from unittest import mock

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0,str(root))
from tools.serve_recovery import test_gateway_nginx as peer
from tools.serve_audit import stored_write_matrix as matrix

captures = Path(sys.argv[1]).resolve()
out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(parents=True, mode=0o700)
os.environ['Q4T_TEST_OUTPUT_DIR'] = str(out)
native = Path(os.environ['Q4T_INGRESS']).resolve(strict=True)
nginx = Path(os.environ['Q4T_TEST_NGINX']).resolve(strict=True)
wire = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'wire.json.gz')
routes = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'routes.json')
cases = {routes[i]['uri']:json.loads(wire['guard-'+str(i)+'.wire']) for i in (0,6,9,14,15,18,19,20)}
for mode, binary in (('native',native), ('optional',nginx)):
    probe = dict(binary=sha256(binary.read_bytes()).hexdigest(),clients={},closed=False)
    fixture = peer.NginxTests()
    fixture.setUpClass()
    try:
        with mock.patch.object(peer,'NGINX',nginx):
            stack = fixture.stack = peer.Stack(fixture.output,
                                               native_ingress=native if mode=='native' else None)
        try:
            fixture.ready()
            class Capture(stack.servers[0].RequestHandlerClass):
                def application_path(self, method):
                    return method=='POST' and self.path in cases

                def application(self, method):
                    fields = lambda name: self.headers.get_all(name, [])
                    assert self.headers['X-Q4T-Gateway-Token']==stack.token
                    assert self.headers['X-Q4T-Client-Id']=='alpha'
                    if fields('Transfer-Encoding') == ['chunked']:
                        body = bytearray()
                        while True:
                            n = int(self.rfile.readline(128).strip(), 16)
                            assert 0 <= n <= 16384-len(body)
                            body.extend(self.rfile.read(n))
                            assert self.rfile.read(2)==b'\r\n'
                            if not n:
                                break
                    else:
                        n = int(self.headers.get('Content-Length','0'))
                        assert 0 <= n <= 16384
                        body = self.rfile.read(n)
                    count = fields('X-Stainless-Retry-Count')
                    log.append(dict(path=self.path, beta=fields('OpenAI-Beta'), count=count,
                                    media=fields('Content-Type'), sha256=sha256(body).hexdigest()))
                    stack.response_headers = [('X-Should-Retry','false')]
                    self.response(409 if count==['1'] else 503, cases[self.path])

            for server in stack.servers:
                server.RequestHandlerClass = Capture
            for name in ('node-7.47.0','python-3.55.1'):
                log, results = [], []
                rows = json.loads((captures/(name+'.json')).read_bytes())['reports']['async']
                for row in rows:
                    index = row['index']
                    uri = routes[index]['uri']
                    if uri not in cases:
                        continue
                    request = row['attempts'][1]
                    assert request['url']=='https://q4t.invalid'+uri and request['method']=='POST'
                    headers = {'Authorization':'Bearer '+'A'*40, 'Connection':'close'}
                    for key, field in [('Content-Type','media'),('X-Stainless-Retry-Count','count'),
                                       ('OpenAI-Beta','beta')]:
                        if request[field]:
                            headers[key], = request[field]
                    conn = HTTPConnection('127.0.0.1',stack.value['policy']['listen_port'],timeout=4)
                    try:
                        conn.request('POST',uri,base64.b64decode(request['body'],validate=True),headers)
                        reply = conn.getresponse()
                        parsed = json.loads(reply.read())
                        results.append([index, reply.status, parsed['error']['code'],
                                        reply.headers.get_all('x-should-retry',[])])
                    finally:
                        conn.close()
                    time.sleep(.16)
                probe['clients'][name] = dict(upstream=log,reports=results)
                print(mode,name,len(log),results,flush=True)
        finally:
            fixture.tearDown()
            probe['closed'] = stack.process.poll() is not None
    finally:
        fixture.tearDownClass()
    (out/(mode+'.json')).write_text(json.dumps(probe))
