"""Exercise both public paths of the extracted Python client, offline."""
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import json
import sys

sys.path.insert(0, str(Path(sys.argv[1]) / 'tools/examples'))
import chat_client as chat


def inspect(case):
    pages, expected, cid = case['pages'], case['messages'], case['id']
    calls = []

    class Opener:
        def open(self, request, timeout):
            i = len(calls)
            url = urlsplit(request.full_url)
            assert request.get_method() == 'GET' and request.data is None
            assert request.get_header('Authorization') == 'Bearer fixture'
            assert url.netloc == 'q4t.invalid' and url.path == f'/v1/chat/completions/{cid}/messages'
            query = dict(order=['asc'], limit=['100'])
            if i:
                query['after'] = [pages[i-1]['last_id']]
            assert parse_qs(url.query) == query
            calls.append('GET')
            stream = BytesIO(json.dumps(pages[i]).encode())
            stream.headers = Message()
            stream.headers['Content-Type'] = 'application/json'
            stream.status = 200
            return stream

    def outcome(read):
        try:
            actual = read(cid, expected_count=len(expected))
        except chat.ProtocolError:
            return False
        assert actual == expected
        return True

    client = chat.ChatClient('https://q4t.invalid/v1', api_key='fixture')
    client.opener = Opener()
    saved = outcome(lambda k, **kw: chat.restore_stored_messages(k, pages, **kw))
    fetched = outcome(client.stored_messages)
    assert saved == fetched
    return [saved, fetched, len(calls)]


print(json.dumps({name: inspect(case) for name, case in json.load(sys.stdin).items()}))
