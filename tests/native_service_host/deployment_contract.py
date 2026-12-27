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


def journals(binding, cls, initial, target, request, earlier=False):
    access_store.initialize_bound(binding, initial, cls)
    with access_store.open_bound(binding, cls) as db:
        policy = cls.contract
        offset = 0
        if earlier:
            old = dict(initial['current'], version=2, deployment_revision=1,
                       deployment_id=uid(4))
            first = dp.prepare(initial, old, uid(4), [])
            db.transact(journal.transaction_id(uid(4), 'prepare'), 0, first)
            initial = dp.finish(first)
            db.transact(journal.transaction_id(uid(4), 'finish'), 1, initial)
            offset = 2
        step = policy.prepare(initial, target, request, [] if policy is dp else False)
        db.transact(journal.transaction_id(request, 'prepare'), offset, step)
        db.transact(journal.transaction_id(request, 'finish'), offset+1, policy.finish(step))


def native_images(package, data):
    # Inert CPU files only. No registration or launch approval.
    def inventory(path, value):
        return put(path, ledger.canonical(value)+b'\n')

    def pin(value):
        return hashlib.sha256(ledger.canonical(value)+b'\n').hexdigest()

    engine = package/'engine'
    (package/'bin').mkdir(mode=0o700)
    files = {}
    for name in ('q4t', 'q4t-guardian', 'q4t-ingress', 'q4t-cuda-probe',
                 'q4t-device-control', 'q4t-resource-control', 'q4t-resource-enter'):
        files['bin/'+name] = put(package/'bin'/name, b'\x7fELF'+name.encode(), 0o700)
    control = dict(format='q4t-managed-control-v1', entry='bin/q4t', tls=True, files=files)
    workers = {name: put(engine/name, b'\x7fELF'+name.encode(), 0o700)
               for name in ('q4t-live-sip', 'q4t-sip-media', 'q4t-live-webrtc')}
    live = dict(profile='q4t-live-workers-v1', engine_sha256=data['q4t'], files=workers)
    images = dict(format='q4t-managed-images-v1', control=control, live_workers=live,
                  controller_sha256=files['bin/q4t-guardian'], dispatcher_sha256=files['bin/q4t'],
                  engine_images_sha256=pin(live), control_manifest_sha256=pin(control))
    digest = inventory(package/'images.json', images)
    binaries = {**data, **workers}
    for name in ('acceptance.json', 'client-policy.json'):
        binaries[name] = put(engine/name, {})
    base = put(engine/'manifest.json', dict(version=12, live_workers=live, files=binaries))
    contents = {**files, 'images.json':digest}
    for name in ('gateway-policy.json', 'profile-primary.json', 'profile-light.json'):
        contents[name] = put(package/name, {})
    return dict(version=29, profile='q4t-service-recovery-v29', files=contents,
                engine_manifest_sha256=base, images_sha256=digest)


def setup(root, binding, fault=None, *, native=False):
    sid = binding['service_id']
    def change(name, original, altered):
        return altered if fault == name else original

    (root/'publication.lock').touch(mode=0o600)
    package, default = root/'package', root/'build'
    engine = package/'engine'
    package.mkdir(mode=0o700)
    engine.mkdir(mode=0o700)
    default.mkdir(mode=0o755)
    binary = b'not executable code\n'
    if native:
        binary = b'\x7fELF'+binary
    engine_sha = put(engine/'q4t', binary, 0o700 if native else 0o500)
    release_sha = put(engine/'q4t.release.json', dict(release=True))
    data = {'q4t':engine_sha, 'q4t.release.json':release_sha}
    if native:
        manifest = native_images(package, data)
    else:
        base_sha = put(engine/'manifest.json', dict(version=11, files=data, hosted_shell={}))
        manifest = dict(version=28, engine_manifest_sha256=base_sha)
    manifest['repository'] = change('repository', str(root), str(package))
    digest = put(package/'manifest.json', manifest)
    request = uid(5)
    previous = dict(version=1, service_id=sid, package=str(package), manifest_sha256='5'*64)
    desc = dict(previous, version=2, manifest_sha256=digest,
                deployment_revision=change('earlier', 1, 2), deployment_id=request)
    deployment.write_descriptor(root, desc)
    journals(binding, deployment.Store, dp.initial(previous), desc, request, fault == 'earlier')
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
                  service_id=change('service', sid, uid(32)))
    generation = dict(version=1, format='q4t-default-generation-v1', root=str(default),
                      service_id=sid, package=str(package), manifest_sha256=digest,
                      files={**data, 'service.release.json':ledger.digest(record),
                             'service.acceptance.json':ledger.digest(decision)})
    selected = files.record(generation)
    prior = dict(selected, generation_sha256='8'*64, manifest_sha256='5'*64)
    journals(binding, publication.Store, pp.initial(default, prior), selected,
             change('request', request, uid(56)))
    private = default/files.DIRECTORY
    private.mkdir(mode=0o700)
    owner = default.stat()
    put(private/'owner.json', dict(version=1, root=str(default), service_id=sid,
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
    if not native:
        (target/'hosted-shell').symlink_to('service/engine/hosted-shell')
    (private/'current').symlink_to(target.relative_to(private))
    for name in files.ALIASES:
        (default/name).symlink_to(files.DIRECTORY+'/current/'+name)
    expected = dict(format='q4t-selected-deployment-v1', phase='stable',
                    deployment_revision=desc['deployment_revision'],
                    deployment_journal_revision=change('earlier', 2, 4),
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


def retained_native():
    with fixture() as (c, root, binding):
        desc, target, expected = setup(root, binding, native=True)
        digest = desc['manifest_sha256']
        c.same(expected, 'deployment', manifest=digest)
        package = root/'package'
        original = (target/'q4t').read_bytes()
        images = [package/'engine/q4t', *sorted((package/'engine').glob('q4t-*')),
                  *sorted((package/'bin').iterdir())]
        assert len(images) == 11
        for path in images:
            with replaced(path, data=b'\x7fELFchanged'):
                assert (target/'q4t').read_bytes() == original
                c.reject('deployment', manifest=digest)
            c.same(True, 'deployment', manifest=digest, hold=True)
            with replaced(path, data=path.read_bytes()):
                c.reject('continue')
            path.chmod(0o705)
            c.reject('deployment', manifest=digest)
            path.chmod(0o700)
            extra = root/'alias'
            extra.hardlink_to(path)
            c.reject('deployment', manifest=digest)
            extra.unlink()
        with replaced(target/'q4t', data=b'changed'):
            assert images[0].read_bytes() == original
            c.reject('deployment', manifest=digest)
        c.same(expected, 'deployment', manifest=digest)
    print('PASS all 11 package programs and the independent published engine copy')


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


def common_tail():
    with fixture() as (c, root, binding):
        desc, target, expected = setup(root, binding, 'earlier')
        digest = desc['manifest_sha256']
        c.same(expected, 'deployment', manifest=digest)
        mistakes = []
        for family in ('service-deployment', 'service-publication'):
            path = root/family/'policy.json'
            for field in ('package', 'manifest_sha256', 'prepare_id', 'finish_id'):
                envelope = json.loads(path.read_bytes())
                state = envelope['state']
                policy = state['policy']
                if field.endswith('_id'):
                    index = -2 if field == 'prepare_id' else -1
                    state['receipts'][index]['id'] = uid(779)
                else:
                    row = policy['history'][-1]
                    if family == 'service-publication':
                        row = row['previous']
                    row[field] = str(root/'other') if field == 'package' else '9'*64
                    state['receipts'][-1].update(policy_sha256=ledger.digest(policy),
                        request_sha256=ledger.digest(dict(
                            expected_revision=policy['revision'] - 1, policy=policy)))
                envelope['sha256'] = ledger.digest(state)
                cls = deployment.Store if family == 'service-deployment' else publication.Store
                cls.validate_state(state)
                with replaced(path, envelope):
                    result = c.call('deployment', manifest=digest)
                    if set(result) != {'error'}:
                        mistakes.append([family, field])
                        continue
                    c.denials += 1
                    c.reject('start', registered=desc, revision=1, mode='normal')
                    assert not read_outer(binding)['total']
        assert not mistakes, mistakes
    print('PASS common history and both transaction IDs despite earlier private switches')


def private_switch():
    with fixture() as (c, root, binding):
        (root/'publication.lock').touch(mode=0o600)
        previous = deployment.read_descriptor(root)
        current = dict(previous, version=2, deployment_revision=1,
                       deployment_id=uid(7), manifest_sha256='e'*64)
        journals(binding, deployment.Store, dp.initial(previous), current, uid(7))
        deployment.write_descriptor(root, current)
        deployment.ready(root, current)
        c.reject('deployment', manifest=current['manifest_sha256'])
        c.reject('start', registered=current, revision=1, mode='normal')
        c.same(True, 'release')
        for name in ('service-publication.json', 'service-publication',
                     'service-publication-intents', 'service-publication.json.pending'):
            path = root/name
            path.touch(mode=0o600)
            c.reject('start', registered=current, revision=1, mode='normal', private=True)
            path.unlink()
        assert not read_outer(binding)['total']
        active = c.call('start', registered=current, revision=1, mode='normal', private=True)
        assert 'ready' in active and active['recorded'], active
        COUNTS['starts'] += 1
        before = read_core(root, SERVICE)
        finish(c)
        drain(c)
        retire(c)
        preserved(root, binding, before)
    print('PASS explicit private v2 selection with no publication, no downgrade on partial history')


if __name__ == '__main__':
    common_tail()
    private_switch()
    installed()
    retained()
    retained_native()
    supervisor()
    print('PASS counts', json.dumps(COUNTS, sort_keys=True))
