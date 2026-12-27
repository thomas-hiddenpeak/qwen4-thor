"""Thor v28 repair registration. Use gpu_exclusive with an inherited lease."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys

if not __debug__:
    raise SystemExit('Assertions required')
sys.path.insert(0, str(Path(__file__).resolve().parent))
from version_loop import business, read, sha, store, uid, seed_faults
from version_contract import Registered, policy


def change(args, key, value):
    out = args.copy()
    out[out.index(key)+1] = value
    return out


def setup(exe, work, path, initial=1):
    os.umask(0o077)
    assert os.geteuid() and Path(work).resolve().is_relative_to(Path.cwd()/'.q4t-work')
    approved = read(Path(path))
    packages = [(Path(r['root']['package']), r['root']['manifest_sha256']) for r in approved]
    f = Registered(Path(exe).resolve(), Path(work), packages)
    f.call(f.args(initial))
    f.generation = f.call(f.args(initial, initial))['generation_sha256']
    f.head = f.state/'version-selection/policy.json'
    f.passed, f.denied = [], []
    f.rotate()
    return f, approved


def pins(f, approved, target):
    path, digest = f.packages[1-target]
    release = approved[target]['fallback_acceptance']['release']
    return ['--fallback-package', path, '--fallback-manifest-sha256', digest,
            '--fallback-release', release['path'], '--fallback-release-sha256', release['sha256']]


def exercise(f, approved, mode):
    b, a = uid(), uid()
    protected = f.protected()
    result = dict(model_starts=0, cuts=[], refusals=[], publications=[])
    directory = f.state/'version-registrations'

    def reject(label, args):
        before = f.protected()
        f.call(args, 1)
        assert before == f.protected()
        result['refusals'].append(label)
        print('PASS refused', label, flush=True)

    def cut(args, name, edge='before'):
        f.call(args, 75, cut=(name, edge, 1))
        assert f.protected() == protected
        result['cuts'].append([name.replace(a, 'A').replace(b, 'B'), edge])
        print('PASS cut', result['cuts'][-1], flush=True)

    def issued(index, cycle, prior):
        row = read(directory/(cycle+'.json'))
        original = deepcopy(approved[index])
        original['registry']['cycle_id'] = cycle
        original['bootstrap_boot_id'] = store.stamp().boot_id
        assert row['registration'] == original and row['previous'] == prior
        assert row['candidate'] == read(f.head)['state']['policy']
        assert row['binding'] == f.binding
        assert f.protected() == protected
        assert (f.default/'service').resolve() == f.packages[index][0]
        print('PASS v28 registration', index, flush=True)
        return row['candidate']

    register = ['managed-register', *f.identity(1), '--model-dir', f.model,
                '--request-id', b, '--root', f.default, '--expected-revision', '2',
                *pins(f, approved, 1)]
    if mode == 'contract':
        reject('wrong receipt', change(register, '--fallback-release-sha256', 'a'*64))
        reject('wrong publication', change(register, '--expected-revision', '4'))
        assert not directory.exists()
        cut(register, 'version-selection.json')
        reject('another bootstrap', change(register, '--request-id', uid()))
        cut(register, 'native-version-bootstrap.json')
        reject('incomplete bootstrap', ['verify-versions', *f.identity(1), '--model-dir', f.model])
        reject('replace prepared issuer', change(register, '--request-id', uid()))
    original = f.call(register)
    assert original['registered'] and original['revision'] == 0 and original['cycle_id'] == b
    assert f.call(register)['replayed']
    previous = issued(1, b, None)
    if mode == 'contract':
        # A failed gateway before the replacement capacity is installed.
        # The live profile is still that of the primary, with no completion.
        before = seed_faults(f, False)
        proof = dict(desired='RUNNING', boot_id=before['boot_id'],
                     payload_sha256=before['registry']['payloads']['fallback']['manifest_sha256'],
                     generations=dict(model=1, controller=1, gateway=2),
                     termination_requested=False, **{k: True for k in policy.GUARDS})
        event = dict(role='gateway', generation=2, boot_id=proof['boot_id'],
                     payload_sha256=proof['payload_sha256'], kind='native_process_signal',
                     fingerprint='b'*64, signal=11)
        previous = policy.observe(before, event, proof, uid())
        f.commit(previous)
        assert f.call(register)['replayed']
        assert read(f.head)['state']['policy'] == previous
    deploy = ['managed-deploy', *f.args(0, 1, 2)[1:], '--version-cycle-id', b,
              '--expected-version-revision', str(previous['revision']), *pins(f, approved, 0)]
    deploy = change(deploy, '--request-id', a)
    if mode == 'contract':
        count = len(list((f.default/'.q4t-publication/generations').iterdir()))
        reject('wrong cycle', change(deploy, '--version-cycle-id', uid()))
        reject('stale revision', change(deploy, '--expected-version-revision', '0'))
        reject('bad repair receipt', change(deploy, '--fallback-release-sha256', 'b'*64))
        assert count == len(list((f.default/'.q4t-publication/generations').iterdir()))
        cut(deploy, 'native-deployment.pending', 'after')
        alternate = f.work/'alternative.json'
        alternate.write_bytes(Path(deploy[deploy.index('--fallback-release')+1]).read_bytes())
        reject('substituted receipt path', change(deploy, '--fallback-release', alternate))
        reject('deployment pending', ['verify-versions', *f.identity(1), '--model-dir', f.model])
        cut(deploy, 'policy.json')
        reject('different transaction', change(deploy, '--request-id', uid()))
        cut(deploy, a+'.json', 'after')
        reject('changed retry', change(deploy, '--expected-version-revision', '1'))
        cut(deploy, 'service.json', 'after')
    published = f.call(deploy)
    assert published['registered'] and published['cycle_id'] == a
    assert published['version_revision'] == previous['revision']+1
    assert not (f.state/'native-deployment.pending').exists()
    assert published['revision'] == 4 and published['desired'] == 'STOPPED'
    assert not published['automatic_start'] and not published['model_actions']
    assert f.call(deploy)['replayed']
    current = issued(0, a, previous)
    assert current['revision'] == previous['revision']+1
    assert current['switch'] is None and current['terminal_fault'] is None
    result['publications'].append(4)
    f.cycle = a
    f.registrations = 2
    f.intent = directory/(a+'.json')
    f.inspect = ['verify-versions', *f.identity(0), '--model-dir', f.model]
    assert f.compare('fresh cycle') == current
    if mode == 'business':
        result.update(business(f))
        protected = f.protected()
        current = read(f.head)['state']['policy']
    back = [*f.args(1, 0, 4, f.generation), '--version-cycle-id', a,
            '--target-version-cycle-id', b]
    assert f.call(back)['revision'] == 6 and f.call(back)['replayed']
    assert read(f.head)['state']['policy'] == dict(previous, revision=current['revision']+1)
    result['publications'].append(6)
    reject('reissue retained root', change(change(change(deploy, '--request-id', uid()),
        '--expected-revision', '6'), '--expected-version-revision', str(current['revision']+1)))
    forward = [*f.args(0, 1, 6), '--version-cycle-id', b, '--target-version-cycle-id', a]
    assert f.call(forward)['revision'] == 8 and f.call(forward)['replayed']
    assert f.compare('retained cycle') == dict(current, revision=current['revision']+2)
    assert protected == f.protected()
    result['publications'].append(8)
    result.update(legacy_inputs_match=True, history_preserved=True, protected_unchanged=True)
    return result


if __name__ == '__main__':
    f, approved = setup(*sys.argv[1:4])
    assert sys.argv[4] in ('contract', 'business')
    result = exercise(f, approved, sys.argv[4])
    (f.work/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PASS', sys.argv[4])
