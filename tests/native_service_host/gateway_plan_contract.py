"""Compare one approved v28 package with the native parser, without starting it."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.serve_gateway import gateway
from tools.serve_recovery import access_policy, access_store, bundle, ledger, quota_policy
from tools.serve_service import package


def compare(checker, temporary, state, approved):
    descriptor = json.loads((state / 'service.json').read_bytes())
    root = Path(descriptor['package'])
    raw = (root / 'manifest.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest() == descriptor['manifest_sha256'] == approved
    manifest = json.loads(raw)
    assert manifest['version'] == 28
    assert json.loads((state / 'ledger.json').read_bytes())['state']['desired'] == 'STOPPED'
    before = set(state.iterdir())
    with tempfile.TemporaryDirectory(dir=temporary) as tmp:
        run = Path(tmp)
        bound = access_store.binding(state, descriptor['service_id'])
        value = bundle.gateway_config_for(root, manifest, run, access=bound)
        config = run / 'gateway.json'
        package.save(config, value)
        digest = hashlib.sha256(config.read_bytes()).hexdigest()
        result = subprocess.run([checker, config, digest, descriptor['service_id']],
                                capture_output=True, timeout=15, env={'PATH': '/nonexistent'})
        assert result.returncode == 0 and not result.stderr, result.returncode
        profiles = value['recovery_profiles']['profiles']
        clients = value['policy']['clients']
        initial = access_policy.from_keys([dict(id=c['id'], api_keys=[c['api_key']])
                                           for c in clients])
        expected = dict(clients=len(clients), tls=value['tls'] is not None,
                        policy=ledger.digest(gateway.policy(value['policy'])),
                        access=access_policy.digest(initial),
                        backend=quota_policy.digest(value['backend_policy']),
                        primary=ledger.digest(profiles['primary']),
                        light=ledger.digest(profiles['light']))
        assert json.loads(result.stdout) == expected
        assert list(run.iterdir()) == [config] and set(state.iterdir()) == before
        print('PASS pinned private plan', manifest['version'], value['version'],
              value['policy']['version'], len(clients), expected['tls'])


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) != 5:
        raise SystemExit('Require assertions, checker, private temporary directory, state and approved digest')
    compare(*(Path(arg).resolve(strict=True) for arg in sys.argv[1:4]), sys.argv[4])
