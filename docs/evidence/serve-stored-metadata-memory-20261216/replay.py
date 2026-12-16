"""Run isolated SDK workers on the archived metadata responses, without a listening service."""
from concurrent.futures import ThreadPoolExecutor
import gzip, json, subprocess, sys
from pathlib import Path

here = Path(__file__).resolve().parent
config = json.loads(Path(sys.argv[1]).read_bytes())
evidence = Path(sys.argv[2])
wire = json.load(gzip.open(evidence/'http.json.gz'))['wire']
rows = json.load(gzip.open(evidence/'observation.json.gz'))['result']['business']['requests']
payload = [dict(row, patch=json.loads(wire['patch.json']), wire=wire[row['name']+'.wire']) for row in rows if row['name'].startswith(('chat_', 'conversation_', 'small_updated'))]
assert len(payload)==12


def run(label):
    location = config['sdks'][label]
    cmd = ([location, '-IB', here/'sdk.py'] if label.startswith('python-') else
           [config['node'], here/'sdk.mjs', location])
    out = json.loads(subprocess.check_output(cmd, input=json.dumps(payload).encode(), timeout=45))
    assert out['sdk']==label and out['calls']==[r['status'] for r in payload]
    return label, out['calls']


with ThreadPoolExecutor(max_workers=3) as pool:
    records = dict(pool.map(run, config['sdks']))
assert len(records)==6
with Path(sys.argv[3]).open('x') as target:
    json.dump(records, target, indent=2)
    target.write('\n')
print(len(records),len(payload))
