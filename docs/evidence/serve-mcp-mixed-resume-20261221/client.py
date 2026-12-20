"""Generated SDK writes and real reader entry points on an isolated transport."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
sys.path.append(str(Path(__file__).resolve().parents[3]/'tools/serve_responses'))
import stream_client as api
from write_client import single_write_client

data = json.load(sys.stdin)


async def run(sync):
    sent, results = [], {}
    def handle(req):
        assert req.url.host=='q4t.invalid'
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get('idempotency-key'),
                     json.loads(req.content) if req.content else None])
        if len(sent)==1:
            if not known:
                raise httpx.ReadError('lost after POST',request=req)
            reply = row['first']
        else:
            assert len(sent)==2
            reply = row['reply']
        if isinstance(reply,str):
            return httpx.Response(200,headers={'content-type':'text/event-stream'},content=reply.encode())
        return httpx.Response(row.get('status',200),json=reply,headers={'x-should-retry':'true'})

    async def call(fn,*args,**kw):
        if sync:
            return fn(*args,**kw)
        return await getattr(api,fn.__name__+'_async')(*args,**kw)

    transport = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(handle),trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
        max_retries=1,http_client=transport)
    try:
        for name,row in data['rows'].items():
            parent,mode,body = row['source'],row['mode'],row['body']
            known = mode in ('resume','get')
            checks = dict(request=parent['request'],response_id=parent['resource']['id'],
                          tool_history=parent['history'])
            args = parent['resource'],parent['results']
            if data.get('baseline'):
                # Independently valid decisions and tool outputs cannot be
                # checked as one submitted body through the previous entry.
                api.response_mcp_decisions(args[0],parent['review'],**checks)
                if args[1]:
                    api.response_tool_outputs(*args,**checks)
                try:
                    api.verified_response_tool_submission(*args,body,**checks)
                except api.ResponseStreamProtocolError:
                    assert not sent
                    results[name] = 'unverified'
                    continue
                raise AssertionError('baseline unexpectedly accepted a mixed write')

            def verify(submitted,review):
                return api.verified_response_tool_submission(*args,submitted,**checks,mcp_decisions=review)

            def reviewed(review):
                return dict(mcp_approval_requests=api.response_mcp_decisions(
                    parent['resource'],review,**checks)['mcp_approval_requests'])

            for beta in (False, True):
                label = ('beta-' if beta else '')+name
                sent.clear()
                key = 'lookup-'+label
                original = verify(body,parent['review'])
                assert original==body and original is not body
                local = reviewed(parent['review'])
                once = single_write_client(client)
                named = beta and getattr(getattr(once,'beta',None),'responses',None)
                options = dict(extra_body=original,extra_headers={'Idempotency-Key':key})
                if 'stream' in original:
                    options['stream'] = original['stream']
                if beta and not named:
                    options['extra_query'] = dict(beta='true')
                cursor = api.ResponseStreamCursor()
                try:
                    op = (named or once.responses).create(**options)
                    events = op if sync else await op
                    if sync:
                        with events:
                            api.read_response_terminal(events,cursor=cursor,request=original,**local)
                    else:
                        async with events:
                            await api.read_response_terminal_async(events,cursor=cursor,request=original,**local)
                    raise AssertionError('unexpected complete response')
                except openai.APIConnectionError:
                    assert not known
                except api.ResponseStreamProtocolError:
                    assert known and cursor.response_id==row['rid'] and not cursor.terminal
                    assert cursor.sequence_number==row['position'], (label,cursor.sequence_number)
                assert len(sent)==1
                before = [cursor.sequence_number,cursor.terminal]
                stage = 'local'
                try:
                    review = row.get('altered',parent['review'])
                    submitted = deepcopy(row.get('changed',body))
                    change = row.get('cursor_change')
                    if change=='order':
                        submitted['input'].reverse()
                    checked = verify(submitted,review)
                    assert checked==submitted
                    local = reviewed(review)
                    if mode=='resume':
                        stage = 'cursor'
                        signing = dict(key=b'k'*32,scope='offline-'+label)
                        token = cursor.checkpoint(**signing)
                        if change=='scope':
                            signing['scope'] += '-other'
                        if change=='request':
                            checked['metadata'] = dict(tag='other')
                        if change=='proposal':
                            local['mcp_approval_requests'][0]['arguments'] += ' '
                        cursor = api.ResponseStreamCursor.from_checkpoint(token,response_id=row['rid'],**signing)
                    stage = 'protocol'
                    if mode=='get':
                        reply = await call(api.retrieve_stored_response,client,checked,beta=beta,
                                           response_id=cursor.response_id,**local)
                    elif mode=='resume':
                        reply = await call(api.resume_stored_response,client,checked,beta=beta,cursor=cursor,**local)
                    else:
                        reply = await call(api.recover_stored_response,client,checked,beta=beta,
                                           key=key,capabilities=data['capabilities'],**local)
                    assert reply.id==row['rid'] and reply.status=='completed'
                    item = reply.output[0]
                    stage = 'approved' if item.status=='completed' else 'denied'
                    if stage=='denied':
                        assert api._field(item.error,'content')['code']=='mcp_approval_denied'
                    value = [reply.id,item.approval_request_id,item.arguments,item.status]
                except api.ResponseStreamProtocolError:
                    if mode=='resume' and stage=='protocol' and len(sent)==1:
                        stage = 'cursor'
                    value = None
                except openai.APIStatusError as e:
                    assert e.status_code==row['status']
                    stage,value = e.code,None
                assert client.max_retries==1
                results[label] = [stage,sent.copy(),before,[cursor.sequence_number,cursor.terminal],value]
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return results


print(json.dumps(dict(version=openai.__version__,sync=asyncio.run(run(True)),async_=asyncio.run(run(False)))))
