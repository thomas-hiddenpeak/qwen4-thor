from concurrent.futures import ThreadPoolExecutor
import json,sys,subprocess
from pathlib import Path
w=Path(__file__).resolve().parent
sys.path.insert(0,str(w))
from cases import cases,files
sdks=json.load(open(sys.argv[1]))['sdks']
site=subprocess.check_output([sys.argv[2],'-IB','-c',
    'import sysconfig;print(sysconfig.get_path("purelib"))'],text=True).strip()
def run(task):
    group,domain,sdk=task
    origin=w/'legacy' if group=='before' else w/'client' if domain=='chat' else w.parents[1]
    out=w/(group+'-'+domain+'-sdk')
    out.mkdir(exist_ok=True)
    if domain=='chat':
        cmd=[sdks[sdk],'-IB',w/'read.py',origin,site]
        payload=cases(group=='before')
    else:
        cmd=[sdks[sdk],'-IB',w/'python_sdk.py',origin]
        payload=files()
    with (out/(sdk+'.err')).open('xb') as f:
        result=subprocess.run(cmd,input=json.dumps(payload).encode(),stdout=subprocess.PIPE,stderr=f,timeout=80)
    if result.returncode:
        print(task,'failed',flush=True)
        return False
    data=json.loads(result.stdout)
    (out/(sdk+'.json')).write_bytes(result.stdout)
    if domain=='chat':assert list(data)==[sdk]
    else:assert data['version']==sdk.split('-')[-1]
    print(group,domain,sdk,'ok',flush=True)
    return True
with ThreadPoolExecutor(5) as pool:
    assert all(list(pool.map(run,[(g,d,s) for d in ['files','chat'] for g in ['before','after']
                                  for s in sdks if s.startswith('python-')])))
