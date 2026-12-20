"""Exercise native SDK auth and raw replies over an in-memory transport."""
import asyncio
import base64
from email import policy
from email.parser import BytesParser
from hashlib import sha256
from contextlib import nullcontext
import json
from pathlib import Path
import sys
from unittest.mock import patch

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path[:0] = [str(Path(sys.argv[1]).resolve()), str(Path(__file__).resolve().parents[3])]
from tools.serve_audio import client as audio
from copy import deepcopy

plan = json.load(sys.stdin)
cases, wav = plan['rows'], base64.b64decode(plan['audio'])
names = dict(speech='create_speech', translations='create_translation', transcriptions='create_transcription')


def check_upload(request, row):
    mime = request.headers['content-type']
    data = BytesParser(policy=policy.default).parsebytes(('Content-Type: '+mime+'\r\n\r\n').encode()+request.content)
    fields = {}
    for part in data.iter_parts():
        name = part.get_param('name', header='content-disposition')
        assert name not in fields
        if name == 'file':
            assert part.get_content_type() == 'audio/wav' and part.get_filename() == 'clip.wav'
            assert part.get_payload(decode=True) == wav
            fields[name] = True
        else:
            fields[name] = part.get_payload(decode=True).decode()
    assert fields.pop('file')
    expected = {}
    for key, value in row['request'].items():
        if isinstance(value,list):
            assert len(value) == 1
            key, value = key+'[]', value[0]
        expected[key] = str(value).lower() if type(value) is bool else str(value)
    assert fields == expected, fields


async def run(sync):
    trace, results = [], {}

    def handle(request):
        assert request.url.host == 'q4t.invalid' and not request.url.fragment
        assert request.headers['authorization'] == 'Bearer fixture'
        trace.append([request.method, request.url.path, sorted(request.url.params.multi_items()),
                      request.headers['x-stainless-retry-count'], request.headers.get('openai-beta')])
        assert 'idempotency-key' not in request.headers
        if row['route'] == 'speech':
            assert json.loads(request.content) == row['request']
        else:
            check_upload(request, row)
        assert len(trace) == 1
        code, body = row['code'], row['raw']
        if code == 0:
            raise httpx.ReadError('Lost response', request=request)
        return httpx.Response(code, headers={'content-type': 'application/json',
                              'x-should-retry': 'true', **row['headers']},
                              stream=httpx.ByteStream(base64.b64decode(body)))

    for mode in ('key', 'workload'):
        auth, exchange = dict(api_key='fixture'), nullcontext()
        if mode == 'workload':
            if openai.__version__ == '2.8.1':
                continue
            from openai.auth._workload import WorkloadIdentityAuth
            auth = dict(api_key=None, workload_identity=dict(
                client_id='fixture', identity_provider_id='fixture', service_account_id='fixture',
                provider=dict(token_type='jwt', get_token=lambda:'fixture')))
            exchange = patch.object(WorkloadIdentityAuth, '_fetch_token_from_exchange',
                                    return_value={'access_token':'fixture','expires_in':3600})
        transport = (httpx.Client if sync else httpx.AsyncClient)(
            transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
        client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
            **auth, base_url='https://q4t.invalid/gateway/v1', http_client=transport, max_retries=2)
        try:
            with exchange:
                for row in cases:
                    trace.clear()
                    body = deepcopy(row['request'])
                    if row['route'] != 'speech':
                        body['file'] = ('clip.wav', wav, 'audio/wav')
                    call = getattr(audio, names[row['route']]+('' if sync else '_async'))
                    try:
                        reply = call(client,body)
                        obj = reply if sync else await reply
                    except openai.APIStatusError as exc:
                        outcome = str(exc.status_code)
                    except openai.APIConnectionError:
                        outcome = 'lost'
                    except ValueError:
                        outcome = 'reject' if trace else 'blocked'
                    else:
                        if row['route'] == 'speech':
                            obj = dict(digest=sha256(obj['audio']).hexdigest(),usage=obj['usage'])
                        assert obj == row['expected'], (row['name'],str(obj)[:160])
                        json.dumps(obj, allow_nan=False)
                        outcome = 'accepted'
                    body.pop('file', None)
                    assert body == row['request']
                    assert client.max_retries == 2 and transport.follow_redirects
                    results[mode+'/'+row['name']] = dict(trace=trace.copy(), outcome=outcome)
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
