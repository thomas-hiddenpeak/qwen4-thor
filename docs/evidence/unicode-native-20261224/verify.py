"""Offline checks of tokenizer parity, link limits and the real API exchange."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parent


def read(name):
    return json.loads((root / name).read_bytes())


cases = read('checks.json')
assert cases['base'] == 'e357c770758e9ad40716c4577bd7de04bf2b2629'
assert len(set(cases['host'])) == 50
assert cases['initial'][-2:] == ['left=0 right=380 edits=760', 'cases=3531562 edit_failures=760']
assert cases['oracle'] == ['rows=19074 edits=0', 'left=0 right=0 edits=0',
                           'cases=3531562 edit_failures=0']
assert cases['samples'] == '871238e37e3be0696ec2bd0891119a041b052da1a84485eda05a5438724b223e'
assert cases['generator'] == 'c8042603604cf23684bcf252948670758d9e73a0f94c8d1ae02cdd4f3a6c912f'
assert cases['split'] == ['marks=1 inputs=7684 spans=6792278 scalars=1112064',
                          'marks=0 inputs=7684 spans=6814052 scalars=1112064']
assert set(cases['parity']) == {'old', 'native', 'nopkg'}
assert set(cases['parity'].values()) == {'5b1d09ba610fe76ae9c0aae59c7e32ba182c1d622fdd90888f54e037dbaa59bd'}
assert set(cases['needed']) == {'q4t_unicode_native_tests', 'q4t_pretokenizer_parity',
                                'q4t_voice_consent_tests', 'q4t_asr_tokenizer_tests',
                                'q4t_tts_execution_tests'}
assert all(v and not any('icu' in f for f in v) for v in cases['needed'].values())
assert set(cases['icu_symbols']) == {'ubrk_close_74', 'ubrk_first_74', 'ubrk_next_74',
    'ubrk_open_74', 'ubrk_setUText_74', 'utext_close_74', 'utext_openUTF8_74'}
assert 'libicuuc.so.74' in cases['strict']
portable = read('portable.json')
torch = 'test_reference_venv_entry_keeps_torch_environment'
assert len(portable['device']) == 5 and set(portable['device'].values()) == {'ok'}
assert portable['hosted_simulation'] == {**portable['device'], torch: 'skipped'}
assert portable['missing_environment_control'] == {**portable['device'], torch: 'ERROR'}
probe = portable['probe']
assert probe['contract'] and probe['profile'] and probe['rendered']
assert 'hello e\u0301' in probe['prompt'] and len(probe['ids']) == 69
assert portable['probe_needed'] and not any('icu' in s for s in portable['probe_needed'])
assert cases['registered'] == dict(revision=796, unchanged=True, desired='STOPPED',
    binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
lease = read('lease.json')
assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
monitor = lease['nvml_session']
assert monitor['status'] == 'OK' and monitor['worker_returncode'] == 0
assert monitor['worker_reaped'] and monitor['queries'] == monitor['completed_queries'] == 40
run = read('business.json')
assert run['binary'] == cases['engine'] and run['guardian'] == cases['guardian']
assert run['state'] == run['desired'] == 'STOPPED'
assert run['passed'] and run['stop_durable'] and run['cleanup_confirmed']
assert run['port_closed'] and run['roles_exited'] and run['duplicate_refused']
assert run['exit_code'] == 0 and run['generations'] == dict(controller=1, model=1)
for sample in ('ready', 'chat', 'echo', 'edge'):
    assert run['icui18n_mapped'][sample] == dict(guardian=False, journal=False,
                                               controller=False, model=False)
    assert run['python_mapped'][sample] is False
packets = read('synthetic.json')
assert [r['name'] for r in run['requests']] == ['ready', 'models', 'chat', 'echo', 'edge']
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
assert response['usage']['prompt_tokens'] == 19
expected = [0, 2, 3, 4, 5, 7, 9, 11, 13, 14, 15, 16, 18, 20, 21, 22, 22, 22, 22]
assert choice['logprobs']['text_offset'] == expected == run['echo_offsets']
edge = packets['edge']
assert edge['request']['prompt'] == 'Ą\u0344e\u0301각\u0344'
reply = json.loads(edge['body'])
assert reply['choices'][0]['text'] == edge['request']['prompt']
assert reply['usage']['completion_tokens'] == 0
assert reply['usage']['prompt_tokens'] == len(cases['edge_ids']) == 9
raw = edge['request']['prompt'].encode()
expected = [len(raw[:b].decode(errors='ignore')) for b in cases['edge_offsets']]
assert reply['choices'][0]['logprobs']['text_offset'] == expected == [0,1,1,1,2,4,7,7,7]
print('PASS native Unicode, scalar and byte boundaries, 50 host tests and real Chat plus two echoes')
