"""Verify the original phase failure and the count and execute contracts on both layouts."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
cases = (HERE / 'cases.txt').read_text().splitlines()
assert len(cases) == len(set(cases)) == 7
for layout in ('without-shell', 'with-shell'):
    lines = (HERE / (layout + '.txt')).read_text().splitlines()
    assert lines[-1] == '7 tests, 7 passed, 0 failed, 0 skipped'
    assert {line.removeprefix('[PASS] ') for line in lines[:-1]} == set(cases)
phase = (HERE / 'phase-first.txt').read_text()
assert '4239 tests, 4238 passed, 1 failed' in phase
assert '[FAIL] responses_tokens_hosted_shell_renders_without_opening_a_workspace' in phase
assert 'shell_network_policy_unavailable' in phase
device = json.loads((HERE / 'thor.json').read_bytes())
assert device['arch'] == 'aarch64' and 'Thor' in device['model'] and device['model_starts'] == 0
print('Verified both optional layouts, private discovery and separate execution denial.')
