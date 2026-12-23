"""Send ChatKit management requests through one installed Python SDK."""
from contextlib import ExitStack
import json
import ssl
import sys
from urllib.parse import urlsplit

import openai


def send(value):
    print(json.dumps(value), flush=True)


def main():
    config = json.loads(sys.stdin.readline())
    origin = urlsplit(config['base'])
    assert (origin.scheme, origin.hostname, origin.path) == ('https', '127.0.0.1', '/v1')
    assert openai.__version__ == config['version']
    calls = []

    def observe(response):
        req = response.request
        assert (req.url.scheme, req.url.host, req.url.port) == (origin.scheme, origin.hostname, origin.port)
        calls.append(dict(method=req.method, path=req.url.path, query=req.url.query.decode('ascii'),
                          status=response.status_code, trace=response.headers['x-request-id'],
                          mime=response.headers['content-type'].split(';')[0], reply=json.loads(response.read())))

    context = ssl.create_default_context(cafile=config['certificate'])
    with ExitStack() as stack:
        clients = {}
        for role in ('owner', 'peer'):
            transport = openai.DefaultHttpxClient(verify=context, trust_env=False, event_hooks={'response': [observe]})
            api = stack.enter_context(openai.OpenAI(
                api_key=config[role], base_url=config['base'], http_client=transport,
                max_retries=0, timeout=45,
                _strict_response_validation=config.get('strict_response_validation', False)))
            clients[role] = api.beta.chatkit
        send({'version': openai.__version__})
        page = None
        for line in sys.stdin:
            command = json.loads(line)
            api = clients[command['role']]
            resource, name = command['op'].split('.')
            try:
                if name == 'next_page':
                    assert page.has_next_page()
                    page = result = page.get_next_page()
                else:
                    result = getattr(getattr(api, resource), name)(*command['args'], **command['params'])
                    if name == 'list_items':
                        page = result
                parsed = result.model_dump(exclude_unset=True)
            except openai.NotFoundError:
                parsed = None
            assert len(calls) == 1
            send({'parsed': parsed, 'wire': calls.pop()})


if __name__ == '__main__':
    main()
