"""Offline assertions over the redacted Thor receipt."""
from pathlib import Path
import json
import re

if not __debug__:
    raise SystemExit('Enable assertions')
d = Path(__file__).resolve().parent
def record(folder):
    return json.loads((folder/'device.json').read_bytes())

r = record(d)
prior = record(d.parent/'native-deployment-20261225')
old = record(d.parent/'native-custody-20261225')
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert not r['registration_changed'] and not r['model_starts']
assert set(r['programs']) == set(prior['programs']) and r['direct'] == prior['direct']
assert {k for k,v in r['programs'].items() if v != prior['programs'][k]} == {
    'q4t','q4t-resource-enter'}
assert r['entry_pin'] == r['programs']['q4t']
for k in ('registration','desired','automatic_start','unchanged','selection_revision'):
    assert r['live'][k] == prior[k]
assert r['live']['cases'] == prior['cases'][:2]+prior['cases'][6:]
assert r['compat_guardian'] == old['compat_guardian']
assert re.fullmatch('[a-f0-9]{64}',r['fixture'])
assert r['core'] == old['core'] and r['custody'] == old['counts']
assert r['deployment'] == prior['counts']
assert r['prior_stop'] == 'RUNNING' and r['prior_rewind'] == dict(bootstraps=2, charged=1)
assert r['counts'] == dict(comparisons=76, fixtures=18, rejections=58, starts=12)
assert r['cooldown_ns'] >= 30_000_000_000 and len(set(r['reference'])) == 6
assert set(r['groups']) == {
    'same instance, new tree and ticket, two spent attempts',
    'disabled and protected rollback refused, stop retained on unreadable self',
    'newer stop or disable retained across mixed journal revisions',
    'disable retained during core contention, unchanged policy can retry',
    'rewinding either or both valid journals cannot refund cooldown',
    'stop before dispatch, busy core, lost charge and stop during cooldown',
    'unconfirmed stop, interrupted core rename, quarantine, busy outer journal'}
print('PASS durable managed stop and bounded rearm on isolated Thor CPU roots')
