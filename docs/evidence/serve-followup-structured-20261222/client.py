"""Use the pinned SDKs against a private, bounded in-memory transport."""
import asyncio
from copy import deepcopy
from collections import UserDict
from openai.types.responses.response_output_item import McpApprovalRequest
import json
import sys

import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0, sys.argv[1])
from tools.serve_responses import stream_client as api, tool_input_recovery as helper

from tools.examples.response_project_title import ProjectTitleMismatch, verified_project_title

fixtures = json.load(sys.stdin)


async def run(sync):
    logs = {}
    for name, fixture in fixtures.items():
        for beta in (False, True):
            sample, sent = deepcopy(fixture), []
            src = sample['source']
            if name.endswith(('/allow/approval-only','/allow/ref-implicit','/disavowed')):
                decision, = src['review']
                src['review'] = [UserDict(decision,proposal=McpApprovalRequest(**decision['proposal']))]

            def handle(req):
                assert req.url.host == 'q4t.invalid' and len(sent) < 8
                assert req.headers['authorization'] == 'Bearer fixture'
                sent.append([req.method, req.url.raw_path.decode(), req.headers.get('idempotency-key'),
                             json.loads(req.content) if req.content else None])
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
            options = dict(request=src['request'],
                           response_id=src['resource']['id'], before=sample['before'], submission_targets=sample['proof'],
                           tool_history=src['history'], mcp_decisions=src.get('review'), beta=beta,
                           confirmed_appends=sample.get('appends'), limit=sample['limit'], max_pages=sample['budget'])
            if sample['lookup']:
                options.update(key=sample['key'], capabilities=sample['capabilities'])
                recover = helper.recover_tool_followup if sync else helper.recover_tool_followup_async
            else:
                options.update(followup_id=sample['rid'])
                recover = helper.read_tool_followup if sync else helper.read_tool_followup_async
            received = structured = False
            try:
                reply = recover(*args, **options) if sync else await recover(*args, **options)
                received = True
                assert reply.id == sample['rid'] and reply.status == 'completed'
                selectors = {} if sample['lookup'] else dict(retrieval_include=[])
                text = api.response_structured_text(reply, request=fixture['body'],
                                                    response_id=reply.id, **selectors)
                structured = text is not None
                value = None if text is None else json.loads(text)
                if 'record' in sample:
                    checked = verified_project_title(reply, submitted=fixture['body'], review=src['review'][0],
                                                     record=sample['record'], **selectors)
                    assert checked == value
            except ProjectTitleMismatch:
                value = 'business-mismatch'
            except openai.APIConnectionError:
                value = 'disconnect'
            except api.ResponsePending as exc:
                assert exc.response_id == sample['rid'] and exc.status == 'queued'
                value = 'pending'
            except api.ResponseStreamProtocolError as exc:
                if name == 'key/lost-start':
                    assert exc.response_id == sample['rid']
                value = 'rejected'
            finally:
                if sync:
                    client.close()
                else:
                    await client.close()
            logs[('beta-' if beta else '') + name] = [value, received, structured, sent]
    return logs


print(json.dumps(dict(version=openai.__version__, sync=asyncio.run(run(True)), async_=asyncio.run(run(False)))))
