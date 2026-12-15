"""Read temporary, internally consistent wire and receipt pairs without dispatch."""
from dataclasses import asdict
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
reader = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(reader), str(ROOT / 'tools/examples'), str(HERE)]
import test_tool_recovery as fixtures
from replay import cases
chat = fixtures.client
assert Path(fixtures.recovery.__file__).parent == reader == Path(chat.__file__).parent


def inspect(row):
    test = fixtures.RecoveryContracts()
    test.setUp()
    try:
        # Project the captured response into the test journal's message history.
        req = test.request
        body = row['body']
        for field in ('request_id', 'response_format', 'tools', 'tool_choice', 'parallel_tool_calls',
                      'stream', 'stream_options', 'logprobs', 'top_logprobs'):
            if field in body:
                req[field] = body[field]
            else:
                req.pop(field, None)
        test.submitted()
        raw = row['raw'].encode()
        (test.directory / 'round-00-wire.bin').write_bytes(raw)
        result = (chat.read_sse if req['stream'] else chat.read_json)(BytesIO(raw))
        test.save('round-00-response.json', asdict(result))
        saved = test.inspect()  # Also checks unchanged files and automatic_retry == False.
        return [saved['state'], len(saved.get('pending_tool_calls', []))]
    finally:
        assert test.doCleanups()


def sibling(valid, select):
    test = fixtures.RecoveryContracts()
    test.setUp()
    try:
        test.request.update(n=2, response_format=dict(type='json_schema', json_schema=dict(
            name='record', schema=dict(type='object', properties={'count': {'const': 16}}, required=['count']))))
        test.submitted()
        envelope = fixtures.whole(identifier=test.request['request_id'])
        envelope['choices'].insert(0, dict(index=1, finish_reason='stop', message=dict(
            role='assistant', content=json.dumps(dict(count=16 if valid else 17)))))
        raw = json.dumps(envelope).encode()
        (test.directory / 'round-00-wire.bin').write_bytes(raw)
        parsed = chat.read_json(BytesIO(raw))
        test.save('round-00-response.json', asdict(parsed))
        if select:
            test.save('round-00-choice.json', fixtures.recovery.choice_receipt(parsed, raw, 0))
        saved = test.inspect()
        return [saved['state'], len(saved.get('pending_tool_calls', []))]
    finally:
        assert test.doCleanups()


(ROOT / 'build').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=ROOT / 'build') as temp:
    os.environ['Q4T_TEST_OUTPUT_DIR'] = temp
    table = {row['label']: inspect(row) for row in cases()}
    for valid in (True, False):
        for select in (True, False):
            table[f'sibling_{valid}_{select}'] = sibling(valid, select)
    print(json.dumps(table, indent=2))
