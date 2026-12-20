"""Run one real SDK write and one explicit read in an in-memory transport."""
import asyncio
import json
from pathlib import Path
import sys
import warnings

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/serve_responses'))
import stream_client as api
from write_client import read_vector_activity, read_vector_activity_async, single_write_client

warnings.filterwarnings('ignore', category=DeprecationWarning)
cases = json.load(sys.stdin)


async def run(sync):
    results, sent = {}, []

    def handle(req):
        assert req.url.host == 'q4t.invalid' and not req.url.fragment
        sent.append([req.method, req.url.raw_path.decode(), req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'), req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        assert len(sent) <= 2
        if len(sent) == 1 or case['fault'] == 'lost':
            raise httpx.ReadError('lost', request=req)
        wire = case.get('wire', json.dumps(case['reply'])).encode()
        return httpx.Response(case['fault'], content=wire, headers={
            'content-type': 'application/json', 'x-should-retry': 'true', 'location': '/v1/other'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle), trust_env=False, follow_redirects=True)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport, api_key='fixture', max_retries=2, base_url='https://q4t.invalid/gateway/v1')
    try:
        for case in cases:
            sent.clear()
            sdk = single_write_client(client)
            vector, identifier = case['group'] == 'vector', case['id']
            headers = {'OpenAI-Beta': 'responses_multi_agent=v1'} if case['multi'] else {}
            try:
                if vector:
                    response = sdk.vector_stores.search(identifier, **case['request'])
                elif hasattr(sdk.beta, 'responses'):
                    response = sdk.beta.responses.delete(identifier, extra_headers=headers)
                else:
                    response = sdk.delete(case['target'][3:], cast_to=object, options={'headers': headers})
                if not sync:
                    await response
                raise AssertionError('Expected dropped acknowledgement')
            except openai.APIConnectionError:
                assert len(sent) == 1
            try:
                if vector:
                    result = (read_vector_activity(client, case['target']) if sync else
                              await read_vector_activity_async(client, case['target']))
                else:
                    read = api.retrieve_stored_response if sync else api.retrieve_stored_response_async
                    reply = read(client, case['request'], response_id=identifier, beta=True,
                                 multi_agent=case['multi'])
                    resource = reply if sync else await reply
                    assert resource.id == identifier and resource.status == 'completed'
                    assert resource.output[0].content[0].text.strip() == '42'
                    result = 'visible'
            except api.ResponsePending as exc:
                assert not vector and exc.response_id == identifier
                result = exc.status
            except api.ResponseStreamProtocolError:
                assert not vector and case['fault'] == 200
                result = 'reject'
            except openai.APIStatusError as exc:
                assert exc.status_code == case['fault']
                result = 'unknown'
            except openai.APIConnectionError:
                assert case['fault'] == 'lost'
                result = 'unknown'
            except ValueError:
                assert vector and case['fault'] in (200, 206)
                result = 'reject'
            assert len(sent) == 2 and transport.follow_redirects and client.max_retries == 2
            results[case['name']] = [sent.copy(), result]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
