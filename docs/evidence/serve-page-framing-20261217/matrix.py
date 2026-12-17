from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import cases
payload=json.dumps(cases(legacy='--legacy' in sys.argv),ensure_ascii=False).encode()
plan=json.load(open(sys.argv[1]))
site=subprocess.check_output([sys.argv[2],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
client=Path(sys.argv[3]).resolve()
out=Path(sys.argv[4])
out.mkdir()

def run(name):
    if name=='python':
        cmd=[sys.executable,'-IB',here/'read.py',client]
    elif name.startswith('node-'):
        cmd=[plan['node'],here/'read.mjs',client,plan['sdks'][name]]
    else:
        cmd=[plan['sdks'][name],'-IB',here/'read.py',client,site]
    with (out/(name+'.err')).open('xb') as error:
        proc=subprocess.run(cmd,input=payload,stdout=subprocess.PIPE,stderr=error,timeout=90)
    if proc.returncode:
        print(name,'failed',flush=True)
        return False
    values=json.loads(proc.stdout)
    assert list(values)==[name]
    (out/(name+'.json')).write_bytes(proc.stdout)
    print(name,[(k,len(v),sum(len(c['requests']) for c in v.values())) for k,v in values[name].items()],flush=True)
    return True

with ThreadPoolExecutor(4) as pool:
    results=list(pool.map(run,['python', *plan['sdks']]))
assert all(results)
