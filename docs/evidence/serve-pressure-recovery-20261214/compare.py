"""Compare the actual selected profile coordinator on a single Thor sample trace."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path.cwd()
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import tools.serve_recovery as recovery


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(role, trace):
    result = dict(role=role, readers={})
    if role == 'candidate':
        source = ROOT
    else:
        receipt = json.loads((ROOT / 'docs/evidence/serve-inference-contract-release-20261214/registration/packages.json').read_bytes())[role]
        base = Path(receipt['package'])
        result['manifest'] = digest(base / 'manifest.json')
        assert result['manifest'] == receipt['manifest_sha256']
        source = base / 'source'
        files = json.loads((base / 'manifest.json').read_bytes())['files']
        recovery.__path__ = [str(source / 'tools/serve_recovery'), *recovery.__path__]
    from tools.serve_recovery import profile_controller, profile_memory, resource_client, test_resource_memory
    for module in (profile_controller, profile_memory, resource_client):
        path = Path(module.__file__).resolve()
        name = str(path.relative_to(source))
        result['readers'][name] = digest(path)
        if role != 'candidate':
            assert result['readers'][name] == files['source/' + name]
    profiles, actor, selection = test_resource_memory.PressureTests().coordinator('light')
    assert type(profiles) is profile_controller.Profiles
    assert type(profiles.resource_pressure) is resource_client.ReclaimPressure
    assert selection.state['configuration']['recovery_seconds'] == 30
    for index, sample in enumerate(trace['samples']):
        now = sample['sampled_monotonic_ns']
        selection.nanos.return_value = now
        actor.watchdog.snapshot.return_value = dict(sample['physical'], state='OPEN',
                                                    sampled_monotonic=now / 10**9)
        actor.resource_memory.snapshot.return_value = sample
        assert not profiles.switch_ready(actor)
        assert not selection.confirm.called and selection.error != 'profile_state_unavailable'
        if selection.prepare.called:
            selection.prepare.assert_called_once_with('primary', 'sustained_memory_recovery', 1)
            result.update(first_proposal=index, monotonic_ns=now, clear=profiles.resource_pressure.clear)
            return result
    raise AssertionError('Healthy samples never allow promotion')


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1], json.loads(Path(sys.argv[2]).read_bytes()))))
