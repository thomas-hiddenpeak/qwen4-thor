"""Compare native launch inputs offline. Never execute a package command."""
import copy
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import uuid

if not __debug__:
    raise SystemExit('Assertions required before starting this fixture')

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests/native_service_host')]
from managed_model_contract import digest, encode, fingerprint
from tools.serve_recovery import access_store, binding, bundle, child, controller
from tools.serve_recovery import ledger


def private(path, directory=False):
    info = path.lstat()
    assert info.st_uid == os.geteuid()
    if directory:
        assert stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700
    else:
        assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        assert stat.S_IMODE(info.st_mode) == 0o600


def compare(source, manifest, state, run, service, lines):
    expected = bundle.gateway_config_for(source, manifest, run,
                                         access=access_store.binding(state, service))
    config = run / 'gateway.json'
    private(config)
    gateway = config.read_bytes()
    assert json.loads(gateway) == expected and lines[0] == digest(gateway)
    base = json.loads((source / 'engine/manifest.json').read_bytes())
    original = json.loads((source / 'engine/client-policy.json').read_bytes())['gateway_token']
    tokens = {original, '0' * 64}
    assert len(lines) == 9 and len(set(lines[3:])) == 6
    for number, role in enumerate(('primary', 'light'), 1):
        directory = run / f'model-{number}'
        private(directory, directory=True)
        path = directory / 'client-policy.json'
        private(path)
        raw = path.read_bytes()
        token = json.loads(raw)['gateway_token']
        assert re.fullmatch('[a-f0-9]{64}', token) and token not in tokens
        assert token.encode() not in gateway
        tokens.add(token)
        assert raw == binding.policy_bytes(expected['backend_policy'], token)
        settings = copy.deepcopy(base)
        settings['settings']['profile'] = manifest['recovery_profiles']['profiles'][role]
        for index, cause in enumerate(('PLE_UNAVAILABLE', 'CUDA_CONTEXT',
                                       'EXECUTION_DEADLINE'), 3 * number):
            expected_key = ledger.digest(dict(
                binary=base['files']['q4t'], assets=manifest['model_assets'],
                configuration=settings['settings'], cause=cause))
            assert lines[index] == expected_key
            if role == 'light':
                for prior in (lines[index - 3], expected_key):
                    history = dict(generations=dict(model=1), failures=[], quarantine=None,
                                   not_before=dict(model=0), attempts=dict(model=[]))
                    def record(key):
                        return ledger.record_fault(history, dict(
                            generation=history['generations']['model'],
                            fingerprint=key, unknown=False), 0)
                    assert record(prior)['quarantine'] is None
                    history['generations']['model'] = 2
                    expected_reason = 'repeated_model_fault' if prior == expected_key else None
                    assert record(lines[index])['quarantine'] == expected_reason
        args = controller.model_command(source, settings, {'state_directory': str(state)}, path)
        child.validate_command(args)
        assert token not in args and lines[number] == fingerprint(args)
    assert set(p.name for p in run.iterdir()) == {'gateway.json', 'model-1', 'model-2'}


def one(adapter, source, trusted, work, mode):
    state, run = work / 'state', work / 'run'
    state.mkdir(mode=0o700)
    run.mkdir(mode=0o700)
    service = str(uuid.uuid4())
    manifest = json.loads((source / 'manifest.json').read_bytes())
    engine = json.loads((source / 'engine/manifest.json').read_bytes())
    model = engine['model_dir']
    path = run / 'gateway.json'
    marker = work / 'untouched'
    marker.write_bytes(b'original')
    if mode == 'occupied':
        path.write_bytes(b'original')
    if mode == 'symlink':
        path.symlink_to(marker)
    if mode == 'model-symlink':
        (run / 'model-1').symlink_to(state)
    if mode == 'model-collision':
        (run / 'model-1').mkdir()
        (run / 'model-1/client-policy.json').write_bytes(b'original')
    if mode == 'bad-pin':
        trusted = '0' * 64
    if mode == 'bad-model':
        model = str(work)
    if mode == 'private-root':
        run.chmod(0o755)
    args = [adapter, source, trusted, model, service, state, run, mode]
    env = {'PATH': '/nonexistent', 'LANG': 'C.UTF-8', 'HOME': str(work)}
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env, cwd=work) as proc:
        try:
            first = proc.stdout.readline(80)
            if mode == 'replace-state':
                state.rename(work / 'previous')
                state.mkdir()
            if mode == 'replace-run':
                run.rename(work / 'previous')
                run.mkdir()
            if mode in ('alter-file', 'stale-input'):
                path.write_bytes(path.read_bytes() + b' ')
            if mode == 'wrong-service':
                assert service != '00000000-0000-4000-a000-000000000001'
            tail, stderr = proc.communicate(b'prepare\n', timeout=24)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    assert not stderr and marker.read_bytes() == b'original'
    assert not list(state.iterdir())
    assert not first or re.fullmatch(rb'[0-9a-f]{64}\n', first)
    if mode in ('valid', 'tls'):
        assert proc.returncode == 0, (mode, proc.returncode, bool(first))
        compare(source, manifest, state, run, service, (first + tail).decode().splitlines())
    else:
        assert proc.returncode == 1 and not tail, (mode, proc.returncode)
        after = mode in ('wrong-digest', 'wrong-service', 'repeat', 'replace-state',
                         'replace-run', 'alter-file', 'stale-input', 'model-symlink', 'model-collision')
        assert bool(first) == after, mode
        if not after and mode not in ('occupied', 'symlink'):
            assert not path.exists()
        if mode in ('occupied', 'symlink'):
            assert path.read_bytes() == b'original'
        elif mode == 'model-collision':
            assert (run / 'model-1/client-policy.json').read_bytes() == b'original'
        elif mode != 'model-symlink':
            assert not list(run.glob('model-*'))
        if mode in ('repeat', 'wrong-service', 'wrong-digest', 'replace-state'):
            assert digest(path.read_bytes()) == first.decode().strip()
        if mode == 'replace-run':
            assert not list(run.iterdir()) and not list((work / 'previous').glob('model-*'))


def run(adapter, source, trusted, base, mutations):
    assert source == source.resolve() and adapter.is_file()
    raw = (source / 'manifest.json').read_bytes()
    assert digest(raw) == trusted
    cases = []

    def test(mode, package=source, pin=trusted):
        with tempfile.TemporaryDirectory(dir=base) as home:
            one(adapter, package, pin, Path(home).resolve(), mode)
        print('PASS', mode, flush=True)
        cases.append(mode)

    test('valid')
    if mutations:
        for mode in ('repeat', 'occupied', 'symlink', 'private-root', 'wrong-run', 'wrong-state',
                     'wrong-service', 'wrong-digest', 'alter-file', 'stale-input', 'bad-pin', 'bad-model',
                     'model-symlink', 'model-collision', 'replace-state', 'replace-run'):
            test(mode)
        with tempfile.TemporaryDirectory(dir=base) as home:
            package = Path(home).resolve() / 'copy'
            shutil.copytree(source, package, symlinks=True)
            config = package / 'gateway-policy.json'
            policy = config.read_bytes()
            manifest = json.loads(raw)

            def modified(mode, settings, edits):
                data = encode(dict(json.loads(policy), **settings))
                config.write_bytes(data)
                envelope = copy.deepcopy(manifest)
                envelope['files'][config.name] = digest(data)
                envelope.update(edits)
                updated = encode(envelope)
                (package / 'manifest.json').write_bytes(updated)
                test(mode, package, digest(updated))

            config.write_bytes(policy + b' ')
            test('policy-digest', package)
            config.write_bytes(policy)
            config.chmod(0o644)
            test('public-policy', package)
            config.chmod(0o600)
            modified('wrong-upstream', dict(upstream_operations_port=1), {})
            modified('missing-quota', {}, dict(quota_enforced=False))
            tls = dict(certificate=str(package / 'cert.pem'), key=str(package / 'key.pem'),
                       ca=str(package / 'client.pem'), crl=str(package / 'revocation.pem'),
                       require_client_certificate=True)
            modified('tls-flag', {}, dict(tls=False, tls_configuration=tls))
            modified('tls-path', {}, dict(tls=True, tls_configuration=dict(tls, key='relative')))
            modified('tls-ca', {}, dict(tls=True, tls_configuration=dict(tls, ca='')))
            modified('tls', {}, dict(tls=True, tls_configuration=tls))
    return cases


if __name__ == '__main__':
    os.umask(0o077)
    signal.alarm(180)
    exe, package, digest_pin, work = sys.argv[1:]
    run(Path(exe).resolve(), Path(package), digest_pin, Path(work), True)
