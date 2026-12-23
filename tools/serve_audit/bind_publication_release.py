"""Prepare a stopped deployment's release metadata from an accepted test instance."""
import argparse
from pathlib import Path

from tools.serve_audit.refresh_release_handoff import verify_registration
from tools.serve_recovery import deployment, profile_evidence, publication_files
from tools.serve_recovery import version_contract
from tools.serve_service import package


def bind(origin_path, origin_sha256, build, previous, output):
    origin_path = Path(origin_path).absolute()
    output = Path(output).absolute()
    build = Path(build).resolve(strict=True)
    state = build / 'service-native-state'
    if package.sha(origin_path) != origin_sha256:
        raise ValueError('qualification origin digest differs')
    origin = package.read(origin_path)
    selected = origin['descriptor']
    qualified = origin['acceptance']
    release_path = Path(qualified['release']['path'])
    metadata = package.read(release_path)
    source_state = Path(metadata['state'])
    source = deployment.read_descriptor(source_state)
    dest = deployment.read_descriptor(state)
    verify_registration(build, previous)
    ledger = package.read(state / 'ledger.json')['state']
    if (previous['desired'] != 'STOPPED' or ledger['desired'] != 'STOPPED' or
            any(ledger['active'].values())):
        raise ValueError('publication target must be stopped')
    installed = package.read((build / 'service.release.json').resolve(strict=True))
    if (installed['state'] != str(state) or installed['service_id'] != dest['service_id'] or
            installed['manifest_sha256'] != previous['primary'] or
            installed['engine_binary_sha256'] != previous['engine'] or
            dest['manifest_sha256'] != previous['primary'] or
            package.sha(build / 'q4t') != previous['engine'] or
            package.sha(build / 'service/manifest.json') != previous['primary']):
        raise ValueError('installed predecessor identity differs')
    if output in (origin_path, release_path, Path(qualified['decision']['path'])):
        raise ValueError('publication output must preserve the qualification inputs')
    publication_files.directory(output.parent)
    with profile_evidence.qualification_scope():
        version_contract.accepted_fallback(qualified, version_contract.payload(selected))
        publication_files.accepted(release_path, selected['package'], selected['manifest_sha256'],
                                   source_state, source)
        rebound = dict(metadata, state=str(state), service_id=dest['service_id'],
                       qualification_origin=dict(path=str(origin_path), sha256=origin_sha256,
                                                 release=qualified['release'], state=str(source_state),
                                                 service_id=source['service_id']),
                       publication_predecessor=dict(revision=previous['publication_revision'],
                                                    manifest_sha256=previous['primary']))
        publication_files.immutable_json(output, rebound)
        publication_files.accepted(output, selected['package'], selected['manifest_sha256'],
                                   state, dest)
    if package.sha(origin_path) != origin_sha256 or package.sha(release_path) != qualified['release']['sha256']:
        raise ValueError('qualification changed during binding')
    return rebound


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', required=True, type=Path)
    parser.add_argument('--origin-sha256', required=True)
    parser.add_argument('--build', required=True, type=Path)
    parser.add_argument('--previous-issuance', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    bind(args.origin, args.origin_sha256, args.build,
         package.read(args.previous_issuance)['publication'], args.output)
