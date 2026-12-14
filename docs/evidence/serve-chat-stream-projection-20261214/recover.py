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
    test = fixtures.RecoveryContracts()
    test.setUp()
    try:
        test.response()
        path = test.directory / 'round-00-request.json'
        for name, opts in [('null', None), ('empty', {}), ('usage', dict(include_usage=False)),
                           ('obfuscation', dict(include_obfuscation=True))]:
            path.write_text(json.dumps(dict(test.request, stream_options=opts)))
            row = test.inspect()
            observed[name] = dict(state=row['state'], exposed=len(row.get('pending_tool_calls', [])))
    finally:
        test.doCleanups()
print(json.dumps(observed, indent=2))
