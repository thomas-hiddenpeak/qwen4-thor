"""Run local SDKs through two real entry points to a 503 then 409 CPU fixture."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest import mock

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path.insert(0,str(root))
from tools.serve_recovery import test_gateway_nginx as peer
from tools.serve_audit import stored_write_matrix as matrix

paths = json.loads(Path(sys.argv[1]).read_bytes())
out = Path(sys.argv[2]).resolve()
assert (root/'build').resolve() in out.parents
out.mkdir(parents=True, mode=0o700)
os.environ['Q4T_TEST_OUTPUT_DIR'] = str(out)
native = Path(os.environ['Q4T_INGRESS']).resolve(strict=True)
nginx = Path(os.environ['Q4T_TEST_NGINX']).resolve(strict=True)
wire = matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES, 'wire.json.gz')
routes = matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES, 'routes.json')
cases = {routes[i]['uri']:json.loads(wire['guard-'+str(i)+'.wire']) for i in (13,14,15)}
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
                    def fields(name):
                        return self.headers.get_all(name, [])
                    count = fields('X-Stainless-Retry-Count')
                    status = 409 if count==['1'] else 503
                    log.append(dict(path=self.path, method=method, beta=fields('OpenAI-Beta'),
                                    count=count, length=fields('Content-Length'),
                                    coding=fields('Transfer-Encoding'), status=status))
                    stack.response_headers = [('X-Should-Retry','false')] if status==409 else []
                    body = cases[self.path] if status==409 else dict(error=dict(code='fixture_busy'))
                    self.response(status,body)

            for server in stack.servers:
                server.RequestHandlerClass = Capture
            for name in ('node-7.47.0','python-3.42.1','python-3.55.1'):
                exe = paths['sdks'][name]
                log = []
                args = ([exe,'-IB',here/'empty.py'] if name.startswith('python-') else
                        [paths['node'],here/'empty.mjs',exe])
                data = dict(sdk=name,port=stack.value['policy']['listen_port'])
                result = subprocess.run(args,input=json.dumps(data).encode(),capture_output=True,timeout=30)
                if result.returncode:
                    (out/(mode+'-'+name+'.err')).write_bytes(result.stderr)
                    raise RuntimeError(name)
                probe['clients'][name] = dict(upstream=log,reports=json.loads(result.stdout))
                print(mode,name,len(log),flush=True)
        finally:
            fixture.tearDown()
            probe['closed'] = stack.process.poll() is not None
    finally:
        fixture.tearDownClass()
    (out/(mode+'.json')).write_text(json.dumps(probe))
