"""Replay a real denial both immediately and mid-read. No network or sleeps."""
import io
import json
from email.message import Message
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.examples.chat_client import ChatClient, RemoteError

wire = json.load(sys.stdin)
cid = json.loads(wire['create.wire'])['id']
first = json.loads(wire['small.wire'])['last_id']
api = ChatClient('https://q4t.invalid/v1', api_key='capture')
responses = iter(['denied', 'small', 'denied', 'small', 'next'])
observed = []


def send(req, timeout):
    assert timeout > 0 and req.method == 'GET'
    url = urlsplit(req.full_url)
    assert url.hostname == 'q4t.invalid'
    assert url.path == f'/v1/chat/completions/{cid}/messages'
    name = next(responses)
    observed.append(name)
    query = dict(order=['asc'], limit=['100'])
    if len(observed) in (3, 5):
        query['after'] = [first]
    assert parse_qs(url.query) == query
    reply = io.BytesIO(wire[name + '.wire'].encode())
    reply.headers, reply.status = Message(), 200
    reply.headers['Content-Type'] = 'application/json'
    if name == 'denied':
        raise HTTPError(req.full_url, 503, 'unavailable', reply.headers, reply)
    return reply


api.opener.open = send
for count in (1, 3):
    try:
        api.stored_messages(cid, expected_count=2)
    except RemoteError as error:
        assert error.status == 503 and error.body == wire['denied.wire']
        assert len(observed) == count
    else:
        raise AssertionError('Returned partial history')
assert api.stored_messages(cid, expected_count=2) == json.loads(wire['create.json'])['messages']
print(json.dumps(dict(reader='python', requests=observed, errors=[503, 503], restored=True)))
