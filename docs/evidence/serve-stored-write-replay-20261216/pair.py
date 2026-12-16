"""Two isolated, sequential services within a single exclusive device lease."""
import json,os,subprocess,sys,time
from pathlib import Path
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.serve_startup_memory.native_pool_stage import verify_device_lease

start=time.monotonic()
fd=int(os.environ['Q4T_MANAGED_LEASE_FD'])
base=root/'.q4t-work'/w.name
for role in ('before','after'):
    verify_device_lease(fd)
    assert time.monotonic()-start < 335
    work=base/role
    work.mkdir(mode=0o700)
    subprocess.run([sys.executable,'-IB',w/'device.py',work/'http'],pass_fds=(fd,),check=True)
    verify_device_lease(fd)
    assert json.loads((work/'cleanup.json').read_bytes())['removed']
    row=json.loads((work/'http/result.json').read_bytes())
    assert row['status']=='PASS' and row['protected_unchanged'] and row['ports_free']
    print(role,row['starts'],len(row['business']['requests']),row['business']['answers'],round(time.monotonic()-start,3),flush=True)
