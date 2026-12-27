"""Stopped v28 recovery before a repair. No role authorization or model load."""
import json
import os
from pathlib import Path
import sys
from unittest import mock
import uuid

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deployment_capacity import arguments, inventory
from repair_contract import change, pins, read, seed_faults, setup, uid
from tools.serve_recovery import ledger, profile_migration, version_registration


def stage(head, candidate, request):
    # Recompute the entire valid successor, even for the foreign request.
    # A negative test must not fail just because an outer digest is stale.
    prior = read(head)
    revision = candidate['revision']
    receipt = dict(id=request, revision=revision, policy_sha256=ledger.digest(candidate),
                   request_sha256=ledger.digest(dict(expected_revision=revision-1,
                                                     policy=candidate)))
    state = dict(policy=candidate, receipts=[*prior['state']['receipts'][-127:], receipt])
    raw = ledger.canonical(dict(prior, state=state, previous_sha256=prior['sha256'],
                                sha256=ledger.digest(state)))
    head.with_name('policy.pending').write_bytes(raw)
    return raw


def replay(exe, work, pair):
    f, approved = setup(exe, work, pair)
    old, new = uid(), uid()
    register = ['managed-register', *f.identity(1), '--model-dir', f.model,
                '--request-id', old, '--root', f.default, '--expected-revision', '2',
                *pins(f, approved, 1)]
    assert f.call(register)['cycle_id'] == old
    protected = f.protected()
    command = ['managed-replay-version', *arguments(f.state, f.default)]
    with mock.patch.object(f, 'commit') as writer:
        switched = seed_faults(f, False)
        writer.assert_called_once_with(switched)
    request = switched['switch']['request_id']

    def deny(args):
        snapshot = inventory(f.state, f.default)
        f.call(args, 1)
        assert inventory(f.state, f.default) == snapshot

    def check(version, capacity):
        status = f.call(command)
        assert status['version_replayed'] == version and status['profile_replayed'] == capacity
        assert status['version_revision'] == 1 and status['desired'] == 'STOPPED'
        assert status['cycle_id'] == old and not status['model_actions'] and not status['automatic_start']
        assert f.protected() == protected

    stage(f.head, switched, uid())
    deny(command)
    expected = stage(f.head, switched, request)
    deny(change(command, '--version-cycle-id', uid()))
    check(True, False)
    assert f.head.read_bytes() == expected
    check(False, False)
    print('PASS staged debit', flush=True)
    profile = f.state/'profile-selection/policy.json'
    original = read(profile)['state']['policy']
    qualified = version_registration.qualification_for_state(
        f.state, read(f.state/'service.json'), switched)
    clock = original['clock']
    candidate = profile_migration.candidate(
        original, qualified.permit, ledger.Stamp(clock['boot_id'],clock['monotonic_ns']))
    migration = str(uuid.uuid5(uuid.UUID(request), 'version-profile-migration'))
    stage(profile, candidate, uid())
    deny(command)
    expected = stage(profile, candidate, migration)
    deny(['managed-deployment-plan', *command[1:]])
    deny(change(command, '--expected-revision', '4'))
    f.call(command, 75, cut=('policy.json','before',1))
    assert profile.with_name('policy.pending').read_bytes() == expected
    assert read(profile)['state']['policy'] == original
    check(False, True)
    check(False, False)
    assert profile.read_bytes() == expected and not profile.with_name('policy.pending').exists()
    assert read(f.head)['state']['policy'] == switched
    print('PASS staged automatic profile', flush=True)
    deploy = ['managed-deploy', *f.args(0, 1, 2)[1:], '--version-cycle-id', old,
              '--expected-version-revision', '1', *pins(f,approved,0)]
    deploy = change(deploy, '--request-id', new)
    assert f.call(deploy)['version_revision'] == 2 and f.call(deploy)['replayed']
    assert profile.read_bytes() == expected and f.protected() == protected
    assert read(f.state/'version-registrations'/(new+'.json'))['previous'] == switched
    assert f.call(['verify-versions', *f.identity(0), '--model-dir', f.model])['cycle_id'] == new
    return dict(model_starts=0, staged_debit=True, automatic_profile=True, interrupted=True,
                refusals=5, exact_heads=True, prior_switch_preserved=True,
                repair_revision=2, protected=True)


if __name__ == '__main__':
    os.umask(0o077)
    result = replay(*sys.argv[1:4])
    (Path(sys.argv[2])/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS',result)
