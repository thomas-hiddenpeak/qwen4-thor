"""Compare a checkout and its CMake protocol manifest with the two sealed packages."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def compare(old, candidate):
    if old.keys() != candidate.keys():
        raise ValueError('File set changed, inspect additions and deletions before freezing this release')
    return {'compared': len(old), 'differences': {p: {'registered': left, 'source': candidate[p]}
            for p, left in sorted(old.items()) if left != candidate[p]}}


def payload(package, entries, prefix):
    old = {p.removeprefix(prefix): value for p, value in entries.items() if p.startswith(prefix)}
    for name, value in old.items():
        if sha(package / prefix / name) != value:
            raise ValueError('Sealed payload differs: ' + name)
    return compare(old, {name: sha(ROOT / name) for name in old})


def inspect(paired, protocol_manifest):
    issued = read(HERE.parent / 'serve-video-software-codecs-20261211/packages.json')['programs']
    candidate = read(protocol_manifest)
    if any(sha(ROOT / p) != value for p, value in candidate.items()):
        raise ValueError('CMake manifest differs from checkout')
    raw = ''.join(f'{p}:{candidate[p]}\n' for p in sorted(candidate)).encode()
    result = {'protocol_sha256': hashlib.sha256(raw).hexdigest(), 'programs': {}}
    for role, expected in issued.items():
        directory = paired / role
        repo = directory / 'inputs/tested-source.json'
        package = directory / 'bundle'
        service = package / 'manifest.json'
        engine = package / 'engine/manifest.json'
        if (sha(repo), sha(service), sha(engine)) != (
                expected['source_inventory'], expected['manifest'], expected['engine_manifest']):
            raise ValueError('Wrong registered ' + role + ' package')
        service_files, engine_record = read(service)['files'], read(engine)
        clients = {'clients/' + name: value for group, paths in engine_record.items()
                   if group.endswith('_sdk_readers') for name, value in paths.items()}
        on_disk = {str(p.relative_to(engine.parent)) for p in (engine.parent / 'clients').rglob('*') if p.is_file()}
        if on_disk != clients.keys():
            raise ValueError('Packaged SDK file set differs from its manifest')
        result['programs'][role] = {
            'manifest': sha(service), 'engine_manifest': sha(engine), 'source_inventory': sha(repo),
            'native': compare(read(repo), candidate),
            'clients': payload(engine.parent, clients, 'clients/'),
            'service_tools': payload(package, service_files, 'source/'),
            'engine_tools': payload(engine.parent, engine_record['files'], 'source/'),
        }
    programs = result['programs']
    primary = programs['primary']['native']['differences']
    fallback = programs['fallback']['native']['differences']
    result['both_packages'] = sorted(p for p in primary if primary[p] == fallback.get(p))
    result['fallback_only'] = sorted(fallback.keys() - primary.keys())
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paired', type=Path)
    parser.add_argument('protocol_manifest', type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect(args.paired, args.protocol_manifest), indent=2))
