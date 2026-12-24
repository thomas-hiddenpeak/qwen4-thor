"""Check the sanitized device result against the prior three program identities."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
base = Path(__file__).resolve().parent
r = json.loads((base/'device.json').read_bytes())
prior = json.loads((base/'../native-profile-io-20261225/device.json').read_bytes())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['programs'] == prior['programs'] and len(r['programs']) == 3
assert r['direct_elf_checks'] == 3 and r['legacy_tests'] == 19
assert not r['registration_changed'] and not r['model_starts']
assert r['controller_harness'] == 'isolated' and r['memory_source'] == 'synthetic'
assert re.fullmatch('[a-f0-9]{64}', r['test_program_sha256'])
old = json.loads((base/'../native-profile-io-20261225/cases.json').read_bytes())
assert len(r['runtime']) == 7 and r['runtime'] == old['runtime']
names = ['primary pressure', 'both post-receipt', 'eleven resource', 'ten wrong-domain',
         'replacement light', 'lost receipt', 'in-flight', 'unknown health',
         'both samples during receipt']
assert len(r['health']) == len(names)+1
assert all(name in line for name, line in zip(names, r['health']))
assert r['health'][-1] == 'matched decisions 1596'
print('PASS live profile decisions in the isolated harness and unchanged release programs')
