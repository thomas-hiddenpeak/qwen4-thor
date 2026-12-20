"""Observe cache policy on a persistent backend connection and on private native TLS."""
from contextlib import closing
import hashlib
from http.client import HTTPConnection, HTTPSConnection
import json
import ssl
import time


def run(front, ca, keys, model, out, get, proc, ingress, port, token):
    rows = []
    beta = 'chatkit_beta=v1'
    base = '/v1/chatkit/sessions'
    connections = {}
    result = dict(status='INCOMPLETE', requests=rows)

    def save():
        (out/'business.json').write_text(json.dumps(result, indent=2)+'\n')

    def call(name, method, target, data=None, *, tenant='alpha', selector=beta, public=False,
             retry=None):
        assert len(rows) < 20 and proc.poll() is None and ingress.poll() is None
        conn = tls if public else direct
        time.sleep(.12)
        if public:
            headers = {'Authorization':'Bearer ' + keys[tenant]}
        else:
            headers = {'X-Q4T-Client-Id':tenant,
                       'X-Q4T-Gateway-Token':token if tenant in keys else 'private-invalid-token'}
            if target == base:
                issuer = hashlib.sha256(keys[tenant].encode()).hexdigest()
                headers['Authorization'] = 'Q4T-Issuer ' + issuer
        if selector:
            headers['OpenAI-Beta'] = selector
        if retry is not None:
            headers['X-Stainless-Retry-Count'] = str(retry)
        body = json.dumps(data).encode() if data is not None else None
        if body is not None:
            headers['Content-Type'] = 'application/json'
        conn.request(method, target, body, headers)
        channel = connections.setdefault(conn.sock.getsockname(), len(connections)+1)
        res = conn.getresponse()
        wire = res.read(1 << 20)
        assert len(wire) < 1 << 20
        row = dict(name=name, tenant=tenant, method=method, target=target, code=res.status,
                   transport='tls' if public else 'backend', channel=channel,
                   cache=res.headers.get_all('cache-control') or [], selector=selector,
                   allow=res.getheader('allow'), retry=retry, retry_hint=res.getheader('x-should-retry'))
        rows.append(row)
        parsed = json.loads(wire)
        if res.status >= 400:
            row['error'] = parsed['error']['code']
        if method == 'GET' and target.startswith(base) and res.status == 200:
            assert set(parsed) == {'object','id','status','expires_at'}
            row['current'] = parsed
        if target.startswith(base) and method == 'POST' and res.status == 200:
            row['grant'] = dict(id=parsed['id'], status=parsed['status'], expires_at=parsed['expires_at'],
                                issued=parsed['client_secret'].startswith('cksec_'))
        save()
        return parsed

    ctx = ssl.create_default_context(cafile=str(ca))
    with closing(HTTPConnection('127.0.0.1', port, timeout=6)) as direct, \
         closing(HTTPSConnection('127.0.0.1', front, context=ctx, timeout=6)) as tls:
        agent = call('agent', 'POST', '/v1/agents', {'model':model}, selector='agents=v1', public=True)
        request = dict(user='cache-policy', workflow={'id':agent['id']})
        grant = call('issue', 'POST', base, request)
        session = base + '/' + grant['id']
        status = session + '/status'
        call('active', 'GET', status)
        call('unrelated', 'GET', '/v1/models', selector=None)
        call('before', 'GET', status)
        call('cancel', 'POST', session+'/cancel', {})
        call('after', 'GET', status)
        call('tls-status', 'GET', status, public=True)
        call('no-beta', 'GET', status, selector=None)
        call('query', 'GET', status+'?extra=1')
        call('other', 'GET', status, tenant='beta')
        call('method', 'GET', session+'/cancel')
        call('retry', 'POST', base, request, retry=1)
        call('unauthorized', 'GET', status, tenant='unknown')
        call('tls-other', 'GET', status, tenant='beta', public=True)
        call('archive', 'DELETE', '/v1/agents/'+agent['id'], selector='agents=v1', public=True)
    assert get('/readyz')[0] == 200 and proc.poll() is None and ingress.poll() is None
    result['status'] = 'CAPTURED'
    save()
    return result
