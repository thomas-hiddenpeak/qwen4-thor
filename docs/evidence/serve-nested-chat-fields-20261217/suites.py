"""Keep both --check jobs in distinct logs even with a common flag."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json,os,sys,subprocess
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.ci.check_change import select, unit_for
from tools.ci.selected_unit import schema_versions_match
assert schema_versions_match()
paths=subprocess.check_output(['git','diff','HEAD','--name-only'],text=True).splitlines()+['tools/serve_protocol/test_generation_schema.py','tools/serve_protocol/generation_schema.py']
jobs=list(select(paths)[0])
cmds={Path(c[-2] if c[-1].startswith('--') else c[-1]).name:c for c in jobs}
assert len(cmds)==len(jobs)
env=dict(os.environ,TMPDIR=str(w),PYTHONDONTWRITEBYTECODE='1')
def run(item):
    key,cmd=item
    log=w/('suite-'+key+'.log')
    with log.open('xb') as f:rc=subprocess.run(cmd,env=env,stdout=f,stderr=f,timeout=150).returncode
    print(key,rc,log.read_text()[-89:].strip(), flush=True)
    return key,rc
with ThreadPoolExecutor(3) as pool:codes=dict(pool.map(run,cmds.items()))
(w/'suites.json').write_text(json.dumps(dict(commands=cmds, exits=codes)))
sys.exit(any(codes.values()))
