"""Check the redacted receipt without opening a deployment or a model."""
import json
from pathlib import Path
import re

if not __debug__:
    raise SystemExit('Enable assertions')
base = Path(__file__).resolve().parent
r = json.loads((base/'device.json').read_bytes())
prior = json.loads((base/'../native-custody-20261225/device.json').read_bytes())
assert r['arch'] == 'aarch64' and 'Thor' in r['model']
assert r['registration'] == dict(format='q4t-selected-deployment-v1', phase='stable',
    deployment_revision=401, deployment_journal_revision=802, publication_revision=796,
    generation_sha256='31b93b8d3131d9843179b53a8e1aa9dacc2a857b93e2f35f9cd08ac541c3ba86',
    engine_sha256='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74',
    model_actions=False, launch_authorized=False)
assert r['selection_revision'] == 198 and r['desired'] == 'STOPPED'
assert not r['registration_changed'] and not r['automatic_start'] and not r['model_starts']
assert r['test_path'] == '/nonexistent' and r['unchanged'] == 28
assert set(r['direct']) == set(prior['direct_elf_checks'])
assert set(r['programs']) == set(prior['programs'])
assert all(re.fullmatch('[0-9a-f]{64}', sha) for sha in [*r['programs'].values(), r['fixture']])
assert set(r['host']) == set(prior['host']) and r['custody'] == prior['counts']
assert r['outer'] == prior['outer'] and r['selection'] == [482, 175]
assert r['counts'] == dict(fixtures=14, comparisons=19, rejections=87, starts=2)
assert len(set(r['reference'])) == 38
assert r['pre_fix'] == dict(altered_request_digest='accepted',traversal_only_parent='rejected')
assert set(r['cases']) == {'installed primary', 'prior selection mode', 'duplicate',
    'fallback independently qualified', 'fallback not selected', 'unapproved hash',
    'retained independently qualified', 'retained not selected', 'unbound',
    'wrong mode', 'foreign service'}
assert r['review_before_fix'] == dict(private_switch='rejected',
    differences_accepted=[[family, key] for family in ('service-deployment', 'service-publication')
        for key in ('package', 'manifest_sha256', 'prepare_id', 'finish_id')])
assert set(r['groups']) == {
    'common history and both transaction IDs despite earlier private switches',
    'explicit private v2 selection with no publication, no downgrade on partial history',
    'locks, pending writes, missing markers, aliases, file hashes, inventory and history',
    'same-content replacement of an open registration or selected file refused',
    'bad decisions cannot charge, running child remains healthy, cleanup needs valid binding'}
print('PASS selected default and deployment match the stopped published generation')
