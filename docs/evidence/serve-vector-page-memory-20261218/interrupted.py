"""Dispose only this stage's temporary credentials and verified empty cgroup."""
import sys,os,json,stat,subprocess
from pathlib import Path
w=Path(__file__).resolve().parent
root=w.parents[1]
sys.path.insert(0,str(root))
from tools.serve_recovery import resource_kernel as kernel
session=root/'.q4t-work'/w.name
if sys.argv[1]=='ingest':session=session/'ingest'
else:assert sys.argv[1]=='first'
def read(p):return json.loads(p.read_bytes())
exit=read(session/'lease/exit.json')
assert exit['status']=='ENV_ABORT' and exit['command'][-1]=='build/'+w.name+'/run.py'
work=session/'after'
record=read(work/'domain.json')
d=Path(record['root'])
assert d==kernel.CGROUP/('q4t-resource-'+record['domain_id'])
assert 'gpu-exclusive' not in subprocess.check_output(['lslocks','--notruncate'],text=True)
if len(sys.argv)==3:
    assert sys.argv[-1]=='remove' and os.geteuid()==0 and record['runtime_uid']==int(os.environ['SUDO_UID'])
    with kernel.Scope(record) as verified:
        assert all(verified.empty(k) for k in kernel.NAMES)
        assert kernel.read(verified.fds['root'],'cgroup.events').splitlines()[0]=='populated 0'
        verified.check()
        for k in kernel.NAMES:(d/k).rmdir()
    d.rmdir()
else:
    assert record['runtime_uid']==os.getuid()
    if d.exists():
        subprocess.run(['sudo','-n','/usr/bin/python3','-IB',__file__,sys.argv[1],'remove'],check=True)
    assert not d.exists()
    removed=[]
    for f in ['client-policy.json','tls/key.pem','ingress/ingress.json']:
        p=work/'http'/f
        if p.exists():
            info=p.lstat()
            assert p.resolve()==p and info.st_uid==os.getuid() and stat.S_ISREG(info.st_mode) and info.st_nlink==1
            assert subprocess.run(['fuser','-s',p]).returncode==1
            p.unlink()
            removed.append(f)
    result=dict(temporary_credentials_removed=removed,domain_removed=True,status=exit['status'])
    with (work/'abort-cleanup.json').open('x') as out:json.dump(result,out)
    print(result)
