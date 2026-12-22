"""Pinned SDK reads over a local five-request project tool exchange."""
import asyncio
from copy import deepcopy
import importlib
import json
import os
import sys

import openai

http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
sys.path.insert(0, sys.argv[1])
from tools.serve_responses import tool_input_recovery as helper

sample = json.load(sys.stdin)


async def run(sync, known, beta, case):
    os.environ.pop('OPENAI_CUSTOM_HEADERS',None)
    row = deepcopy(sample)
    src, trace = row['source'], []
    headers = {'OpenAI-Project':'original', 'x-scope':'first'}
    def handle(req):
        assert req.url.host == 'q4t.invalid' and len(trace) < 5
        assert req.headers['authorization'] == 'Bearer fixture'
        trace.append([req.method, req.url.raw_path.decode(), req.headers.get('idempotency-key'),
                      json.loads(req.content) if req.content else None,req.headers['openai-project'],
                      req.headers['x-scope'],req.headers.get('x-transport')])
        if len(trace)==(3 if case.endswith('page') else 1):
            if case.startswith('defaults'):
                client._custom_headers.update({'OpenAI-Project':'other', 'x-scope':'second'})
            if case in ('environment','environment-page'):
                os.environ['OPENAI_CUSTOM_HEADERS'] = 'X-Transport: other'
            if case.startswith('transport'):
                transport.headers['x-transport'] = 'other'
        if len(trace)==4 and case=='lost':
            raise http.ReadError('lost',request=req)
        payload = row['reply'] if len(trace)==1 else row['pages'][len(trace)-2]
        return http.Response(200,json=payload,headers={'x-should-retry':'true'})

    transport = (http.Client if sync else http.AsyncClient)(transport=http.MockTransport(handle),trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        api_key='fixture', base_url='https://q4t.invalid/record/v1', default_headers=headers, max_retries=2,
        http_client=transport,project='original')
    if case=='environment-initial':
        os.environ['OPENAI_CUSTOM_HEADERS'] = 'X-Transport: other'
    options = dict(request=src['request'], response_id=src['resource']['id'], before=row['before'],
                   submission_targets=row['proof'], tool_history=src['history'], mcp_decisions=src['review'],
                   beta=beta,limit=row['limit'],max_pages=row['budget'])
    if known:
        options['followup_id'] = row['rid']
        read = helper.read_tool_followup if sync else helper.read_tool_followup_async
    else:
        options.update(key=row['key'],capabilities=row['capabilities'])
        read = helper.recover_tool_followup if sync else helper.recover_tool_followup_async
    try:
        value = read(client,src['resource'],src['results'],row['body'],**options)
        reply = value if sync else await value
        assert reply.id==row['rid'] and reply.status=='completed'
        status = 'delivered'
    except ValueError as error:
        if not case.startswith('transport') or 'Shared HTTP headers changed' not in str(error):
            raise
        status = 'stopped'
    except openai.APIConnectionError:
        assert case == 'lost'
        status = 'lost'
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return [status,trace]


async def cases(sync):
    return {f'{route}/{selector}/{case}':await run(sync,route=='id',selector=='beta',case)
            for route in ('id','key') for selector in ('normal','beta')
            for case in ('control','defaults','defaults-page','environment-initial','environment','environment-page','transport','transport-page','lost')}


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(cases(True)),async_=asyncio.run(cases(False)))))
