"""Offline identity and outcome checks for the #1655 STOPPED device receipt."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

if not __debug__:
    raise SystemExit("assertions required")
here = Path(__file__).resolve().parent
root = here.parents[2]
prior = here.parent / 'native-control-rebind-20261228'
trial = here.parent / 'native-pair-recovery-20261228'


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def valid(*pins):
    assert pins and all(re.fullmatch('[0-9a-f]{64}', value) for value in pins)


issued = read(here / 'issued.json')
pair = read(here / 'binding.json')
device = read(here / 'host.json')
ci = read(here / 'phase.json')
for key, name in [('bindings', 'binding'), ('device_record', 'host'), ('phase_record', 'phase')]:
    assert issued[key + '_sha256'] == digest(here / (name + '.json'))
canonical = json.dumps(pair, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n'
assert sha256(canonical.encode()).hexdigest() == '3ec866a21f158db91c28136fb1fe6589791d1e9e10dbc49cf59277a33da7c70b'
for path, expected in pair['materials'].items():
    assert digest(root / path) == expected
previous = read(here.parent / 'serve-tool-registration-20261224/issued.json')
assert previous['publication'] == pair['predecessor']
for k in ('method_reference', 'declared_methods', 'required_methods',
          'exact_success_declarations', 'pending_methods'):
    assert issued[k] == previous[k]
assert len(issued['pending_methods']) == 12 and issued['operator_hours'] == 0
assert issued['operator_state'] == 'awaiting_verified_plan'
assert not issued['physical_hard_limit_qualified'] and issued['stage'] == 'issued'
pub = issued['publication']
assert issued['status'] == pub['status'] == 'PASS'
assert pub['desired'] == 'STOPPED' and pub['model_starts'] == 0
assert pub['previous_profile_revision'] == previous['publication']['profile_revision'] == 198
assert pub['profile_budget_preserved'] and pub['protected_files'] == 13
assert [pub[k+'_revision'] for k in ('publication', 'version', 'profile')] == [798, 328, 199]
assert pub['primary'] != pub['fallback'] and pub['engine'] == pair['roles'][0]['engine']
assert pair['proposal'] == issued['approval_sha256'] == device['approval']['sha256']
assert pair['pair'] == issued['recovery_pair'] != read(trial / 'recovery.json')['private_pair']
assert set(pair['bridge']) == {previous['publication'][r] for r in ('primary', 'fallback')}
assert device['approval'] == dict(sha256=pair['proposal'], copies=2, uid=0, mode='0444', service_writable=False)
assert pair['archive_plan'] == issued['archive_plan_sha256'] == read(trial/'host.json')['device']['plan_sha256']
assert device['archive'] == ['service-publication-intents', 'version-registrations', 'generations']
assert device['pools'] == {'plan-before': [128, 32, 18], 'plan-next': [127, 31, 17]}
assert device['before_paths'] == 472 and device['state_files_verified'] == 178
assert device['arch'] == 'aarch64' and 'Thor' in device['model']
assert device['status']['state'] == device['status']['desired'] == 'STOPPED'
assert device['status']['cleanup_confirmed'] and device['status']['stop_durable']
assert device['status']['owner'] == 'none' and not device['status']['business_ready']
assert device['status']['protected'] is False and device['status']['quarantined'] is False
assert device['receipts']['status-before.json'] == device['receipts']['status-after.json']
assert not device['status']['reconciliation_required'] and not device['status']['live_control']
s = device['selection']
assert s['selected'] == s['launch_payload'] == 'primary'
assert s['registrations'] == 18 and s['revision'] == pub['version_revision']
assert not any(s[k] for k in ('pending', 'fallback_consumed', 'protected', 'model_actions',
                              'role_launch_authority'))
actual = device['deployed']
assert all(actual[k] for k in ('published', 'registered', 'durable'))
assert not any(actual[k] for k in ('model_actions', 'automatic_start', 'replayed', 'rollback'))
assert actual['revision'] == pub['publication_revision'] and actual['version_revision'] == s['revision']
assert actual['desired'] == pub['desired'] and actual['manifest_sha256'] == pub['primary']
reg = device['registration']
assert reg['manifest'] == pub['primary'] and reg['host_approval'] == pair['proposal']
assert reg['archive_items'] == 3 and reg['archived_paths'] >= 3
assert reg['prior_two_generations'] and reg['previous_checkpoint'] and reg['old_bundles_unchanged']
assert not reg['model_actions']
valid(actual['generation_sha256'], *device['receipts'].values())
for name, field in [('installed-approval', 'approval'), ('cycle-proof', 'cycle'),
                    ('postflight', 'registration')]:
    raw = json.dumps(device[field], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    assert sha256((raw + '\n').encode()).hexdigest() == device['receipts'][name + '.json']
assert {'deploy.json', 'selection-before.json', 'selection-after.json', 'protected.json',
        'inventory.json', 'status-after.json', 'archive.json'} <= device['receipts'].keys()
assert reg['archived_paths'] == 10 and reg['read_only'] and reg['inventory_unchanged']
assert reg['inspected_paths'] == device['after_paths'] == 485
cycle = device['cycle']
assert cycle['format'] == 'q4t-version-registration-intent-v1'
assert cycle['previous_checkpoint_location'] == 'version-registration.previous'
assert not cycle['root_transfer_checkpoint']
assert (cycle['original_revision'], cycle['current_revision']) == (327, 328)
assert cycle['previous_sha256'] == cycle['frozen_sha256'] == cycle['original_candidate_sha256']
assert cycle['current_sha256'] == cycle['candidate_sha256'] != cycle['previous_sha256']
valid(cycle['current_sha256'], cycle['previous_sha256'], cycle['original_intent_sha256'],
      cycle['new_intent_sha256'])
assert cycle['original_intent_sha256'] != cycle['new_intent_sha256']
failed, recovery = device['initial_postcheck'], device['recovery_check']
assert failed['failed'] and failed['committed_before_check']
assert failed['step'] == 'expected separate root-transfer checkpoint after fresh cycle'
assert recovery['command'] == 'read-only' and not recovery['redeployed']
valid(failed['driver_sha256'], failed['log_sha256'], recovery['driver_sha256'], recovery['log_sha256'])
assert 'cycle-proof.json' in device['receipts']
for label, count in [('preview', 7), ('register', 15), ('postflight', 6)]:
    lease = device['leases'][label]
    expected = ('COMMAND_FAILED', 1) if label == 'register' else ('COMPLETED', 0)
    assert (lease['status'], lease['child_returncode']) == expected
    assert lease['compute_backend'] == 'nvml' and lease['conflicts'] == 0 and lease['samples'] == count
    assert lease['samples'] > 0 and lease['session_closed'] and lease['lock_free']
    valid(*lease['original'].values())

baseline = read(here.parent / 'native-admission-20261228/baseline.json')['packages']
for index, role in enumerate(('primary', 'fallback')):
    b = pair['roles'][index]
    case = read(prior / 'host.json')['business'][role]
    assert b['role'] == role and b['manifest'] == pub[role] == case['manifest_sha256']
    assert b['engine'] == case['engine'] and b['source'] == read(prior / 'review.json')['sources'][role]['source']
    assert reg['dispatcher'] == case['dispatcher'] == read(trial / 'host.json')['device']['dispatcher']
    assert case['answer'] and case['stored_matches'] and case['foreign_status'] == 404
    assert case['final_event'] == 'response.completed' and case['events'] == 51
    assert case['sdk'] == ('2.8.1', '2.33.0')[index]
    assert read(trial / 'recovery.json')['faults'][index]['payload_sha256'] == pub[role]
    assert read(trial / 'media.json')['business'][index]['manifest_sha256'] == pub[role]
    valid(b['acceptance'], b['release'])
    expected = baseline[('main', 'reserve')[index]]
    assert expected['engine'] == b['engine']
    assert device['clients'][role] == dict(
        protocol=expected['protocol'], engine=b['engine'], ingress=expected['ingress'],
        service_version=29, engine_version=12, files=20, bundled_clients=False)
first = read(here / 'initial.json')
assert issued['initial_record_sha256'] == digest(here / 'initial.json')
assert first['run'] == ci['phase']['run'] and first['commit'] == pair['controller_source']
assert first['attempt'] == 1 and first['conclusion'] == 'failure' and first['cause'] == 'undetermined'
assert first['ctest'] == dict(total=65, passed=64)
assert first['group'] == dict(total=4655, passed=4654, skipped=0)
assert first['error'] == 'object_timeout: Object deadline already expired'
assert first['test'] == 'responses_mcp_resource_capacity_cannot_erase_tool_or_frozen_sibling'
assert first['position'] == 'tests/server_responses_mcp_state_test.cpp:1027'
assert first['check'] in (root / first['position'].split(':')[0]).read_text().splitlines()[1026]
local = first['local']
assert local['head'] == pair['observations'] and local['machine'] == 'aarch64'
assert local['deadline_ms'] == 8000 and local['io_timeout_ms'] == 2000 and local['model_starts'] == 0
assert len(local['tests']) == 4
assert {row['name'] for row in local['tests']} == {
    first['test'], 'responses_mcp_resource_concurrent_permission_has_one_winner',
    'responses_mcp_resource_reserves_space_to_close_pending_siblings',
    'responses_mcp_resource_count_bound_keeps_existing_preparations'}
valid(first['first_log_sha256'], local['binary'], local['test_sources'])
for row in local['tests']:
    assert row['passed'] and row['elapsed_ms'] > 0
    valid(row['stdout'], row['stderr'])
assert ci['phase']['attempt'] == 2
assert ci['phase'] == issued['source_phase'] and ci['phase']['checked']
assert ci['phase']['commit'] == pair['controller_source']
assert ci['phase']['run'] == 'https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/' + str(pair['stage_run'])
assert ci['runtime_unchanged'] and ci['event'] == 'workflow_dispatch'
assert ci['workflow'] == 'Phase host contracts' and ci['job'] == 'phase-host-contracts'
steps = {s['number']:s for s in ci['steps']}
assert set(range(1, 44)) <= steps.keys()
for i in range(1, 44):
    assert steps[i]['conclusion'] == 'success' or (
        steps[i]['name'] == 'Diagnose document worker failure' and steps[i]['conclusion'] == 'skipped')
assert steps[10]['name'] == 'Build with warnings as errors'
assert steps[11]['name'] == 'Run all public host contracts'
ledger = read(here.parents[1] / 'serve-master-goals-v2.json')
queue = ledger['execution_queue']
history = queue['integrated_group_history']
group, = [item for item in history if item['revision'] == pub['publication_revision']]
assert group['revision_before'] == previous['publication']['publication_revision']
assert group['previous_receipt'] == issued['predecessor']
assert group['receipt'] == group['last_issued'] == 'evidence/' + here.name + '/issued.json'
assert group['delivery'] == 'evidence/' + here.name + '/host.json'
qualification = group['qualification']
assert qualification['phase'] == issued['source_phase']
assert qualification['manager'] == read(prior / 'binding.json')['base']
assert qualification['runtime_by_role'] == {role['role']: role['source'] for role in pair['roles']}
assert qualification['manifests'] == {key: pub[key] for key in ('primary', 'fallback')}
assert qualification['approval_sha256'] == pair['proposal']
assert qualification['pair_sha256'] == pair['pair']
if queue['registered_baseline'] == group['revision']:
    assert queue['last_issued_group'] == history[-1] == group
    assert queue['current_group']['last_issued'] == queue['registration'] == group['receipt']
    tasks = {row['id']: row for row in ledger['tasks']}
    for task, field in [('R07', 'current_cold_preflight'), ('Q03', 'current_day_handoff'),
                        ('Q03', 'current_native_day_handoff')]:
        assert tasks[task][field]['revision'] == group['revision']
        current = tasks[task][field]
        if field == 'current_native_day_handoff' and 'package' in current:
            assert current['package']['manifest_sha256'] == pub['primary']
            assert current['plan_sha256'] == tasks[task]['current_day_handoff']['plan_sha256']
        else:
            assert current['receipt'] == group['receipt']
        retained = tasks[task]['retained_rev796_' + field.removeprefix('current_')]
        assert retained['revision'] == group['revision_before']
        if field == 'current_native_day_handoff':
            assert retained['package']['manifest_sha256'] == previous['publication']['primary']
        else:
            assert retained['receipt'] == group['previous_receipt']
        assert retained['plan_sha256'] == previous['cold' if task == 'R07' else 'day']['plan_sha256']
assert issued['client_channels_sha256'] == digest(here / 'clients.json')
clients = read(here / 'clients.json')
assert clients['commit'] == pair['observations']
standalone = [
    ('native-idna-20261224', 'q4t-chat-responses-handoff.tar.gz', 8),
    ('serve-response-local-target-package-20261223', 'q4t-responses-tool-followup.tar.gz', 10),
    ('serve-response-local-target-title-20261223', 'q4t-responses-project-title.tar.gz', 16)]
for row, (folder, name, count) in zip(clients['archives'], standalone, strict=True):
    receipt = read(here.parent / folder / 'readback.json')
    assert row['readback'] == folder + '/readback.json'
    assert row['archive'] == name and row['files'] == len(receipt['files']) == count
    assert row['sha256'] == receipt['final_archive_sha256'] and row['application_files_verified']
    assert row['original_source'] == receipt['source_commit']
    assert row['verified_source'] == (clients['commit'] if count == 8 else row['original_source'])

# Exercise the client's real bounded, offline reader with both receipt layouts.
sys.path.insert(0, str(root))
from tools.examples import response_project_receipt as lookup

for source, version in [(here.parent / 'serve-tool-registration-20261224', 796), (here, 798)]:
    path = source / 'issued.json'
    name = path.relative_to(root).as_posix()
    result = lookup._read_revision(dict(record=name, sha256=digest(path)))
    assert result == dict(publication_revision=version, citation=f'[{name}:L4-L6]', sha256=digest(path))
try:
    lookup._read_revision(dict(record=name, sha256=digest(here / 'host.json')))
except lookup.ReleaseLookupError as exc:
    assert exc.code == 'lookup_invalid'
else:
    raise AssertionError('release lookup accepted an unrelated receipt hash')
print('PASS rev798 device handoff, distinct approved payloads, retained rev796 and STOPPED')
