"""Use the standard-library reader with an isolated opener and recorded payloads."""
from email.message import Message
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
import sys
from urllib.error import HTTPError, URLError

sys.path.insert(0,str(Path.cwd()))
from tools.examples.chat_client import ChatClient, ProtocolError

sample=json.load(sys.stdin)
ident=sample['detail']['id']


def run(turn,when,fault):
    sent=[]
    plan=([[200,sample['detail']]] if turn else [])+sample['pages']
    api=ChatClient('https://fixture.invalid/project/v1',api_key='fixture',timeout=15)

    def send(request,timeout,channel='original'):
        assert 0<timeout<=15 and request.method=='GET' and request.data is None
        index=len(sent)
        sent.append([request.full_url,request.get_header('Authorization')=='Bearer fixture',channel,None,None])
        if index==when:
            if fault=='prefix':
                api.base='https://fixture.invalid/other/v1'
            if fault=='key':
                api.api_key='next'
            if fault=='transport':
                api.opener=SimpleNamespace(open=lambda req,timeout:send(req,timeout,'late'))
        if fault=='lost' and index==len(plan)-1:
            raise URLError('lost')
        code,value=plan[index]
        raw=BytesIO(json.dumps(value).encode())
        raw.status=code
        raw.headers=Message()
        raw.headers['Content-Type']='application/json'
        raw.headers['X-Q4T-Chat-History']='b'*32 if fault=='wrong-tag' and index==len(plan)-1 else sample['tag']
        if code==503:
            raise HTTPError(request.full_url,code,'busy',raw.headers,raw)
        return raw

    api.opener=SimpleNamespace(open=send)
    options=dict(page_size=4,expected_count=6,expected_history_id=sample['tag'],shrink_on_pressure=True)
    verdict='ok'
    try:
        if turn:
            result=api.stored_turn(ident,sample['body'],**options)
            assert result['history_id']==sample['tag']
            messages=result['messages']
        else:
            messages=api.stored_messages(ident,**options)
        assert messages==sample['body']['messages']
    except ProtocolError as error:
        if fault!='wrong-tag' or 'history changed' not in str(error):
            raise
        verdict='rejected'
    except URLError:
        assert fault=='lost'
        verdict='lost'
    return [verdict,sent]


print(json.dumps({f'{route}/{when}/{case}':run(route=='turn',when,case)
                  for route in ('turn','messages')
                  for when in ([0,1,2] if route=='turn' else [0,1])
                  for case in sample['shared']+sample['python']}))
