"""Exercise the real SDK request builders, with all transports local to the process."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import runpy
import subprocess
import sys

here = Path(__file__).resolve().parent
root = next(p for p in here.parents if (p/'docs/evidence').is_dir())
evidence = root/'docs/evidence'
history = evidence/'serve-chat-history-guard-20261217'
case = runpy.run_path(str(history/'cases.py'))['cases']()['original']
with gzip.open(history/'wire.json.gz') as f:
    wire = json.load(f)
with gzip.open(evidence/'serve-file-list-memory-20261217/wire.json.gz') as f:
    files = json.load(f)
payload = json.dumps(dict(case=case, detail=wire['detail-a.wire'],
                          request=json.loads(wire['create-a.request']),
                          files=files['original.wire'], filtered=files['filtered.wire'])).encode()
assert json.loads(files['filtered.wire'])['data'] != json.loads(files['original.wire'])['data']
plan = json.loads(Path(sys.argv[1]).read_bytes())
site = subprocess.check_output([sys.argv[2],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
out = Path(sys.argv[3])
out.mkdir()
policy = sys.argv[4:]==['policy']
def run(name):
    sdk = plan['sdks'][name]
    args = ([sdk,'-IB',here/'pages.py',root,site] if name.startswith('python-') else
            [plan['node'],here/'pages.mjs',root,sdk])
    if policy:
        args.append('policy')
    proc = subprocess.run(args,input=payload,capture_output=True,timeout=60)
    (out/(name+'.log')).write_bytes(proc.stderr)
    if proc.returncode==0:
        (out/(name+'.json')).write_bytes(proc.stdout)
    print(name,proc.returncode,flush=True)
    return proc.returncode

with ThreadPoolExecutor(4) as workers:
    names = list(plan['sdks']) if len(sys.argv)==4 else sys.argv[4:]
    if policy:
        names = [k for k in plan['sdks'] if k.startswith('python-')]
    raise SystemExit(max(workers.map(run, names)))
