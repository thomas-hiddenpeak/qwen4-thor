"""Read the two installed rev786 packages and the frozen candidate tree."""
import gzip
import json
from pathlib import Path
import sys

ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
from tools.ci import release_evidence as evidence, release_preflight as preflight


def read(p):
    return json.loads(p.read_bytes())


def capture(output, commit, sources):
    tree = evidence.Snapshot(ROOT)
    issued = ROOT / 'docs/evidence/serve-reader-provider-release-20261215'
    reg = issued / 'registration'
    packages = read(reg / 'packages.json')
    release = read(issued / 'issued.json')
    parent = read(reg / 'distribution-plan.json')
    record = parent['live_workers']['record']
    plan = preflight.plan_distribution(release, packages, commit, live_worker_record=record)
    source_map = read(sources)
    assert tree.hashes(commit, source_map) == source_map
    preview = preflight.preview_task_transitions(packages, ROOT, sources)
    inputs = {}
    before = preflight.task_bindings(packages, source_maps=inputs)
    assert before == preview['bindings']['previous']
    assert tree.hashes(parent['source_commit'], inputs['primary']) == inputs['primary']
    assert plan['live_workers'] == parent['live_workers']
    checked = {}
    for role, row in packages.items():
        bundle = Path(row['package'])
        service = read(preflight.checked(bundle / 'manifest.json', row['manifest_sha256']))
        engine = bundle / 'engine'
        core = read(preflight.checked(engine / 'manifest.json', row['engine_manifest_sha256']))
        assert row['manager'] == parent['source_commit']
        recorded = parent['roles'][role]['files']
        candidate = plan['roles'][role]
        assert recorded == candidate['files'] | candidate['changes']
        media = preflight.verify_live_workers(bundle, service, plan['live_workers'])
        profile, kinds = preflight.compare_schemas(engine, core, ROOT / 'docs')
        names = {'docs/' + preflight.SCHEMAS[Path(k).stem]: v for k, v in kinds.items()}
        assert tree.hashes(commit, names) == {k: v['candidate'] for k,v in names.items()}
        assert tree.hashes(parent['source_commit'], names) == {k: v['registered'] for k,v in names.items()}
        checked[role] = dict(binary=row['binary'], member_count=len(recorded),
                             media=media, declarations=profile, schemas=names,
                             manifest=row['manifest_sha256'])
    report = dict(previous=parent['source_commit'], source_commit=commit,
                  roles=checked, candidate_packages_built=False, migration_grants=0,
                  model_starts=0, device_registration_changed=False)
    for name, data in [('sources.json.gz', source_map), ('distribution.json.gz',plan),
                       ('preview.json',preview), ('pair.json',report)]:
        raw = (json.dumps(data,indent=2)+'\n').encode()
        (output / name).write_bytes(gzip.compress(raw,mtime=0) if name.endswith('.gz') else raw)
    print('verified', [(k,v['member_count'],len(v['schemas']),[p for p,r in v['schemas'].items()
        if r['changed']]) for k,v in checked.items()])
    print(len(source_map),len(preview['changes']),len(preview['retained_fallback_inputs']),
          preview['needs_review'])


if __name__ == '__main__':
    capture(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
