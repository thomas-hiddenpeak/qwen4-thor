from email.message import Message
import io
import json
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlsplit

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from tools.examples import chat_client as chat
assert Path(chat.__file__).resolve().is_relative_to(root)


def one(case):
    calls = []
    def send(request, timeout):
        i = len(calls)
        url = urlsplit(request.full_url)
        assert timeout > 0 and request.method == 'GET' and url.netloc == 'q4t.invalid'
        assert url.path == '/v1/chat/completions/'+case['id']+('/messages' if i else '')
        calls.append(sorted(parse_qsl(url.query)))
        if i == 0 and case['swap']:
            case['request']['messages'] = [] if case['outcome'] == 'ok' else case['original']
        response = io.BytesIO(case['wire'][i].encode())
        response.status = 200
        response.headers = Message()
        response.headers['content-type'] = 'application/json'
        response.headers['x-q4t-chat-history'] = case['tag']
        return response

    client = chat.ChatClient('https://q4t.invalid/v1', api_key='fixture')
    client.opener.open = send
    try:
        turn = client.stored_turn(case['id'],case['request'],page_size=case['size'])
        assert turn['messages'] == case['original'] and turn['history_id'] == case['tag']
        assert turn['completion'].message['content'] == case['answer']
        outcome = 'ok'
    except chat.ProtocolError as exc:
        outcome = str(exc)
    return dict(calls=calls,outcome=outcome)


print(json.dumps({'python': {name:one(case) for name,case in json.load(sys.stdin).items()}}))
