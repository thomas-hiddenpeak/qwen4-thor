from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
here = Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import cases
payload = json.dumps(cases(),ensure_ascii=False).encode()
plan = json.load(open(sys.argv[1]))
site = subprocess.check_output([sys.argv[2],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
out = Path(sys.argv[3])
out.mkdir()

def run(name):
    with (out/(name+'.err')).open('xb') as error:
        proc = subprocess.run([plan['sdks'][name],'-IB',here/'read.py',site], input=payload,
                               stdout=subprocess.PIPE,stderr=error,timeout=75)
    if proc.returncode:
        print(name,'failed',flush=True)
        return False
    rows = json.loads(proc.stdout)
    assert list(rows)==[name]
    (out/(name+'.json')).write_bytes(proc.stdout)
    print(name,[(mode,len(r),sum(len(row['calls']) for row in r.values())) for mode,r in rows[name].items()])
    return True

with ThreadPoolExecutor(3) as pool:
    assert all(list(pool.map(run,[n for n in plan['sdks'] if n.startswith('python-') and
                                 (len(sys.argv)==4 or n in sys.argv[4:])])))
