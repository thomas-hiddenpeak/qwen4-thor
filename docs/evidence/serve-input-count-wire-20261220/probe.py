"""Exercise native SDK auth and raw replies over an in-memory transport."""
import asyncio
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
from write_client import count_response_input_tokens, count_response_input_tokens_async, single_write_client
from compact_client import compact_window, compact_window_async
from copy import deepcopy

cases = json.load(sys.stdin)


async def run(sync):
    trace, results = [], {}

    def handle(request):
        assert request.url.host == 'q4t.invalid' and not request.url.fragment
        assert request.headers['authorization'] == 'Bearer fixture'
        trace.append([request.method, request.url.path, sorted(request.url.params.multi_items()),
                      request.headers['x-stainless-retry-count'], request.headers.get('openai-beta')])
        assert 'idempotency-key' not in request.headers
        assert json.loads(request.content) == row['request']
        assert len(trace) == 1
        code, body = row['code'], row['raw']
        if code == 0:
            raise httpx.ReadError('Lost response', request=request)
        return httpx.Response(code, headers={'content-type': 'application/json',
                              'x-should-retry': 'true', **row['headers']},
                              stream=httpx.ByteStream(body.encode()))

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
                    if row['name'].endswith('/old-options'):
                        continue
                    trace.clear()
                    body, beta = deepcopy(row['request']), row['beta']
                    compact = row['path'] == 'compact'
                    try:
                        if row['control']:
                            once = single_write_client(client)
                            reply = (once.post('/responses/input_tokens?beta=true', body=body, cast_to=object)
                                     if beta else once.responses.input_tokens.count(**body))
                        else:
                            if compact:
                                call = compact_window if sync else compact_window_async
                            else:
                                call = count_response_input_tokens if sync else count_response_input_tokens_async
                            reply = call(client, body, beta=beta)
                        obj = reply if sync else await reply
                        if row['control']:
                            outcome = obj['input_tokens'] if beta else obj.input_tokens
                        elif compact:
                            assert obj.to_dict() == json.loads(row['raw'])
                            outcome = 'window'
                        else:
                            assert type(obj) is int
                            outcome = obj
                    except openai.APIStatusError as exc:
                        outcome = str(exc.status_code)
                    except openai.APIConnectionError:
                        outcome = 'lost'
                    except ValueError:
                        outcome = 'reject'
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
