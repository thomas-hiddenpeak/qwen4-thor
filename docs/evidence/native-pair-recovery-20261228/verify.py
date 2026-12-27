"""Offline checks on the redacted #1655 results. Never install approvals."""
from hashlib import sha256
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("assertions required")
here = Path(__file__).resolve().parent
prior = here.parent / 'native-control-rebind-20261228'
audit = here.parent / 'native-runtime-audit-20261228'


def read(p):
    return json.loads(p.read_bytes())


def pin(p):
    return sha256(p.read_bytes()).hexdigest()


def encoded(value, *, compact=True):
    options = dict(ensure_ascii=False, separators=(',', ':')) if compact else {}
    data = json.dumps(value, sort_keys=True, **options) + '\n'
    return sha256(data.encode()).hexdigest()


def hashes(values):
    assert values and all(re.fullmatch('[a-f0-9]{64}', x) for x in values)


def check_gate(rows):
    assert len(rows) == 4
    previous = -10**9
    for row in rows:
        assert previous + 10**9 <= row['ns'] < 120 * 10**9
        previous = row['ns']
        assert row['available'] >= row['threshold'] == 120783008684 + 512 * 2**20


def check_accounting(row):
    start, stop = row['admission'], row['release']
    assert start['state'] == 'admitted' and start['headroom_bytes'] == 2**31
    assert start['estimate_bytes'] == 118635525036
    assert start['observed_total_bytes'] >= start['observed_available_bytes']
    assert start['observed_available_bytes'] >= start['required_bytes'] == 120783008684
    assert stop['event'] == 'server_destroyed' and stop['enabled']
    assert stop['limit_bytes'] == 118728574156 >= stop['peak_bytes'] > 0
    assert not stop['physical_ram_limit'] and not stop['poisoned']
    for key in ('entries', 'charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
                'backend_failures', 'contract_failures', 'byte_rejections', 'entry_rejections',
                'stream_rejections'):
        assert stop[key] == 0


host = read(here / 'host.json')
assert host['base'] == '2f811642e748dead65e658676797eb6bffc94cb0'
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
assert not host['installed_approval'] and not host['deployment_authorized']
assert host['inputs'] == pin(prior / 'candidates.json')
assert host['inputs'] == '91de3088ffa5f4fbc54cc70e9ec72422568ef0289c1d0ed324dfa5cac180ea04'
pair = read(prior / 'candidates.json')['receipt']
files = read(prior / 'binding.json')['files']
for key, count, driver in (('recovery', 109, 'fault.py'), ('media', 99, 'media.py'),
                           ('plan', 6, 'preflight.py')):
    lease = host['leases'][key]
    assert lease['samples'] == count and lease['status'] == 'COMPLETED'
    assert lease['driver'] == driver and lease['sha256'] == pin(here / (driver + '.txt'))
    assert set(lease['files']) == {'exit.json', 'events.jsonl', 'nvml-queries.jsonl'}
    hashes(lease['files'].values())

dev = host['device']
assert dev['revision'] == 796 and dev['version_revision'] == 327
assert dev['desired'] == 'STOPPED' and dev['model_starts'] == 0
assert dev['checked'] == 472 and dev['confirmation'] == 'unchanged'
assert not dev['archived'] and not dev['registered']
assert [dev[k] for k in ('intents', 'generations', 'registrations')] == [128, 32, 18]
assert dev['pools'] == ['generations', 'service-publication-intents', 'version-registrations']
hashes([dev['plan_sha256']])

f = read(here / 'recovery.json')
r = f['result']
assert f['revision'] == 7 and r['model_starts'] == 2
assert r['roles'] == ['gateway', 'gateway'] and r['revoked'] == 401
assert r['passed'] == ['isolated native primary', 'terminal']
assert r['denied'] == ['terminal refuses restart'] and not r['deployment_authorized']
assert r['plan'] == f['records']['plan.json']
assert encoded(r, compact=False) == f['records']['result.json']
assert r['generations'] == dict(controller=2, gateway=2, model=2)
assert all(r[k] for k in ('observer_replaced', 'retired', 'sealed', 'inherited',
                          'terminal', 'stopped'))
assert r['chats'] == [dict(finish='stop', http=200, text='42', tokens=87)] * 2
hashes([*f['records'].values(), f['private_pair'], r['history']])
check_gate(f['gate'])
assert len(f['accounting']) == len(f['bindings']) == len(f['faults']) == 2
stages = r['stages']
assert [x[5] for x in stages if x[0] in ('READY', 'READY_DEGRADED')] == [
    'primary', 'primary', 'primary', 'fallback']
assert [x[0] for x in stages if x[4]] == ['READY', 'READY_DEGRADED', 'READY', 'READY']
assert any(x[6] and not x[4] for x in stages)
assert all(not (x[6] and x[4]) for x in stages)
assert stages[-1] == ['QUARANTINED', 2, 2, 2, False, 'fallback', False, True, 2, True]

m = read(here / 'media.json')
assert m['package'] == 'install ok installed 0.1.21-2build3'
lib = read(audit / 'origins.json')['objects']['libgstnice.so']
assert lib == dict(package='gstreamer1.0-nice:arm64', sha256=m['library'])
hashes(m['records'].values())
assert len(m['business']) == 2
assert encoded(m['business']) == m['records']['business.json']
for i, role in enumerate(('primary', 'fallback')):
    binary = files[role]['current']
    manifest = pair[role]['manifest_sha256']
    assert f['bindings'][i]['manifest'] == manifest
    hashes(f['bindings'][i].values())
    assert f['faults'][i] == dict(generation=i+1, role='gateway', signal=11,
                                  kind='native_process_signal', payload_sha256=manifest)
    check_accounting(f['accounting'][i])
    side = m['hardware'][role]
    hashes(side['records'].values())
    check_gate(side['gate'])
    assert len(side['accounting']) == 1
    check_accounting(side['accounting'][0])
    case = m['business'][i]
    assert encoded(case) == side['records']['observed.json']
    assert encoded(case['data']) == side['records']['peer.json']
    assert case['role'] == role and case['manifest_sha256'] == manifest
    assert case['dispatcher'] == dev['dispatcher'] == binary['bin/q4t']
    assert case['engine'] == binary['engine/q4t']
    assert case['stage'] == 'isolated_managed' and not case['service_release_issued']
    assert case['http_requests'] == 2 and case['model_requests'] == 0
    assert case['model_starts'] == 1 and case['sdk'] == '7.47.0'
    assert all(case[k] for k in ('owned_processes_gone', 'ports_free', 'usage_sealed',
                                 'stop_durable', 'sources_unchanged', 'private_test_publication'))
    assert case['data'] == dict(node='7.47.0', session_started=True, session_closed=True,
                                status=201, foreign_hangup=404, opus=48000, requests=2,
                                plugin_sha256=m['library'], service_gst_overrides=False)
print('PASS two native gateway faults, observer replacement, managed Opus and read-only rev796')
