"""Offline checks of tokenizer parity, link limits and the real API exchange."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


cases = read('checks.json')
assert cases['base'] == '60a9cb90f319fb217904b7f88c99069a3a3ab3db'
assert len(set(cases['host'])) == 46 and len(cases['vocabularies']) == 9
assert len(cases['initial_missing_assets']) == 10
for line in cases['initial_missing_assets']:
    assert line.split()[1].removesuffix(':') in cases['host']
    assert line.endswith('_ASSETS is required')
assert cases['compare'] == [
    dict(marks=1, inputs=7684, spans=6792278, scalars=1112064),
    dict(marks=0, inputs=7684, spans=6814052, scalars=1112064)]
for k in ('old', 'new', 'target'):
    assert cases['streams'][k] == dict(count=3000,
        sha256='5b1d09ba610fe76ae9c0aae59c7e32ba182c1d622fdd90888f54e037dbaa59bd')
assert cases['candidate'] != cases['prior']
assert set(cases['prior_needed']) - set(cases['needed']) == {'libicui18n.so.74'}
assert not set(cases['needed']) - set(cases['prior_needed'])
assert 'libicuuc.so.74' in cases['needed'] and 'libicuuc.so.74' in cases['strict']
assert 'libicui18n.so.74' in cases['old_failure']
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED',
    binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
monitor = lease['nvml_session']
assert monitor['status'] == 'OK' and monitor['worker_returncode'] == 0
assert monitor['worker_reaped'] and monitor['queries'] == monitor['completed_queries'] == 40
run = read('business.json')
assert run['binary'] == cases['candidate'] and run['guardian'] == cases['guardian']
assert run['state'] == run['desired'] == 'STOPPED'
assert run['passed'] and run['stop_durable'] and run['cleanup_confirmed']
assert run['port_closed'] and run['roles_exited'] and run['duplicate_refused']
assert run['exit_code'] == 0 and run['generations'] == dict(controller=1, model=1)
for sample in ('ready', 'chat', 'echo'):
    assert run['icui18n_mapped'][sample] == dict(guardian=False, journal=False,
                                               controller=False, model=False)
    assert run['python_mapped'][sample] is False
packets = read('synthetic.json')
assert [r['name'] for r in run['requests']] == ['ready', 'models', 'chat', 'echo']
for row in run['requests']:
    wire = packets[row['name']]['body'].encode()
    assert row['code'] == 200 and hashlib.sha256(wire).hexdigest() == row['body_sha256']
assert json.loads(packets['ready']['body'])['ready']
assert [x['id'] for x in json.loads(packets['models']['body'])['data']] == run['models']
chat = json.loads(packets['chat']['body'])['choices'][0]
assert chat['finish_reason'] == 'stop' and chat['message']['content'].strip() == '42'
req = packets['echo']['request']
assert req['echo'] and req['logprobs'] == 1 and req['max_tokens'] == 0
assert req['prompt'] == "e\u0301\nX 中文 I'm   23!?\r\n\t 𐐀"
response = json.loads(packets['echo']['body'])
choice = response['choices'][0]
assert choice['text'] == req['prompt'] and response['usage']['completion_tokens'] == 0
assert response['usage']['prompt_tokens'] == len(cases['echo']['ids']) == 19
raw = req['prompt'].encode()
expected = [len(raw[:b].decode(errors='ignore')) for b in cases['echo']['source_byte_offsets']]
assert choice['logprobs']['text_offset'] == expected == run['echo_offsets']
print('PASS native scanner, paired token and offset streams, real Chat and exact echo')
