"""In-process SDK reads. Verify the exact original request on marked lookups."""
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

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.serve_responses import stream_client as reader
cases = json.load(sys.stdin)


async def run(sync):
    def send(req):
        assert req.url.host == 'q4t.invalid' and req.headers['x-stainless-retry-count']=='0'
        query = [('beta','true')] if row['beta'] else []
        if mode.startswith('keyed'):
            assert req.method=='POST' and req.url.path=='/v1/responses'
            assert req.headers['idempotency-key']=='k-generation'
            assert json.loads(req.content)==dict(original,q4t_replay_only=True)
        else:
            assert req.method=='GET' and req.url.path=='/v1/responses/'+rid
            if mode in ('replay','resume','suffix'):
                query.append(('stream','true'))
            if mode=='suffix':
                query.append(('starting_after',str(row['after'])))
        assert sorted(req.url.params.multi_items()) == sorted(query)
        calls.append(req.method)
        stream = mode in ('keyed','resume','replay','suffix')
        return httpx.Response(200, content=row['wire' if stream else 'saved'].encode(),
            headers={'content-type':'text/event-stream' if stream else 'application/json'})

    http = (httpx.Client if sync else httpx.AsyncClient)(transport=httpx.MockTransport(send),trust_env=False)
    sdk = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key='fixture',base_url='https://q4t.invalid/v1',
                                                         http_client=http,max_retries=0)
    results = {}
    try:
        for name,row in cases.items():
            rid,mode,body = row['id'],row['mode'],row['body']
            original = deepcopy(body)
            calls = []
            cursor = reader.ResponseStreamCursor(rid)
            history = None
            params = dict(beta=row['beta'],tool_history=history)
            local = dict(request=body,response_id=rid,tool_history=history)
            if 'legacy' in row and Path(sys.argv[1]).name == 'new':
                params['legacy_queue'] = local['legacy_queue'] = deepcopy(row['legacy'])
            try:
                if mode in ('direct','deliver'):
                    resource = json.loads(row['saved'])
                    if mode=='direct':
                        result = reader.read_response_resource(resource,**local)
                    elif row['source']=='answer':
                        result = resource
                    else:
                        result = dict(output=reader.response_client_calls(resource,**local))
                elif mode in ('live','lookup'):
                    events = [json.loads(s[6:]) for s in row['wire'].splitlines() if s.startswith('data: ')]
                    lookup = None
                    if mode == 'lookup':
                        lookup = lambda key:sdk.responses.with_raw_response.retrieve(
                            key,extra_query={'beta':'true'} if row['beta'] else {})
                    options = dict(cursor=cursor,retrieve_stored=lookup,**local)
                    async def stream():
                        for e in events:
                            yield e
                    result = (reader.read_response_terminal(events,**options) if sync else
                              await reader.read_response_terminal_async(stream(),**options))
                else:
                    if mode=='suffix':
                        prefix = [json.loads(x[6:]) for x in row['prefix'].splitlines() if x.startswith('data: ')]
                        try:
                            reader.read_response_terminal(prefix,cursor=cursor,**local)
                            raise AssertionError('accepted prefix')
                        except reader.ResponseStreamProtocolError as exc:
                            assert 'before a terminal' in str(exc) and exc.response_id==rid
                        assert cursor.sequence_number==row['after'] and not cursor.terminal
                        auth = dict(key=bytes(32),scope='test')
                        cursor = reader.ResponseStreamCursor.from_checkpoint(
                            cursor.checkpoint(**auth),response_id=rid,**auth)
                    method = {'suffix':'resume','get':'retrieve','resume':'resume','replay':'replay'}.get(mode,'recover')
                    call = getattr(reader,method+'_stored_response'+('' if sync else '_async'))
                    if mode in ('resume','replay','suffix'):
                        params.update(cursor=cursor)
                    else:
                        params.update(response_id=rid)
                        if mode.startswith('keyed'):
                            params.update(key='k-generation', capabilities=row['capabilities'])
                    reply = call(sdk,body,**params)
                    result = reply if sync else await reply
                if row['source']=='answer':
                    assert reader.response_structured_text(result,**local) == '{"revision": 792}'
                else:
                    output = result['output'] if isinstance(result,dict) else result.output
                    assert len(output)==1
                    action = output[0]
                    actual = action['call_id'] if isinstance(action,dict) else action.call_id
                    assert actual == json.loads(row['saved'])['output'][0]['call_id']
                outcome = 'returned'
            except reader.ResponseStreamProtocolError as exc:
                assert exc.response_id==rid,(name,str(exc),exc.response_id)
                outcome = str(exc)
            assert body==original and cursor.response_id==rid
            assert calls == ([] if mode in ('live','direct','deliver') else
                             ['POST'] if mode.startswith('keyed') else ['GET']), (name,calls)
            results[name] = [calls,outcome,cursor.terminal,cursor.sequence_number]
    finally:
        if sync:
            sdk.close()
        else:
            await sdk.close()
    return results


print(json.dumps(dict(tag='python-'+openai.__version__,sync=asyncio.run(run(True)),asynchronous=asyncio.run(run(False)))))
