"""Drive the unpacked Python client with an in-memory single-request transport."""
from copy import deepcopy
from email.message import Message
import io
import json
from pathlib import Path
import sys
import urllib.error

sys.path.insert(0, str(Path(sys.argv[1]).resolve()/'tools/examples'))
import chat_client as chat


def one(row):
    original, mode = row['request'], row['mode']
    body = deepcopy(original)
    sent = []

    def send(req, timeout):
        assert not sent and req.get_method()=='POST' and timeout>0
        assert req.full_url=='https://q4t.invalid/v1/chat/completions'
        assert req.get_header('Idempotency-key')==key
        assert json.loads(req.data)==(dict(original,q4t_replay_only=True) if mode=='lookup' else original)
        sent.append(mode)
        stream = io.BytesIO(row['wire'].encode())
        stream.status, stream.headers = row['status'], Message()
        stream.headers['Content-Type'] = row['mime']
        stream.headers['X-Q4T-Chat-History'] = row['tag']
        if stream.status>=400:
            raise urllib.error.HTTPError(req.full_url,stream.status,'failed',stream.headers,stream)
        return stream

    client = chat.ChatClient('https://q4t.invalid/v1',api_key='fixture')
    client.opener.open = send
    key = None if mode=='plain' else row['key']
    opts = dict(key=key,capabilities=caps,with_history_id=True)
    try:
        if mode=='plain':
            result = client.complete(body)
        else:
            if mode=='lookup':
                prefix = row.get('prefix')
                value = client.recover_stored_completion(body, completion_id=row['id'],
                    expected_history_id=row['tag'], received_sse=prefix.encode() if prefix else None, **opts)
            else:
                value = client.create_stored_completion(body,**opts)
            assert value['history_id']==row['tag']
            result = value['completion']
        assert result.id==row['id']
        outcome = [result.finish_reason,result.message]
    except chat.RemoteError as exc:
        outcome = [exc.status,exc.code]
    except chat.ProtocolError:
        outcome = 'invalid'
    assert body==original
    return [sent,outcome]


data = json.load(sys.stdin)
caps = chat.read_capabilities(io.BytesIO(data['caps'].encode()), 'qwen3.8-flash-next')
print(json.dumps({name:one(row) for name,row in data['rows'].items()}))
