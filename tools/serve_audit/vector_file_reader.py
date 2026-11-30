"""Invoke the stock Python resource methods and capture the TLS replies for vector files."""
from contextlib import ExitStack
import base64
import hashlib
import json
import ssl
import sys
from urllib.parse import urlsplit

import openai


def digest(data):
    return dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))


def emit(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def artifact_reply(api, command):
    from typing import Any
    agents = getattr(api.beta, 'agents', None)
    op, params = command['op'], command['params']
    if agents is not None:
        result = getattr(agents.sessions.artifacts, op)(*command['args'], **params)
        return digest(result.read()) if op == 'content' else result.model_dump(mode='json', by_alias=True, exclude_unset=True)
    options = {'headers': {'OpenAI-Beta': 'agents=v1'}}
    if op == 'list':
        options['params'] = params
    if op == 'content':
        options['headers']['Accept'] = 'application/octet-stream'
        return digest(api.get(command['path'], cast_to=bytes, options=options))
    method = api.delete if op == 'delete' else api.get
    return method(command['path'], cast_to=dict[str, Any], options=options)


def main():
    config = json.loads(sys.stdin.readline())
    origin = urlsplit(config['base'])
    assert (origin.scheme, origin.hostname, origin.path) == ('https', '127.0.0.1', '/v1')
    assert config['version'] == openai.__version__ and config['owner'] != config['peer']
    roles = {'Bearer ' + config[role]: role for role in ('owner', 'peer')}
    observed = []

    def capture(response):
        request = response.request
        assert (request.url.scheme, request.url.host, request.url.port) == (
            origin.scheme, origin.hostname, origin.port)
        kind = request.headers.get('content-type', '').split(';')[0]
        body = json.loads(request.content) if kind == 'application/json' and request.content else None
        raw = response.read()
        mime = response.headers['content-type'].split(';')[0]
        payload = json.loads(raw) if mime == 'application/json' else digest(raw)
        observed.append(dict(method=request.method, path=request.url.path, query=request.url.query.decode(),
            role=roles[request.headers['authorization']], request_type=kind, body=body, mime=mime,
            status=response.status_code, trace=response.headers['x-request-id'], reply=payload))
        if config.get('family') == 'artifacts':
            observed[-1]['beta'] = request.headers.get('openai-beta')
        if config.get('family') == 'vector-batch' and '/file_batches' in request.url.path:
            observed[-1].update(sdk_language=request.headers.get('x-stainless-lang'),
                                sdk_version=request.headers.get('x-stainless-package-version'),
                                vary=response.headers.get('vary'))
            if request.url.path.endswith('/cancel'):
                observed[-1]['request_bytes'] = len(request.content)

    context = ssl.create_default_context(cafile=config['certificate'])
    with ExitStack() as stack:
        clients = {}
        for role in ('owner', 'peer'):
            http = openai.DefaultHttpxClient(verify=context, trust_env=False, follow_redirects=False,
                                             event_hooks={'response': [capture]})
            clients[role] = stack.enter_context(openai.OpenAI(base_url=config['base'], api_key=config[role],
                max_retries=0, timeout=45, http_client=http))
        artifact_mode = config.get('family') == 'artifacts'
        emit(dict(version=openai.__version__, mode='per-method' if artifact_mode else 'resource'))
        for line in sys.stdin:
            command = json.loads(line)
            api = clients[command['role']]
            if artifact_mode:
                accessor = 'resource' if hasattr(api.beta, 'agents') else 'generic'
                try:
                    parsed = artifact_reply(api, command)
                except openai.APIStatusError as error:
                    if error.status_code != command['expected']:
                        raise
                    parsed = None
                assert len(observed) == 1
                emit(dict(wire=observed.pop(), parsed=parsed, accessor=accessor))
                continue
            resource = {'file': api.files, 'store': api.vector_stores, 'member': api.vector_stores.files,
                        'batch': api.vector_stores.file_batches, 'response': api.responses}[command['resource']]
            args, params = command['args'], dict(command['params'])
            if command['resource'] == 'file' and command['op'] == 'create':
                record = params.pop('document')
                params['file'] = (record['name'], base64.b64decode(record['base64'], validate=True), 'text/plain')
            try:
                result = getattr(resource, command['op'])(*args, **params)
                if command['resource'] == 'file' and command['op'] == 'content':
                    parsed = digest(result.read())
                else:
                    parsed = result.model_dump(mode='json', by_alias=True, exclude_unset=True)
            except openai.APIStatusError as error:
                if error.status_code != command['expected']:
                    raise
                parsed = None
            assert len(observed) == 1
            emit(dict(wire=observed.pop(), parsed=parsed))


if __name__ == '__main__':
    main()
