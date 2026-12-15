"""Offline verification of the paired reader, without any credential or model."""
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RELEASE = HERE.parent / 'serve-runtime-safety-release-20261215'


def lines(name):
    return [json.loads(row) for row in (HERE / name).read_bytes().splitlines()]


def verify():
    row = json.loads((HERE / 'observed.json').read_bytes())
    pkg = json.loads((RELEASE / 'registration/packages.json').read_bytes())['primary']
    assert row['engine'] == pkg['binary'] and row['package'] == pkg['manifest_sha256']
    inputs = {}
    for line in (HERE / 'sources.sha256').read_text().splitlines():
        expected, name = line.split('  ')
        assert expected == sha256((ROOT / name).read_bytes()).hexdigest()
        inputs[name] = expected
    assert len(inputs) == 3 and inputs['tools/serve_responses/private_record_probe.py'] == row['reader']
    assert row['model_starts'] == row['external_requests'] == row['live_accounts'] == 0
    assert row['private_directory_removed'] is True
    paths = {'a': RELEASE / 'issued.json', 'b': HERE.parent / 'serve-provider-pages-20261215/all.log'}
    assert row['records'] == {k: sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}
    assert len(set(row['records'].values())) == 2
    unit = (HERE / 'units.log').read_text()
    assert 'Ran 12 tests' in unit and unit.strip().endswith('OK')
    names = re.findall(r'    def (test_\w+)\(', (ROOT / 'tools/serve_responses/test_private_record_probe.py').read_text())
    assert len(names) == 12 and all(f'{n} (' in unit for n in names)

    def result(status, rc, calls):
        return dict(calls=calls, code=rc, result=dict(status=status, automatic_retry=False))

    public = [None, 200]
    calls = [[None, 401], ['a', 200], ['b', 200], ['a', 200], [None, 401]]
    expected = {
        'offline': result('tenant_bindings_checked', 0, []),
        'wrong_scope': result('preflight_failed', 1, []),
        'single': result('record_matched', 0, calls[:2]),
        'paired': result('tenant_records_matched', 0, calls),
        'shared_public': result('anonymous_denial_unconfirmed', 1, [public]),
        'cached_a': result('tenant_record_crossover', 1, calls[:3]),
        'cached_b': result('tenant_record_crossover', 1, calls[:4]),
        'lost_denial': result('final_anonymous_denial_unconfirmed', 1, calls[:4] + [public]),
        'denied_b': result('authorized_read_failed', 1, calls[:2] + [['b', 403]]),
        'redirect_b': result('authorized_read_failed', 1, calls[:2] + [['b', 302]]),
        'other_token': result('invalid_record', 1, calls[:3]),
    }
    assert row['cases'] == expected
    gets = [c for v in expected.values() for c in v['calls']]
    assert len(gets) == 29 and sum(c[0] is not None for c in gets) == 18
    lease = json.loads((HERE / 'exit.json').read_bytes())
    events, queries = lines('events.jsonl'), lines('nvml-queries.jsonl')
    state = lease['nvml_session']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    assert lease['command'][:6] == ['timeout', '--kill-after=5s', '85s', 'python3', '-IB',
                                     (HERE / 'loopback.py').relative_to(ROOT).as_posix()]
    assert state['worker_reaped'] and state['status'] == 'OK'
    assert len(queries) == state['queries'] == state['completed_queries'] > 0
    assert all(q['status'] == 'OK' and q['pids'] == [] for q in queries)
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert all(not e.get('conflicts') and not e.get('unreadable_processes') for e in events)
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 85


if __name__ == '__main__':
    verify()
    print('11 cases, 29 loopback GETs, two distinct project records, no live accounts.')
