"""Exercise AsyncOpenAI's multipart retry and lookup on the native TLS fixture."""
import asyncio
import json
import ssl
import sys

import openai
if openai.__version__.startswith('3.'):
    import httpx2 as httpx
else:
    import httpx


async def exercise(config):
    seen, calls = set(), []

    async def response_hook(response):
        await response.aread()
        req = response.request
        assert req.method == 'POST'
        key = req.headers['Idempotency-Key']
        body = response.json()
        row = dict(key=key, path=req.url.path, query=req.url.query.decode(), media=req.headers['Content-Type'],
                   status=response.status_code, retry=req.headers['X-Stainless-Retry-Count'],
                   should_retry=response.headers.get('X-Should-Retry'))
        calls.append(row)
        if response.status_code == 409:
            row['error'] = body['error']['code']
            return
        assert response.status_code == 200
        row['id'] = body['id']
        if key not in seen:
            seen.add(key)
            raise httpx.ReadError('Interrupt before returning the response to AsyncOpenAI', request=req)

    def opts(name, lookup=False):
        return dict(extra_headers={'Idempotency-Key': config['tag']+'-'+name},
                    extra_query={'q4t_replay_only': 'true'} if lookup else {})

    ca = ssl.create_default_context(cafile=config['ca'])
    transport = openai.DefaultAsyncHttpxClient(verify=ca, trust_env=False, event_hooks={'response': [response_hook]})
    raw = b'four\x00two\n'
    async with openai.AsyncOpenAI(base_url=config['url'], api_key=config['owner'], http_client=transport,
                                  max_retries=2, timeout=8) as client:
        def file(data, **options):
            return client.files.create(file=('answer.txt', data, 'text/plain'), purpose='user_data', **options)

        def upload(size, **options):
            return client.uploads.create(bytes=size, filename='answer.txt', mime_type='text/plain',
                                         purpose='user_data', **options)

        for lookup in (False, True):
            result = await file(raw, **opts('file', lookup))
            session = await upload(len(raw), **opts('upload', lookup))
            part = await client.uploads.parts.create(session.id, data=raw, **opts('part', lookup))
            assert result.bytes == session.bytes == len(raw) and part.upload_id == session.id
            ids = [result.id, session.id, part.id]
            if not lookup:
                original = ids
            else:
                assert original == ids
        for call in (
            lambda: file(raw[::-1], **opts('file')),
            lambda: upload(len(raw)+1, **opts('upload')),
            lambda: client.uploads.parts.create(session.id, data=raw[::-1], **opts('part')),
            lambda: file(raw, **opts('missing', True)),
        ):
            try:
                await call()
            except openai.APIStatusError as error:
                assert error.status_code == 409
            else:
                raise AssertionError('An invalid request published a second resource')
    assert len(calls) == 13
    return dict(version=openai.__version__, ids=ids, events=calls)


if __name__ == '__main__':
    print(json.dumps(asyncio.run(exercise(json.load(sys.stdin)))))
