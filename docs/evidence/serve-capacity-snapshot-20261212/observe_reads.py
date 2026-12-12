"""Count capacity-file opens at three real verification entry points on Thor."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def observe(source, package, history):
    sys.path.insert(0, str(source.resolve(strict=True)))
    from tools.serve_recovery import profile_bundle, profile_evidence, profile_manager, profile_record
    from tools.serve_service import package as engine

    modules = [profile_record, profile_bundle, profile_manager]
    assert all(Path(m.__file__).resolve(strict=True).is_relative_to(source.resolve()) for m in modules)
    modules_sha = {m.__name__: sha(Path(m.__file__)) for m in modules}
    paths = {}
    counts = Counter()

    def audit(event, args):
        if event == 'open' and paths and isinstance(args[0], str) and args[0] in paths:
            counts[paths[args[0]]] += 1

    sys.addaudithook(audit)

    def counted(targets, work):
        counts.clear()
        paths.update({str(p): k for k, p in targets.items()})
        try:
            value = work()
        finally:
            paths.clear()
        assert set(counts) == set(targets)
        return dict(counts), value

    manifest = read(package / 'manifest.json')
    base = engine.verify(package / 'engine', manifest['engine_manifest_sha256'])
    names = ('primary', 'light')
    files = {name: package / f'profile-{name}.json' for name in names}
    pins = {name: sha(path) for name, path in files.items()}
    assert all(pins[n] == manifest['files'][files[n].name] == manifest['recovery_profiles']['qualifications'][n]['evidence_sha256']
               for n in names)
    with profile_evidence.qualification_scope():
        packaging, _ = counted(files, lambda: profile_bundle.verify(package, manifest, base))
    migration, evidence = counted(files, lambda: profile_manager.evidence(package, manifest))
    assert all(evidence[n]['sha256'] == pins[n] and evidence[n]['record'] == read(files[n]) for n in names)

    plan = history / 'composed-profiles-01/plan.json'
    historical = read(history / 'delivery-01/candidate-registration.json')['root']
    old = Path(historical['package'])
    assert sha(old / 'manifest.json') == historical['manifest_sha256']
    original_files = {n: plan.parent / 'qualified' / (n+'.json') for n in names}
    old_manifest = read(old / 'manifest.json')
    old_pins = {n: sha(original_files[n]) for n in names}
    assert all(old_pins[n] == old_manifest['files'][f'profile-{n}.json'] for n in names)
    primary = profile_record.read(old / 'profile-primary.json')
    managed_files = dict(original_files, registry=plan.parent / 'qualified/registry.json')
    actor, actual = counted(managed_files, lambda: profile_record.accepted_source(plan, old_manifest, primary, old))
    assert actual == read(plan)
    return dict(modules=modules_sha, current_manifest=sha(package / 'manifest.json'), current_files=pins,
                historical_manifest=historical['manifest_sha256'], historical_files=old_pins,
                historical_plan=sha(plan), opens=dict(package=packaging, migration=migration, managed_source=actor))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for field in ('source', 'package', 'history', 'output'):
        p.add_argument('--'+field, type=Path, required=True)
    a = p.parse_args()
    a.output.write_text(json.dumps(observe(a.source, a.package.resolve(), a.history.resolve()), indent=2)+'\n')
