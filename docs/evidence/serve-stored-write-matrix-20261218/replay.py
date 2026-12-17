"""Run only the new reads. All endpoints are in-memory SDK transports."""
import concurrent.futures
import json
from pathlib import Path
import os
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0,str(here.parents[2]))
from tools.serve_audit.creation_recovery_matrix import bound_record
origin = 'serve-chat-creation-history-20261217'
wire = bound_record(here.parent,origin,'wire.json.gz')
reqs = bound_record(here.parent,origin,'requests.json.gz')
payload = json.dumps(dict(wire=wire,requests={r['name']:r for r in reqs})).encode()
paths = json.load(open(sys.argv[1]))
client = Path(sys.argv[2]).resolve()
site = subprocess.check_output([os.environ['Q4T_SCHEMA_PYTHON'],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
folder = Path(sys.argv[3])
folder.mkdir(exist_ok=True)
def run(sdk):
    if len(sys.argv)>4 and sdk not in sys.argv[4:]:return 0
    exe = paths['sdks'][sdk]
    cmd = ([exe,'-IB',here/'async_reader.py',client,site] if sdk.startswith('python-')
           else [paths['node'],here/'stale.mjs',client,exe])
    output = folder/(sdk+'.json')
    assert not output.exists() or not output.stat().st_size
    with output.open('wb') as out,output.with_suffix('.err').open('wb') as err:
        status = subprocess.run(cmd,input=payload,stdout=out,stderr=err,timeout=60).returncode
    print(sdk,status,flush=True)
    return status
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    raise SystemExit(max(pool.map(run,paths['sdks'])))
