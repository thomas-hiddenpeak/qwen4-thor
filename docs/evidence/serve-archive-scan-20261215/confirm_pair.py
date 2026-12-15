"""Count historical visits in one real, read-only sealed deployment comparison."""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from time import monotonic
from unittest.mock import patch


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def main(repo, work, label, profiles):
    sys.path.insert(0, str(repo))
    from tools.serve_recovery import bundle, profile_bundle, profile_evidence, profile_live_reuse, profile_migration
    source = work / label / 'deployment.py'
    spec = importlib.util.spec_from_file_location('deployment_' + label, source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    before, after = (json.loads(profile.read_bytes())['primary'] for profile in profiles)
    assert after['parent'] == before['manifest_sha256']
    descriptors = [{key: pkg[key] for key in ('package', 'manifest_sha256')} for pkg in (before, after)]
    def pins():
        result = {}
        for row in descriptors:
            package = Path(row['package'])
            members = {key: sha(package / key) for key in (
                'manifest.json', 'profile-primary.json', 'profile-light.json',
                'engine/manifest.json', 'engine/q4t')}
            assert members['manifest.json'] == row['manifest_sha256']
            result[row['manifest_sha256']] = members
        return result

    counts, details = Counter(), []
    def watch(module, name, key):
        original = getattr(module, name)
        def wrapper(*args, **kwargs):
            counts[key] += 1
            return original(*args, **kwargs)
        return patch.object(module, name, wrapper)

    verify = bundle.verify
    def observed(path, pin):
        start, previous = monotonic(), counts.copy()
        value = verify(path, pin)
        assert json.loads((Path(path) / 'manifest.json').read_bytes()) == value
        done = dict(manifest=pin, seconds=round(monotonic() - start, 3), counts=dict(counts-previous))
        print(label, done, flush=True)
        details.append(done)
        return value

    inputs = pins()
    with ExitStack() as stack:
        for module_, name, key in (
                (profile_live_reuse, 'validate', 'history'),
                (profile_bundle, 'verify_record', 'capacity'),
                (profile_evidence, 'validate', 'current_observation'),
                (profile_migration, 'observations', 'migration_review'),
                (profile_bundle, 'compatible', 'program_binding')):
            stack.enter_context(watch(module_, name, key))
        stack.enter_context(patch.object(bundle, 'verify', observed))
        start = monotonic()
        compared = module.check_target(*descriptors)
        seconds = round(monotonic() - start, 3)
    assert profile_evidence._verified_live_records.get() is None
    assert profile_evidence._maintenance_live_records.get() is None
    assert pins() == inputs
    returned = [sha256(json.dumps(x, sort_keys=True).encode()).hexdigest() for x in compared]
    result = dict(source=sha(source), label=label, inputs=inputs, seconds=seconds, details=details,
                  results=returned, counts=dict(counts), model_actions=0,
                  scope_closed=True, files_unchanged=True, accepted=True)
    with (work / ('pair-' + label + '.json')).open('x') as f:
        f.write(json.dumps(result, indent=2)+'\n')
    print(label, seconds, counts, flush=True)


if __name__ == '__main__':
    root, work, label, *profiles = sys.argv[1:]
    main(Path(root).resolve(), Path(work).resolve(), label, [Path(p) for p in profiles])
