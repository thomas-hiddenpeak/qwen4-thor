"""Run isolated SDK workers on the archived GET responses, without a listening service."""
from concurrent.futures import ThreadPoolExecutor
import gzip, json, subprocess, sys
from pathlib import Path

here = Path(__file__).resolve().parent
config = json.loads(Path(sys.argv[1]).read_bytes())
evidence = Path(sys.argv[2])
wire = json.load(gzip.open(evidence/'http.json.gz'))['wire']
rows = json.load(gzip.open(evidence/'observation.json.gz'))['result']['business']['requests']
payload = [dict(row, wire=wire[row['name']+'.wire']) for row in rows if row['method']=='GET' and row['name']!='filtered']
assert len(payload)==9


def run(label):
    location = config['sdks'][label]
    cmd = ([location, '-IB', here/'sdk.py'] if label.startswith('python-') else
           [config['node'], here/'sdk.mjs', location])
    out = json.loads(subprocess.check_output(cmd, input=json.dumps(payload).encode(), timeout=45))
    assert out['sdk']==label and out['gets']==[r['status'] for r in payload]
    return label, out['gets']


with ThreadPoolExecutor(max_workers=3) as pool:
    records = dict(pool.map(run, config['sdks']))
assert len(records)==6
with Path(sys.argv[3]).open('x') as target:
    json.dump(records, target, indent=2)
    target.write('\n')
print(len(records),len(payload))
