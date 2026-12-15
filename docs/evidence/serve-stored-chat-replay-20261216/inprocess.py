"""Exercise both client readers with the production planner's stored projection."""
import io
import json
import sys
from copy import deepcopy
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.examples import chat_client as api


class Reply(io.BytesIO):
    def __init__(self, body):
        super().__init__(json.dumps(body, ensure_ascii=False).encode())
        self.status = 200
        self.headers = Message()
        self.headers['Content-Type'] = 'application/json'


def check(args, outcome):
    cid, pages, count = args['key'], args['pages'], args['count']
    assert pages == untouched
    opened = []

    def send(request, seconds):
        url = urlsplit(request.full_url)
        assert url.path == '/v1/chat/completions/' + cid + '/messages'
        i = len(opened)
        query = dict(order=['asc'], limit=['100'])
        if i:
            query['after'] = [pages[i-1]['last_id']]
        assert parse_qs(url.query) == query and request.method == 'GET'
        assert 0 < seconds <= 23 and request.get_header('Authorization') == 'Bearer capture'
        opened.append(url.query)
        return Reply(pages[i])

    def run(f):
        try:
            return f()
        except api.ProtocolError:
            return None

    with patch.object(client, '_open', side_effect=send):
        result = run(lambda: client.stored_messages(cid, expected_count=count))
    offline = run(lambda: api.restore_stored_messages(cid, pages, expected_count=count))
    assert pages == untouched
    outcome.update(online=result, offline=offline, queries=opened)


client = api.ChatClient('https://q4t.invalid/v1', api_key='capture', timeout=23)
results = {}
for name, case in json.load(sys.stdin).items():
    untouched = deepcopy(case['pages'])
    check(case, results.setdefault(name, {}))
print(json.dumps(results))
