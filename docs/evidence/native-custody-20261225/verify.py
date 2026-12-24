"""Check the public receipt only. No state or process inspection."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit("Enable assertions")
base = Path(__file__).resolve().parent
r = json.loads((base/'device.json').read_bytes())
prior = json.loads((base/'../native-outer-20261225/device.json').read_bytes())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['registered_version'] == 796 and not r['registration_changed']
assert not r['model_starts'] and r['unchanged_files'] == 7
assert r['test_cli_search_path'] == '/nonexistent'
for name in ('registered', 'cli_checks', 'core', 'direct_elf_checks'):
    assert r[name] == prior[name]
assert r['outer'] == prior['counts'] and set(r['host']) == set(prior['host'])
assert set(r['programs']) == set(prior['programs'])
assert all(re.fullmatch('[a-f0-9]{64}', v) for v in
           [*r['programs'].values(), r['native_fixture'], r['compat_guardian']])
assert r['compat_guardian'] != r['programs']['q4t-guardian']
assert r['guardian_process_tests'] == 18 and len(set(r['reference'])) == 20
assert r['reference_setup'] == ['missing default executable',
    'native rejects legacy arguments', 'separate legacy executable']
assert r['first_replacement'] == dict(retired=3, descriptor='identical bytes on new inode')
assert r['first_review_failures'] == ['owned tree cleanup unconfirmed',
                                       'outer process ownership changed']
assert r['production_rebuild_identical']
assert r['counts'] == dict(fixtures=20, starts=17, comparisons=66, rejections=46)
assert set(r['custody']) == {
    'unreadable unrelated PID and direct child lost before pidfd acquisition',
    'dedicated owner, both locks, operator stop, single dispatch, replay, cooldown',
    'real root death, two adopted children, setsid, TERM resistance, timeout retention',
    'interrupted charge, lost spawn receipt, model-first retirement, quarantine and intent',
    'replacement of either lock, service descriptor, markers and both writer files',
    'foreign boot and reacquired instance refused without clearing pending state'}
print('PASS continuous native ownership and durable cleanup on isolated CPU trees')
