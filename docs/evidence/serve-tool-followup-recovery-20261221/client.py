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
            append,known = mode=='append',mode in ('resume','get')
            for beta in ([False] if append else [False,True]):
                label = ('beta-' if beta else '')+name
                sent.clear()
                key = 'lookup-'+label
                opts = dict(key=key, capabilities=data['capabilities'])
                checks = dict(request=parent['request'],response_id=parent['resource']['id'],
                              confirmed_call_ids=parent['confirmed'],tool_history=parent.get('history'))
                args = parent['resource'],parent['results']
                built = api.response_tool_outputs(*args,**checks)
                assert built==parent['expected']
                ready = hasattr(api,'verified_response_tool_submission')
                if ready:
                    original = api.verified_response_tool_submission(*args,body,conversation_id=row.get('owner'),**checks)
                    assert original==body
                else:
                    original = deepcopy(body)
                # Exactly one write. For known IDs the first SSE event arrives
                # before EOF. Otherwise the connection fails after the POST.
                once = single_write_client(client)
                headers = {'Idempotency-Key':key}
                cursor = api.ResponseStreamCursor()
                try:
                    if append:
                        op = once.conversations.items.create(row['owner'],items=original['items'],extra_headers=headers)
                    else:
                        named = beta and getattr(getattr(once,'beta',None),'responses',None)
                        options = dict(extra_body=original,extra_headers=headers)
                        if 'stream' in original:
                            options['stream'] = original['stream']
                        if beta and not named:
                            options['extra_query'] = dict(beta='true')
                        op = (named or once.responses).create(**options)
                    events = op if sync else await op
                    if sync:
                        with events:
                            api.read_response_terminal(events,cursor=cursor,request=body)
                    else:
                        async with events:
                            await api.read_response_terminal_async(events,cursor=cursor,request=body)
                    raise AssertionError('short first write unexpectedly completed')
                except openai.APIConnectionError:
                    assert not known
                except api.ResponseStreamProtocolError:
                    assert known and cursor.response_id==row['rid'] and cursor.sequence_number==0 and not cursor.terminal
                assert len(sent)==1
                before = [cursor.sequence_number,cursor.terminal]
                stage = 'local'
                owner = row.get('local_owner',row.get('owner'))
                submitted = deepcopy(row.get('changed',body))
                try:
                    if ready:
                        approved = api.verified_response_tool_submission(*args,submitted,conversation_id=owner,**checks)
                    else:
                        # The previous builder checks the outputs but cannot
                        # bind a saved operation. Do not replay a damaged body.
                        if 'changed' in row or 'local_owner' in row:
                            results[label] = ['manual',sent.copy(),before,before,None]
                            continue
                        approved = submitted
                    assert approved==submitted
                    stage = 'protocol'
                    if append:
                        reply = await call(api.recover_stored_write,client,
                            '/v1/conversations/'+owner+'/items',approved,**opts)
                        value = [r['call_id'] for r in reply['data']]
                        stage = 'receipt'
                    else:
                        if mode=='get':
                            reply = await call(api.retrieve_stored_response,client,approved,beta=beta,
                                               response_id=cursor.response_id)
                        elif mode=='resume':
                            reply = await call(api.resume_stored_response,client,approved,beta=beta,cursor=cursor)
                        else:
                            rid = row['rid'] if name.endswith('-id') else None
                            reply = await call(api.recover_stored_response,client,approved,beta=beta,
                                              response_id=rid,**opts)
                        assert reply.id==row['rid'] and reply.status=='completed'
                        value = json.loads(api.response_structured_text(reply,request=approved))
                        stage = 'answer' if value==row['answer'] else 'quality'
                except api.ResponsePending as e:
                    assert e.response_id==row['rid'] and e.status=='queued'
                    stage,value = 'pending',e.response_id
                except api.ResponseStreamProtocolError:
                    value = None
                except openai.APIStatusError as e:
                    assert e.status_code==409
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
