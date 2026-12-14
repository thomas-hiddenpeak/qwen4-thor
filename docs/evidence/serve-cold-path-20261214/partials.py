"""Build private empty paths only. Never attach a rule on the host."""
import fcntl, hashlib, json, os, sys, tempfile, uuid
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from tools.serve_recovery import device_domain as d
uid,gid=map(int,(os.environ['SUDO_UID'],os.environ['SUDO_GID']))
binary=Path(sys.argv[1]).resolve(strict=True);sha=hashlib.sha256(binary.read_bytes()).hexdigest()
def example(remove):
 with tempfile.TemporaryDirectory(prefix='q4t-standalone-l2-', dir='/run') as tmp:
    state=Path(tmp)/'state'; lock=Path(tmp)/'lease'
    config=d.initialize(state,str(uuid.uuid4()),uid,gid,binary,sha)['configuration']
    group,pins=d.names(config)
    assert not os.path.lexists(group) and not os.path.lexists(pins)
    result={'interrupted_after': 'create_group' if remove=='pins' else 'remove_group'}
    with lock.open('x+') as f:
        fd=f.fileno();os.fchown(fd,uid,gid);fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try:
            with d.scope(config,create=True):pass
            (pins if remove=='pins' else group).rmdir()
            result['initial']=[group.exists(),pins.exists()]
            try: result['recovery']=d.disarm(state,fd,lock)
            except BaseException as exc: result['error']=repr(exc)
            result['remaining']=[group.exists(),pins.exists()]
            print(json.dumps(result),flush=True)
        finally:
            for p in (pins,group):
                if p.exists():p.rmdir()
assert os.geteuid()==0
os.umask(0o077)
for remove in ['pins','group']:example(remove)
