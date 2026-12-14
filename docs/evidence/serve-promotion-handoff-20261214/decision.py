from pathlib import Path
import sys,json
sys.path.insert(0,str(Path.cwd()))
from tools.serve_recovery.test_resource_memory import PressureTests,observed
from tools.serve_recovery import ledger

def check(case):
    p,a,s=PressureTests().coordinator('light')
    for t in range(32):
        s.nanos.return_value=t*ledger.SECOND
        a.watchdog.snapshot.return_value=dict(state='OPEN',sampled_monotonic=t,total_bytes=128<<30,available_bytes=120<<30)
        a.resource_memory.snapshot.return_value=observed(t,1,10**9)
        assert not p.switch_ready(a)
    s.prepare.assert_called_once()
    s.state.update(pending=dict(target='primary',source='light',source_generation=1,request_id='pending'),clock=dict(monotonic_ns=t*ledger.SECOND))
    if case=='host_low':a.watchdog.snapshot.return_value.update(available_bytes=1<<30,state='LOW')
    if case=='host_unknown':a.watchdog.snapshot.return_value=None
    if case=='memcg_missing':a.resource_memory.snapshot.return_value=None
    if case=='oom':a.resource_memory.snapshot.return_value['memory_events']['oom_kill']=1
    if case=='not_ready':a.phase='WAIT_DEPENDENCY'
    if case!='cached':
        s.nanos.return_value=(t+1)*ledger.SECOND
        if a.watchdog.snapshot.return_value:a.watchdog.snapshot.return_value['sampled_monotonic']=t+1
        if a.resource_memory.snapshot.return_value:a.resource_memory.snapshot.return_value['sampled_monotonic_ns']=(t+1)*ledger.SECOND
    permission=p.switch_ready(a)
    s.prepare.assert_called_once()
    s.confirm.assert_not_called()
    return permission
print(json.dumps({k:check(k) for k in ['cached','host_low','host_unknown','memcg_missing','oom','not_ready']}))
