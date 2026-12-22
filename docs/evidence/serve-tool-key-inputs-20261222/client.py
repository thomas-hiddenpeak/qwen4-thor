"""Use the pinned SDKs against a private, bounded in-memory transport."""
import asyncio
from copy import deepcopy
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api, tool_input_recovery as helper

fixtures = json.load(sys.stdin)


async def run(sync):
    logs = {}
    for name, fixture in fixtures.items():
        for beta in (False, True):
            sample, sent = deepcopy(fixture), []
            src = sample['source']

            def handle(req):
                assert req.url.host == 'q4t.invalid' and len(sent) < 8
                assert req.headers['authorization'] == 'Bearer fixture'
                sent.append([req.method, req.url.raw_path.decode(), req.headers.get('idempotency-key'),
                             json.loads(req.content) if req.content else None])
                if len(sent) == 1 and name.endswith('/snapshot'):
                    client.api_key = 'other'
                    client.base_url = 'https://other.invalid/v1'
                    sample['body'].clear()
                    sample['before']['items'].clear()
                    src['results'].clear()
                payload = sample['reply'] if len(sent) == 1 else sample['pages'][len(sent)-2]
                if payload == 'disconnect':
                    raise httpx.ReadError('lost', request=req)
                if isinstance(payload, str):
                    return httpx.Response(200, content=payload.encode(), headers={'content-type':'text/event-stream'})
                return httpx.Response(sample.get('status', 200), json=payload, headers={'x-should-retry':'true'})

            transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle))
            client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
                api_key='fixture', base_url='https://q4t.invalid/v1', max_retries=2, http_client=transport)
            args = client, src['resource'], src['results'], sample['body']
            options = dict(key=sample['key'], capabilities=sample['capabilities'], request=src['request'],
                           response_id=src['resource']['id'], before=sample['before'], submission_targets=sample['proof'],
                           tool_history=src['history'], mcp_decisions=src.get('review'), beta=beta,
                           confirmed_appends=sample.get('appends'), limit=sample['limit'], max_pages=sample['budget'])
            try:
                reply = (helper.recover_tool_followup(*args, **options) if sync else
                         await helper.recover_tool_followup_async(*args, **options))
                assert reply.id == sample['rid'] and reply.status == 'completed'
                if 'review' in src:
                    call, msg = api._field(reply, 'output')
                    part = api._field(msg, 'content')[0]
                    value = [api._field(call, 'approval_request_id'), api._field(call, 'status'),
                             api._field(part, 'type'), api._field(part, 'refusal') or api._field(part, 'text')]
                else:
                    value = json.loads(api.response_structured_text(reply, request=fixture['body']))
            except openai.APIConnectionError:
                value = 'disconnect'
            except openai.APIStatusError as exc:
                assert exc.status_code == 409
                value = 'conflict'
            except api.ResponsePending as exc:
                assert exc.response_id == sample['rid'] and exc.status == 'queued'
                value = 'pending'
            except api.ResponseStreamProtocolError as exc:
                if name == 'receipt/truncated':
                    assert exc.response_id == sample['rid']
                elif name == 'receipt/truncated-parent':
                    assert exc.response_id is None
                value = 'rejected'
            except ValueError as exc:
                if not (name.endswith('/wrong-page') and type(exc) is ValueError and str(exc) == 'Unexpected history item'):
                    raise
                value = 'rejected'
            finally:
                if sync:
                    client.close()
                else:
                    await client.close()
            logs[('beta-' if beta else '') + name] = [value, sent]
    return logs


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
