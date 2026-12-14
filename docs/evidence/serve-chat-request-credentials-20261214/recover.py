"""Check a stopped, synthetic tool journal. Never reissue the request."""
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
    for label, identifier in [('valid', 'a_B-9'), ('max', 'f'*128), ('over', 'f'*129),
                              ('space', 'id x'), ('slash', 'id/2'), ('unicode', '中文'),
                              ('auto', 'chatcmpl-auto-x'), ('legacy_auto', 'cmpl-auto-y')]:
        test = fixtures.RecoveryContracts()
        test.setUp()
        try:
            test.request['request_id'] = identifier
            test.response()
            row = test.inspect()
            observed[label] = dict(state=row['state'], exposed=len(row.get('pending_tool_calls', [])))
        finally:
            assert test.doCleanups()
print(json.dumps(observed, indent=2))
