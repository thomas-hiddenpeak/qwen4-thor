"""Check v28 command equivalence without executing packaged programs."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_recovery import binding, child, controller, quota_policy
from tools.serve_gateway import client_policy


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode() + b'\n'


def fingerprint(args):
    options = []
    rest = iter(args[2:])
    for key in rest:
        assert key.startswith('--')
        value = '' if key in ('--mtp', '--no-mtp', '--allow-media',
                              '--live-recordings', '--require-cuda-mps') else next(rest)
        options.append((key, value))
    # Stable sort preserves repeated alias order. No rewriting of defaults.
    normalized = args[:2] + [word for pair in sorted(options, key=lambda x: x[0])
                             for word in pair]
    return digest(b''.join(os.fsencode(word) + b'\0' for word in normalized))


def run(adapter, exe, source, trusted, base, mutations):
    if not __debug__:
        raise RuntimeError('assertions required')
    assert exe.is_file() and adapter.is_file() and source == source.resolve()
    manifest_bytes = (source / 'manifest.json').read_bytes()
    assert digest(manifest_bytes) == trusted
    manifest = json.loads(manifest_bytes)
    engine_bytes = (source / 'engine/manifest.json').read_bytes()
    assert digest(engine_bytes) == manifest['engine_manifest_sha256']
    engine = json.loads(engine_bytes)
    model = engine['model_dir']
    policy = client_policy.read_private(source / 'engine/client-policy.json')
    assert digest(policy) == engine['files']['client-policy.json']
    results = {}
    with tempfile.TemporaryDirectory(dir=base) as home:
        work = Path(home).resolve()
        state = work / 'fixture-state'
        runtime = work / 'generation.json'
        env = dict(PATH='/nonexistent', HOME=home, LC_ALL='C')

        def compare(package, pin, row, label):
            token = secrets.token_hex(32)
            base_policy = client_policy.read_private(package / 'engine/client-policy.json')
            base_policy = quota_policy.from_base(json.loads(base_policy))
            rotated = binding.policy_bytes(base_policy, token)
            runtime.write_bytes(rotated)
            runtime.chmod(0o600)
            expected = []
            for role in ('primary', 'light'):
                config = copy.deepcopy(row)
                config['settings']['profile'] = manifest['recovery_profiles']['profiles'][role]
                args = controller.model_command(
                    package, config, {'state_directory': str(state)}, runtime)
                assert args[:2] == [str(package / 'engine/q4t'), 'serve']
                assert args.count('--mtp' if role == 'primary' else '--no-mtp') == 1
                child.validate_command(args)
                expected.append(fingerprint(args))
            proc = subprocess.run(
                [adapter, package, pin, model, state, runtime], input=token.encode(),
                capture_output=True, timeout=18, env=env)
            assert not proc.returncode and not proc.stderr, (label, proc.returncode)
            assert proc.stdout.splitlines() == [x.encode() for x in expected], label
            assert not state.exists()
            results[label] = 'matched both'

        compare(source, trusted, engine, 'installed arguments')
        if not mutations:
            return results

        # Copy only files reached by the offline verifier. No user state.
        bundle = work / 'bundle'
        bundle.mkdir(mode=0o700)
        (bundle / 'bin').mkdir(mode=0o700)
        (bundle / 'engine').mkdir(mode=0o700)
        files = ['engine/q4t.release.json', 'engine/acceptance.json',
                 'manifest.json', 'engine/manifest.json', 'profile-primary.json',
                 'profile-light.json', 'engine/q4t', 'engine/q4t-live-sip',
                 'engine/q4t-sip-media', 'engine/q4t-live-webrtc',
                 'bin/q4t-guardian', 'bin/q4t-ingress', 'bin/q4t-device-control',
                 'bin/q4t-cuda-probe']
        for name in files:
            original = source / name
            assert original.is_file() and not original.is_symlink()
            shutil.copyfile(original, bundle / name)
            (bundle / name).chmod(0o600 if name.endswith('.json') else 0o700)

        def check(label, row, allowed=False):
            # Refresh both enclosing manifests to reach each inner check.
            raw = encode(row)
            (bundle / 'engine/manifest.json').write_bytes(raw)
            outer = encode(dict(manifest, engine_manifest_sha256=digest(raw)))
            (bundle / 'manifest.json').write_bytes(outer)
            pin = digest(outer)
            proc = subprocess.run(
                [exe, 'service', 'verify-profiles', '--package', bundle,
                 '--manifest-sha256', pin, '--model-dir', model],
                capture_output=True, timeout=15, env=env)
            assert label not in results and proc.returncode == int(not allowed), label
            for token in (home, model, str(source), 'private-marker',
                          json.loads(policy)['gateway_token']):
                assert token.encode() not in proc.stderr + proc.stdout, label
            if allowed:
                value = json.loads(proc.stdout)
                assert not proc.stderr and value['manifest_sha256'] == pin
                assert not any(value[k] for k in (
                    'business_requalified', 'launch_authorized', 'model_actions'))
                compare(bundle, pin, row, label)
            else:
                assert not proc.stdout and proc.stderr.startswith(
                    b'Native service command failed.'), label
                results[label] = 'rejected'

        check('missing policy', engine)
        client = bundle / 'engine/client-policy.json'
        client.write_bytes(policy)
        client.chmod(0o644)
        check('public policy', engine)
        client.chmod(0o600)
        link = work / 'alias'
        link.hardlink_to(client)
        check('linked policy', engine)
        link.unlink()
        client.write_bytes(runtime.read_bytes())
        check('changed policy', engine)
        client.write_bytes(policy)
        check('intact copy', engine, True)
        # The manager converts all four accepted input schemas to a v3/v4
        # revision-zero snapshot before rotating the credential.
        for version in (1, 3, 4):
            template = quota_policy.from_base(json.loads(policy))
            template.update(version=version, revision=17, gateway_token=secrets.token_hex(32))
            if version == 1:
                del template['revision'], template['fair_queue']
                for item in template['clients']:
                    del item['requests_per_minute'], item['tokens_per_minute']
            if version == 4:
                for item in template['clients']:
                    item['max_file_body_bytes'] = item['max_body_bytes'] + 1024
            client.write_bytes(encode(template))
            row = copy.deepcopy(engine)
            meta = client_policy.binding(client.read_bytes())
            row['files']['client-policy.json'] = meta['sha256']
            row['client_policy'] = meta
            check(f'v{version} startup', row, True)
            if version >= 3:
                for field, bad in [('mutable', False), ('snapshot', 'live'), ('revision', 0),
                                   ('content_sha256', '0' * 64)]:
                    check(f'v{version} {field}', dict(row, client_policy=dict(meta, **{field: bad})))
                fixed = {k: meta[k] for k in ('enabled', 'clients', 'sha256')}
                check(f'v{version} incomplete', dict(row, client_policy=fixed))
        client.write_bytes(policy)
        for label, key, bad in [
                ('port', 'port', 0), ('privileged', 'port', 443),
                ('too large', 'operations_port', 65536),
                ('operations_port', 'operations_port', engine['settings']['port']),
                ('unknown setting', 'command', '--private-marker'),
                ('aliases', 'model_names', dict(name='x', aliases=['x'])),
                ('null objects', 'application_state', None),
                ('invalid path', 'application_state',
                 dict(engine['settings']['application_state'], directory='../private-marker'))]:
            row = copy.deepcopy(engine)
            row['settings'][key] = bad
            check(label, row)
        for label, change in [
                ('bad address', dict(webrtc_address='0.0.0.0')),
                ('orphan SIP pin', dict(sip_trunks_sha256='1' * 64)),
                ('SIP path', dict(sip_trunks_file='/tmp/../private-marker',
                                  sip_trunks_sha256='2' * 64))]:
            row = copy.deepcopy(engine)
            row['live_transport'].update(change)
            check(label, row)
        check('client count', dict(engine, client_policy=dict(
            engine['client_policy'], clients=999)))
        check('client pin', dict(engine, client_policy=dict(
            engine['client_policy'], sha256='0' * 64)))
        check('missing payload', dict(engine, web_policy=dict(source_sha256='2' * 64)))

        # Synthetic bindings exercise argv and file identity only. Application
        # policy semantics belong to the individual engine policy readers.
        row = copy.deepcopy(engine)
        row['settings']['model_names'] = dict(name='sample', aliases=['z', 'a'])
        row['settings']['application_state'].update(
            directory=str(work / 'objects'), live_recordings=True)
        row['live_transport'].update(sip_trunks_file=str(work / 'private-marker'),
                                     sip_trunks_sha256='3' * 64)
        for name, profile in [('access-program', 'access-program-policy'),
                              ('file-input', 'file-input-policy'),
                              ('mcp', 'mcp-deployment-policy'), ('web', 'web-deployment-policy'),
                              ('shell-network', 'shell-resource'),
                              ('webhook', 'webhook-delivery-policy')]:
            filename = name + '-policy.json'
            raw = encode(dict(fixture=name))
            path = bundle / 'engine' / filename
            path.write_bytes(raw)
            path.chmod(0o600)
            row['files'][filename] = digest(raw)
            meta = dict(profile='q4t-' + profile + '-v1')
            if name == 'access-program':
                meta.update(authority='q4t-local', model='sample')
            else:
                meta.update(configured=True, request_override=False)
            meta['source_sha256' if name == 'web' else 'sha256'] = digest(raw)
            row[name.replace('-', '_') + '_policy'] = meta
        check('optional flags', row, True)
        check('orphan payload', {k: v for k, v in row.items() if k != 'mcp_policy'})
        check('web pin', dict(row, web_policy=dict(row['web_policy'], source_sha256='4' * 64)))
        check('web scope', dict(row, web_policy=dict(row['web_policy'], configured=False)))
        check('web override', dict(row, web_policy=dict(row['web_policy'], request_override=True)))
        path.chmod(0o644)
        check('public optional policy', row)
        path.chmod(0o600)
        path.write_bytes(b'{}')
        check('changed optional policy', row)
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('adapter', 'exe', 'source', 'trusted', 'base'):
        parser.add_argument(name, type=str if name == 'trusted' else Path)
    parser.add_argument('--mutations', action='store_true')
    print(json.dumps(run(**vars(parser.parse_args())), indent=2))
