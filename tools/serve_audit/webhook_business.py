"""Exercise a native Webhook endpoint, its TLS subscriber and a stock SDK.

Signing keys exist only in the service, the SDK and the live verifier. Only
fingerprints of one-time key fields are included in the retained HTTP record.
"""
from contextlib import contextmanager
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from queue import Empty, Queue
import ssl
import subprocess
import threading
from urllib.parse import parse_qsl


@contextmanager
def subscriber(cert, key, port=0):
    deliveries = Queue()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers.get('Content-Length', 0))
            if not self.path.startswith('/events/') or not 0 < size <= 65536:
                self.send_error(400)
                return
            raw = self.rfile.read(size).decode()
            headers = {name:self.headers[name] for name in ('webhook-id','webhook-timestamp','webhook-signature')}
            deliveries.put((self.path, raw, headers))
            self.send_response(self.server.reply_status)
            self.send_header('Content-Length','0')
            self.end_headers()

        def log_message(self, *args):
            pass

    with HTTPServer(('127.0.0.1',port), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.reply_status = 202
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield server, deliveries
        finally:
            server.shutdown()
            thread.join()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def actor(sdk, runtime, config, listener, contract, events, stderr):
    language, version = sdk.split('-', 1)
    folder = Path(__file__).parent
    args = ([runtime, '-I', '-B', folder/'webhook_sdk_actor.py'] if language == 'python' else
            ['node', folder/'webhook_sdk_actor.mjs', runtime])
    env = dict(os.environ, NODE_EXTRA_CA_CERTS=config['certificate'])
    env.pop('NODE_TLS_REJECT_UNAUTHORIZED', None)
    server, deliveries = listener
    route = '/events/' + sdk
    url = f'https://127.0.0.1:{server.server_port}' + route
    wires, verified = [], []
    expected_mode = 'generic' if sdk in ('python-2.8.1','python-2.33.0','node-6.34.0') else 'resource'
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=stderr, text=True, env=env) as child:
        def exchange(message):
            child.stdin.write(json.dumps(message) + '\n')
            child.stdin.flush()
            line = child.stdout.readline()
            if not line:
                raise RuntimeError(f'{sdk} exited without a reply')
            return json.loads(line)

        def call(op, verb, path, *, ident=None, params=None, tenant='owner', missing=False):
            params = params or {}
            result = exchange(dict(op=op, verb=verb, path=path, id=ident, params=params, tenant=tenant))
            raw = result['wire']
            assert (raw['method'], raw['path'], raw['mime'], raw['status']) == (
                verb, '/v1'+path, 'application/json', 404 if missing else 200)
            query = sorted((k,str(v)) for k,v in params.items()) if verb == 'GET' else []
            assert sorted(parse_qsl(raw['query'],strict_parsing=True,keep_blank_values=True)) == query
            assert raw['trace'] and all(r['trace'] != raw['trace'] for r in wires)
            method, template, source = contract.check(raw, raw['reply'])
            assert method == verb and source == 'operation'
            body = raw['reply']
            record = dict(raw, tenant=tenant, schema=template)
            if 'signing_secret' in body:
                assert op in ('create','rotate_secret')
                secret = body['signing_secret']
                assert secret.startswith('whsec_') and len(base64.b64decode(secret[6:],validate=True)) == 32
                record['reply'] = {k:v for k,v in body.items() if k != 'signing_secret'}
                record['signing_secret_sha256'] = digest(secret.encode())
                record['full_reply_sha256'] = digest(json.dumps(body, sort_keys=True, separators=(',', ':'),
                                                                ensure_ascii=False).encode())
            wires.append(record)
            if missing:
                assert result['parsed'] is None and body['error']['code'] == 'object_not_found'
                return None
            assert result['parsed'] == body, 'Parsed Webhook resource differs from HTTP response'
            return result['parsed']

        def deliver(status, accepted, revoked):
            server.reply_status = status
            kind = 'response.completed'
            result = call('test','POST',detail+'/test',ident=first['id'],params={'event_type':kind})
            assert result == {'object':'webhook_endpoint.test','event_type':kind,
                              'webhook_endpoint_id':first['id'],'success':True,'status_code':status}
            path, payload, headers = deliveries.get(timeout=4)
            assert path == route
            event = json.loads(payload)
            assert event['object'] == 'event' and event['id'] == headers['webhook-id']
            assert event['type'] == kind and event['data']['id'].startswith('resp_test_')
            timestamp = headers['webhook-timestamp']
            signed = (event['id']+'.'+timestamp+'.'+payload).encode()
            signatures = headers['webhook-signature'].split()
            expected = {'v1,'+base64.b64encode(hmac.digest(base64.b64decode(k[6:]),signed,'sha256')).decode()
                        for k in accepted}
            assert len(signatures) == len(expected) and set(signatures) == expected
            check = exchange(dict(op='verify', tenant='owner', payload=payload, headers=headers,
                                  accepted=accepted, revoked=revoked))
            assert check == dict(event=event['id'],resource=event['data']['id'],type=kind,
                                 accepted=len(accepted),rejected=1+len(revoked))
            verified.append(dict(check, subscriber_status=status, payload=payload, timestamp=timestamp,
                                 payload_sha256=digest(payload.encode()),
                                 request_trace=wires[-1]['trace'], accepted_sha256=[digest(k.encode()) for k in accepted],
                                 revoked_sha256=[digest(k.encode()) for k in revoked]))

        try:
            assert exchange(dict(config,version=version)) == {'version':version,'mode':expected_mode}
            catalog = call('catalog','GET','/webhook_event_types')
            assert catalog == {'object':'list','data':events}
            endpoints = '/webhook_endpoints'
            params = dict(name='Project release results',url=url,event_types=['response.completed'])
            first = call('create','POST',endpoints,params=params)
            ident = first['id']
            assert ident.startswith('whe_') and first['name'] == params['name'] and first['url'] == url
            detail = endpoints+'/'+ident
            initial = first['signing_secret']
            public = {k:v for k,v in first.items() if k!='signing_secret'}
            assert call('retrieve','GET',detail,ident=ident) == public
            call('retrieve','GET',detail,ident=ident,tenant='peer',missing=True)
            assert not call('list','GET',endpoints,tenant='peer')['data']
            extra = call('create','POST',endpoints,params=dict(params,name='Batch release results',event_types=['batch.failed']))
            after = call('list','GET',endpoints,params={'limit':1})
            row, = after['data']
            assert after['has_more'] and row['id'] == after['first_id'] == after['last_id']
            next_page = call('next_page','GET',endpoints,params={'limit':1,'after':row['id']})
            remaining, = next_page['data']
            assert not next_page['has_more'] and {row['id'], remaining['id']} == {ident, extra['id']}
            updated = call('update','POST',detail,ident=ident,params={'name':'Verified project release'})
            assert updated['name'] == 'Verified project release' and updated['id'] == ident
            deliver(202,[initial],[])
            rollover = call('rotate_secret','POST',detail+'/rotate_secret',ident=ident,
                            params={'keep_old_secret_active_for_24_hours':True})['signing_secret']
            assert rollover != initial
            deliver(429,[rollover,initial],[])
            current = call('rotate_secret','POST',detail+'/rotate_secret',ident=ident)['signing_secret']
            assert current not in (rollover,initial)
            deliver(200,[current,initial],[rollover])
            call('delete','DELETE',detail,ident=ident,tenant='peer',missing=True)
            for key in (ident,extra['id']):
                deleted = call('delete','DELETE',endpoints+'/'+key,ident=key)
                assert deleted == {'id':key,'object':'webhook_endpoint.deleted','deleted':True}
                call('retrieve','GET',endpoints+'/'+key,ident=key,missing=True)
            clean = call('list','GET',endpoints)
            assert not clean['data'] and not clean['has_more']
            assert len(wires) == 20
            try:
                deliveries.get_nowait()
            except Empty:
                pass
            else:
                raise ValueError('Unexpected additional subscriber event')
        finally:
            child.stdin.close()
        assert child.wait(timeout=5) == 0
    return dict(sdk=sdk, mode=expected_mode, endpoint=ident, other=extra['id'],
                subscriber=url, requests=wires, deliveries=verified)
