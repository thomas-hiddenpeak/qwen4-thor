"""Read the original media response with a derived program caller."""
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.serve_responses.stream_client import read_response_resource, ResponseStreamProtocolError

row = json.load(sys.stdin)
request = row['body']
assert 'call_id' not in request['input'][1]
try:
    reply = read_response_resource(row['reply'], request=request, response_id=row['rid'],
                                   tool_history=dict(inherited=row['before']))
    assert reply['id'] == row['rid'] and 'call_id' not in request['input'][1]
    print('read')
except ResponseStreamProtocolError as exc:
    assert str(exc) == 'Invalid program child ID'
    print('missing id')
