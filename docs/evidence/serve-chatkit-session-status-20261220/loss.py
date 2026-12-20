"""Use the real HTTPS endpoint. Discard one successful cancel reply at the SDK transport."""
import json
from pathlib import Path
import ssl
import sys
import time

import httpx2 as httpx
import openai

assert openai.__version__ == '3.55.1'
cfg = json.load(sys.stdin)
out = Path(cfg['out'])
origin = 'https://127.0.0.1:' + str(cfg['port'])
ctx = ssl.create_default_context(cafile=cfg['ca'])
keys = cfg['keys']
base = '/v1/chatkit/sessions'
beta = 'chatkit_beta=v1'
contract = dict(method='GET', path=base + '/{session_id}/status',
                retention_after_expiry_seconds=86400, client_secret=False)
rows = []
report = dict(status='INCOMPLETE', sdk='python-' + openai.__version__, requests=rows)


def save():
    (out / 'business.json').write_text(json.dumps(report, indent=2) + '\n')


def dispatch(name, req, tenant, expected):
    assert len(rows) < 22 and str(req.url).startswith(origin + '/v1/')
    assert req.headers.get_list('authorization') == ['Bearer ' + keys.get(tenant, 'deliberate-invalid-key')]
    time.sleep(.08)
    with httpx.Client(verify=ctx, trust_env=False, follow_redirects=False, timeout=10) as wire:
        res = wire.send(req)
    row = dict(name=name, tenant=tenant, method=req.method, path=req.url.raw_path.decode(),
               status=res.status_code, beta=req.headers.get('openai-beta'),
               retry=req.headers.get('x-stainless-retry-count'))
    rows.append(row)
    if res.is_error:
        row['error'] = res.json().get('error', {}).get('code')
    save()
    assert res.status_code == expected, (name, res.status_code, row.get('error'))
    return res


def ask(name, method, path, status, data=None, tenant='alpha', version=beta, count=None):
    headers = {'Authorization': 'Bearer ' + keys.get(tenant, 'deliberate-invalid-key')}
    if version:
        headers['OpenAI-Beta'] = version
    if count is not None:
        headers['X-Stainless-Retry-Count'] = str(count)
    req = httpx.Request(method, origin + path, headers=headers, json=data)
    return dispatch(name, req, tenant, status).json()


def create(name, ttl=600):
    body = dict(user='private-fixture', workflow={'id': agent['id']},
                expires_after=dict(anchor='created_at', seconds=ttl))
    data = ask(name, 'POST', base, 200, body)
    assert data['status'] == 'active' and data['client_secret'].startswith('cksec_')
    assert data['id'].startswith('cksess_') and type(data['expires_at']) is int
    return dict(id=data['id'], expires_at=data['expires_at'])


def check(name, obj, session, state):
    assert obj == dict(session, object='q4t.chatkit.session_status', status=state)
    assert type(obj['expires_at']) is int and rows[-1]['name'] == name
    rows[-1]['projection'] = obj
    save()


caps = ask('capabilities', 'GET', '/v1/capabilities', 200, version=None)
assert caps['chatkit']['session_status'] == contract
report['contract'] = caps['chatkit']['session_status']
agent = ask('agent', 'POST', '/v1/agents', 201, {'model': cfg['model']}, version='agents=v1')
first = create('create')
path = base + '/' + first['id']
target = path + '/status'
check('active', ask('active', 'GET', target, 200), first, 'active')
ask('missing-beta', 'GET', target, 400, version=None)
assert rows[-1]['error'] == 'beta_required'
ask('other-tenant', 'GET', target, 404, tenant='beta')
ask('invalid-key', 'GET', target, 401, tenant='invalid')
ask('query', 'GET', target + '?unexpected=1', 400)
check('retry-read', ask('retry-read', 'GET', target, 200, count=1), first, 'active')
step = ['cancel', 'observe']


def intercept(req):
    kind = step.pop(0)
    assert req.headers.get_list('openai-beta') == [beta]
    assert req.headers.get_list('x-stainless-retry-count') == ['0']
    if kind == 'cancel':
        assert req.url.path == path + '/cancel' and req.method == 'POST'
        res = dispatch('discard-cancel', req, 'alpha', 200)
        assert res.json()['status'] == 'cancelled' and res.json()['id'] == first['id']
        res.close()
        raise httpx.ReadError('discard successful cancel response', request=req)
    assert req.method == 'GET' and req.url.path == target and req.content == b''
    return dispatch('sdk-status', req, 'alpha', 200)


with openai.OpenAI(api_key=keys['alpha'], base_url=origin + '/v1', max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(intercept),
                                            follow_redirects=False, trust_env=False)) as sdk:
    try:
        sdk.beta.chatkit.sessions.cancel(first['id'])
    except openai.APIConnectionError:
        assert step == ['observe']
        report['cancel_result'] = 'APIConnectionError'
    else:
        raise AssertionError('unexpected usable cancel acknowledgement')
    obj = sdk.get(target[3:], cast_to=dict, options={'headers': {'OpenAI-Beta': beta}})
    assert not step
    check('sdk-status', obj, first, 'cancelled')
ask('other-after', 'GET', target, 404, tenant='beta')
short = create('short', ttl=3)
deadline = short['expires_at'] - time.time() + .25
assert 0 < deadline < 4
time.sleep(deadline)
expired = base + '/' + short['id'] + '/status'
check('natural-expiry', ask('natural-expiry', 'GET', expired, 200), short, 'expired')
check('unchanged', ask('unchanged', 'GET', target, 200), first, 'cancelled')
ask('archive', 'DELETE', '/v1/agents/' + agent['id'], 200, version='agents=v1')
report['status'] = 'PASS'
save()
