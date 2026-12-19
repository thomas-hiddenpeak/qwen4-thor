"""Replay actual stored JSON and event streams through the six locked SDKs."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
prior = root / 'docs/evidence/serve-responses-progress-20261219'
directory = Path(sys.argv[2])
sdk = json.loads(Path(sys.argv[1]).read_bytes())
raw = lambda name: (directory/name).read_bytes().decode()
request = json.loads(raw('interrupted.request'))
full = json.loads(raw('full.wire'))
prefix, rest = raw('interrupted.wire'), raw('resumed.wire')
events = [json.loads(row[6:]) for row in (prefix+rest).splitlines() if row.startswith('data: {')]
assert events[-1]['response'] == full and events[0]['sequence_number'] == 0
assert [e['sequence_number'] for e in events] == list(range(len(events)))
assert [e['type'] for e in events[:2]] == ['response.created','response.queued']
parts = rest.split('\r\n\r\n', 1)
assert len(parts)==2
pre = prefix+parts[0]+'\r\n\r\n'
rows = {mode:dict(mode=mode, rid=full['id'], request=request,
                  position=0 if mode == 'numeric' else 1,
                  raw=raw('full.wire') if mode=='get' else rest if mode=='numeric' else parts[1],
                  prefix=pre)
        for mode in ('get','numeric','live','signed')}


def replay(tag):
    cmd = ([sdk[tag], '-IB', prior / 'python_sdk.py', root] if tag.startswith('python-') else
           ['node', prior / 'node_sdk.mjs', root, sdk[tag]])
    result = subprocess.run(cmd,input=json.dumps(rows),text=True,timeout=45,capture_output=True)
    if result.returncode:
        raise RuntimeError(tag, result.stderr[-1200:])
    obj = json.loads(result.stdout)
    assert obj.pop('tag') == tag
    return tag, obj


with concurrent.futures.ThreadPoolExecutor(6) as pool:
    print(json.dumps(dict(pool.map(replay,sdk))))
