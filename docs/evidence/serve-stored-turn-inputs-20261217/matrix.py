from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path
import sys,json,subprocess
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import cases
plan=json.load(open(sys.argv[1]))
fixtures=json.dumps(cases()).encode()
home=Path(sys.argv[2]).resolve()
commands=[[sys.executable,'-IB',here/'read.py',home]]
commands.extend([plan['node'],here/'read.mjs',home,path] for name,path in plan['sdks'].items() if name.startswith('node-'))
def run(cmd):
    return json.loads(subprocess.check_output(cmd,input=fixtures,timeout=40))
out={}
with ThreadPoolExecutor(3) as pool:
    for results in pool.map(run,commands):
        for key, data in results.items():
            print(key,len(data),Counter(r['outcome'] for r in data.values()))
        out.update(results)
with open(sys.argv[3],'x') as f:
    json.dump(out,f)
