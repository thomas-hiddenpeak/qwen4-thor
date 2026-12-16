"""Write or consume a test checkpoint in a separate process using a reviewed reader."""
import json
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
import stream_client as reader

row = json.load(sys.stdin)
rid = row['response']['id']
auth = dict(key=bytes(range(32)), scope='fixture')
args = dict(request=row['request'], response_id=rid, retrieval_include=row['get'])
file = Path(sys.argv[2])
if sys.argv[3] == 'save':
    cursor = reader.ResponseStreamCursor()
    try:
        reader.read_response_terminal(row['events'][:2], cursor=cursor, **args)
        raise AssertionError('Expected interruption')
    except reader.ResponseStreamProtocolError as exc:
        assert 'before a terminal' in str(exc)
    assert cursor.sequence_number == 1 and not cursor.terminal
    with file.open('x') as out:
        out.write(cursor.checkpoint(**auth))
else:
    token = file.read_text()
    cursor = reader.ResponseStreamCursor.from_checkpoint(token, response_id=rid, **auth)
    assert cursor.sequence_number == 1 and not cursor.terminal
    try:
        result = reader.read_response_terminal(row['events'][2:], cursor=cursor, **args)
        assert result['id'] == rid and cursor.terminal
        print('resumed')
    except reader.ResponseStreamProtocolError as exc:
        assert 'Request tool settings changed' in str(exc)
        assert cursor.sequence_number == 1 and not cursor.terminal
        assert cursor.checkpoint(**auth) == token
        # Only a separate lookup is allowed after a policy mismatch.
        stored = reader.read_response_resource(row['response'], **args)
        assert stored['id'] == rid and stored['output'] == row['response']['output']
        print('held-and-read-stored')
