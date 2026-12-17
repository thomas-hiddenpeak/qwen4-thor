"""Two TLS tenants. Keep keys in memory and pass them only on stdin."""
import json
from pathlib import Path
import subprocess
import time

def run(port,ca,keys,model,out,get,proc,ingress,leaf,limitfd):
    w=Path(__file__).resolve().parent
    sdk=json.loads((w/'paths.json').read_bytes())['sdks']['python-3.55.1']
    jobs=json.loads((w/'requests.json').read_bytes())
    assert model==jobs['tool']['model']
    assert get('/readyz')[0]==200 and proc.poll() is None and ingress.poll() is None
    def counters():
        return dict(row.split() for row in (leaf/'memory.events').read_text().splitlines())
    before=counters()
    report=out/'sdk.json'
    cmd=[sdk,'-IB',str(w/'client.py'),str(report)]
    data=json.dumps(dict(port=port,ca=str(ca),keys=keys,jobs=jobs))
    subprocess.run(cmd,input=data,text=True,timeout=125,check=True)
    assert get('/readyz')[0]==200 and proc.poll() is None and ingress.poll() is None
    after=counters()
    assert all(int(after[k])==int(before[k]) for k in ('oom','oom_kill','max'))
    result=dict(json.loads(report.read_bytes()),model_pid=proc.pid,ingress_pid=ingress.pid,
                memory_events=[before,after])
    (out/'business.json').write_text(json.dumps(result,indent=2)+'\n')
    return result
