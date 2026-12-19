import asyncio
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,str(Path(sys.argv[1])/'tools/serve_responses'))
import stream_client as reader
from write_client import single_write_client

fixture = json.load(sys.stdin)
old = sys.argv[2]=='before'
lookup = ('recover','stream')
direct = ('create','direct-cancel','compact','count','delete')


async def run(sync):
    reports = []
    sent = []

    def handle(req):
        assert req.url.host=='q4t.invalid' and not req.url.fragment
        payload = json.loads(req.content) if req.content else None
        sent.append([req.method,req.url.raw_path.decode(),req.headers.get('x-stainless-retry-count'),
                     req.headers.get('openai-beta'),req.headers.get('idempotency-key'),payload])
        assert len(sent)==1
        if row['status']=='lost':
            raise httpx.ReadError('lost',request=req)
        kind = 'text/event-stream' if row['status']==200 and action in ('stream','resume') else 'application/json'
        return httpx.Response(row['status'], content=row['raw'].encode(), headers={
            'content-type':kind,'location':'/v1/responses/resp_other','x-should-retry':'true'})

    transport = (httpx.Client if sync else httpx.AsyncClient)(
        transport=httpx.MockTransport(handle),follow_redirects=True,trust_env=False)
    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(
        http_client=transport,base_url='https://q4t.invalid/gateway/v1',api_key='fixture',max_retries=2)
    named = hasattr(client.beta,'responses')
    try:
        for row in fixture['rows']:
            sent.clear()
            action, body, rid = row['action'], row['body'], row['id']
            cursor = None
            if old and action=='resume':
                continue
            api = 'resource' if named or not row['beta'] else 'resource_query'
            try:
                if action in direct:
                    guard = single_write_client(client)
                    args = {'extra_headers':{'Idempotency-Key':'original'}} if action=='create' else {}
                    if named:
                        service = guard.beta.responses
                        call = {'create':lambda:service.create(**body,**args),
                                'compact':lambda:service.compact(**body),
                                'count':lambda:service.input_tokens.count(**body),
                                'delete':lambda:service.delete(rid),
                                'direct-cancel':lambda:service.cancel(rid)}[action]()
                    else:
                        suffix = {'create':'','compact':'/compact','count':'/input_tokens',
                                  'delete':'/'+rid,'direct-cancel':'/'+rid+'/cancel'}[action]
                        path = '/responses'+suffix+'?beta=true'
                        api = 'sdk_delete' if action=='delete' else 'sdk_post'
                        call = (guard.delete(path,cast_to=object) if action=='delete' else
                                guard.post(path,cast_to=object,body=None if action=='direct-cancel' else body,
                                           options={'headers':args.get('extra_headers',{})}))
                elif action in ('items','next'):
                    params = dict(order='asc', limit=1)
                    if row['after']:
                        params['after'] = row['after']
                    once = client.with_options(max_retries=0)
                    if named:
                        call = once.beta.responses.input_items.list(rid,**params)
                    else:
                        api = 'sdk_get'
                        # Python 2.8.1 replaces embedded query parameters when paginating.
                        path = '/responses/'+rid+'/input_items'
                        if old:
                            path += '?beta=true'
                        else:
                            params['beta'] = 'true'
                        call = once.get(path,cast_to=object,
                                        options={'params':params,'follow_redirects':False})
                else:
                    opts = dict(multi_agent=row['multi'])
                    if row['beta']:
                        opts['beta'] = True
                    if action=='resume':
                        name = 'resume_stored_response'
                        cursor = reader.ResponseStreamCursor(rid,row['position'])
                        opts.update(cursor=cursor)
                        if row['name']=='resume-project':
                            opts['retrieval_include']=['file_search_call.results','web_search_call.results']
                    elif action in lookup:
                        name = 'recover_stored_response'
                        opts.update(key='original',capabilities=fixture['capabilities'])
                    else:
                        name = 'cancel_background_response' if action=='cancel' else 'retrieve_stored_response'
                        opts.update(response_id=rid)
                        if action=='project':
                            opts['retrieval_include']=['file_search_call.results','web_search_call.results']
                    call = getattr(reader,name+('' if sync else '_async'))(client,body,**opts)
                result = call if sync else await call
                if action in ('items','next'):
                    data = result.to_dict() if named else result
                    assert data['first_id']==json.loads(row['raw'])['first_id']
                    outcome = 'page'
                else:
                    assert result.id==rid and result.output[0].content[0].text.strip()=='42'
                    outcome = result.status
                    if cursor:
                        assert cursor.terminal and cursor.sequence_number==9
                if cursor:
                    assert row['name'] not in ('resume-gap','resume-truncated','resume-foreign')
            except reader.ResponseStreamProtocolError as exc:
                assert cursor and row['name'] in ('resume-gap','resume-truncated','resume-foreign'),str(exc)
                outcome = 'rejected'
            except openai.APIStatusError as exc:
                assert exc.status_code==row['status']
                outcome = str(exc.status_code)
                if exc.status_code in (404,409):
                    outcome += '/'+exc.response.json()['error']['code']
            except openai.APIConnectionError:
                assert row['status']=='lost'
                outcome='disconnect'
            except (TypeError,ValueError) as exc:
                assert old and row['beta'] and not sent and ('beta' in str(exc) or 'relative SDK' in str(exc)), str(exc)
                outcome='blocked'
            if cursor and outcome!='completed':
                assert not cursor.terminal and cursor.sequence_number==row['position']
            assert client.max_retries==2 and transport.follow_redirects
            reports.append([row['name'], api, outcome,sent.copy()])
    finally:
        if sync:
            client.close()
        else:
            await client.close()
    return reports


async def main():
    print(json.dumps(dict(version=openai.__version__, sync=await run(True), async_=await run(False))))


asyncio.run(main())
