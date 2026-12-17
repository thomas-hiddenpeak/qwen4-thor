import openai,sys,json
import httpx2 as httpx
from pathlib import Path
w=Path(__file__).resolve().parent
session='as_test'
targets=[('create',lambda s:s.create(agent=dict(model='qwen3.8-flash-next'),environment=dict(type='none'))),
         ('update',lambda s:s.update(session,metadata={'stage':'old'})),
         ('cancel',lambda s:s.events.create(session,events=[{'type':'agent.session.input.cancel'}])),
         ('unknown-cancel',lambda s:s.events.create(session,events=[{'type':'agent.session.input.cancel'}],idempotency_key='unseen')),
         ('result',lambda s:s.events.create(session,events=[dict(type='agent.session.input.tool_result',turn_id='turn_one',call_id='call_one',success=True,output='794')],idempotency_key='once'))]
reports={}
for label,f in targets:
    stream=[]
    def intercept(req):
        assert req.method=='POST' and req.headers.get('OpenAI-Beta')=='agents=v1'
        stream.append(dict(path=req.url.path,key=req.headers.get('Idempotency-Key'),
            count=req.headers.get('X-Stainless-Retry-Count'),method=req.method,body=json.loads(req.content)))
        if len(stream)==1:raise httpx.ReadError('lost',request=req)
        if label=='result':return httpx.Response(202,content=b'',headers={'Content-Type':'application/json'})
        return httpx.Response(409,json={'error':{'message':'lost','code':'stored_write_outcome_unknown'}},headers={'X-Should-Retry':'false'})
    client=httpx.Client(transport=httpx.MockTransport(intercept),trust_env=False)
    with openai.OpenAI(api_key='fixture',http_client=client,base_url='https://127.0.0.1/v1') as sdk:
        try:
            f(sdk.beta.agents.sessions)
            assert label=='result'
        except openai.ConflictError as err:
            assert err.code=='stored_write_outcome_unknown'
    assert len(stream)==2 and stream[0]['count']=='0' and stream[1]==dict(stream[0],count='1')
    assert stream[0]['key']=={'result':'once','unknown-cancel':'unseen'}.get(label)
    reports[label]=stream
    print(label,stream[0]['path'],stream[0]['key'])
(w/'sdk-requests.json').write_text(json.dumps(dict(version=openai.__version__,httpx=httpx.__version__,reports=reports),indent=2)+'\n')
