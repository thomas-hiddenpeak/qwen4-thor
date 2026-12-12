"""Compare the tested runner with both registered source lineages before the next release."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def compare(paired, prior, manifest, output):
    target = read(manifest)
    assert all(sha((ROOT / k).read_bytes()) == v for k, v in target.items())
    issued = read(HERE.parent / 'serve-audio-shell-release-20261212/issued.json')['publication']
    assert issued['publication_revision'] == 766
    old = {r:read(paired / r / 'inputs/tested-source.json') for r in ('primary','fallback')}
    assert old['primary'].keys() == old['fallback'].keys()
    differences = sorted(k for k in old['primary'] if old['primary'][k] != old['fallback'][k])
    assert differences == ['src/server/eval_model_grading.cpp','src/server/eval_model_grading.h','src/server/eval_runs.cpp']
    branches = {'primary': dict(target), 'fallback': dict(target)}
    output.mkdir(parents=True)
    for path in differences:
        left, base, candidate = prior / 'fallback/source' / path, prior / 'primary/source' / path, ROOT / path
        assert sha(left.read_bytes()) == old['fallback'][path] and sha(base.read_bytes()) == old['primary'][path]
        merged = subprocess.run(['git','merge-file','-p','--',left,base,candidate],
                                check=True,stdout=subprocess.PIPE).stdout
        assert merged != candidate.read_bytes()
        if path.endswith('eval_runs.cpp'):
            assert merged.count(b'ProtectEvalRun(objects, access, run)') == 1
            assert b'ValidateModelCriteria(*criteria);' in merged and b'{"criteria", *criteria}' in merged
        dest = output / 'fallback' / path
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(merged)
        branches['fallback'][path] = sha(merged)
    final = re.search(r'kProtocol\[\] = "([a-f0-9]{64})"', manifest.with_name('chat_protocol_identity.h').read_text())[1]
    result = {'based_on_publication':766, 'business_tested_protocol':read(HERE/'execution.json')['protocol'],
              'proposed_phase_protocol':final,
              'retained_role_differences':differences, 'registered_role':{}}
    for role, new in branches.items():
        folder=paired/role
        assert sha((folder/'bundle/manifest.json').read_bytes()) == issued[role]
        changes = {p:{'from':old[role].get(p),'to':new.get(p)} for p in sorted(set(old[role])|set(new))
                   if old[role].get(p) != new.get(p)}
        assert all(change['to'] for change in changes.values())
        result['registered_role'][role] = {'manifest_sha256':issued[role],
            'old_source_list_sha256':sha((folder/'inputs/tested-source.json').read_bytes()),
            'old_inputs':len(old[role]), 'planned_inputs':len(new), 'changes':changes,
            'added':sum(row['from'] is None for row in changes.values())}
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('paired','prior','manifest','out'):
        parser.add_argument('--'+arg,type=Path,required=True)
    args=parser.parse_args()
    result=compare(args.paired,args.prior,args.manifest,args.out)
    (args.out/'scope.json').write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
