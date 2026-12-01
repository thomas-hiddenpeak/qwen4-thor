"""Repeat the six pinned SDK call flows on the exact issued engine and ingress."""
from pathlib import Path
import importlib.util
import sys

base = Path(__file__).resolve().parent
repo = base.parents[1]
workspace = repo.parent
host = workspace.parents[1]
sys.path.insert(0, str(repo))

from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_service import package

spec = importlib.util.spec_from_file_location('dial_sdk', base/'dial-sdk-carrier.py')
dial = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dial)
core = dial.core
group = repo/'docs/evidence/serve-live-outbound-sip-20261201'


def issued():
    registered = package.read(group/'delivery.json')['publication']
    assert registered == package.read(base/'issued.json')
    assert registered['publication_revision'] == 640 and registered['desired'] == 'STOPPED'
    verify_registration(host/'build', registered)
    service = (host/'build/service').resolve(strict=True)
    protected = package.read(base/'managed-protected.json')
    actual = {str(host/rel):package.sha(host/rel) for rel in protected}
    state = host/'build/service-native-state'
    assert package.read(state/'ledger.json')['state']['desired'] == 'STOPPED'
    assert package.sha(service/'manifest.json') == registered['primary']
    manifest = package.read(service/'manifest.json')
    engine = service/'engine'
    assert package.sha(engine/'manifest.json') == manifest['engine_manifest_sha256']
    descriptor = package.read(engine/'manifest.json')
    assert package.sha(engine/'q4t') == descriptor['files']['q4t'] == registered['engine']
    packages = package.read(group/'packages.json')
    assert package.sha(service/'bin/q4t-ingress') == manifest['files']['bin/q4t-ingress'] == packages['native_transport']
    measured = {n: package.sha(engine/n) for n in core.names}
    assert measured == descriptor['live_workers']['files']
    assert measured == packages['optional_media_package']['workers']
    return registered, service, actual, measured


def main():
    pub, service, protected, workers = issued()
    core.engine = service/'engine'
    if sys.argv[1] == 'prepare':
        assert not core.out.exists()
        dial.prepare()
        plan = package.read(core.out/'plan.json')
        assert set(plan['protected']) == set(protected)
        assert set(plan['sdks']) == set(dial.modes) and plan['workers'] == workers
        node = Path(plan['node'])
        assert node.is_absolute() and package.sha(node) == plan['sdk_files'][str(node)]
        ingress = service/'bin/q4t-ingress'
        plan.update(sdk_node=str(node), ingress=str(ingress), ingress_sha256=package.sha(ingress),
                    protected=protected, issued_revision=640, issued_manifest=pub['primary'],
                    issued_delivery_sha256=package.sha(group/'delivery.json'))
        plan['sources'][str(Path(__file__).resolve().relative_to(repo))] = package.sha(Path(__file__))
        package.save(core.out/'plan.json',plan)
        return
    assert sys.argv[1] == 'run'
    plan = package.read(core.out/'plan.json')
    assert plan['binary'] == str(service/'engine/q4t') and plan['binary_sha256'] == pub['engine']
    assert plan['ingress'] == str(service/'bin/q4t-ingress') and plan['protected'] == protected
    assert plan['issued_manifest'] == pub['primary'] and plan['issued_revision'] == pub['publication_revision']
    assert plan['issued_delivery_sha256'] == package.sha(group/'delivery.json') and plan['workers'] == workers
    core.Stage = dial.Stage
    core.run()


if __name__ == '__main__':
    main()
