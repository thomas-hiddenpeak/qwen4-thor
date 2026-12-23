"""Offline verification of the native service observations and synthetic calls."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent
run = json.loads((root/'business.json').read_bytes())
cases = json.loads((root/'checks.json').read_bytes())
lease = json.loads((root/'lease.json').read_bytes())
assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
assert lease['nvml_session']['completed_queries'] == lease['nvml_session']['queries'] > 0
assert run['state'] == run['desired'] == 'STOPPED'
assert run['passed'] and run['stop_durable'] and run['cleanup_confirmed']
assert run['port_closed'] and run['roles_exited'] and run['duplicate_refused']
assert run['exit_code'] == 0 and run['generations'] == {'controller': 1, 'model': 1}
assert run['native_roles'] == ['guardian', 'journal', 'controller', 'model']
assert run['python_mapped'] == dict(ready=False, chat=False)
assert cases['interpreter_trap_hits'] == 0 and cases['legacy_build'] is False
assert cases['engine_sha256'] == run['binary'] == '848f00fcb685762939118f162b1ee9073315b4fd9189bed789a8ff1c23a20e6f'
assert cases['guardian_sha256'] == run['guardian']
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED')
assert set(cases['guardian']) == {'libc.so.6', 'libgcc_s.so.1', 'libstdc++.so.6',
                                  'ld-linux-aarch64.so.1'}
assert len(set(cases['native'])) == len(set(cases['legacy_journal'])) == 13
assert 'packaged config and external journal refused' in cases['native']
assert 'packaged_journal_refuses_native_worker' in cases['legacy_journal']
assert len(cases['test_projects']) == 2
assert all(s.endswith('13 tests, 13 passed, 0 failed, 0 skipped') for s in cases['test_projects'])
assert len(cases['compatibility']) == 7 and cases['compatibility'][-1] == 'OK'
assert all(s.endswith('... ok') for s in cases['compatibility'][:5])
commands = json.loads((root/'boundary.json').read_bytes())
assert commands['before']['sha256'] == '81af8baed1a4229a9c7dff92ff64c3e09a576ca97332027affe30a74d5cabaef'
assert len({row['sha256'] for row in commands.values()}) == 3
assert commands['native']['sha256'] == run['guardian']
assert commands['legacy']['native_entry_exit'] == 2
for flag in ('--activate', '--resume'):
    assert commands['before'][flag] == commands['legacy'][flag]
    assert commands['legacy'][flag]['code'] == 1
    assert 'cannot open startup file' in commands['legacy'][flag]['error']
    assert commands['native'][flag] == {'code': 2, 'error': 'Start the native Guardian through q4t service.'}
initial = json.loads((root/'initial.json').read_bytes())
assert initial['status'] == 'ENV_ABORT' and initial['reason'] == 'competing workload during lease'
assert initial['monitor']['completed_queries'] == initial['monitor']['queries'] == 28
assert initial['conflicts'] == ['q4t_guardian_journal_tests']
assert initial['business']['cleanup_confirmed'] and initial['business']['port_closed']
assert not initial['business']['requests'] and initial['business']['guardian'] == run['guardian']
packets = json.loads((root/'synthetic.json').read_bytes())
assert [r['name'] for r in run['requests']] == ['ready', 'models', 'chat']
for row in run['requests']:
    wire = packets[row['name']]['body'].encode()
    assert row['code'] == 200 and hashlib.sha256(wire).hexdigest() == row['body_sha256']
assert json.loads(packets['ready']['body'])['ready']
assert [x['id'] for x in json.loads(packets['models']['body'])['data']] == run['models']
chat = json.loads(packets['chat']['body'])['choices'][0]
assert chat['finish_reason'] == 'stop' and chat['message']['content'].strip() == '42'
print('PASS isolated native and packaged Guardians, deployment and real Chat')
