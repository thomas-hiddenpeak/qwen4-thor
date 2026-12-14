"""Drive the real coordinator with two independent monotonic sample clocks."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from tools.serve_recovery.test_resource_memory import PressureTests, observed
from tools.serve_recovery import ledger


def run(case):
    profiles, actor, runtime = PressureTests().coordinator('light')
    for second in range(65):
        runtime.nanos.return_value = second * ledger.SECOND
        actor.watchdog.snapshot.return_value = dict(state='OPEN', sampled_monotonic=second,
            total_bytes=128*1024**3, available_bytes=120*1024**3)
        at = 30 if case == 'cached_at_31' and second == 31 else second
        value = observed(at, current=1, high=10**9)
        if case in ('high', 'max', 'oom', 'oom_kill') and second >= 31:
            value['memory_events'][case] += 1
        actor.resource_memory.snapshot.return_value = value
        assert not profiles.switch_ready(actor) and not runtime.confirm.called
        if runtime.prepare.called:
            runtime.prepare.assert_called_once_with('primary', 'sustained_memory_recovery', 1)
            return second
    return None


print(json.dumps({k: run(k) for k in ('control', 'cached_at_31', 'high', 'max', 'oom', 'oom_kill')}))
