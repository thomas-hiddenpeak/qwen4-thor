"""Test each archive after extracting its eight verified files."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from tools.serve_responses.stream_client import (
    ResponseStreamProtocolError, response_tool_outputs, verified_response_tool_submission)

c = json.load(sys.stdin)
src, batch = c['source'], c['appends'][0]
args = src['resource'], batch['results']
original = dict(request=src['request'], response_id=args[0]['id'], tool_history=src['history'])
append = dict(original, conversation_id=batch['conversation'])
targets = dict(batch['targets'], resolved_items=batch['receipt']['data'])
submitted = batch['submitted']
result = []
for call in (lambda: response_tool_outputs(*args, **append),
             lambda: verified_response_tool_submission(*args, submitted, **append, submission_targets=targets)):
    try:
        call()
        raise AssertionError("Unexpected partial append")
    except ResponseStreamProtocolError as error:
        assert str(error) == 'Missing synchronous tool result'
        result.append(str(error))
if sys.argv[2] == 'new':
    assert response_tool_outputs(*args, **append, partial_append=True) == submitted['items']
    assert verified_response_tool_submission(*args, submitted, **append, partial_append=True,
                                             submission_targets=targets) == submitted
    result.extend(['partial', 'receipt'])
assert response_tool_outputs(args[0], src['results'], **original,
                             confirmed_call_ids=targets['call_ids']) == c['body']['input']
result.append('complete')
print(json.dumps(result))
