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
    for label in ('tool-only', 'object', 'refusal', 'clipped', 'array', 'missing-key',
                  'dupe', 'cut', 'bad-ref', 'bad-sibling', 'bad-sibling-unselected'):
        test = fixtures.RecoveryContracts()
        test.setUp()
        try:
            request = test.request
            request['response_format']=dict(type='json_object')
            if label in ('bad-ref','missing-key'):
                schema = dict(type='object',properties=dict(n=dict(type='integer')),
                              required=['n'],additionalProperties=False)
                if label=='bad-ref':
                    schema={'$ref':'#/$defs/item','$defs':{'item':{'$ref':'#/$defs/item'}}}
                request['response_format']=dict(type='json_schema',json_schema=dict(name='test',schema=schema))
            if label.startswith('bad-sibling'):
                parsed,wire=test.two_choices()
                if label=='bad-sibling':
                    test.save('round-00-choice.json',fixtures.recovery.choice_receipt(parsed,wire,0))
            elif label=='tool-only':
                test.response()
            else:
                content={'array':'[]','missing-key':'{}','dupe':'{"a":1,"\\u0061":2}',
                         'cut':'{"a":','clipped':'{"a":','refusal':None}.get(label,'{"n":1e400}')
                message=dict(role='assistant',content=content)
                if label=='refusal':message['refusal']='no'
                test.response(message,'length' if label=='clipped' else 'stop')
            row = test.inspect()
            observed[label] = dict(state=row['state'], exposed=len(row.get('pending_tool_calls', [])))
        finally:
            assert test.doCleanups()
print(json.dumps(observed, indent=2))
