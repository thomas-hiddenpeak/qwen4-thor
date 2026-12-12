"""Verify the scoped contracts and independently inspect the Thor object records."""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
cases = (HERE / 'cases.txt').read_text().splitlines()
output = (HERE / 'contracts.txt').read_text().splitlines()
assert len(cases) == len(set(cases)) == 7
assert sorted(output[:-1]) == sorted('[PASS] ' + name for name in cases)
assert output[-1] == '7 tests, 7 passed, 0 failed, 0 skipped'
host = json.loads((HERE / 'thor.json').read_bytes())
assert host['arch'] == 'aarch64' and 'Thor' in host['model'] and host['model_starts'] == 0
assert re.fullmatch('[0-9a-f]{64}', host['native_contract_sha256'])
rows = json.loads((HERE / 'records.json').read_bytes())
for kind, row in rows.items():
    record = row['record']
    content = json.dumps(record, ensure_ascii=False, separators=(',', ':')).encode()
    assert hashlib.sha256(content).hexdigest() == row['sha256']
    assert b'fixture-private-shell-value' not in content and b'RELEASE_TOKEN' not in content
    assert record['kind'] == kind and b'release.test' in content
assert {key: v['record']['revision'] for key, v in rows.items()} == {
    'prompt': 2, 'item': 2, 'conversation': 1}
versions = rows['prompt']['record']['data']['versions']
assert [v['version'] for v in versions] == ['1', '2']
request = versions[0]['definition']['request']
item = rows['item']['record']['data']['item']
assert item == rows['conversation']['record']['data']['items'][0]
policy = {'type': 'allowlist', 'allowed_domains': ['release.test']}
for declaration in [request['tools'][0], request['input'][0]['tools'][0], item['tools'][0]]:
    assert declaration['environment']['network_policy'] == policy
print('7 Thor contracts. Verified tenant history, item and prompt version directly from the three disk records.')
