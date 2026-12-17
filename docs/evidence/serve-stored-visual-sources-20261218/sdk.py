from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
config = json.loads(Path(sys.argv[1]).read_bytes())
dependencies = subprocess.check_output([sys.argv[2],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()


def run(name):
    result = subprocess.check_output([config['sdks'][name],'-IB',here/"pages.py",dependencies,*sys.argv[4:]],timeout=60)
    data = json.loads(result)
    assert name == 'python-' + data['version']
    return name, data


with ThreadPoolExecutor(4) as pool:
    results = dict(pool.map(run,[k for k in config['sdks'] if k.startswith('python-')]))
with Path(sys.argv[3]).open('x') as h:
    json.dump(results,h,sort_keys=True)
for k, r in results.items():
    print(k,r['gets'],sum(v[0] is True for v in r['decisions'].values()),sum(v[1] is True for v in r['decisions'].values()))
