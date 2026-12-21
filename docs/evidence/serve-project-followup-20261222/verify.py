"""Reconcile both manual entry points and automatic controls without SDKs."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDS = {'792':'serve-storage-guard-release-20261216','794':'serve-combined-delivery-20261217'}
INTENT = ('bool-version','changed-answer-key','different-job','typed-temperature')
RESULT = ('answer-key','parent','call-id','output','numeric-store','nested-strict','operation',
          'hash','citation','revision','claim')


def check(name, fixed):
    data = json.loads((HERE/name).read_bytes())
    assert data.keys()==RECORDS.keys()
    denied = 0
    for revision, folder in RECORDS.items():
        path = HERE.parent/folder/'issued.json'
        cases = {k:['lookup_invalid' if fixed else 'returned'] for k in INTENT}
        for k in RESULT:
            cases[k] = (['lookup_invalid']*2 if fixed else
                        ['returned','lookup_invalid' if k=='claim' else 'returned'])
        expected = dict(cases=cases,stable=True,reads=[32,16],sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        assert json.dumps(data[revision],sort_keys=True)==json.dumps(expected,sort_keys=True)
        denied += sum(v.count('lookup_invalid') for v in cases.values())
    assert denied==(52 if fixed else 2)
    print(name,denied,'out of 52 conflicts rejected')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    check('before.json',False)
    check('after.json',True)
    cases = {direction+'/'+label:dict(executed_on_handoff=label=='prepared',unchanged=True,revision=792)
             for direction in ('upgrade','rollback') for label in ('prepared','answered')}
    expected = dict(previous_sha256='5a8410204b23dbec210aab9b59ffaaf799b5a75d8ee5b442c4fa417ab474e65a',
                    cases=cases, same_file=dict(legacy='undetected_legacy_conflict',current='lookup_invalid'))
    assert json.dumps(json.loads((HERE/'compat.json').read_bytes()),sort_keys=True)==json.dumps(expected,sort_keys=True)
    previous = HERE.parent/'serve-project-answer-pin-20261222'
    assert (HERE/'cross.json.gz').read_bytes()==(previous/'after.json.gz').read_bytes()
    assert (HERE/'versions.json').read_bytes()==(previous/'versions.json').read_bytes()
    assert json.loads((HERE/'device.json').read_bytes())==dict(
        arch='aarch64',model='NVIDIA Jetson AGX Thor Developer Kit')
    print('4 manual version controls, 16 automatic handoffs, 4 automatic version controls')
    print('Same-file conflict detected on new writes, undetected for legacy single-file results')
