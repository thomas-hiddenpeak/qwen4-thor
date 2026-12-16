"""Run the unpacked standard library ChatClient against the recorded transport."""
from copy import deepcopy
from email.message import Message
import io
import json
from pathlib import Path
import sys
import urllib.error

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / 'tools/examples'))
import chat_client as chat

data=json.load(sys.stdin)
caps=chat.read_capabilities(io.BytesIO(data['caps'].encode()), 'qwen3.8-flash-next')
rows=[]
for case in data['rows']:
    sent=[]
    class Opener:
        def open(self, request, timeout):
            assert request.get_method()=='POST' and not sent
            assert request.full_url=='https://q4t.invalid/v1/chat/completions'
            assert request.get_header('Authorization')=='Bearer fixture'
            assert request.get_header('Idempotency-key')==case['key']
            assert json.loads(request.data)==case['sent']
            sent.append('lookup' if case['lookup'] else 'create')
            stream=io.BytesIO(case['raw'].encode())
            stream.headers=Message()
            stream.headers['Content-Type']=case['media']
            stream.status=case['status']
            if stream.status>=400:
                raise urllib.error.HTTPError(request.full_url,stream.status,'missing',stream.headers,stream)
            return stream
    api=chat.ChatClient('https://q4t.invalid/v1',api_key='fixture')
    api.opener=Opener()
    current=deepcopy(caps)
    if case.get('unsupported'):
        del current['application_state']['stored_chat_creation_receipt']
    options=dict(key=case['key'],capabilities=current)
    body=deepcopy(case['original'])
    try:
        result=(api.recover_stored_completion(body, completion_id=case['pin'], **options)
                if case['lookup'] else api.create_stored_completion(body, **options))
        assert result.id==case['id']
        if result.finish_reason=='tool_calls':
            tool,=result.message['tool_calls']
            assert tool['function']==dict(name='read_release_record',arguments='{}')
            outcome=tool['id']
        else:
            assert result.finish_reason=='stop'
            outcome=result.message['content']
    except chat.RemoteError as error:
        assert error.status==409 and error.code=='stored_write_outcome_unknown'
        outcome='unknown'
    except chat.ProtocolError:
        outcome='invalid'
    assert body==case['original']
    rows.append(dict(name=case['name'],sent=sent,outcome=outcome))
print(json.dumps(rows))
