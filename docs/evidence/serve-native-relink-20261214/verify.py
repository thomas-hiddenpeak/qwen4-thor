"""Reconcile both incremental links and the rejected seed without executing q4t."""
import json
from pathlib import Path
import re
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parents[2]))
from tools.ci import native_relink as link


def read(name, area=folder):
    return json.loads((area / name).read_bytes())


base = folder.parent / 'serve-memory-observation-20261214'
sip = folder.parent / 'serve-sip-recovery-20261214'
parent, pins = read('native.json', base), read('intermediates.json', base)
original, candidate = read('first-native.json', sip), read('native.json', sip)
recompiled = read('intermediates.json', sip)
direct = link.link_inputs(parent)
observation = read('comparison.json')
assert len(direct) == 6
assert original['candidate_protocol'] == candidate['candidate_protocol']
assert original['lib'] == candidate['lib']
assert observation['direct'] == {k: pins[k] for k in direct} == {k: recompiled[k] for k in direct}
assert observation['all_inputs'] == 1 + len(candidate['retained']) + len(direct) == 35
stale = {k for k in direct if pins[k] != original['retained'][k]}
assert len(stale) == 3 and observation['replaced'] == sorted(stale)
assert observation['seed_hits'] == sorted(direct - stale)
hits = {k: pins[k] for k in direct - stale}
assert read('mixed.json') == dict(rebuild_direct=sorted(stale), reuse_direct=hits, files_verified=False)
try:
    link.check(parent, original, hits)
except ValueError as failure:
    assert str(failure) == (folder / 'stale.log').read_text().strip()
    assert all(k in str(failure) for k in stale)
else:
    raise AssertionError('The old main object passed')
assert link.check(parent, candidate) == sorted(direct)
assert read('current.json') == dict(rebuild_direct=sorted(direct), reuse_direct={}, files_verified=True)
rebuilt = dict(candidate, recompiled=sorted(set(candidate['recompiled']) - direct),
               retained=candidate['retained'] | observation['direct'])
assert link.check(parent, rebuilt, pins) == []
assert read('verified-reuse.json') == dict(rebuild_direct=[], reuse_direct=observation['direct'],
                                          files_verified=True)
log = (folder / 'replay.log').read_text().splitlines()
for key, name, source in [('engine', 'q4t', 'candidate_engine'), ('ingress', 'q4t-ingress', 'ingress')]:
    assert observation[key] == candidate[source] == recompiled[name]
    assert f'identical {name} {candidate[source]}' in log
assert re.search(r'Ran 35 tests in [0-9.]+s\s+OK\s*$', (folder / 'contracts.log').read_text())
queue = read('serve-master-goals-v2.json', folder.parents[1])['execution_queue']
progress = queue['bounded_next']['verified_independent']['native_relink']
assert progress == dict(level=1, receipt=f'evidence/{folder.name}/change-validation.json',
                        direct_objects=len(direct), stale_in_failed_seed=len(stale),
                        link_inputs=observation['all_inputs'],
                        byte_identical_programs=sum(line.startswith('identical ') for line in log),
                        contract_cases=35, model_starts=0, registered_revision=782)
print('Checked native link inheritance and both program identities.')
