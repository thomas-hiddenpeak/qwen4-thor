"""Manual Thor L2. Never send archive/restore commands to the reference host."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

if not __debug__:
    raise SystemExit('Assertions required')
sys.path.insert(0, str(Path(__file__).resolve().parent))
from repair_contract import change, pins, read, setup, sha, store, uid
from tools.serve_recovery import access_store, ledger, version_store


def inventory(state, default):
    def identity(p):
        s = p.lstat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mode, s.st_mtime_ns, s.st_ctime_ns,
                os.readlink(p) if p.is_symlink() else sha(p) if p.is_file() else '')
    paths = [default/k for k in ('service', 'q4t', 'q4t.release.json', 'service.release.json')]
    for base in [state, default/'.q4t-publication']:
        paths += [base, *base.rglob('*')]
    return {p:identity(p) for p in paths}


def arguments(state, default):
    desc = read(state/'service.json')
    package = Path(desc['package'])
    current = read(state/'service-publication/policy.json')['state']['policy']
    head = read(state/'version-selection/policy.json')['state']['policy']
    model = read(package/'engine/manifest.json')['model_dir']
    return ['--state', state, '--service-id', desc['service_id'], '--package', package,
            '--manifest-sha256', desc['manifest_sha256'], '--model-dir', model,
            '--root', default, '--expected-revision', str(current['revision']),
            '--version-cycle-id', head['registry']['cycle_id']]


def report(data):
    assert not data['archived'] and not data['restored']
    assert data['desired'] == 'STOPPED' and not data['automatic_start'] and not data['model_actions']
    return {**{k:data[k] for k in ('revision', 'version_revision', 'intents',
                                   'generations', 'registrations', 'desired')},
            'pools':sorted(entry['pool'] for entry in data['entries'])}


def live(exe):
    default = Path.cwd()/'build'
    state = default/'service-native-state'
    before = inventory(state, default)
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    args = arguments(state, default)
    proc = subprocess.run([exe, 'service', 'managed-deployment-plan', *args],
                          env={'PATH':'/nonexistent', 'Q4T_MANAGED_LEASE_FD':str(fd)},
                          pass_fds=(fd,), capture_output=True, timeout=90)
    assert before == inventory(state, default)
    assert proc.returncode == 0 and not proc.stderr, (proc.returncode,proc.stderr[:150])
    assert b'/home/' not in proc.stdout and b'api_key' not in proc.stdout
    return dict(report(json.loads(proc.stdout)), unchanged=len(before), model_starts=0)


def fill(f):
    # Retain the real v28 lineage in a private legacy fixture. Only the store
    # binding changes. Production never copies, signs or edits old receipts.
    source = Path.cwd()/'build/service-native-state'
    head = read(source/'version-selection/policy.json')
    policy = head['state']['policy']
    assert policy['registry']['root_manifest_sha256'] == f.packages[0][1]
    initial = version_store.version_policy.initial(policy['registry'], policy['boot_id'])
    access_store.bootstrap_bound(f.binding, initial, version_store.Store)
    private = read(f.head)
    for name in ('service_id', 'state_identity'):
        head[name] = private[name]
    f.head.write_bytes(ledger.canonical(head))
    for pool in ('version-registrations', 'version-registrations-reserve'):
        (f.state/pool).mkdir()
        for path in (source/pool).glob('*.json'):
            row = dict(read(path), binding=f.binding)
            (f.state/pool/path.name).write_bytes(ledger.canonical(row))
    with version_store.open_bound(f.binding) as writer:
        assert writer.head == head
    # Inert, unreferenced slots exercise the limits without 31 executable
    # copies. These are never eligible for selection or used as proof.
    directory = f.state/'service-publication-intents'
    first = read(next(directory.iterdir()))
    for _ in range(127):
        name = uid()
        (directory/(name+'.json')).write_bytes(ledger.canonical(dict(first, request_id=name)))
    slots = f.default/'.q4t-publication/generations'
    original = read(slots/f.generation/'generation.json')
    for n in range(31):
        files = {key:f'inert-{n}-{key}'.encode() for key in original['files']}
        value = dict(original, manifest_sha256=ledger.digest(n),
                     files={key:hashlib.sha256(data).hexdigest() for key,data in files.items()})
        slot = slots/ledger.digest(value)
        slot.mkdir()
        for key, data in files.items():
            (slot/key).write_bytes(data)
        for key in ('intent.json', 'generation.json'):
            (slot/key).write_bytes(ledger.canonical(value))
        (slot/'service').symlink_to(value['package'])
    return policy


def capacity(exe, work, path):
    f, approved = setup(exe, work, path, initial=0)
    old = fill(f)
    prev = old['registry']['cycle_id']
    args = arguments(f.state, f.default)
    plan = ['managed-deployment-plan', *args]
    before = inventory(f.state, f.default)
    data = f.call(plan)
    assert before == inventory(f.state, f.default)
    full = report(data)
    assert (full['intents'], full['generations'], full['registrations']) == (128, 32, 18)
    assert len(data['entries']) == 3
    print('PASS stopped plan', full, flush=True)
    protected = f.protected()
    chosen = {}
    for entry in data['entries']:
        pool, name = entry['pool'], entry['name']
        assert name not in (prev+'.json', f.generation)
        base = f.default/'.q4t-publication' if pool == 'generations' else f.state
        chosen[pool] = base/pool/name
    digest = data['plan_sha256']
    move = ['managed-archive', *args, '--plan-sha256', digest]
    undo = ['managed-restore', *move[1:]]
    f.call(change(move,'--plan-sha256','b'*64),1)
    f.call(change(move,'--expected-revision','4'),1)
    f.call(undo,1)
    # EXDEV on the last move must be caught before retiring the first.
    for cmd in (plan, move):
        f.call(cmd,1,cut=('distinct-mount','before',1))
        assert before == inventory(f.state, f.default)
    with (f.state/'guardian.lock').open('rb') as busy:
        fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
        f.call(move,1)
    assert before == inventory(f.state, f.default)
    # A valid pending RUNNING transition belongs to another operator.
    core = read(f.state/'ledger.json')
    request = dict(id=uid(), expected_revision=core['state']['revision'],
                   operation='desired', args=dict(state='RUNNING'))
    state, _ = ledger.transition(core['state'],request,store.stamp())
    pending = f.state/'ledger.pending'
    pending.write_bytes(ledger.canonical(dict(core, state=state, sha256=ledger.digest(state),
                                             previous_sha256=core['sha256'])))
    snapshot = inventory(f.state, f.default)
    f.call(plan,1)
    assert snapshot == inventory(f.state, f.default)
    pending.unlink()
    ref = f.state/'supplemental.json'
    ref.write_bytes(ledger.canonical(dict(files=[str(chosen['generations']/'q4t')])))
    f.call(plan,1)
    f.call(move,1)
    assert all(p.exists() for p in chosen.values())
    ref.unlink()
    f.call(move,75,cut=('intent','after',1))
    assert not chosen['service-publication-intents'].exists()
    f.call(undo,1)
    f.call(plan,1)
    for _ in range(2):
        assert f.call(move)['archived']
    assert not any(p.exists() for p in chosen.values())
    smaller = report(f.call(plan))
    assert (smaller['intents'], smaller['generations'], smaller['registrations']) == (127,31,17)
    assert smaller['pools'] == []
    print('PASS archive and resume', smaller, flush=True)
    f.call(undo,75,cut=(chosen['service-publication-intents'].name,'after',1))
    f.call(move,1)
    for _ in range(2):
        assert f.call(undo)['restored']
    assert f.call(plan) == data
    after = inventory(f.state, f.default)
    # Renames change ctime on moved entries. Bytes, inode, ownership,
    # default links and the recovery and client journals must survive.
    for file in before:
        if file.is_dir() and not file.is_symlink():
            assert before[file][:2] == after[file][:2]
        else:
            assert before[file][:5]+before[file][6:] == after[file][:5]+after[file][6:]
    assert f.call(move)['archived']
    deploy = ['managed-deploy', *f.args(1, 0, 2)[1:], '--version-cycle-id', prev,
              '--expected-version-revision', str(old['revision']), *pins(f,approved,1)]
    result = f.call(deploy)
    assert result['registered'] and result['revision']==4 and f.call(deploy)['replayed']
    assert result['desired']=='STOPPED' and not result['model_actions']
    assert f.protected() == protected
    f.call(undo,1)
    with version_store.open_bound(f.binding) as writer:
        current = writer.head['state']['policy']
        assert current['revision']==old['revision']+1
        assert current['registry']['cycle_id']==result['cycle_id']
    assert f.call(['verify-versions',*f.identity(1),'--model-dir',f.model])['registrations']==18
    assert (f.default/'service').resolve()==f.packages[1][0]
    return dict(before=full, archived=smaller, restored=True, cuts=2, stale_refused=True,
                mount_refused_before_writes=True, reversed_retry_refused=True, busy_refused=True, pending_unchanged=True, active_reference_refused=True,
                publication=4, version_revision=current['revision'], protected=True, model_starts=0)


if __name__ == '__main__':
    os.umask(0o077)
    exe, work = map(Path, sys.argv[1:3])
    assert work.resolve().is_relative_to(Path.cwd()/'.q4t-work')
    if sys.argv[3]=='live':
        work.mkdir(mode=0o700)
        result = live(exe)
    else:
        assert sys.argv[3]=='capacity'
        result = capacity(exe, work, sys.argv[4])
    (work/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print('PASS', result)
