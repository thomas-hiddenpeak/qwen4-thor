"""Verify the scoped Thor contract run and the unissued protocol preview."""
import gzip
import hashlib
import json
from pathlib import Path

d = Path(__file__).resolve().parent
root = d.parents[2]
parent = d.parent / 'serve-body-headroom-20261214'
freeze = d.parent / 'serve-recovery-distribution-20261214'


def read(name):
    return json.loads((d / name).read_bytes())


def decompress(name):
    return gzip.decompress((d / name).read_bytes())


def identity(sources):
    pairs = ''.join(f'{key}:{value}\n' for key, value in sorted(sources.items()))
    return hashlib.sha256(pairs.encode()).hexdigest()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


native = read(parent / 'native.json')
host = read('thor.json')
assert host['arch'] == 'aarch64' and 'Thor' in host['model']
assert host['base'] == (d / 'base.txt').read_text().strip()
assert host['model_starts'] == host['package_changes'] == 0
assert host['registered_revision'] == 782
before, after = read('before.json'), read('after.json')
assert before['linked'] == after['linked'] == native['lib']
assert before['binary'] != after['binary']
assert before['sources'].items() <= after['sources'].items()
assert set(before['sources']) == {'tests/test_main.cpp', 'tests/server_responses_plan_test.cpp'}
assert all(sha(root / k) == v for k, v in after['sources'].items())
observed = read('returns.json')
for name, code in [('before', 1), ('after', 0)]:
    assert observed[name] == dict(returncode=code, stdout=(d / (name+'.log')).read_text(), stderr='')
case = 'responses_credentials_report_the_same_invalid_field_as_text_apis'
assert '[FAIL] '+case in observed['before']['stdout']
assert 'check(id, "cancel_token")' in observed['before']['stdout']
cases = (d / 'selected.txt').read_text().splitlines()
assert len(set(cases)) == len(cases) == host['selected_tests'] == 7 and case in cases
assert all(observed['after']['stdout'].count('[PASS] '+name+'\n') == 1 for name in cases)
assert '7 tests, 7 passed, 0 failed, 0 skipped' in observed['after']['stdout']
assert not read('inventory.json')['errors'] and read('inventory.json')['inventory_current']
previous = json.loads(decompress(parent / 'sources.json.gz'))
sources = json.loads(decompress('sources.json.gz'))
assert identity(previous) == native['candidate_protocol']
assert previous.keys() == sources.keys() and len(sources) == native['native_inputs']
delta = {k: [previous[k], v] for k, v in sources.items() if previous[k] != v}
assert sorted(delta) == ['include/q4t/server/input_contract.h', 'src/server/chat_contract.cpp',
                         'src/server/completion_plan.cpp', 'src/server/input_contract.cpp',
                         'src/server/responses_plan.cpp']
assert all(sha(root / k) == v[1] for k, v in delta.items())
assert read('semantics.json') == {k: v for k, v in delta.items() if k.endswith('.cpp')}
assert set(after['sources']) - set(before['sources']) == set(read('semantics.json'))
semantics = read(root / 'docs/serve-input-semantics-v1.json')['sources_sha256']
assert all(semantics[k] == v[1] for k, v in read('semantics.json').items())
preview = read('preview.json')
primary, fallback = (json.loads(decompress(freeze / (role+'-inputs.json.gz')))
                     for role in ('primary', 'fallback'))
changed = {k:v for k,v in sources.items() if v != primary[k]}
separate = {k:v for k,v in fallback.items() if v != primary[k]}
assert len(changed) == 87 and changed == preview['changes']
assert len(separate) == 3 and separate == preview['retained_fallback_inputs']
assert not separate.keys() & changed.keys()
for role, contents in [('primary', sources), ('fallback', sources | separate)]:
    assert preview['bindings']['candidate'][role]['protocol_sha256'] == identity(contents)
assert not preview['candidate_packages_verified'] and preview['needs_review'] == 6
assert [row['status'] for row in preview['transitions']] == ['needs_review'] * 6


print('Verified original credential error, 7 passing native contracts, and six pending package transitions.')
