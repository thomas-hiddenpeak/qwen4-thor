"""Independently check the Thor workspace transaction and both failure paths."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
read = lambda name: json.loads((HERE / name).read_bytes())
raw = read('thor.json')
assert raw['arch'] == 'aarch64' and 'Thor' in raw['model'] and not raw['model_starts']
assert raw['runtime_sha256'] == (ROOT / 'src/server/contracts/shell_workspace.sha256').read_text().strip()
s = raw['workspace']
for key in ('seed', 'python_read', 'after_interruptions', 'reopened'):
    assert not s[key]['error'], (key, s[key]['logs'])
out = s['first']['output']
assert out == s['observed'] and len(out) == 6
assert [r['outcome'] for r in out] == [{'type': 'exit', 'exit_code': i} for i in (3, 0, 0, 1, 0, 0)]
assert out[0]['stdout'] == '2\n' and out[0]['stderr'] == 'warning'
assert out[2]['stdout'] == out[5]['stdout'] == 'original skill\n'
assert out[3]['stderr'] == out[4]['stderr'] == 'bash: /mnt/skills/visit/note.txt: Read-only file system\n'
assert out[4]['stdout'] == 'beforeafter'
assert s['python_read']['logs'] == '00ff8041\n上海🚀\n'
first = {f['path']: f for f in s['first']['files']}
assert set(first) == {'/mnt/data/answer', '/mnt/data/nested/copy'}
assert first['/mnt/data/answer']['bytes'] == len('上海🚀'.encode()) and first['/mnt/data/nested/copy']['bytes'] == 4
updated = s['update']['files']
assert len(updated) == 1 and updated[0]['id'] == first['/mnt/data/answer']['id']
assert all(f['path'] != '/mnt/data/nested/copy' for f in s['update']['generated_files'])
budget = [(r['stdout'], r['stderr']) for r in s['unicode_budget']['output']]
assert budget == [('上🚀', '海'), ('', '')]
assert s['empty_budget']['output'] == [{'stdout': '', 'stderr': '', 'outcome': {'type': 'exit', 'exit_code': 9}}]
for name, status, code in [('cancel', 499, 'request_cancelled'),
                            ('expired', 408, 'request_deadline_exceeded'),
                            ('foreign', 404, 'object_not_found'),
                            ('conflict', 409, 'object_revision_conflict'),
                            ('bad_commands', 400, 'shell_action_invalid'),
                            ('network', 503, 'shell_network_policy_unavailable')]:
    assert s[name] == {'status': status, 'code': code, 'unknown': False}
assert s['cancel_frames'] == 1 and s['foreign_frames'] == 0
assert s['expired_frames'] == [{'stdout': 'ready', 'stderr': '', 'outcome': {'type': 'exit', 'exit_code': 0}}]
assert s['after_interruptions']['logs'] == 'replacement False False\n'
assert s['reopened']['logs'] == 'concurrent publication False replacement\n'
assert s['winning_file']['source'] == 'user' and s['winning_file']['path'] == '/mnt/data/winner.txt'
for key in ('missing', 'tampered'):
    assert raw[key]['healthy_python']
    assert raw[key]['shell'] == {'status': 503, 'code': 'program_execution_unavailable', 'unknown': False}
old = read('initial.json')
assert 'EROFS' in old['redirection'] and 'UnicodeDecodeError' in old['python_read']['logs']
assert all(old[n]['error'] for n in ('python_read', 'after_interruptions', 'reopened'))
assert all('FileNotFoundError' in old[n]['logs'] for n in ('after_interruptions', 'reopened'))
build = read('runtime.json')
assert build['first'] == build['second'] and len(build['first']) == 7
assert build['first']['shell.js'] == raw['runtime_sha256']
assert build['base_with_errno_table_sha256'] == raw['runtime_sha256']
lines = (HERE / 'cpu.txt').read_text().splitlines()
assert sum('[PASS]' in line for line in lines) == 13
assert any('hosted_python_workspace_utf8_and_missing_file_errno' in line for line in lines)
print('Thor tenant workspace, rollback, conflict, optional runtime and 13 native contracts verified')
