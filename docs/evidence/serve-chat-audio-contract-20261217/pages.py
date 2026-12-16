"""Drive the actual SDK list operation using only an in-memory HTTP transport."""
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
from matrix import ROOT, inputs, page
sys.path.insert(0,str(ROOT))
from tools.serve_chat_storage.python_client import (
    list_stored_messages, restore_stored_history, stored_messages_validator)
from tools.ci.selected_unit import schema_versions_match
from tools.examples.chat_client import ProtocolError
from jsonschema import ValidationError

assert schema_versions_match()
calls = []
cursor = 0


def dispatch(request):
    global cursor
    assert request.method == 'GET' and request.url.host == 'q4t.invalid'
    assert request.url.path == '/v1/chat/completions/chatcmpl_local/messages'
    assert request.url.params.get('order') == 'asc'
    assert request.url.params.get('after') == (pages[cursor-1]['last_id'] if cursor else None)
    calls.append(key)
    reply=pages[cursor]
    cursor+=1
    return httpx.Response(200,json=reply)


def fixture(body):
    wire=page(body,True)
    for i,row in enumerate(wire['data']):
        row['id']='chatmsg_'+hashlib.sha256(f'chatcmpl_local:{i}'.encode()).hexdigest()
    wire.update(first_id=wire['data'][0]['id'],last_id=wire['data'][-1]['id'])
    return wire


result = {}
validator = stored_messages_validator()
with openai.OpenAI(api_key='fixture',base_url='https://q4t.invalid/v1',max_retries=0,
                   http_client=httpx.Client(transport=httpx.MockTransport(dispatch))) as sdk:
    for key,body in inputs():
        if key.startswith('aggregate-'):
            break  # byte boundaries covered by the native and schema matrix
        pages=[fixture(body)]
        cursor=0
        try:
            actual=list_stored_messages(sdk,'chatcmpl_local',validator=validator,order='asc')
        except ValidationError:
            result[key]=False
        else:
            assert actual==pages[0]
            result[key]=True
        assert cursor==1
        if key in ('split-eight','split-nine'):
            key='pages-'+key
            pages=[dict(pages[0],data=[row],first_id=row['id'],last_id=row['id'],has_more=i==0)
                   for i,row in enumerate(pages[0]['data'])]
            cursor=0
            try:
                values=restore_stored_history(sdk,'chatcmpl_local',validator=validator,
                                              expected_count=2,page_size=1)
            except ProtocolError as error:
                assert 'too many stored audio parts' in str(error)
                result[key]=False
            else:
                assert values==body['messages']
                result[key]=True
            assert cursor==2
print(json.dumps(dict(version=openai.__version__,gets=len(calls),decisions=result)))
