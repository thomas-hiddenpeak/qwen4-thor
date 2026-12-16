from email.message import Message
import io,json,sys,urllib.error
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()/'tools/examples'))
import chat_client as chat

observed=[]
for case in json.load(sys.stdin):
    sent=[]
    class Opener:
        def open(self,request,timeout):
            assert request.get_method()=='GET' and request.data is None
            assert request.full_url=='https://q4t.invalid/v1/chat/completions/'+case['id']
            assert request.get_header('Authorization')=='Bearer fixture'
            sent.append('GET')
            stream=io.BytesIO(case['raw'].encode())
            stream.headers=Message()
            stream.headers['Content-Type']='application/json'
            stream.status=case['status']
            if stream.status>=400:
                raise urllib.error.HTTPError(request.full_url,stream.status,'missing',stream.headers,stream)
            return stream
    api=chat.ChatClient('https://q4t.invalid/v1',api_key='fixture')
    api.opener=Opener()
    try:
        outcome=api.stored_completion(case['id'],case['contract']).message['content']
    except chat.RemoteError:
        outcome='missing'
    except chat.ProtocolError:
        outcome='invalid'
    observed.append(dict(name=case['label'],calls=sent,outcome=outcome))
print(json.dumps(observed))
