"""Run actual SDK readback and checkpoint recovery with an in-memory transport."""
import asyncio
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api


async def run(sync, cases):
    result = {}
    for beta in (False, True):
        for label, row in cases.items():
            request, payload = row['request'], row['payload']
            stream = row['offset'] is not None
            rid = (payload[-1]['response'] if stream else payload)['id']
            cursor = api.ResponseStreamCursor(rid)
            sent = []
            if stream:
                # Build the cursor from the original, unmodified prefix.
                events = cases['cut-1']['payload'][:row['offset']]
                try:
                    api.read_response_terminal(events, request=request, cursor=cursor)
                except api.ResponseStreamProtocolError as exc:
                    assert 'before a terminal' in str(exc)
                else:
                    raise AssertionError('partial tool delivered')
                assert cursor.sequence_number == min(1, row['offset']-1) and not cursor.terminal

            def handle(req):
                assert not sent and req.method == 'GET' and req.url.path == '/v1/responses/'+rid
                assert req.headers['openai-beta'] == 'responses_multi_agent=v1'
                sent.append(str(req.url))
                if not stream:
                    return httpx.Response(200, json=payload)
                after = int(req.url.params['starting_after'])
                assert after == cursor.sequence_number
                raw = ''.join('event: '+v['type']+'\ndata: '+json.dumps(v)+'\n\n' for v in payload[after+1:])
                return httpx.Response(200, headers={'content-type':'text/event-stream'}, content=raw.encode())

            transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
            client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
                api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=0, http_client=transport)
            options = dict(multi_agent=True, beta=beta)
            if stream:
                fn = api.resume_stored_response if sync else api.resume_stored_response_async
                options.update(cursor=cursor)
            else:
                fn = api.retrieve_stored_response if sync else api.retrieve_stored_response_async
                options.update(response_id=rid)
            try:
                resource = fn(client, request, **options)
                if not sync:
                    resource = await resource
                opts = dict(request=request, response_id=rid, retrieval_include=[])
                call, = api.response_client_calls(resource, **opts)
                assert call.name == 'multi_agent_list_agents' and call.input == 'READ docs/MODEL.md 1 3'
                items = api.response_tool_outputs(resource, {call.call_id:row['result']['output']}, **opts)
                assert items == [row['result']]
                outcome = 'accepted'
            except api.ResponseStreamProtocolError as exc:
                outcome = str(exc)
            finally:
                if sync:
                    client.close()
                else:
                    await client.close()
            result[label+'/'+str(int(beta))] = [outcome, cursor.sequence_number, cursor.terminal, sent]
    return result


async def main():
    cases = json.load(sys.stdin)
    print(json.dumps(dict(version=openai.__version__, sync=await run(True, cases), async_=await run(False, cases))))


asyncio.run(main())
