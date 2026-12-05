"""Consume complete Beta Responses with the installed resource or public generic SDK."""
import base64
import json
from pathlib import Path
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


def consume(stream):
    with stream:
        values = []
        for event in stream:
            assert len(values) < 256
            values.append(event if isinstance(event, dict) else
                          event.model_dump(mode='json', by_alias=True, exclude_unset=True))
        return values


def run(cfg):
    sdk = 'python-' + openai.__version__
    base = urlsplit(cfg['base'])
    assert sdk == cfg['sdk'] and (base.scheme, base.hostname, base.path) == ('https', '127.0.0.1', '/v1')
    rows = []

    def client(key, role):
        def observe(reply):
            req = reply.request
            assert (req.url.scheme, req.url.host, req.url.port) == (base.scheme, base.hostname, base.port)
            assert req.headers['authorization'] == 'Bearer ' + key and len(rows) < 3
            original = reply.stream
            raw = bytearray()
            stream_type = next(t for t in type(original).__mro__ if t.__name__ == 'SyncByteStream')

            class Capture(stream_type):
                def __iter__(self):
                    for chunk in original:
                        assert len(raw) + len(chunk) <= 1 << 20
                        raw.extend(chunk)
                        yield chunk

                def close(self):
                    original.close()

            reply.stream = Capture()
            rows.append(dict(method=req.method, path=req.url.path, query=req.url.query.decode(),
                             role=role, body=json.loads(req.content) if req.content else None,
                             lang=req.headers['x-stainless-lang'], version=req.headers['x-stainless-package-version'],
                             trace=reply.headers['x-request-id'], status=reply.status_code,
                             mime=reply.headers['content-type'].split(';')[0], raw=raw))

        http = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=cfg['certificate']),
                                         trust_env=False, follow_redirects=False, event_hooks={'response': [observe]})
        return openai.OpenAI(api_key=key, base_url=cfg['base'], http_client=http, max_retries=0,
                             timeout=60, _strict_response_validation=True)

    with client(cfg['owner'], 'owner') as owner, client(cfg['peer'], 'peer') as peer:
        named = hasattr(owner.beta, 'responses')
        generic = dict(cast_to=dict[str, Any], stream=True, stream_cls=openai.Stream[dict[str, Any]])
        result = consume(owner.beta.responses.create(**cfg['request']) if named else
                         owner.post('/responses?beta=true', body=cfg['request'], **generic))
        assert result[-1]['type'] == 'response.completed'
        rid = result[-1]['response']['id']
        replay = error = None
        if cfg['retrieve']:
            def get(api):
                if named:
                    return api.beta.responses.retrieve(rid, stream=True)
                return api.get('/responses/' + rid + '?beta=true&stream=true', **generic)

            replay = consume(get(owner))
            try:
                with get(peer) as stream:
                    list(stream)
            except openai.NotFoundError as exc:
                error = dict(kind=type(exc).__name__, status=exc.status_code, code=exc.code)
            else:
                raise ValueError('Peer could read the stored Beta response')
    for row in rows:
        row['wire'] = base64.b64encode(row.pop('raw')).decode()
    return dict(sdk=sdk, named=named, created=result, replay=replay, error=error, requests=rows)


if __name__ == '__main__':
    print(json.dumps(run(json.load(sys.stdin)), ensure_ascii=False))
