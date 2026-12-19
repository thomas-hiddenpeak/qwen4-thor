"""Use the selected local Python SDK and interrupt only the cancellation."""
import json
from pathlib import Path
import ssl
import sys

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.serve_responses.write_client import single_write_client

cfg = json.load(sys.stdin)
tag = cfg['tag']
assert tag == 'python-' + openai.__version__
prior = cfg['prior']
events = []


def sending(request):
    assert len(events) < (2 if prior else 4)
    events.append(dict(method=request.method, path=request.url.path,
                       query=request.url.query.decode(),
                       retry=request.headers.get('X-Stainless-Retry-Count'),
                       key=request.headers.get('Idempotency-Key'),
                       body=json.loads(request.content) if request.url.path.endswith('/uploads') else None))


def received(response):
    row = events[-1]
    row['status'] = response.status_code
    if row['path'].endswith('/cancel'):
        assert row['status'] == 200 and not response.is_stream_consumed
        response.close()
        row['dropped'] = True
        raise httpx.ReadError('Lost cancellation response', request=response.request)
    response.read()
    row['result'] = response.json()


def opts(name, lookup=False):
    return dict(extra_headers={'Idempotency-Key': tag + '-' + name},
                extra_query={'q4t_replay_only': 'true'} if lookup else {})


transport = openai.DefaultHttpxClient(verify=ssl.create_default_context(cafile=cfg['ca']),
    trust_env=False, event_hooks={'request': [sending], 'response': [received]})
with openai.OpenAI(base_url=cfg['url'], api_key=cfg['owner'], http_client=transport,
                   max_retries=2, timeout=6) as client:
    if not prior:
        upload = single_write_client(client).uploads.create(**cfg['spec'], **opts('create'))
        uid = upload.id
        part = single_write_client(client).uploads.parts.create(uid, data=b'abc', **opts('part'))
        assert part.upload_id == uid
        try:
            single_write_client(client).uploads.cancel(uid)
        except openai.APIConnectionError:
            assert events[-1].get('dropped')
        else:
            raise AssertionError('Cancellation was not interrupted')
    else:
        uid = prior
    current = single_write_client(client).uploads.create(**cfg['spec'], **opts('create', True))
    assert current.id == uid and current.status == 'cancelled' and current.file is None
    if prior:
        try:
            single_write_client(client).uploads.parts.create(uid, data=b'abc', **opts('part', True))
        except openai.ConflictError:
            assert events[-1]['result']['error']['code'] == 'upload_not_pending'
        else:
            raise AssertionError('Recovered a retired part')
print(json.dumps(dict(tag=tag, id=uid, events=events)))
