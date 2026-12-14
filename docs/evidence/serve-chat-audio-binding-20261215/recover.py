"""Check a stopped, synthetic tool journal. Never reissue the request."""
from decimal import Decimal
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
    for label in ('tool-only', 'with-text', 'unrequested', 'missing', 'changed', 'empty', 'hidden-text'):
        test = fixtures.RecoveryContracts()
        test.setUp()
        try:
            audio = dict(id='audio_fixture', expires_at=42, transcript='ready', data='AAEC/w==')
            if label != 'unrequested':
                test.request.update(modalities=['text', 'audio'], audio={'voice': 'ryan', 'format': 'pcm16'})
            msg = dict(fixtures.MESSAGE, content=None if label in ('tool-only', 'hidden-text') else 'ready')
            if label not in ('missing', 'tool-only'):
                msg['audio'] = audio
            if label in ('empty', 'changed'):
                audio['transcript'] = '' if label == 'empty' else 'different'
            test.response(msg)
            row = test.inspect()
            observed[label] = dict(state=row['state'], exposed=len(row.get('pending_tool_calls', [])))
        finally:
            assert test.doCleanups()
print(json.dumps(observed, indent=2))
