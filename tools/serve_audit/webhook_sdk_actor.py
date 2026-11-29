"""Use an installed Python SDK for Webhook requests and verification over private pipes."""
from contextlib import ExitStack
import json
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


def verify(hooks, command):
    payload, headers = command['payload'], command['headers']
    accepted = command['accepted']
    event = hooks.unwrap(payload, headers, secret=accepted[0])
    for key in accepted[1:]:
        hooks.verify_signature(payload, headers, secret=key)
    negative = [(payload + ' ', accepted[0]), *((payload, key) for key in command['revoked'])]
    for invalid, key in negative:
        try:
            hooks.verify_signature(invalid, headers, secret=key)
        except openai.InvalidWebhookSignatureError:
            continue
        raise AssertionError('Webhook signature counterexample verified')
    return dict(event=event.id, resource=event.data.id, type=event.type,
                accepted=len(accepted), rejected=len(negative))


def main():
    cfg = json.loads(sys.stdin.readline())
    assert openai.__version__ == cfg['version']
    base = urlsplit(cfg['base'])
    assert (base.scheme, base.hostname) == ('https', '127.0.0.1')
    wire = []
    page = None

    def capture(response):
        request = response.request
        assert (request.url.scheme, request.url.host, request.url.port) == (base.scheme,base.hostname,base.port)
        wire.append(dict(method=request.method, path=request.url.path, query=request.url.query.decode('ascii'),
                         status=response.status_code, trace=response.headers['x-request-id'],
                         mime=response.headers['content-type'].split(';')[0], reply=json.loads(response.read())))

    with ExitStack() as stack:
        clients = {}
        for tenant in ('owner', 'peer'):
            http = openai.DefaultHttpxClient(trust_env=False, verify=ssl.create_default_context(cafile=cfg['certificate']),
                                             event_hooks={'response':[capture]})
            clients[tenant] = stack.enter_context(openai.OpenAI(api_key=cfg[tenant], base_url=cfg['base'],
                                                      http_client=http, timeout=20, max_retries=0))
        native = hasattr(clients['owner'].webhooks, 'create')
        print(json.dumps(dict(version=openai.__version__, mode='resource' if native else 'generic')), flush=True)
        for line in sys.stdin:
            cmd = json.loads(line)
            api = clients[cmd['tenant']]
            op = cmd['op']
            if op == 'verify':
                print(json.dumps(verify(api.webhooks, cmd)), flush=True)
                continue
            try:
                params = cmd['params']
                if not native:
                    method = cmd['verb']
                    call = getattr(api, method.lower())
                    options = {'params': params} if method == 'GET' else {}
                    body = {'body':params} if method == 'POST' else {}
                    parsed = call(cmd['path'], cast_to=dict[str, Any], options=options, **body)
                else:
                    if op == 'catalog':
                        result = api.webhooks.event_types.list()
                    elif op == 'next_page':
                        assert page.has_next_page()
                        result = page.get_next_page()
                    else:
                        call = getattr(api.webhooks, op)
                        result = call(*([cmd['id']] if cmd.get('id') else []), **params)
                    if op == 'list':
                        page = result
                    parsed = result.model_dump(exclude_unset=True)
            except openai.NotFoundError:
                parsed = None
            assert len(wire) == 1
            print(json.dumps(dict(parsed=parsed, wire=wire.pop())), flush=True)


if __name__ == '__main__':
    main()
