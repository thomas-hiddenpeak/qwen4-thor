from pathlib import Path
import sys,os,json,subprocess,concurrent.futures
w=Path(__file__).resolve().parent
root=w.parents[1]
h=root/'.q4t-work'/w.name/'after/http'
t=w/'matrix';t.mkdir(exist_ok=True)
plan=json.loads((w/'paths.json').read_bytes())
fixture=json.dumps(dict(requests={r['name']:r for r in json.loads((h/'business.json').read_bytes())['requests']},
    wire={p.name:p.read_bytes().decode() for p in h.iterdir() if p.suffix in ('.wire','.request')})).encode()
jobs={'standalone':[sys.executable,'-IB',w/'read.py',w/'client']}
site=subprocess.check_output([os.environ['Q4T_SCHEMA_PYTHON'],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
for name,p in plan['sdks'].items():
    jobs[name]=[plan['node'],w/'read.mjs',w/'client',p] if name.startswith('node-') else [p,'-IB',w/'read.py',w/'client',root,site]
def run(name):
    if len(sys.argv)>1 and name not in sys.argv[1:]:return 0
    log=t/(name+'.json')
    assert not log.exists() or not log.stat().st_size
    with log.open('wb') as out,log.with_suffix('.err').open('wb') as err:
        ret=subprocess.run(jobs[name],input=fixture,stdout=out,stderr=err,timeout=60,cwd=w/'client').returncode
    print(name,ret,flush=True)
    return ret
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    raise SystemExit(max(pool.map(run,jobs)))
