import asyncio
import json
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx

sys.path.insert(0,sys.argv[1])
sys.path.append(sys.argv[2])
from tools.serve_responses import files_client as files
from tools.serve_chat_storage import python_client as chat

samples = json.load(sys.stdin)
case = samples['case']
validator = chat.stored_messages_validator()
reply, sent = [], []
redirect = '/shifted'
path = '/tenant/v1/chat/completions/'+case['id']


def dispatch(request):
    assert request.url.host=='q4t.invalid' and request.method=='GET'
    assert not request.content
    retry = config=='retry' and len(sent)==1
    assert request.headers['x-stainless-retry-count']==('1' if retry else '0')
    sent.append([request.url.path,dict(request.url.params)])
    if config=='retry' and len(sent)==1:
        return httpx.Response(503,headers={'retry-after-ms':'1'},json={'error':{'message':'busy'}})
    if config in ('first','later') and len(sent)==(1 if config=='first' else 2):
        return httpx.Response(307,headers={'location':redirect})
    if action=='files':
        data = samples['filtered' if request.url.path==redirect or 'purpose' in request.url.params else 'files']
        return httpx.Response(200,content=data.encode(),headers={'content-type':'application/json'})
    step = case['steps'][int('after' in request.url.params or
                              (config=='later' and action=='history' and request.url.path==redirect))]
    detail = action=='turn' and (len(sent)==1 or (config=='first' and request.url.path==redirect))
    return httpx.Response(200,content=(samples['detail'] if detail else step['body']).encode(),
                          headers=step['headers'])


async def check(client, mode):
    original = client.request
    sent.clear()
    try:
        if action=='files':
            pages = (list(files.iter_file_pages(client)) if mode=='sync' else
                     [p async for p in files.iter_file_pages_async(client)])
            assert len(pages)==1
            assert pages[0] in (json.loads(samples['files']),json.loads(samples['filtered']))
            outcome = len(pages[0]['data'])
        else:
            fn = dict(history='restore_stored_history',page='list_stored_messages',turn='restore_stored_turn')[action]
            read = getattr(chat,fn+('_async' if mode=='async' else ''))
            args = [client,case['id']]
            kwargs = dict(validator=validator,expected_count=case['count'])
            if action=='page':
                kwargs.update(limit=1,order='asc',extra_query={'q4t_history_id':case['expected']})
            else:
                kwargs.update(expected_history_id=case['expected'],page_size=1)
                if action=='turn':
                    args.append(samples['request'])
            response = read(*args,**kwargs)
            if mode=='async':
                response = await response
            if action=='page':
                assert response==json.loads(case['steps'][0]['body'])
            else:
                assert (response['messages'] if action=='turn' else response)==case['original']
            outcome='accepted'
    except openai.APIStatusError as error:
        assert error.status_code==307 and config in ('first','later')
        outcome='redirect_error'
    except ValueError as error:
        if 'Unexpected SDK query' not in str(error):raise
        outcome='rejected'
    assert client.max_retries==2 and client._client.follow_redirects and client.request==original
    reply.append([mode,action,config,outcome,sent.copy()])


async def run():
    global action,config
    policy = sys.argv[3:]==['policy']
    actions = ('page','history') if policy else ('files','page','history','turn')
    settings = ('retry',) if policy else ('clean','first','later','defaults','transport','fragment')
    for action in actions:
        for config in settings:
            if config=='later' and action in ('files','page'):continue
            base='https://q4t.invalid/tenant/v1'+('#x' if config=='fragment' else '')
            default = {'purpose':'evals'} if action=='files' else {'extra':'1'}
            options=dict(api_key='fixture',base_url=base,max_retries=2,
                         default_query=default if config=='defaults' else {})
            def transport():
                return dict(transport=httpx.MockTransport(dispatch),follow_redirects=True,
                            params=default if config=='transport' else {})
            with openai.OpenAI(http_client=httpx.Client(**transport()),**options) as client:
                await check(client,'sync')
            async with openai.AsyncOpenAI(http_client=httpx.AsyncClient(**transport()),**options) as client:
                await check(client,'async')


asyncio.run(run())
print(json.dumps(reply))
