"""Read-only check of the registered pair against the frozen source comparison."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.ci import release_evidence as evidence, release_preflight as preflight

RELEASE = HERE.parent / 'serve-inference-contract-release-20261214'
NATIVE = HERE.parent / 'serve-object-write-budget-20261215'
CLIENTS = HERE.parent / 'serve-responses-probability-reader-20261215'
LEGACY = 'docs/evidence/serve-legacy-migration-20261214/change-validation.json'


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def capture():
    review = read(HERE / 'review.json.gz')
    tip = review['source_commit']
    tree = evidence.Snapshot(ROOT)
    base = review['source_delta']['base_commit']
    # Reproduce the original queue and the changes from this one supplement.
    original = evidence.review(ROOT, tip, since_commit=base)
    assert original['groups'] == review['groups']
    assert original['receipts'] == {k: v for k, v in review['receipts'].items() if k != LEGACY}
    missing = sorted(k for k, v in original['source_delta']['inputs'].items()
                     if not v['references_at_level'])
    pub = read(RELEASE / 'issued.json')
    packages = read(RELEASE / 'registration/packages.json')
    plan = read(CLIENTS / 'plan.json')
    actual = preflight.plan_distribution(pub, packages, tip,
                                          live_worker_record=plan['live_workers']['record'])
    assert actual == dict(plan, source_commit=tip)
    # The service manager commit came after native and client qualification.
    parent = read(RELEASE / 'registration/distribution-plan.json')
    assert parent['source_commit'] == base
    sources = read(NATIVE / 'sources.json.gz')
    assert tree.hashes(tip, sources) == sources
    paired = {}
    for role, row in packages.items():
        target = actual['roles'][role]
        installed = parent['roles'][role]['files']
        assert row['manager'] == base and installed == target['files'] | target['changes']
        root = Path(row['package']) / 'engine'
        core = read(preflight.checked(root / 'manifest.json', row['engine_manifest_sha256']))
        assert core['files']['q4t'] == row['binary']
        preflight.checked(root / 'q4t', row['binary'])
        path = root / 'hosted-shell/engine-sources.json'
        inputs = read(preflight.checked(path, row['shell']['source_manifest_sha256']))
        assert preflight.protocol_hash(inputs) == core['protocol_sha256'] == row['protocol']
        if role == 'primary':
            assert tree.hashes(base, inputs) == inputs
        _, schemas = preflight.compare_schemas(root, core, ROOT / 'docs')
        names = {'docs/' + preflight.SCHEMAS[Path(k).stem]: v for k, v in schemas.items()}
        assert tree.hashes(tip, names) == {k: v['candidate'] for k, v in names.items()}
        assert tree.hashes(base, names) == {k: v['registered'] for k, v in names.items()}
        paired[role] = dict(manifest=target['manifest'], binary=row['binary'], schemas=names,
                            locations=len(installed), changes=target['changes'])
    return dict(source_commit=tip, base_commit=base, unreferenced_before=missing,
                roles=paired, candidate_packages_verified=False, model_starts=0)


if __name__ == '__main__':
    print(json.dumps(capture(), indent=2, sort_keys=True))
