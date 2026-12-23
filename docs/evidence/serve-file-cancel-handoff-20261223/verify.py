"""Check the actual three-stage Files run offline. No two-package claims."""
from collections import Counter
import base64
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_audit import file_receipt_handoff as handoff
from tools.serve_audit.creation_recovery_matrix import bound_record


def verify():
    first, lease = [json.loads((HERE/name).read_bytes()) for name in ('first.json', 'lease.json')]
    assert first['command'] == lease['command'] == [
        'python3', '-IB', f'docs/evidence/{HERE.name}/driver.py', '$REGISTERED_BUILD',
        '.q4t-work/serve-upload-cancel-lookup-20261219', f'.q4t-work/{HERE.name}/run']
    assert first['status'] == 'COMMAND_FAILED' and first['child_returncode'] == 1
    assert first['error'] == "KeyError: 'Q4T_MANAGED_LEASE_FD'" and not first.get('lease_inherited_by_child')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['external_lease'] and lease['lease_inherited_by_child']
    session = lease['nvml_session']
    assert session['status'] == 'OK' and session['worker_reaped'] and session['worker_returncode'] == 0
    assert len(lease['queries']) == session['completed_queries'] == session['queries'] > 0
    assert all(q['status'] == 'OK' and q['pids'] == [] for q in lease['queries'])
    events = lease['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED' and sum(e['event'] == 'child_started' for e in events) == 1
    assert all(not e.get('conflicts') and not e.get('unreadable_processes') for e in events)
    data = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    assert data['model_starts'] == data['distinct_packages'] == 0
    assert data['protected'] == 13 and data['unchanged'] is True
    source = data['source_capabilities']
    assert source == 'serve-file-recovery-20261217'
    build = bound_record(HERE.parent, source, 'build.json.gz')
    assert data['binaries'] == dict(host=build['links']['host']['binary'], ingress=build['ingress']['binary'])
    original = bound_record(HERE.parent, source, 'observation.json.gz')
    caps = json.loads(base64.b64decode(original['base64']['capabilities.wire']))
    stages, stores = data['stages'], data['stores']
    assert len(stores) == len(stages) == 3
    assert all(stage['format'] == handoff.FORMAT for stage in stages)
    assert [len(s['requests']) for s in stages] == [6, 21, 19]
    assert Counter(r['status'] for s in stages for r in s['requests']) == {200:29, 409:17}
    assert len({s[k] for s in stores for k in ('backend_pid','ingress_pid')}) == 6
    files, uploads = set(), {}
    for i, (stage, store, state) in enumerate(zip(stages, stores, handoff.review(stages), strict=True)):
        assert stage['receipts'] == handoff._live_receipts(caps)
        assert store['backend_exit'] == store['ingress_exit'] == 0
        assert store['ports_free'] is store['peer_closed'] is True
        calls = [[r['request']['method'], r['request']['path'], r['status'], r['body'] is None]
                 for r in stage['requests']]
        assert calls == store['requests'] and sum(c[-1] for c in calls) == int(i < 2)
        if i:
            files.add(state['finished']['file']['id'])
            uploads[state['finished']['id']] = 'completed'
            assert uploads[state['cancelled']['id']] == 'cancelled'
        if i < 2:
            files.add(state['created']['file']['id'])
            uploads[state['created']['upload']['id']] = 'pending'
            uploads[state['cancelling']['upload']['id']] = 'cancelled'
        assert store['receipts'] == [5,10,10][i]
        assert store['files'] == sorted(files) and store['uploads'] == uploads
    print('Three private restarts, 46 TLS requests, two lost cancellation bodies, 17 refusals. No package pair.')


if __name__ == '__main__':
    assert not sys.flags.optimize
    verify()
