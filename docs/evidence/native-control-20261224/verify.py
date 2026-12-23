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
assert cases['tool_revision'] == 'cf482a4424d24d790379ff1234c2d84153386db4'
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED')
assert 'Ran 5 tests' in cases['compatibility'] and 'OK' in cases['compatibility']
assert 'Ran 8 tests' in cases['standalone'] and 'OK' in cases['standalone']
assert len(cases['native']) == 7 and all(x.startswith('PASS ') for x in cases['native'])
assert cases['engine_sha256'] == run['binary'] and cases['guardian_sha256'] == run['guardian']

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
print('PASS native service evidence, role cleanup and tool round trip')
