import json,os,subprocess,sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
cfg=json.load(open(sys.argv[1]))
deps=subprocess.check_output([sys.argv[2],'-IB','-c','import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
here=Path(__file__).resolve().parent
def one(py):
    return json.loads(subprocess.check_output([py,'-IB',here/'prior.py',deps,sys.argv[3]],timeout=30))
with ThreadPoolExecutor(4) as pool:
    data={v:d for r in pool.map(one,[p for k,p in cfg['sdks'].items() if k.startswith('python-')]) for v,d in r.items()}
print(json.dumps(data))
