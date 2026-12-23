"""One Live audio turn through the pinned official synchronous Python SDK."""
import base64
import hashlib
import json
from pathlib import Path
import ssl
import sys
from urllib.parse import urlsplit

import openai
from websockets.exceptions import ConnectionClosedOK


def run(settings):
    endpoint = urlsplit(settings['base_url'])
    if (endpoint.scheme, endpoint.hostname, endpoint.path) != (
            'https', '127.0.0.1', '/v1') or endpoint.username or endpoint.password:
        raise ValueError('private verified TLS endpoint required')
    if openai.__version__ != settings['version'] or openai.__version__ not in ('3.42.1', '3.55.1'):
        raise ValueError('Live SDK version mismatch')
    pcm = Path(settings['clip']).read_bytes()
    if not 0 < len(pcm) <= 1 << 20 or len(pcm) % 2 or hashlib.sha256(pcm).hexdigest() != settings['clip_sha256']:
        raise ValueError('Live input PCM differs')
    events = []
    received = 0
    sent_audio = closing = False
    context = ssl.create_default_context(cafile=settings['ca'])
    options = dict(ssl=context, open_timeout=10, close_timeout=5, max_size=4 << 20,
                   compression=None, proxy=None)
    with openai.OpenAI(api_key=settings['api_key'], base_url=settings['base_url'],
                       max_retries=0) as client:
        with client.live.connect(max_retries=0, websocket_connection_options=options) as live:
            live.send({'type': 'session.start', 'session': settings['session']})
            while len(events) < 2048:
                try:
                    event = live.recv()
                except ConnectionClosedOK as closed:
                    if not closing or not closed.rcvd or closed.rcvd.code != 1000:
                        raise ValueError('unexpected Live close') from closed
                    return dict(version=openai.__version__, events=events, close_code=closed.rcvd.code)
                value = event if isinstance(event, dict) else event.model_dump(mode='json', exclude_unset=True)
                received += len(json.dumps(value).encode())
                if received > 4 << 20 or value['type'] == 'error':
                    raise ValueError('Live event bound or server error: ' + str(value.get('error', {}))[:240])
                events.append(value)
                if value['type'] == 'session.started' and not sent_audio:
                    sent_audio = True
                    for data in (pcm, bytes(48000)):
                        for i in range(0, len(data), 24000):
                            live.send({'type': 'session.input_audio.append',
                                       'audio': base64.b64encode(data[i:i+24000]).decode('ascii')})
                if value['type'] == 'session.output_transcript.delta' and not closing:
                    closing = True
                    live.send({'type': 'session.close'})
    raise ValueError('Live event count exceeded')


if __name__ == '__main__':
    data = sys.stdin.buffer.read(65537)
    if len(data) > 65536:
        raise ValueError('Live configuration byte bound')
    print(json.dumps(run(json.loads(data))))
