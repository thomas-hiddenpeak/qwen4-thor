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
project = live/'project'
saved = app._load(project/'result')
event, = app._AnswerEvents(project, saved['answer']).read()
result.update(intent=app._load(project/'intent'), answer_tip=app._load(project/'answer-tip'),
              answer_event=event)
client = load(work/'client.json')
client['archive'] = 'build/clients/'+client['sha256']+'/'+Path(client['archive']).name
log = (live/'model.log').read_text().splitlines()
ends = [line for line in log if line.startswith('[q4t][request] ') and ' event=end ' in line]
ledger, = [json.loads(line.partition('] ')[-1]) for line in log
           if line.startswith('[q4t][cuda-quota] ') and '"server_destroyed"' in line]
store('observation.json.gz', dict(client=client, result=result, ends=ends, ledger=ledger,
      events=rows(lease/'events.jsonl'), queries=rows(lease/'nvml-queries.jsonl')))
store('contracts.json.gz', [load(path) for path in sorted(work.glob('python-*.json'))])
