"""Extract the project observation without credentials, reasoning or private directories."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.examples import response_project_receipt as app


def load(path):
    return json.loads(path.read_bytes())


def rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def store(path, value):
    data = json.dumps(value, separators=(',', ':')).encode()
    assert b'Bearer ' not in data and b'api_key' not in data and b'private_key' not in data
    (destination/path).write_bytes(gzip.compress(data, mtime=0))


work = Path(sys.argv[1]).resolve()
assert __debug__ and work.parent == ROOT/'.q4t-work'
destination = work/'collected'
destination.mkdir(mode=0o700)
live = work/'live'
lease = work/'lease'
status = load(lease/'exit.json')
assert status['status'] == 'COMPLETED'
del status['lock_path']
status['command'][0] = '$SDK_PYTHON'
status['command'][3] = '$REGISTERED_CHECKOUT'
status['command'][5] = '$SDK_ENVIRONMENTS'
(destination/'lease.json').write_text(json.dumps(status, indent=2)+'\n')
result = load(live/'results.json')
assert result['status'] == 'OBSERVED'
result['operations'] = {}
for name in ('ordinary', 'beta'):
    project = live/name
    local = {field: app._load(project/field) for field in
             ('intent', 'claim', 'result', 'answer-id', 'final')}
    events = list(app._AnswerEvents(project, local['result']['answer']).read())
    tip = load(project/'answer-tip')
    result['operations'][name] = dict(**local, prefix=events, tip=tip)
result['snapshots'] = {}
for path in sorted((live/'objects').glob('*.response.*.json')):
    value = load(path)['record']['data']['response']
    row = {key: value.get(key) for key in ('id', 'status', 'metadata', 'model',
                                          'previous_response_id', 'usage', 'output')}
    assert all(item['type'] in ('function_call', 'message') for item in row['output'])
    result['snapshots'][row['id']] = row
client = load(work/'client.json')
client['archive'] = 'build/clients/'+client['sha256']+'/'+Path(client['archive']).name
log = (live/'model.log').read_text().splitlines()
ends = [line for line in log if line.startswith('[q4t][request] ') and ' event=end ' in line]
ledger, = [json.loads(line.partition('] ')[-1]) for line in log
           if line.startswith('[q4t][cuda-quota] ') and '"server_destroyed"' in line]
store('observation.json.gz', dict(client=client, result=result, ends=ends, ledger=ledger,
      events=rows(lease/'events.jsonl'), queries=rows(lease/'nvml-queries.jsonl')))
node = {v: (work/f'node-{v}.tap').read_text() for v in ('6.34.0', '7.47.0')}
store('contracts.json.gz', dict(node=node,
      identity=[load(path) for path in sorted(work.glob('identity-*.json'))],
      python=[load(path) for path in sorted(work.glob('python-*.json'))]))
