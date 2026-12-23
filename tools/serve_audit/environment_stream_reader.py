"""Capture an Agent event subscription or an initial background Responses prefix."""
import base64
import json
import ssl
import sys
from typing import Any
from urllib.parse import urlsplit

import openai


def main():
    cfg = json.loads(sys.stdin.readline())
    base = urlsplit(cfg['base'])
    assert (base.scheme, base.hostname, base.path) == ('https', '127.0.0.1', '/v1')
    assert cfg['version'] == openai.__version__
    response_prefix = cfg.get('response_prefix', False)
    path = '/responses' if response_prefix else '/agents/sessions/' + cfg['session'] + '/events'
    stop_event = 'response.output_text.delta' if response_prefix else 'agent.session.idle'
    raw = bytearray()
    wire = {}

    def capture(response):
        request = response.request
        assert not wire and request.url.host == base.hostname and request.url.port == base.port
        assert request.url.scheme == base.scheme and request.url.path == '/v1' + path
        assert request.headers['authorization'] == 'Bearer ' + cfg['owner']
        body = json.loads(request.content) if request.content else None
        assert response.status_code == 200 and body == (cfg['request'] if response_prefix else None)
        original = response.stream
        stream_type = next(t for t in type(original).__mro__ if t.__name__ == 'SyncByteStream')

        class CaptureStream(stream_type):
            def __iter__(self):
                for chunk in original:
                    assert len(raw) + len(chunk) <= 1 << 20
                    raw.extend(chunk)
                    yield chunk

            def close(self):
                original.close()

        response.stream = CaptureStream()
        wire.update(method=request.method, path=request.url.path, query=request.url.query.decode('ascii'),
                    beta=request.headers.get('openai-beta'), accept=request.headers.get('accept'), role='owner',
                    body=body, status=response.status_code, trace=response.headers['x-request-id'],
                    mime=response.headers['content-type'].split(';')[0])
        if response_prefix:
            wire['request_body_bytes'] = len(request.content)

    http = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=cfg['certificate']),
                                     trust_env=False, follow_redirects=False, event_hooks={'response': [capture]})
    with openai.OpenAI(api_key=cfg['owner'], base_url=cfg['base'], http_client=http,
                       max_retries=0, timeout=30) as api:
        if response_prefix:
            resource = getattr(api.beta, 'responses', None) if cfg['beta'] else api.responses
            if resource is not None:
                stream = resource.create(**cfg['request'])
            else:
                stream = api.post('/responses?beta=true', body=cfg['request'], cast_to=dict[str, Any],
                                  stream=True, stream_cls=openai.Stream[dict[str, Any]])
            wire['accessor'] = 'resource' if resource is not None else 'generic'
        elif hasattr(api.beta, 'agents'):
            stream = api.beta.agents.sessions.events.stream(cfg['session'])
        else:
            stream = api.get(path, cast_to=dict[str, Any], stream=True, stream_cls=openai.Stream[dict[str, Any]],
                             options={'headers': {'OpenAI-Beta': 'agents=v1', 'Accept': 'text/event-stream'}})
        with stream:
            assert wire['trace'] and wire['mime'] == 'text/event-stream'
            print(json.dumps(dict(listening=wire['trace'])), flush=True)
            events = []
            for event in stream:
                value = event if isinstance(event, dict) else event.model_dump(mode='json', by_alias=True, exclude_unset=True)
                events.append(value)
                assert len(events) <= 256
                if value['type'] == stop_event:
                    break
        assert events and events[-1]['type'] == stop_event
        wire['sse_base64'] = base64.b64encode(raw).decode('ascii')
        print(json.dumps(dict(wire=wire, parsed=events), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
