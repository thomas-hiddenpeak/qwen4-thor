"""Complete-looking Chat bodies on a length-inconsistent custom transport."""
from email.message import Message
import io,json,sys
from pathlib import Path

sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from tools.examples.chat_client import ChatClient, ProtocolError
client=ChatClient('https://q4t.invalid/v1')
results={}
for row in json.load(sys.stdin):
    calls=[]
    def send(request,timeout):
        calls.append(request.get_method())
        raw=row['wire'].encode()
        answer=io.BytesIO(raw)
        answer.status=200
        answer.headers=Message()
        answer.headers['Content-Type']=row['media']
        answer.headers['Content-Length']=str(len(raw)+row['delta'])
        return answer
    client.opener.open=send
    req=row['input']
    try:
        if row['method']=='GET':
            answer=client.stored_completion(req['request_id'],req)
        else:
            answer=client.complete(req)
        assert answer.id==req['request_id'] and answer.message['content'].strip()=='42'
        outcome='answer'
    except ProtocolError as error:
        assert 'response length' in str(error)
        outcome='length'
    assert calls==[row['method']]
    results[row['name']]=outcome
print(json.dumps({'standalone':results}))
