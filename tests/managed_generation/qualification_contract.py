"""Thor L2. The v28 input array comes from two independent release decisions."""
from pathlib import Path
import json
import os
import subprocess
import sys

if not __debug__:
    raise SystemExit('Assertions required')

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deployment_capacity import inventory
from repair_contract import change, read, sha
from tools.serve_recovery import ledger


def compare(exe, work, pair):
    assert os.geteuid() and work.resolve().is_relative_to(Path.cwd()/'.q4t-work')
    work.mkdir(mode=0o700)
    approved = read(pair)
    default = Path.cwd()/'build'
    state = default/'service-native-state'
    before = inventory(state,default)
    fd = int(os.environ['Q4T_MANAGED_LEASE_FD'])
    model = read(Path(approved[0]['root']['package'])/'engine/manifest.json')['model_dir']

    def args(i, j):
        result = ['--model-dir',model]
        for index, prefix in ((i, '--'), (j, '--fallback-')):
            descriptor = approved[index]['root']
            receipt = approved[1-index]['fallback_acceptance']['release']
            result.extend([prefix+'package',descriptor['package'],
                           prefix+'manifest-sha256',descriptor['manifest_sha256'],
                           prefix+'release',receipt['path'], prefix+'release-sha256',receipt['sha256']])
        return result

    def call(options, success=True):
        run = subprocess.run([exe,'service','qualify-release',*options],capture_output=True,
                             env={'PATH':'/nonexistent','Q4T_MANAGED_LEASE_FD':str(fd)},
                             pass_fds=(fd,), timeout=90)
        assert b'/home/' not in run.stdout + run.stderr and b'api_key' not in run.stdout
        if not success:
            assert run.returncode==1 and not run.stdout, (run.returncode,run.stderr[:115])
            return
        assert run.returncode==0 and not run.stderr, (run.returncode,run.stderr[:115])
        body=json.loads(run.stdout)
        record=body['qualification']
        assert body==dict(qualification=record, pair_sha256=ledger.digest(record),
                          deployment_authorized=False,model_actions=False)
        return record

    forward = args(0,1)
    got=call(forward)
    expected={key:{k:v for k,v in row['registry'].items() if k not in ('cycle_id','format')}
              for key,row in zip(('forward','reverse'),approved,strict=True)}
    assert got==dict(expected,format='q4t-native-release-qualification-v1')
    print('PASS both approved directions',flush=True)
    assert call(args(1,0))==dict(got,forward=got['reverse'],reverse=got['forward'])
    # Moving an otherwise identical release changes the exact evidence binding.
    original = Path(forward[forward.index('--fallback-release')+1])
    alternate = work/'alternate.json'
    alternate.write_bytes(original.read_bytes())
    changed = call(change(forward,'--fallback-release',alternate))
    assert got['forward']['qualification_sha256'] != changed['forward']['qualification_sha256']
    replacement = dict(got['forward'],qualification_sha256=changed['forward']['qualification_sha256'])
    assert changed == dict(got,forward=replacement)
    print('PASS provenance affects only its own direction',flush=True)
    release=read(original)
    decision=read(Path(release['acceptance_record']))
    decision['actual_business']['env_abort']=True
    failed=work/'failure.json'
    failed.write_bytes(ledger.canonical(decision))
    alternate.write_bytes(ledger.canonical(dict(release,acceptance_record=str(failed),
                                                acceptance_sha256=sha(failed))))
    negative={
        'rehashed abort':change(change(forward,'--fallback-release',alternate),
                                '--fallback-release-sha256',sha(alternate)),
        'same program':args(0,0),
        'primary manifest': change(forward,'--manifest-sha256','f'*64),
        'backup manifest': change(forward,'--fallback-manifest-sha256','e'*64),
        'primary origin': change(forward,'--release-sha256','d'*64),
        'backup origin': change(forward,'--fallback-release-sha256','c'*64),
        'wrong model': change(forward,'--model-dir','/absent'),
        'write option': [*forward,'--apply','1'],
        'duplicate': [*forward,*forward[:2]],
    }
    for label,options in negative.items():
        call(options,False)
        print('PASS refused',label,flush=True)
    assert before==inventory(state,default)
    return dict(pair_sha256=ledger.digest(got),qualification=got, swapped=True,
                changed_origin=True,denied=list(negative),unchanged=len(before),model_starts=0)


if __name__ == '__main__':
    os.umask(0o077)
    exe, work, pair=map(Path,sys.argv[1:])
    data=compare(exe,work,pair)
    (work/'result.json').write_text(json.dumps(data,indent=2)+'\n')
    print('PASS',data['pair_sha256'])
