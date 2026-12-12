"""Check count against the public projection through the real TLS endpoint."""
import json
import secrets
import ssl
from http.client import HTTPSConnection


def check(port, ca, key, model):
    private = secrets.token_hex(16)
    tls = ssl.create_default_context(cafile=ca)
    rows = []
    policy = {'type': 'allowlist', 'allowed_domains': ['count.test']}
    env = {'type': 'container_auto', 'network_policy': policy}
    body = {'model': model, 'input': 'count this project request',
            'tools': [{'type': 'shell', 'environment': env}]}

    def post(path, status):
        client = HTTPSConnection('127.0.0.1', port, context=tls, timeout=30)
        try:
            client.request('POST', '/v1/responses' + path, json.dumps(body),
                           {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
            response = client.getresponse()
            raw = response.read(65537)
            assert len(raw) <= 65536 and private.encode() not in raw and key.encode() not in raw
            value = json.loads(raw)
            rows.append({'path': path, 'status': response.status, 'body': value})
            if response.status != status:
                raise ValueError(f'{path}: expected {status}, got {response.status}: {value}')
            return value
        finally:
            client.close()

    public = post('/input_tokens', 200)
    policy['domain_secrets'] = [{'domain': 'count.test', 'name': 'PROJECT_KEY', 'value': private}]
    sensitive = post('/input_tokens', 200)
    assert sensitive == public and public['object'] == 'response.input_tokens' and public['input_tokens'] > 0
    denied = post('', 503)['error']
    assert denied['code'] == 'shell_network_policy_unavailable' and denied['param'] == 'tools[0].environment'
    return rows
