"""Verify the redacted CPU, HTTP, GPU lease and shutdown receipts."""
import json
from pathlib import Path
import re

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


if not __debug__:
    raise SystemExit('Assertions required')
r = read('device.json')
previous = read('../native-gateway-role-20261225/device.json')
for key in ('revision', 'files', 'unchanged', 'operation', 'result', 'access', 'cases'):
    assert r[key] == previous[key]
assert r['result']['desired'] == r['result']['state'] == 'STOPPED'
assert r['revision'] == 796 and r['files'] == 42 and r['unchanged']
assert not r['registration_changed'] and r['failure']
assert r['cpu'] == dict(cases=29, completed=7, duplicates=25, interrupted=1,
                        posts=25, refused=1, rejected=24)
assert len(set(r['passed'])) == 29
assert {'valid', 'next', 'outage', 'retry', 'exact', 'wait-gate', 'ineligible', 'drop',
        'refusal', 'unicode_blank', 'duplicate_content', 'pause', 'trailing'} <= set(r['passed'])
assert r['original'] == 4 and r['wire_http'] == 5
assert r['guardian'] == read('../native-gateway-role-20261225/cases.json')['counts']
assert set(r['elf_checks']) == set(previous['direct'])
assert set(r['programs']) == set(previous['programs'])
b = read('business.json')
for value in [*b['programs'].values(), *r['programs'].values()]:
    assert re.fullmatch('[a-f0-9]{64}', value)
for name in ('q4t', 'q4t-guardian', 'q4t-ingress'):
    assert b['programs'][name] == r['programs'][name]
assert b['model_starts'] == 1 and b['real_engine'] and b['real_ingress']
assert b['synthetic_guardian'] and not b['real_grant']
assert b['private_state'] and not b['registration_changed']
assert b['starting'] == b['restoring'] == b['closing'] == 503
assert b['invalid_key'] == 401 and b['same_process'] and b['no_libpython_observed']
assert b['check'] == dict(post=1, strict_json=True, prompt=209, completion=6,
                          duplicate_denied=True)
assert b['chats'] == [dict(http=200, text='42', finish='stop', tokens=87)] * 2
assert b['sealed'] == dict(generation=1, customers=2, requests=2,
                           tokens_matched=True, bootstrap_replaced=True)
assert b['reaped'] and 0 < b['elapsed_seconds'] < 720
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['lease_inherited_by_child'] and lease['released']
assert not lease['performance_acceptance'] and lease['compute_backend'] == 'nvml'
monitor = lease['nvml_session']
assert monitor['status'] == 'OK' and monitor['worker_reaped'] and monitor['worker_returncode'] == 0
assert monitor['queries'] == monitor['completed_queries'] > 0
cleanup = read('cleanup.json')
a, c = cleanup['reservation'], cleanup['cuda']
assert cleanup['inflight'] == 0 and a['status'] == 'PASS' and a['finalized']
assert a['allocated'] == a['consumed'] == a['freed'] == 1606
assert a['unhanded_remaining'] == a['handed_live'] == a['release_unknown'] == 0
assert c['event'] == 'server_destroyed' and not c['poisoned']
for field in ('charged_bytes', 'live_bytes', 'pending_bytes', 'unknown_bytes',
              'entries', 'contract_failures', 'backend_failures'):
    assert c[field] == 0
print('PASS managed self-check, usage restoration, two client accounts and release of the lease')
