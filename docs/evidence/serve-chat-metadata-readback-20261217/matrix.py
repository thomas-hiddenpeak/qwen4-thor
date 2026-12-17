from concurrent.futures import ThreadPoolExecutor
import json,sys,subprocess
from pathlib import Path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
from cases import writes,framing
w=Path(sys.argv[1]).resolve()
plan=json.loads((w/'paths.json').read_bytes())
out=w/'matrix';out.mkdir(exist_ok=True)
jobs={}
for mode,root in [('before',Path(sys.argv[2]).resolve()),('after',w/'client')]:
    cases=json.dumps(writes(mode=='before')).encode()
    frames=json.dumps(framing()).encode()
    for sdk,exe in plan['sdks'].items():
        if sdk.startswith('python-'):
            cmd=[exe,'-IB',here/'sdk.py',root]
        else:
            cmd=[plan['node'],here/'sdk.mjs',root,exe]
            jobs[mode+'-length-'+sdk]=([plan['node'],here/'framing.mjs',root,exe],frames)
        jobs[mode+'-metadata-'+sdk]=(cmd,cases)
    jobs[mode+'-length-standalone']=([sys.executable,'-IB',here/'framing.py',root],frames)
def run(job):
    if len(sys.argv)>3 and job not in sys.argv[3:]:return 0
    cmd,raw=jobs[job]
    file=out/(job+'.json')
    assert not file.exists() or file.stat().st_size==0
    with file.open('wb') as dst,file.with_suffix('.err').open('wb') as log:
        code=subprocess.run(cmd,input=raw,stdout=dst,stderr=log,timeout=55).returncode
    print(job,code,flush=True)
    return code
with ThreadPoolExecutor(4) as pool:
    raise SystemExit(max(pool.map(run,jobs)))
