"""Read-only owner handoff using a real, already issued package.

Exercise only the verifier and module pinning. This is not a launch plan.
No lease, role changes, resource installation or model actions.
"""
import hashlib
import json
from pathlib import Path
import runpy
import sys

root = Path.cwd()
issued = json.loads(Path(sys.argv[1]).read_bytes())
cold = issued['cold']
raw = Path(cold['plan']).read_bytes()
assert hashlib.sha256(raw).hexdigest() == cold['plan_sha256']
original = json.loads(raw)
driver = 'tools/serve_recovery/outer_acceptance.py'
outer = runpy.run_path(driver)
plan = {k: original[k] for k in ('runtime_uid', 'runtime_gid', 'package', 'protected')}
plan.update(output=str(Path(sys.argv[2]).resolve(strict=True)),
            scenario='outer_resource_version', limits=outer['LIMITS'],
            sources={name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
                     for name in (driver, 'tools/serve_recovery/acceptance_owner.py',
                                  'tools/serve_recovery/acceptance.py')})
outer['verify_as_owner'](plan)
modules = outer['LEGACY']['load_modules'](plan)
source = (Path(plan['package']['package']) / 'source').resolve(strict=True)
for module in modules:
    assert Path(module.__file__).resolve(strict=True).is_relative_to(source)
print(json.dumps(dict(owner_verified=True, package=plan['package']['manifest_sha256'],
                      sealed_modules=[m.__name__ for m in modules], host_actions=0)))
