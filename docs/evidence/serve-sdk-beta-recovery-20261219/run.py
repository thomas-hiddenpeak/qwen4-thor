"""Run the frozen SDK installations in isolated processes with no external transport."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import subprocess
import sys
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import fixtures
plan=json.load(open(sys.argv[1]))
folder,output=map(lambda x:Path(x).resolve(),sys.argv[2:4])
variant=sys.argv[4]
assert variant in ('before','after','post')
raw=b'' if variant=='post' else json.dumps(fixtures()).encode()
py,js=('post_probe.py','post_probe.mjs') if variant=='post' else ('python_probe.py','node_probe.mjs')
output.mkdir(exist_ok=True)


def run(name):
    sdk=plan['sdks'][name]
    args=([sdk,'-IB',here/py,folder,variant] if name.startswith('python-')
          else [plan['node'],here/js,folder,variant,sdk])
    r=subprocess.run(args,input=raw,capture_output=True,timeout=60)
    (output/(name+'.log')).write_bytes(r.stderr)
    print(name,r.returncode,flush=True)
    if not r.returncode:
        assert json.loads(r.stdout)['version']==name.partition('-')[2]
        with (output/(name+'.json')).open('xb') as f:
            f.write(r.stdout)
    return r.returncode


with ThreadPoolExecutor(3) as pool:
    raise SystemExit(max(pool.map(run,sys.argv[5:] or plan['sdks'])))
