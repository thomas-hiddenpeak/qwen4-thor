"""Reconcile native observations with target tests, SDK fields and BPE results."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent


def load(name):
    return json.loads((HERE / name).read_text())


cpu = (HERE / 'cpu.txt').read_text()
names = re.findall(r'^\[PASS\] (\w+)$', cpu, re.M)
assert len(set(names)) == len(names) == 17
assert '17 tests, 17 passed, 0 failed, 0 skipped' in cpu
assert {'responses_tokens_hosted_shell_renders_without_opening_a_workspace',
        'responses_tokens_hosted_shell_rejects_invalid_fields_at_source',
        'responses_tokens_hosted_shell_file_and_skill_count_limits',
        'responses_tokens_hosted_shell_added_in_history_is_counted_in_place',
        'responses_program_shell_reopens_with_canonical_commands_and_outcomes'} <= set(names)
assert '[FAIL] responses_program_shell_reopens' in (HERE / 'cpu-first.txt').read_text()
host = load('thor.json')
cases = host['cases']
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
assert host['tokenizer_sha256'] == '0997f410c57a1f4e53b09e4be8f4a172d90edd9564368fb0847030937229b9f3'
assert len(cases) == 9 and cases['invalid'] == {
    'status': 400, 'code': 'invalid_request', 'param': 'tools[0].environment.container_id'}
counts = {}
for name, row in cases.items():
    if name == 'invalid':
        continue
    assert row['status'] == 200
    assert row['response']['object'] == 'response.input_tokens'
    counts[name] = row['response']['input_tokens']
    assert counts[name] == row['independent_bpe_tokens']
    assert hashlib.sha256(row['prompt'].encode()).hexdigest() == row['prompt_sha256']
hosted = ['omitted', 'null', 'auto', 'owned_reference', 'foreign_reference',
          'unknown_reference']
assert all(cases[name] == cases['auto'] for name in hosted)
assert 'hosted shell' in cases['auto']['prompt'] and '/mnt/data' in cases['auto']['prompt']
assert "client's local shell" in cases['local']['prompt']
assert [counts[k] for k in ('plain', 'local', 'auto')] == [83, 404, 412]
for key in ('owner', 'resource', 'foreign'):
    assert host[key + '_before'] == host[key + '_after']
assert len(host['owner_before']['data']) == 1 and host['foreign_before']['data'] == []
assert host['foreign_workspace_status'] == 404
assert host['resource_before']['id'] not in cases['auto']['prompt']
sdk = load('sdk.json')['sdk']
events = {version for version, row in sdk.items() if all(row['events'].values())}
assert len(sdk) == 6 and events == {'python-3.42.1', 'python-3.55.1', 'node-7.47.0'}
probe = load('portable.json')
rows = probe['commands']
assert rows['pipeline'] == {'stdout': '2\n', 'stderr': 'error', 'exit_code': 3}
assert rows['redirect']['stdout'] == 'kept in A' and rows['second_tenant']['exit_code'] == 1
assert rows['second_tenant']['stdout'] == 'gamma\n'
assert rows['virtual_cwd']['stdout'] == '/mnt/data\n'
assert probe['host_canary_exists'] and rows['host_marker']['exit_code'] == 1
assert rows['host_marker']['stdout'] == '' and rows['unknown']['exit_code'] == 127
assert rows['loop_limit']['exit_code'] == 126 and '32' in rows['loop_limit']['stderr']
assert set(rows['interfaces'].values()) == {'undefined'}
assert probe['deadline']['terminal'] == 'deadline' and probe['deadline']['reaped']
assert probe['deadline']['returncode'] < 0 and probe['deadline']['elapsed_ms'] < 2000
print('17 native contracts, 8 native/independent BPE counts, 1 rejection, '
      'scoped store unchanged; offline shell feasibility only')
