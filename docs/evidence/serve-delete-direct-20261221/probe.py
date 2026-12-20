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
from write_client import delete_response_once, delete_response_once_async
from stream_client import retrieve_stored_response, retrieve_stored_response_async

cases = json.load(sys.stdin)


async def run(sync):
    trace, results = [], {}

    def handle(request):
        assert request.url.host == 'q4t.invalid' and not request.url.fragment
        assert request.headers['authorization'] == 'Bearer fixture'
        trace.append([request.method, request.url.path, sorted(request.url.params.multi_items()),
                      request.headers['x-stainless-retry-count'], request.headers.get('openai-beta')])
        assert 'idempotency-key' not in request.headers
        assert not request.content
        assert len(trace) <= (2 if row.get('read') else 1)
        code, body = row['code'], row['raw']
        if len(trace) == 2:
            code = row['read']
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
                    trace.clear()
                    try:
                        call = delete_response_once if sync else delete_response_once_async
                        source = client.with_options(default_headers=row['defaults']) if row.get('defaults') else client
                        reply = call(source, row['target'], multi_agent=row['multi'])
                        obj = reply if sync else await reply
                    except openai.APIStatusError as exc:
                        outcome = str(exc.status_code)
                    except openai.APIConnectionError:
                        outcome = 'lost'
                        if row.get('read'):
                            assert len(trace) == 1 and trace[0][0] == 'DELETE'
                            read = retrieve_stored_response if sync else retrieve_stored_response_async
                            try:
                                reply = read(client, row['request'], response_id=row['rid'],
                                             beta=row['beta'], multi_agent=row['multi'])
                                observed = reply if sync else await reply
                                assert observed.id == row['rid'] and observed.status == 'completed'
                                assert observed.output[0].content[0].text.strip() == '42'
                                outcome = 'visible'
                            except openai.APIStatusError as exc:
                                assert exc.status_code == row['read'] == 404
                                outcome = 'unknown'
                    except ValueError:
                        outcome = 'reject' if trace else 'blocked'
                    else:
                        assert obj == row['receipt'], row['name']
                        outcome = 'deleted'
                    assert client.max_retries == 2 and transport.follow_redirects
                    results[mode+'/'+row['name']] = dict(trace=trace.copy(), outcome=outcome)
        finally:
            if sync:
                client.close()
            else:
                await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
