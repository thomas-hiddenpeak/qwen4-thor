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
assert run['python_mapped'] == dict(ready=False, chat=False, followup=False)
assert cases['interpreter_trap_hits'] == 0 and cases['legacy_build'] is False
assert cases['engine_sha256'] == run['binary']
assert cases['guardian_sha256'] == run['guardian']
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED')
assert cases['host_total'] == '14 tests, 14 passed, 0 failed, 0 skipped'
assert cases["sanitized_total"] == cases["host_total"]
assert {"libasan", "libubsan"} <= {lib.split(".")[0] for lib in cases["sanitized_needed"]}
assert len(set(cases['host'])) == 14
assert {s for s in cases['host'] if s.startswith('ple_ring_')} == {
    'ple_ring_partial_wakes_wait_for_the_whole_wave',
    'ple_ring_registered_pool_and_bounds',
    'ple_ring_plain_reads_partial_submit_and_cleanup',
    'ple_ring_validate_out_of_order_wrapped_completions',
    'ple_ring_gather_multiple_batches_exact_tail_and_duplicates'}
assert cases['previous_engine_sha256'] == '54eec2a952cf485fe71dd6fc72905abca887afa025a69fcfb614a846289f0192'
assert cases['rejected'] == 'Unexpected direct dependency in engine liburing.so.2'
assert cases['strict'] == 'Unresolved direct engine dependencies libicui18n.so.74;libicuuc.so.74'
for component in ('engine', 'guardian', 'host_needed'):
    assert cases[component] and not any('uring' in dep for dep in cases[component])
assert set(run['ple']) == {'ready', 'chat', 'followup'}
for sample in run['ple'].values():
    assert sample == dict(kernel_rings=1, liburing_mapped=False, sidecar_open=True)
original = json.loads((root/'initial.json').read_bytes())
assert original['commit'] == 'ab5319c05072dd0e3ff342203d02ef128d511290'
assert original['lease']['status'] == 'COMPLETED' and original['business']['passed']
assert original['checks']['host_total'] == '13 tests, 13 passed, 0 failed, 0 skipped'
assert original['checks']['engine_sha256'] == original['business']['binary'] != run['binary']
assert original['business']['guardian'] == run['guardian']
packets = json.loads((root/'synthetic.json').read_bytes())
assert [r['name'] for r in run['requests']] == ['ready', 'models', 'chat', 'tool', 'followup']
for row in run['requests']:
    wire = packets[row['name']]['body'].encode()
    assert row['code'] == 200 and hashlib.sha256(wire).hexdigest() == row['body_sha256']
assert json.loads(packets['ready']['body'])['ready']
assert [x['id'] for x in json.loads(packets['models']['body'])['data']] == run['models']
chat = json.loads(packets['chat']['body'])['choices'][0]
assert chat['finish_reason'] == 'stop' and chat['message']['content'].strip() == '42'
tool = json.loads(packets['tool']['body'])['choices'][0]
assert tool['finish_reason'] == 'tool_calls'
call, = tool['message']['tool_calls']
assert call['type'] == 'function' and call['function']['name'] == 'lookup'
assert json.loads(call['function']['arguments']) == {'code': 'THOR'}
follow = packets['followup']['request']
assert follow['stream'] and follow['messages'][-2]['tool_calls'] == [call]
assert follow['messages'][-1] == {'role': 'tool', 'tool_call_id': call['id'], 'content': '7319'}
lines = [s[5:].strip() for s in packets['followup']['body'].splitlines() if s.startswith('data:')]
assert lines[-1] == '[DONE]' and lines.count('[DONE]') == 1
choices = [c for line in lines[:-1] for c in json.loads(line)['choices']]
assert ''.join(c['delta'].get('content') or '' for c in choices).strip() == '7319'
assert [c['finish_reason'] for c in choices if c['finish_reason']] == ['stop']
print('PASS native PLE reads, failure cases, link audit and real Chat')
