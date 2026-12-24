"""Cross the original registration writers with the C++ managed owner.

Use private temporary files and CPU test roots. No installed state, model,
GPU lease or real publication writer invocation against the host.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from custody_contract import (COUNTS, SERVICE, drain, finish, fixture, ledger,
                              pending, preserved, read_core, read_outer, retire)
from selection_contract import uid
from tools.serve_recovery import access_store, deployment, deployment_policy as dp
from tools.serve_recovery import publication, publication_policy as pp, publication_files as files
from tools.serve_recovery import publication_journal as journal


def put(path, data, mode=0o600):
    path.touch(mode=0o600)
    encoded = data if type(data) is bytes else ledger.canonical(data)
    path.write_bytes(encoded)
    path.chmod(mode)
    return hashlib.sha256(encoded).hexdigest()


def journals(binding, cls, initial, target, request):
    access_store.initialize_bound(binding, initial, cls)
    with access_store.open_bound(binding, cls) as db:
        policy = cls.contract
        step = policy.prepare(initial, target, request, [] if policy is dp else False)
        db.transact(journal.transaction_id(request, 'prepare'), 0, step)
        db.transact(journal.transaction_id(request, 'finish'), 1, policy.finish(step))


def setup(root, binding, fault=None):
    def change(name, original, altered):
        return altered if fault == name else original

    (root/'publication.lock').touch(mode=0o600)
    package, default = root/'package', root/'build'
    engine = package/'engine'
    package.mkdir(mode=0o700)
    engine.mkdir(mode=0o700)
    default.mkdir(mode=0o755)
    binary = b'not executable code\n'
    engine_sha = put(engine/'q4t', binary, 0o500)
    release_sha = put(engine/'q4t.release.json', dict(release=True))
    data = {'q4t':engine_sha, 'q4t.release.json':release_sha}
    base_sha = put(engine/'manifest.json', dict(version=11, files=data, hosted_shell={}))
    digest = put(package/'manifest.json', dict(version=28, engine_manifest_sha256=base_sha,
                 repository=change('repository', str(root), str(package))))
    request = uid(5)
    previous = dict(version=1, service_id=SERVICE, package=str(package), manifest_sha256='5'*64)
    desc = dict(previous, version=2, manifest_sha256=digest,
                deployment_revision=1, deployment_id=request)
    deployment.write_descriptor(root, desc)
    journals(binding, deployment.Store, dp.initial(previous), desc, request)
    verdict = 'ACCEPT_REGRESSION'
    decision = dict(status=change('status', 'PASS_REGRESSION', 'FAILED'),
                    acceptance=change('acceptance', verdict, 'ACCEPT_OTHER'),
                    engine_binary_sha256=engine_sha,
                    manifest_sha256=change('manifest', digest, '1'*64))
    record = dict(recovery_accepted=change('permission', True, 1),
                  package=str(package), manifest_sha256=digest, acceptance=verdict,
                  acceptance_sha256=ledger.digest(decision), state=str(root),
                  engine_binary_sha256=engine_sha,
                  engine_release_sha256=change('release', release_sha, '3'*64),
                  service_id=change('service', SERVICE, uid(32)))
    generation = dict(version=1, format='q4t-default-generation-v1', root=str(default),
                      service_id=SERVICE, package=str(package), manifest_sha256=digest,
                      files={**data, 'service.release.json':ledger.digest(record),
                             'service.acceptance.json':ledger.digest(decision)})
    selected = files.record(generation)
    prior = dict(selected, generation_sha256='8'*64, manifest_sha256='5'*64)
    journals(binding, publication.Store, pp.initial(default, prior), selected,
             change('request', request, uid(56)))
    private = default/files.DIRECTORY
    private.mkdir(mode=0o700)
    owner = default.stat()
    put(private/'owner.json', dict(version=1, root=str(default), service_id=SERVICE,
        state=binding, root_identity=[owner.st_dev, change('owner', owner.st_ino, 1)]))
    target = files.generation(default, selected)
    target.parent.mkdir(mode=0o700)
    target.mkdir(mode=0o700)
    for name in ('generation.json', 'intent.json'):
        put(target/name, generation)
    put(target/'q4t', binary, 0o500)
    put(target/'q4t.release.json', dict(release=True))
    put(target/'service.acceptance.json', decision)
    put(target/'service.release.json', record)
    (target/'service').symlink_to(package)
    (target/'hosted-shell').symlink_to('service/engine/hosted-shell')
    (private/'current').symlink_to(target.relative_to(private))
    for name in files.ALIASES:
        (default/name).symlink_to(files.DIRECTORY+'/current/'+name)
    expected = dict(format='q4t-selected-deployment-v1', phase='stable',
                    deployment_revision=1, deployment_journal_revision=2,
                    publication_revision=2, engine_sha256=engine_sha,
                    generation_sha256=selected['generation_sha256'],
                    model_actions=False, launch_authorized=False)
    return desc, target, expected


@contextmanager
def replaced(path, data=None, link=None):
    # Preserve the original inode. Keep the temporary name outside the
    # generation directory so its exact-inventory test stays independent.
    parent = next(p for p in path.parents if p.name == 'fixture')
    old = parent/'saved'
    path.rename(old)
    try:
        if link is not None:
            path.symlink_to(link)
        elif data is not None:
            put(path, data, old.lstat().st_mode & 0o777)
        yield
    finally:
        path.unlink(missing_ok=True)
        old.rename(path)


def installed():
    with fixture() as (c, root, binding):
        desc, target, expected = setup(root, binding)
        digest = desc['manifest_sha256']
        c.same(expected, 'deployment', manifest=digest)
        try:
            root.parent.chmod(0o100)
            assert not os.access(root.parent, os.R_OK)
            assert deployment.read_descriptor(root) == desc
            c.same(expected, 'deployment', manifest=digest)
        finally:
            root.parent.chmod(0o700)
        c.reject('deployment', manifest='0'*64)
        for item in ('publication.lock', 'deployment.lock',
                     'service-publication/writer.lock', 'service-deployment/writer.lock'):
            with (root/item).open('rb') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                c.reject('deployment', manifest=digest)
        for item in ('service.switch', 'service-publication.json.pending',
                     'service-deployment.json.pending', 'service-publication/policy.pending',
                     'service-deployment/policy.pending'):
            path = root/item
            put(path, b'{')
            c.reject('deployment', manifest=digest)
            assert path.read_bytes() == b'{'
            path.unlink()
        for name in ('service-publication.json', 'service-deployment.json',
                     'service-publication/writer.lock', 'service-deployment/writer.lock'):
            with replaced(root/name):
                c.reject('deployment', manifest=digest)
        for item in ('q4t', 'service.release.json', 'q4t.release.json',
                     'service.acceptance.json', 'intent.json', 'generation.json'):
            path = target/item
            with replaced(path, path.read_bytes()+b'!'):
                c.reject('deployment', manifest=digest)
        for item in ('service', 'hosted-shell'):
            with replaced(target/item, link='unapproved'):
                c.reject('deployment', manifest=digest)
        for name in [*files.ALIASES, files.DIRECTORY+'/current']:
            path = root/'build'/name
            with replaced(path, link='unapproved'):
                c.reject('deployment', manifest=digest)
        (target/'extra').touch()
        c.reject('deployment', manifest=digest)
        (target/'extra').unlink()
        for item in ('service-publication', 'service-deployment'):
            path = root/item/'policy.json'
            for field in ('history', 'phase', 'last_hash', 'request_hash'):
                envelope = json.loads(path.read_bytes())
                state = envelope['state']
                policy = state['policy']
                if field == 'history':
                    row = policy['history'][0]
                    if item == 'service-deployment':
                        row['service_id'] = uid(239)
                    else:
                        row['selected']['package'] = str(root)
                if field == 'phase':
                    policy['phase'] = 'prepared'
                last = state['receipts'][-1]
                last['policy_sha256'] = ledger.digest(policy)
                last['request_sha256'] = ledger.digest(dict(expected_revision=1, policy=policy))
                if field == 'last_hash':
                    last['policy_sha256'] = '4'*64
                if field == 'request_hash':
                    last['request_sha256'] = '1'*64
                envelope['sha256'] = ledger.digest(state)
                with replaced(path, envelope):
                    c.reject('deployment', manifest=digest)
        c.same(expected, 'deployment', manifest=digest)
    print('PASS locks, pending writes, missing markers, aliases, file hashes, inventory and history')


def retained():
    with fixture() as (c, root, binding):
        desc, target, expected = setup(root, binding)
        digest = desc['manifest_sha256']
        for path in (root/'service.json', root/'service-deployment/policy.json',
                     root/'service-publication/policy.json', target/'service.release.json',
                     target/'intent.json', target/'q4t', root/'package/manifest.json'):
            c.same(True, 'deployment', manifest=digest, hold=True)
            with replaced(path, data=path.read_bytes()):
                c.reject('continue')
        c.same(True, 'deployment', manifest=digest, hold=True)
        alias = root/'build/q4t'
        with replaced(alias, link=os.readlink(alias)):
            c.reject('continue')
        c.same(expected, 'deployment', manifest=digest)
    print('PASS same-content replacement of an open registration or selected file refused')


def supervisor():
    for fault in ('service', 'manifest', 'status', 'acceptance', 'release',
                  'request', 'permission', 'owner', 'repository'):
        with fixture() as (c, root, binding):
            desc, target, expected = setup(root, binding, fault)
            c.reject('deployment', manifest=desc['manifest_sha256'])
            c.reject('start', registered=desc, revision=1, mode='normal')
            assert read_outer(binding)['total'] == 0
    with fixture() as (c, root, binding):
        desc, target, expected = setup(root, binding)
        active = c.call('start', registered=desc, revision=1, mode='normal')
        assert active['recorded'] and active['ready'] == {'root':active['pid']}
        COUNTS['starts'] += 1
        before = read_core(root, SERVICE)
        with replaced(root/'build/q4t', link='unapproved'):
            c.same(True,'ping')
            finish(c)
            drain(c)
            c.reject('retire')
            assert pending(root) and before == read_core(root, SERVICE)
        retire(c)
        preserved(root, binding, before)
    print('PASS bad decisions cannot charge, running child remains healthy, cleanup needs valid binding')


if __name__ == '__main__':
    installed()
    retained()
    supervisor()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))
