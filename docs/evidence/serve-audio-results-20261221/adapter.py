"""Install an in-memory peer before executing the unmodified Python entrypoint."""
import base64
import json
import os
from pathlib import Path
import runpy
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

peer = Path(os.environ['Q4T_AUDIO_PEER'])
rows = json.loads(peer.read_bytes())
client = openai.DefaultHttpxClient


def reply(request):
    with peer.with_suffix('.trace').open('a') as trace:
        print(request.url.path, file=trace)
    status, media, data = rows.pop(0)
    assert request.url.host == '127.0.0.1'
    return httpx.Response(status, headers={'content-type':media, 'x-request-id':'req-replay'},
                          stream=httpx.ByteStream(base64.b64decode(data)))


openai.DefaultHttpxClient = lambda **kw: client(transport=httpx.MockTransport(reply), **kw)
runpy.run_path(sys.argv[1], run_name='__main__')
assert not rows
