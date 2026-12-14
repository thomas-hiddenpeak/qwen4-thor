"""Check a stopped, synthetic tool journal. Never reissue the request."""
from dataclasses import asdict
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
reader = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(reader), str(root / 'tools/examples')]
import test_tool_recovery as fixtures
assert Path(fixtures.recovery.__file__).parent == reader
assert Path(fixtures.client.__file__).parent == reader

observed = {}
(root / 'build').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=root / 'build') as temp:
    os.environ['Q4T_TEST_OUTPUT_DIR'] = temp
    for label in ('tool-only', 'with-text', 'bad-option', 'missing', 'empty', 'wrong-lane', 'excess', 'unrequested'):
        test = fixtures.RecoveryContracts()
        test.setUp()
        try:
            if label != 'unrequested':
                test.request.update(logprobs=True, top_logprobs=0)
            if label == 'bad-option':
                test.request['top_logprobs'] = False
            test.submitted()
            msg = dict(fixtures.MESSAGE, content=None if label == 'tool-only' else 'ready')
            value = fixtures.whole(msg, 'tool_calls', test.request['request_id'])
            other = dict(token='other', logprob=-2., bytes=None)
            token = dict(token='ready', logprob=-.1, bytes=list(b'ready'),
                         top_logprobs=[other] if label == 'excess' else [])
            if label != 'missing':
                scores = dict(content=[] if label in ('empty', 'tool-only') else [token], refusal=None)
                if label == 'wrong-lane':
                    scores = dict(content=None, refusal=[token])
                value['choices'][0]['logprobs'] = scores
            raw = json.dumps(value).encode()
            (test.directory / 'round-00-wire.bin').write_bytes(raw)
            parsed = fixtures.client.read_json(BytesIO(raw))
            test.save('round-00-response.json', asdict(parsed))
            row = test.inspect()
            observed[label] = dict(state=row['state'], exposed=len(row.get('pending_tool_calls', [])))
        finally:
            assert test.doCleanups()
print(json.dumps(observed, indent=2))
