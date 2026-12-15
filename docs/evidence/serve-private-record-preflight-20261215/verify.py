"""Check existing observations offline. Never start a worker or read account files."""
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PACKAGES = HERE.parent / 'serve-runtime-safety-release-20261215/registration/packages.json'


def lines(name):
    return [json.loads(v) for v in (HERE / name).read_bytes().splitlines()]


def verify():
    row = json.loads((HERE / 'observed.json').read_bytes())
    pkg = json.loads(PACKAGES.read_bytes())['primary']
    assert row['engine'] == pkg['binary'] and row['package'] == pkg['manifest_sha256']
    inputs = {}
    for line in (HERE / 'sources.sha256').read_text().splitlines():
        expected, filename = line.split('  ')
        assert expected == sha256((ROOT / filename).read_bytes()).hexdigest()
        inputs[filename] = expected
    assert len(inputs) == 3 and inputs['tools/serve_responses/private_record_probe.py'] == row['reader']
    assert row['model_starts'] == row['external_requests'] == row['live_accounts'] == 0
    assert row['private_directory_removed'] is True
    unit = (HERE / 'units.log').read_text()
    assert 'Ran 9 tests' in unit and unit.strip().endswith('OK')

    def result(state, code, *statuses):
        return dict(calls=[[status, i == 1] for i,status in enumerate(statuses)],
                    code=code, result=dict(status=state, automatic_retry=False))

    expected = dict(offline=result('binding_checked', 0),
                    wrong_scope=result('preflight_failed', 1),
                    matched=result('record_matched', 0, 401, 200),
                    refused=result('authorized_read_failed', 1, 401, 403),
                    echo=result('authorized_read_failed', 1, 401, 200),
                    mismatch=result('record_mismatch', 1, 401, 200))
    for name, status in dict(public=200, forbidden=403, redirect=302, timeout=401).items():
        expected[name] = result('anonymous_denial_unconfirmed', 1, status)
    assert row['cases'] == expected
    assert sum(len(v['calls']) for v in expected.values()) == 12
    assert sum(auth for v in expected.values() for _,auth in v['calls']) == 4
    lease = json.loads((HERE / 'exit.json').read_bytes())
    events, queries = lines('events.jsonl'), lines('nvml-queries.jsonl')
    state = lease['nvml_session']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    assert lease['command'][5] == (HERE / 'loopback.py').relative_to(ROOT).as_posix()
    assert state['worker_reaped'] and state['status'] == 'OK'
    assert len(queries) == state['queries'] == state['completed_queries'] == 5
    assert all(q['status'] == 'OK' and q['pids'] == [] for q in queries)
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert all(not e.get('conflicts') and not e.get('unreadable_processes') for e in events)
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 85


if __name__ == '__main__':
    verify()
    print('Verified 10 local cases, 12 loopback GETs, four authorized reads attempted, zero live accounts.')
