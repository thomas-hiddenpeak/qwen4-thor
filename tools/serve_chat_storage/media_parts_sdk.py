"""Read both pages of a stored multimodal Chat through the stock Python SDK."""
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import ssl
import sys
from urllib.parse import urlsplit

import openai


def run(config):
    directory = Path(config['capture'])
    directory.mkdir(mode=0o700)
    assert openai.__version__ == config['version']
    origin = urlsplit(config['base'])
    assert (origin.hostname, origin.path) == ('127.0.0.1', '/v1')
    if origin.scheme == 'https':
        tls = ssl.create_default_context(cafile=config['certificate'])
    else:
        assert origin.scheme == 'http' and config['parent_netns'] > 0
        assert Path('/proc/self/ns/net').stat().st_ino != config['parent_netns']
        assert socket.if_nameindex() == [(1, 'lo')]
        tls = True
    roles = {'Bearer ' + config[role]: role for role in ('owner', 'peer')}
    exchanges = []

    def capture(response):
        request = response.request
        assert (request.url.scheme, request.url.host, request.url.port) == (
            origin.scheme, origin.hostname, origin.port)
        number = len(exchanges) + 1
        assert number <= 3
        (directory / f'{number}.request').write_bytes(request.read())
        (directory / f'{number}.wire').write_bytes(response.read())
        exchanges.append(dict(method=request.method, path=request.url.path,
                              query=request.url.query.decode('ascii'),
                              role=roles[request.headers['authorization']],
                              version=request.headers['x-stainless-package-version'],
                              status=response.status_code, id=response.headers['x-request-id']))

    with ExitStack() as stack:
        def client(role):
            transport = openai.DefaultHttpxClient(verify=tls, trust_env=False,
                follow_redirects=False, event_hooks={'response': [capture]})
            return stack.enter_context(openai.OpenAI(base_url=config['base'], api_key=config[role],
                http_client=transport, max_retries=0, timeout=110))

        owner = client('owner')
        if config['action'] == 'write':
            body = json.loads(Path(config['body']).read_bytes())
            result = owner.chat.completions.create(**body, extra_body={'enable_thinking': False})
            choice = result.choices[0]
            observed = dict(chat_id=result.id, finish=choice.finish_reason,
                            answer=choice.message.content)
        elif config['action'] == 'reject':
            body = json.loads(Path(config['invalid_body']).read_bytes())
            errors = []
            for preflight in (False, True):
                try:
                    if preflight:
                        owner.post('/chat/preflight', cast_to=object, body={'request': body})
                    else:
                        owner.chat.completions.create(**body)
                except openai.BadRequestError as error:
                    errors.append(dict(code=error.code, param=error.param, status=error.status_code))
                else:
                    raise AssertionError('A non-PDF Chat file was accepted')
            observed = dict(errors=errors)
        elif config['action'] == 'read-original':
            owner.chat.completions.messages.with_raw_response.list(config['chat_id'], order='asc')
            observed = dict(chat_id=config['chat_id'])
        else:
            assert config['action'] == 'read'
            chat_id = config['chat_id']
            response = owner.chat.completions.messages.with_raw_response.list(
                chat_id, order='asc', limit=2)
            page = response.parse()
            assert page.has_next_page()
            last = page.get_next_page()
            assert not last.has_more
            rows = [*page.data, *last.data]
            parsed = [row.to_dict() for row in rows]
            wire = [*response.http_response.json()['data'],
                    *json.loads((directory / '2.wire').read_bytes())['data']]
            observed = dict(chat_id=chat_id, ids=[row.id for row in rows],
                            roles=[row.role for row in rows],
                            kinds=[[part['type'] for part in row['content_parts']]
                                   if row.get('content_parts') is not None else None
                                   for row in parsed],
                            parsed_parts_equal_wire=all(a.get('content_parts') == b['content_parts']
                                                        for a, b in zip(parsed, wire, strict=True)))
            try:
                client('peer').chat.completions.messages.list(chat_id)
            except openai.NotFoundError as error:
                assert error.status_code == 404
                observed['denial'] = error.code
            else:
                raise ValueError('Peer could read the original messages')
    return dict(observed, sdk='python-' + openai.__version__, requests=exchanges)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
