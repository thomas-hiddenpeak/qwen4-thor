import json
import os
from pathlib import Path
import subprocess

here=Path(__file__).resolve().parent


def exercise(url,ca,key,thread,save):
    versions=json.loads((here/'paths.json').read_bytes())
    out={}
    for index,(name,path) in enumerate(sorted(versions['sdks'].items())):
        cfg=dict(url=url,ca=str(ca),sdk=name,key=key,modes={})
        python=name.startswith('python-')
        for mode in (['sync','async'] if python else ['async']):
            label=name+'-'+mode
            cfg['modes'][mode]=dict(text=label,request=dict(type='threads.update',
                params=dict(thread_id=thread,title=label)))
        env=dict(os.environ,NODE_EXTRA_CA_CERTS=str(ca))
        cmd=[path,'-IB',here/'client.py'] if python else [versions['node'],here/'client.mjs',path]
        job=subprocess.run(cmd,input=json.dumps(cfg).encode(),capture_output=True,timeout=24,env=env)
        if job.returncode:
            error=job.stderr.decode(errors='replace').replace(key,'[redacted]')
            raise RuntimeError(name+' failed '+error[-650:])
        data=json.loads(job.stdout)
        assert 'cksec_' not in str(data) and 'Bearer ' not in str(data)
        assert data['version']==name.split('-')[1] and data['reports'].keys()==cfg['modes'].keys()
        out[name]=data
        save(out)
    return out
