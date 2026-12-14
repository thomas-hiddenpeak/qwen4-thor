"""Compare both registered policies with the new source, without installing a service."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import ModuleType

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'
PRIOR = HERE.parent / 'serve-pressure-recovery-20261214'
sys.path.insert(0, str(ROOT))
from tools.serve_recovery import ledger, profile_memory, profile_policy as policy


def manifest(role):
    raw = gzip.decompress((PRIOR/(role+'-manifest.json.gz')).read_bytes())
    published = json.loads((ISSUED/'registration/packages.json').read_bytes())[role]
    assert sha256(raw).hexdigest() == published['manifest_sha256']
    return json.loads(raw)


def pending(registry, configuration):
    stamp = lambda t: ledger.Stamp('3f0d9b6f-875a-4b64-ad3f-6c2c7c5a2190', t*ledger.SECOND)
    source = policy.initial(registry, stamp(0), configuration)
    light = policy.prepare(source, 'light', 'cold_memory_capacity',
                           '26ebf44e-9f27-4366-8339-2bac6fd04fc3', 0, stamp(1))
    current = policy.finish(light, 1, light['profiles']['light'], stamp(2))
    return policy.prepare(current, 'primary', 'sustained_memory_recovery',
                          'e903c82b-727e-41df-825f-fbee4bf20119', 1, stamp(602))


def compare():
    archived = gzip.decompress((HERE/'rev782.py.gz').read_bytes())
    legacy = ModuleType('registered')
    result = {}
    for role in ('primary', 'fallback'):
        value = manifest(role)
        prefix = 'source/tools/serve_recovery/'
        assert sha256(archived).hexdigest()==value['files'][prefix+'profile_memory.py']
        for name in ('ledger', 'profile_policy', 'profile_contract'):
            path = ROOT/'tools/serve_recovery'/(name+'.py')
            assert sha256(path.read_bytes()).hexdigest()==value['files'][prefix+path.name]
        exec(compile(archived,'rev782/profile_memory.py','exec'),legacy.__dict__)
        reg = value['recovery_profiles']
        state = pending(reg, value['recovery_profile_policy'])
        original = policy.digest(state)
        small, large = [reg['qualifications'][k]['startup_required_bytes']
                        for k in ('light', 'primary')]
        rows = []
        for free in (None, small-1, small, large-1, large):
            observation = None if free is None else dict(total_bytes=128<<30, available_bytes=free)
            before, now = [m.cold(reg,state,observation) for m in (legacy,profile_memory)]
            if free is not None and small <= free < large:
                assert before==dict(ready=False,target=None,reason='memory_headroom')
                assert now==dict(ready=True,target='light',reason='resume_light')
            else:
                assert before==now
            assert original==policy.digest(state)
            rows.append(dict(available=free, registered=before, source=now))
        result[role]=rows
    return result


if __name__=='__main__':
    print(json.dumps(compare(),indent=2))
