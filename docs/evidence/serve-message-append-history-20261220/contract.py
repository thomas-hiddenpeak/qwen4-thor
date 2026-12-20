"""Cross-check replay-only acceptance separately from ordinary admission."""
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_protocol.check_contract import load_validators

check = load_validators()['conversation_items_create']
fixture = runpy.run_path(str(HERE/'cases.py'))
cases = fixture['fixtures']()
prospective = json.loads(gzip.decompress(fixture['recorded'](
    fixture['PHASES']/'observations.json.gz')))['native']['after']['rows']
native = [row for row in cases['rows'] if row['name'].startswith('history/')]
assert len(native) == 89
for row in native:
    assert check.is_valid(dict(row['body'], q4t_replay_only=True)) == row['expected'], row['name']
    observation = prospective[row['name'].removeprefix('history/')]
    assert check.is_valid(row['body']) == (observation['observed']['append'][0] == 200), row['name']
fresh = sum(result['observed']['append'][0] == 200 for result in prospective.values())
assert fresh == 41 and sum(row['expected'] for row in native) == 60
exact = next(row for row in cases['rows'] if row['name'] == 'legacy/exact')
assert not check.is_valid(exact['body']) and check.is_valid(dict(exact['body'], q4t_replay_only=True))
print('89 original batches, 41 new writes, 60 lookup forms and one cross-version readback')
