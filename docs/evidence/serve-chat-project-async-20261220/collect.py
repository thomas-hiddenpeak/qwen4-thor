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
assert not any((live/name).exists() for name in (
    'tls/key.pem', 'clients.json', 'gateway-0/ingress.json', 'gateway-1/ingress.json'))
result['credentials_removed'] = True
result['replies'] = {}
for path in sorted((live/'objects').glob('*.chat.*.json')):
    response = load(path)['record']['data']['response']
    assert set(response['choices'][0]['message']) <= {'role', 'content', 'tool_calls'}
    result['replies'][response['id']] = {field: response[field] for field in
                                       ('id', 'model', 'created', 'choices', 'usage')}
result['operations'] = {}
for name in ('ordinary', 'typed'):
    directory = live/name
    local = {field: app._load(directory/field) for field in ('intent', 'claim', 'result', 'final')}
    events = app._ChatEvents(directory, local['intent']).read()
    history = app._ChatAnswerHistory(directory, local['result'])
    history.restore()
    result['operations'][name] = dict(**local, events=events.decode(), tip=load(directory/'answer-tip'),
                                     accepted=history.accepted, completion=history.rid)
log = (live/'model.log').read_text().splitlines()
ends = [line for line in log if line.startswith('[q4t][request] ') and ' event=end ' in line]
ledger, = [json.loads(line.partition('] ')[-1]) for line in log
           if line.startswith('[q4t][cuda-quota] ') and '"server_destroyed"' in line]
store('observation.json.gz', dict(result=result, ends=ends, ledger=ledger,
      events=rows(lease/'events.jsonl'), queries=rows(lease/'nvml-queries.jsonl')))
# First invocation stopped at the descriptor check, before creating a model directory.
if (work/'no-inheritance').exists():
    old = load(work/'no-inheritance/exit.json')
    assert old['status'] == 'COMMAND_FAILED' and not old.get('lease_inherited_by_child')
    old.pop('lock_path')
    old['command'] = status['command']
    store('driver-preflight.json.gz', dict(exit=old, events=rows(work/'no-inheritance/events.jsonl')))
