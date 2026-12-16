"""Check native list payloads under matching and misleading SDK transports."""
import hashlib
import json
from pathlib import Path
import sys
import openai
if openai.__version__.startswith('2.'):
    import httpx
else:
    import httpx2 as httpx
sys.path.append(sys.argv[1])
sys.path.insert(0,str(Path(__file__).resolve().parent))
from fixtures import ROOT, samples
sys.path.insert(0,str(ROOT))
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator
from tools.ci.selected_unit import schema_versions_match
from jsonschema import ValidationError
assert schema_versions_match()


def variants():
    records=list(samples())[:7]
    for name,key,options,page,ok in records:
        assert ok
        data=json.dumps(page,ensure_ascii=False).encode()
        yield name,key,options,200,{'Content-Type':'application/json'},data
    _,key,options,page,_=records[0]
    headers={'content-type':'application/json'}
    data=json.dumps(page,ensure_ascii=False).encode()
    yield 'uppercase',key,options,200,{'content-type':'Application/JSON; charset=UTF-8'},data
    yield 'partial',key,options,206,headers,data
    yield 'range',key,options,200,{**headers,'content-range':'bytes 0-99/200'},data
    yield 'accepted',key,options,202,headers,data
    yield 'missing-type',key,options,200,{},data
    yield 'html',key,options,200,{'content-type':'text/html'},data
    yield 'two-types',key,options,200,[('Content-Type','application/json'),('Content-Type','text/html')],data
    yield 'utf16',key,options,200,headers,data.decode().encode('utf-16')
    first=page['first_id']
    cite=dict(start_index=0,end_index=1,title='ok',url='https://example.invalid/')
    row=dict(id=first,role='assistant',content='a',content_parts=None,
             annotations=[dict(type='url_citation',url_citation=cite)])
    value=dict(object='list',data=[row],first_id=first,last_id=first,has_more=False)
    text=json.dumps(value)
    yield 'citation',key,{},200,headers,text.encode()
    yield 'fraction',key,{},200,headers,text.replace('"end_index": 1','"end_index": 1.0000000000000000000001').encode()
    yield 'underflow',key,{},200,headers,text.replace('"start_index": 0','"start_index": -1e-600').encode()
    yield 'unpaired',key,{},200,headers,text.replace('"content": "a"',r'"content": "\ud800"').encode()
    yield 'pair',key,{},200,headers,text.replace('"content": "a"',r'"content": "\ud83d\ude00"').encode()
    yield 'unknown',key,{},404,headers,b'{"error":{"code":"object_not_found","message":"missing"}}'


calls=[]
def dispatch(request):
    assert request.method=='GET' and request.url.host=='q4t.invalid'
    assert request.url.path=='/v1/chat/completions/'+key+'/messages'
    assert dict(request.url.params)=={k:str(v) for k,v in options.items()}
    calls.append(name)
    return httpx.Response(status,headers=headers,content=data)


validator=stored_messages_validator()
decisions={}
with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as client:
    for name,key,options,status,headers,data in variants():
        try:
            page=list_stored_messages(client,key,validator=validator,**options)
        except (ValueError,ValidationError) as exc:
            decisions[name]=type(exc).__name__
        except openai.NotFoundError as exc:
            assert exc.status_code==404
            decisions[name]=404
        else:
            assert page==json.loads(data)
            decisions[name]=True
    assert calls==list(decisions)
print(json.dumps(dict(version=openai.__version__,gets=len(calls),decisions=decisions)))
