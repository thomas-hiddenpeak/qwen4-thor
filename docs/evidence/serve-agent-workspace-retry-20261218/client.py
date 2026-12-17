"""Exercise SDK retries through the local native TLS listener only."""
import asyncio
import hashlib
import json
import ssl
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

p = json.load(sys.stdin)
assert p['sdk'] == 'python-' + openai.__version__
ssl_context = ssl.create_default_context(cafile=p['ca'])


async def exercise(mode, case):
    sync = mode == 'sync'
    attempts = []
    key = p['sdk'] + '-' + mode if case == 'prewarm' else None
    path = p['paths'][case]
    method = 'DELETE' if case in ('session','artifact') else 'POST'
    body = p['bodies'].get(case)
    url = p['sessions'] if method == 'DELETE' else p['workspaces']
    assert url.startswith('https://127.0.0.1:')

    def observe(request):
        assert request.method == method and str(request.url) == url+path
        assert request.headers.get_list('openai-beta') == ['agents=v1']
        assert request.headers.get_list('idempotency-key') == ([key] if key else [])
        assert (json.loads(request.content) if request.content else None) == body
        count = request.headers.get_list('x-stainless-retry-count')
        assert count == [str(len(attempts))] and len(attempts) < 2
        attempts.append(dict(method=method, path=path, key=key, count=count[0],
                             sha256=hashlib.sha256(request.content).hexdigest()))
        if len(attempts) == 1 and not key:
            raise httpx.ReadError('lost before dispatch', request=request)

    def receive(response):
        attempt = attempts[-1]
        attempt['status'] = response.status_code
        attempt['stop'] = response.headers.get_list('x-should-retry')
        data = response.json()
        attempt['result'] = data['id'] if key else data['error']['code']
        if len(attempts) == 1:
            assert key and response.status_code == 201
            raise httpx.ReadError('lost acknowledgement', request=response.request)

    async def sending(request):
        observe(request)

    def after(response):
        response.read()
        receive(response)

    async def received(response):
        await response.aread()
        receive(response)

    hooks = dict(request=[observe if sync else sending], response=[after if sync else received])
    http = (httpx.Client if sync else httpx.AsyncClient)(
        event_hooks=hooks, verify=ssl_context, trust_env=False, follow_redirects=False)
    c = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        base_url=url+'/v1', api_key=p['token'], max_retries=2, timeout=5, http_client=http)
    try:
        if p['access'] == 'generic':
            headers = {'OpenAI-Beta':'agents=v1'}
            if key:
                headers['Idempotency-Key'] = key
            opts = dict(options=dict(headers=headers), cast_to=object)
            if body:
                value = c.post(path[3:], body=body, **opts)
            else:
                value = c.delete(path[3:], **opts)
        else:
            agents = c.beta.agents
            if key:
                value = agents.environments.create(**body, idempotency_key=key)
            elif case == 'file':
                value = agents.environments.files.create(p['environment_id'], **body)
            elif case == 'session':
                value = agents.sessions.delete(p['session_id'])
            else:
                value = agents.sessions.artifacts.delete(p['id'], session_id=p['session_id'])
        if not sync:
            value = await value
        result = value['id'] if isinstance(value, dict) else value.id
        assert key and result == attempts[0]['result'] == attempts[1]['result']
        assert [a['status'] for a in attempts] == [201,201]
    except openai.APIStatusError as error:
        assert not key and error.status_code == 409 and error.code == 'stored_write_outcome_unknown'
        assert attempts[1]['stop'] == ['false']
        result = error.code
    finally:
        if sync:
            c.close()
        else:
            await c.close()
    assert len(attempts) == 2 and attempts[0]['sha256'] == attempts[1]['sha256']
    return dict(attempts=attempts, result=result)


async def main():
    cases = {}
    for mode in ('sync','async'):
        cases[mode] = {name: await exercise(mode,name) for name in p['cases']}
    print(json.dumps(dict(version=openai.__version__, access=p['access'], reports=cases)))


asyncio.run(main())
