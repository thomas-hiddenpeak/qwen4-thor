"""Drop a successful response below the SDK. Inspect its real retry via TLS."""
import json
import ssl
import sys

import openai
if openai.__version__.startswith("3."):
    import httpx2 as httpx
else:
    import httpx

args = json.load(sys.stdin)
events = []
seen = set()


def interrupt(response):
    request = response.request
    key = request.headers['Idempotency-Key']
    response.read()
    record = response.json()
    assert response.status_code == 200, (response.status_code, record)
    row = dict(key=key, path=request.url.path, query=request.url.query.decode(),
               retry=request.headers.get('X-Stainless-Retry-Count'), id=record['id'],
               media=request.headers['content-type'])
    events.append(row)
    if key not in seen:
        seen.add(key)
        raise httpx.ReadError('Simulated loss after commit', request=request)


def options(action, lookup):
    return dict(extra_headers={'Idempotency-Key': args['tag']+'-'+action},
                extra_query={'q4t_replay_only': 'true'} if lookup else {})


context = ssl.create_default_context(cafile=args['ca'])
transport = openai.DefaultHttpxClient(verify=context, trust_env=False,
                                      event_hooks={'response': [interrupt]})
payload = b'four\x00two\n'
with openai.OpenAI(base_url=args['url'], api_key=args['owner'], http_client=transport,
                   max_retries=1, timeout=8) as client:
    for lookup in (False, True):
        file = client.files.create(purpose='user_data', file=('answer.txt', payload, 'text/plain'),
                                   **options('file', lookup))
        upload = client.uploads.create(filename='answer.txt', purpose='user_data',
                                       mime_type='text/plain', bytes=len(payload),
                                       **options('upload', lookup))
        part = client.uploads.parts.create(upload.id, data=payload, **options('part', lookup))
        assert part.upload_id == upload.id and upload.bytes == file.bytes == len(payload)
        ids = [file.id, upload.id, part.id]
        if lookup:
            assert ids == original
        else:
            original = ids
print(json.dumps(dict(version=openai.__version__, events=events, ids=ids)))
