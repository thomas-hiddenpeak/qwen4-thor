"""Offline six-version official SDK replay. Pass the local SDK plan and compiler."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import original, matrix, direct


def sdk_matrix(plan, compiler):
    def run(sdk):
        path = Path(plan['sdks'][sdk])
        if sdk.startswith('python'):
            cmd = [path, '-IBWignore', HERE / 'replay.py']
        else:
            cmd = [plan['node'], HERE / 'replay.mjs', path]
            with tempfile.TemporaryDirectory(dir=ROOT/'build') as temporary:
                work = Path(temporary)
                (work/'node_modules').mkdir()
                (work/'node_modules/openai').symlink_to(path.resolve(),target_is_directory=True)
                shutil.copy(HERE/'consumer.mts',work)
                shutil.copy(ROOT/'tools/serve_responses/stream_client.d.mts',work)
                subprocess.run([plan['node'],compiler,'--strict','--noEmit','--pretty','false',
                                '--target','ES2022','--module','NodeNext',work/'consumer.mts'],
                               stdout=sys.stderr,check=True,timeout=90)
        rows=matrix(sdk)
        output=subprocess.check_output(cmd,input=json.dumps(rows).encode(),timeout=90)
        return sdk,json.loads(output)
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(run, original.CLIENTS))


def check(results):
    assert set(results)==set(original.CLIENTS)
    for sdk,report in results.items():
        assert report['version']==sdk.split('-',1)[1]
        cases=report['cases']
        data=matrix(sdk)
        assert set(cases)==set(data) and len(cases)==37
        assert sum(r.get('reject',False) for r in data.values())==17
        for key,row in data.items():
            outcome=('rejected' if row.get('reject') else
                     'missing_terminal' if row.get('missing_terminal') else len(row['messages']))
            assert cases[key]==dict(messages=outcome,status=row['run']['status'],
                                   requests=2 if sdk.startswith('python-') else 1)
    before=json.loads((HERE/'before.json').read_bytes())
    after=direct(True)
    assert len(before)==17 and all(type(v) is int for v in before.values())
    assert set(after)==set(before) and all(isinstance(v,str) and 'Assistant' in v for v in after.values())
    assert after==json.loads((HERE/'after.json').read_bytes())
    installed=json.loads((HERE/'installed.json').read_bytes())
    pins=json.loads((HERE.parent/'serve-inference-contract-release-20261214/registration/packages.json').read_bytes())
    for role,row in installed.items():
        assert row['python']==row['node']
        if role=='source':
            assert row['python']==dict.fromkeys(after,'rejected')
            assert all(original.sha(ROOT/name)==digest for name,digest in row['hashes'].items())
        else:
            assert row['python']==before
            assert all(pins[role]['client_files'][name]==digest for name,digest in row['hashes'].items())
    assert set(installed)=={'primary','fallback','source'}


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--sdk-plan',type=Path)
    parser.add_argument('--tsc',type=Path)
    args=parser.parse_args()
    if args.sdk_plan:
        results=sdk_matrix(json.loads(args.sdk_plan.read_bytes()),args.tsc)
        check(results)
        print(json.dumps(results,indent=2))
    else:
        check(json.loads((HERE/'matrix.json').read_bytes()))
        print('Assistant Run identities, actions and submissions verified')
