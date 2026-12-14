"""Read back the issued pair and preview a fixed batch. No build or publication."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent/'serve-inference-contract-release-20261214'
sys.path.insert(0,str(ROOT))
from tools.ci import release_evidence as evidence, release_preflight as preflight

ROLES = ('primary','fallback')
SCORE = {'src/server/eval_model_grading.cpp', 'src/server/eval_model_grading.h',
         'src/server/eval_runs.cpp'}


def read(path):
    return json.loads(path.read_bytes())


def protocol(inputs):
    raw=''.join(f'{path}:{digest}\n' for path,digest in sorted(inputs.items()))
    return sha256(raw.encode()).hexdigest()


def registered(role):
    raw=gzip.decompress((HERE/(role+'-inputs.json.gz')).read_bytes())
    row=read(ISSUED/'registration/packages.json')[role]
    assert sha256(raw).hexdigest()==row['shell']['source_manifest_sha256']
    data=json.loads(raw)
    assert len(data)==1152 and protocol(data)==row['protocol']
    return data


def reference_paths(impact, inputs):
    refs={name:[] for name in inputs}
    for path,row in impact['receipts'].items():
        raw=(ROOT/path).read_bytes()
        assert sha256(raw).hexdigest()==row['sha256']
        observed=json.loads(raw)
        if row['changed_artifacts']:
            continue
        for name,pin in inputs.items():
            if observed['inputs'].get(name)==pin:
                refs[name].append(path)
    return refs


def capture():
    issued=read(ISSUED/'issued.json')
    packages=read(ISSUED/'registration/packages.json')
    frozen=read(HERE/'distribution-plan.json')
    commit=frozen['source_commit']
    impact=read(HERE/'impact.json')
    assert impact['source_commit']==commit
    assert frozen==preflight.plan_distribution(issued,packages,commit)
    repo=evidence.Snapshot(ROOT)
    prior=read(ISSUED/'distribution-plan.json')['source_commit']
    manager=packages['primary']['manager']
    assert manager==packages['fallback']['manager']
    old=preflight.plan_distribution(issued,packages,manager)
    wrong=preflight.plan_distribution(issued,packages,prior)
    mismatch=['source/tools/serve_recovery/profile_live_reuse.py',
              'source/tools/serve_recovery/profile_migration.py']
    assert all(sorted(row['changes'])==mismatch for row in wrong['roles'].values())
    registered_plan=read(ISSUED/'registration/distribution-plan.json')
    assert registered_plan['source_commit']==manager
    assert all(old['roles'][role]['files']==registered_plan['roles'][role]['files']
               for role in ROLES)
    native={role:registered(role) for role in ROLES}
    primary=native['primary']
    assert primary.keys()==native['fallback'].keys()
    assert {name for name,pin in primary.items() if native['fallback'][name]!=pin}==SCORE
    assert repo.hashes(prior,primary)==primary
    desired=repo.hashes(commit,primary)
    assert desired.keys()==primary.keys()
    changes={name:pin for name,pin in desired.items() if primary[name]!=pin}
    assert not SCORE.intersection(changes)
    diff=set(repo.git('diff','--no-renames','--name-only',prior,commit,'--',
                      'src','include','cmake','CMakeLists.txt').decode().splitlines())
    assert diff==changes.keys()
    assert not any(o['changes'] for o in old['roles'].values())
    result=dict(revision=frozen['publication_revision'],source_commit=commit,
                frozen_goals=repo.hashes(commit,[evidence.GOALS])[evidence.GOALS],
                wrong_manager_control=mismatch,
                previous_distribution_source=manager,native_baseline=prior,retained_role_differences=sorted(SCORE),
                native_changes=changes,roles={},model_starts=0,issued=False)
    files=deepcopy(changes)
    for role in ROLES:
        pub=packages[role]
        bundle=Path(pub['package'])
        service=read(preflight.checked(bundle/'manifest.json',issued['publication'][role]))
        check=preflight.verify_distribution(bundle,service,old,role)
        core=read(preflight.checked(bundle/'engine/manifest.json',service['engine_manifest_sha256']))
        preflight.checked(bundle/'engine/q4t',pub['binary'])
        assert core['protocol_sha256']==protocol(native[role])
        _,schemas=preflight.compare_schemas(bundle/'engine',core,ROOT/'docs')
        for member,row in schemas.items():
            name='docs/'+preflight.SCHEMAS[Path(member).stem]
            assert repo.hashes(commit,[name])[name]==row['candidate']
            if row['changed']:
                files[name]=row['candidate']
        target=frozen['roles'][role]
        try:
            preflight.verify_distribution(bundle,service,frozen,role)
        except ValueError as exc:
            assert str(exc)==role+' distribution differs from frozen source: '+', '.join(sorted(target['changes']))
        else:
            raise AssertionError('registered pair cannot stand in for the candidate')
        for member in target['changes']:
            name=member.removeprefix('engine/').split('/',1)[1]
            assert files.setdefault(name,target['files'][member])==target['files'][member]
        result['roles'][role]=dict(previous_readback=check,schemas=schemas,
            projected_protocol=protocol(native[role]|changes),registered_protocol=pub['protocol'])
    result['current_input_references']=reference_paths(impact,files)
    assert all(result['current_input_references'].values())
    source=read(HERE.parent/'serve-matroska-input-20261214/native.json')
    assert result['roles']['primary']['projected_protocol']==source['candidate_protocol']
    return result


if __name__=='__main__':
    print(json.dumps(capture(),indent=2))
