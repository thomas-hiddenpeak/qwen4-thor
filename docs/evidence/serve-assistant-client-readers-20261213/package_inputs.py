"""Read the two issued manifests and compare the client and native input sets."""
import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-citations-provider-release-20261213'
NATIVE = HERE.parent / 'serve-assistant-message-terminals-20261213/release-inputs.json'
READERS = tuple('tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs', 'd.mts'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def compare(physical):
    publication = read(ISSUED / 'issued.json')['publication']
    packages = read(ISSUED / 'registration/packages.json')
    frozen = read(NATIVE)
    assert publication['publication_revision'] == frozen['revision'] == 772
    result = {}
    for role, meta in packages.items():
        registered = publication[role]
        staged = frozen['roles'][role]
        assert meta['manifest_sha256'] == registered == staged['manifest']
        delta = {path: dict(registered=meta['client_files'][path], candidate=sha(ROOT / path))
                 for path in READERS}
        assert all(row['registered'] != row['candidate'] for row in delta.values())
        if physical:
            bundle = Path(meta['package'])
            assert sha(bundle / 'manifest.json') == registered
            engine = bundle / 'engine'
            assert sha(engine / 'manifest.json') == read(bundle / 'manifest.json')['engine_manifest_sha256']
            core = read(engine / 'manifest.json')
            assert set(core['response_terminal_sdk_readers']) == set(READERS)
            for name, row in delta.items():
                assert sha(engine / 'clients' / name) == core['response_terminal_sdk_readers'][name] == row['registered']
            inventory = engine / 'hosted-shell/engine-sources.json'
            assert sha(inventory) == core['hosted_shell']['source_manifest_sha256']
            inputs = read(inventory)
            assert len(inputs) == staged['inputs'] and not inputs.keys() & delta.keys()
            changes = {name: old for name, old in inputs.items() if sha(ROOT / name) != old}
            assert changes == {**{name: v['before'] for name, v in staged['changed'].items()},
                               **staged['other_differences']}
        assert all(sha(ROOT / name) == v['after'] for name, v in staged['changed'].items())
        result[role] = dict(manifest=registered, engine=meta['binary'], native_inputs=staged['inputs'],
                            native_changes=sorted(staged['changed']),
                            retained_role_differences=staged['other_differences'], readers=delta)
    return dict(revision=772, native_freeze_sha256=sha(NATIVE), roles=result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', action='store_true', help='Also check the registered Thor file bytes')
    args = parser.parse_args()
    print(json.dumps(compare(args.installed), indent=2))
