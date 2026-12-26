"""Verify sanitized L2 core observation, admission, usage and lease results."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Assertions required')
root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


device = read('device.json')
previous = '../native-managed-session-20261226/'
prior = read(previous + 'device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases',
            'elf_checks', 'cpu', 'passed'):
    assert device[key] == prior[key]
assert device['unchanged'] and not device['registration_changed']
assert device['files'] == 42 and device['revision'] == 796
assert device['result']['desired'] == device['result']['state'] == 'STOPPED'
assert device['actor'] == dict(actors=25, gateways=9, groups=8, http=73, models=10, rejected=16)
assert device['rejected503'] == dict(cases=1, posts=1, duplicates=1, rejected=1,
                                    completed=0, interrupted=0, refused=0)
programs = device['programs']
assert set(programs) == set(prior['programs']) and len(programs) == 5
assert all(re.fullmatch(r'[0-9a-f]{64}', s) for s in programs.values())
cpu = read('cpu.json')
original = read(previous + 'cpu.json')
observer = read('observer.json')
real = read('business.json')
assert not cpu['real_engine'] and not observer['real_engine'] and real['real_engine']
assert cpu['programs'] == observer['programs']
assert real['programs']['q4t'] == programs['q4t']
assert real['programs']['q4t-guardian'] != programs['q4t-guardian']
for result in (cpu, observer, real):
    assert result['programs']['q4t-guardian'] == real['programs']['q4t-guardian']
    assert result['programs']['q4t-ingress'] == programs['q4t-ingress']
    assert result['test_launcher'] and result['real_guardian'] and result['native_journal']
    assert not result['registered_service_changed'] and 0 < result['elapsed_seconds'] < 100
for row in (cpu, original):
    row.pop('programs')
    assert 0 < row.pop('elapsed_seconds') < 100
    assert 0 < row['normal'].pop('recovery_seconds') < 60
assert cpu == original
assert observer['observe']['recovered'] == [
    'not-ready', 'contradiction', 'duplicate', 'extra', 'truncated', 'timeout']
for name, series in [('observe', ['open', 'closed', 'open'] + ['missing', 'open'] * 5),
                     ('ple', ['open', 'ple']), ('cuda', ['open', 'cuda']),
                     ('probe-stop', ['open']), ('real', ['open'])]:
    item = real['observe'] if name == 'real' else observer[name]
    assert item['observations'] == series and item['same_roles']
    assert item['pending_on_stop'] == (name == 'probe-stop')
    assert all(item[k] for k in ('stopped', 'retired', 'preserved_client_totals', 'sealed'))
    baseline = read(previous + 'business.json') if name == 'real' else original
    assert item['generations'] == baseline['normal']['generations'][:1]
review = read('review.json')
assert review['before'] == 'bd9f2f0ddba81cf56d5cd6668458dcdc5fcf91c0'
assert review['before_markers'] == ['probe-1-open', 'probe-2-closed', 'probe-3-open']
assert review['elf_checks'] == device['elf_checks'] and set(review['programs']) == set(programs)
assert all(re.fullmatch(r'[0-9a-f]{64}', v) for v in review['programs'].values())
assert not review['registration_changed'] and review['model_starts'] == 0
fixed = review['observer']
assert fixed['programs'] == review['cpu']['programs']
assert fixed['programs']['q4t-ingress'] == review['programs']['q4t-ingress']
assert fixed['programs']['q4t-guardian'] != real['programs']['q4t-guardian']
assert fixed['observe']['observations'] == ['open', 'closed', 'missing', 'open'] + ['missing', 'open'] * 6
assert fixed['observe']['recovered'] == ['bad-ready', 'not-ready', 'bad-state',
                                         'contradiction', 'duplicate', 'extra', 'truncated', 'timeout']
for key in ('observations', 'recovered'):
    del fixed['observe'][key], observer['observe'][key]
for result in (fixed, review['cpu'], observer):
    assert not result['real_engine'] and 0 < result.pop('elapsed_seconds') < 100
    result.pop('programs')
assert 0 < review['cpu']['normal'].pop('recovery_seconds') < 60
assert fixed == observer and review['cpu'] == original
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['released'] and lease['lease_inherited_by_child'] and not lease['performance_acceptance']
assert lease['compute_backend'] == 'nvml'
monitor = lease['nvml_session']
assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['worker_returncode'] == 0
assert monitor['queries'] == monitor['completed_queries'] > 0
cleanup = read('cleanup.json')
assert cleanup['clean_shutdowns'] == 1
reservation, cuda = cleanup['reservation'], cleanup['cuda']
assert reservation['status'] == 'PASS' and reservation['finalized']
assert reservation['allocated'] == reservation['consumed'] == reservation['freed'] == 1606
for key in ('unhanded_remaining', 'handed_live', 'release_unknown'):
    assert reservation[key] == 0
assert cuda['event'] == 'server_destroyed' and not cuda['poisoned']
for key in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
            'entries', 'contract_failures', 'backend_failures'):
    assert cuda[key] == 0
print('PASS managed health, admission recovery, explicit faults, real Chat and cleanup')
