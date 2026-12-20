"""Read every cache header on the wire with a private nginx or native ingress."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import time
from unittest import mock

root = Path.cwd()
sys.path.insert(0, str(root))
from tools.serve_recovery import test_gateway_nginx as peer
from tools.serve_gateway.test_gateway import optional_nginx_binary
from tools.serve_startup_memory.native_pool_stage import verify_device_lease

fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
verify_device_lease(fd)
rows = []
for mode in ('nginx', 'native'):
    native = mode == 'native'
    case = peer.NginxTests()
    case.setUpClass()
    try:
        binary = None if native else optional_nginx_binary()
        with mock.patch.object(peer, 'NGINX', binary):
            stack = case.stack = peer.Stack(case.output, native_ingress=Path(os.environ['Q4T_INGRESS']) if native else None)
        try:
            case.ready()
            assert not stack.ssl_context
            policy = stack.value['policy']
            for value in ('no-store', None, 'no-cache'):
                stack.response_headers = [('Cache-Control', value)] if value else []
                for key in ('A','B'):
                    time.sleep(.11)
                    conn = HTTPConnection(policy['listen_host'], policy['listen_port'], timeout=5)
                    try:
                        target = '/v1/chatkit/sessions/cksess_sample/status'
                        conn.request('GET', target, headers={'Authorization':'Bearer '+key*40,
                                                             'OpenAI-Beta':'chatkit_beta=v1'})
                        response = conn.getresponse()
                        response.read()
                        upstream = stack.application_requests[-1]
                        client = 'alpha' if key == 'A' else 'beta'
                        assert upstream['client'] == client and upstream['path'] == target
                        assert upstream['openai_beta'] == 'chatkit_beta=v1' and response.status == 200
                        rows.append(dict(entry=mode, client=client, upstream=value, status=response.status,
                                         headers=response.headers.get_all('cache-control')))
                    finally:
                        conn.close()
        finally:
            case.tearDown()
    finally:
        case.tearDownClass()
verify_device_lease(fd)
print(json.dumps(rows,indent=2))
