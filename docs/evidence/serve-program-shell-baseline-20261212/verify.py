"""Verify the scoped CPU outcomes and their binding to the qualified engine."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
observation = json.loads((HERE / 'baseline.json').read_bytes())
original = json.loads((HERE.parent / 'serve-hosted-shell-output-20261212/execution.json').read_bytes())
assert observation['engine'] == original['engine']
assert observation['protocol_sources'] == original['protocol_sources'] == 1137
assert observation['protocol'] == original['protocol']
assert observation['arch'] == 'aarch64' and 'Thor' in observation['device']
cases = (HERE / 'cases.txt').read_text().splitlines()
assert len(cases) == len(set(cases)) == 7
output = (HERE / 'contracts.txt').read_text().splitlines()
assert set(output[:-1]) == {'[PASS] ' + name for name in cases}
assert output[-1] == '7 tests, 7 passed, 0 failed, 0 skipped'
first = (HERE / 'initial-missing-result-worker.txt').read_text()
assert first.count('[FAIL]') == 4 and 'Tool result validator unavailable' in first
assert observation['gpu_starts'] == 0 and observation['public_hosted_programmatic'] == 'pending'
print('Seven Thor CPU contracts passed on the current native inputs. Public hosted dispatch remains pending.')
