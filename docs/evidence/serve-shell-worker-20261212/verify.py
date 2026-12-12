"""Verify the two independent builds and the native process lifecycle."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
build = json.loads((HERE / 'preparation.json').read_bytes())
host = json.loads((HERE / 'thor.json').read_bytes())
lock = json.loads((ROOT / 'tools/serve_responses/shell_runtime/lock.json').read_bytes())
assert build['first'] == build['second']
assert set(build['first']) == {'shell.js', 'manifest.json', 'licenses/just-bash',
                               'licenses/re2js', 'licenses/sprintf-js',
                               'licenses/sprintf-js-CONTRIBUTORS.md', 'licenses/NOTICE'}
assert build['first']['shell.js'] == host['runtime_sha256'] == lock['runtime_sha256']
assert build['commands'] == lock['commands'] and len(set(build['commands'])) == 23
assert build['runtime_bytes'] == 1900164 and build['source_files'] == 194
assert build['existing_output']['status'] != 0
assert build['tampered_library']['status'] != 0 and build['unpublished_after_failure']
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
runs = host['runs']
assert set(runs) == {'success', 'timeout', 'cancellation', 'after_cancellation'}
first = {'stdout': '2\n', 'stderr': 'diagnostic', 'exit_code': 3}
second = {'stdout': 'kept', 'stderr': '', 'exit_code': 0}
for key, row in runs.items():
    assert row['reaped'] and row['elapsed_ms'] < 5000
    assert row['commands'][0] == first
    if key in ('success', 'after_cancellation'):
        assert row['terminal'] and row['failure'] == 'none' and row['exit_status'] == 0
        assert row['commands'] == [first, second]
    else:
        assert not row['terminal'] and row['exit_status'] != 0 and row['commands'] == [first]
        assert row['failure'] == ('timeout' if key == 'timeout' else 'cancelled')
print('Two identical builds, failed inputs stayed unpublished, four native workers reaped')
